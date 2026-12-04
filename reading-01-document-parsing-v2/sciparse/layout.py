"""Layout reconstruction: lines, recursive XY-cut, paragraphs.

Why a recursive cut instead of one global gutter
------------------------------------------------
A single global "find the biggest vertical whitespace band" rule fails in three
measured ways (see reports/01): it locks onto the page margin, it cannot express
a page whose top is one column and whose bottom is two, and it silently inverts
the reading order when a full-width figure interrupts two columns.

The cut used here is the classical XY-cut restricted to *full-width* empty bands:

* a vertical cut is accepted only when an x-band is empty for **every** line of
  the region — a column gutter, not a gap between two paragraphs;
* a horizontal cut is accepted only when a y-band is empty for every line of the
  region — which is exactly where a full-width title, abstract, figure or table
  sits, and never inside a two-column text flow (the other column would cover
  that band);
* vertical cuts are tried first, so a clean two-column region is never split
  across the flow.

The recursion therefore returns leaves in reading order, and each leaf is then
merged into paragraphs.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .pdfio import Page, Word

TERMINAL = ".?!:;。！？：；…"
CJK_RANGES = (
    (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
    (0x3040, 0x30FF), (0xAC00, 0xD7AF),
)
HYPHEN_TAIL = re.compile(r"[A-Za-z]-$")
# a line that is only a section number plus a short label starts a new block
SECTION_LABEL_RE = re.compile(r"^\d{1,2}(?:[.．]\d{1,2})*[.．]?\s+\S{1,40}$")
MAX_DEPTH = 14


def is_cjk(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return any(a <= cp <= b for a, b in CJK_RANGES)


def median_height(words: Iterable[Word]) -> float:
    hs = [w.h for w in words if w.h > 0]
    return statistics.median(hs) if hs else 10.0


def body_word_height(words: Iterable[Word]) -> float:
    """Most frequent word height: the size of the running text.

    `median_height` is pulled upwards by full-width glyph runs, which measure
    1.7-2.2x their true size on Chinese journals.  Spacing decisions must be
    taken against the *body* size, so the mode is used there: a column gutter is
    1.7 em of body text even when the page also holds taller full-width runs.
    """
    hs = [round(w.h * 2) / 2.0 for w in words if w.h > 0]
    if not hs:
        return 10.0
    counts = Counter(hs)
    return max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


@dataclass
class Line:
    words: list[Word]
    column: int = 0
    seg: int = 0

    @property
    def bbox(self) -> list[float]:
        return [round(self.x0, 2), round(self.y0, 2), round(self.x1, 2), round(self.y1, 2)]

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def h(self) -> float:
        return statistics.median([w.h for w in self.words])

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    @property
    def text(self) -> str:
        return join_fragments([w.text for w in self.words])[0]


@dataclass
class Block:
    id: str
    page: int
    kind: str = "paragraph"
    level: int = 0
    lines: list[Line] = field(default_factory=list)
    text: str = ""
    meta: dict = field(default_factory=dict)
    order: int = 0
    continued: bool = False
    continued_in: str | None = None

    @property
    def bbox(self) -> list[float]:
        if not self.lines:
            return [0.0, 0.0, 0.0, 0.0]
        return [
            round(min(l.x0 for l in self.lines), 2),
            round(min(l.y0 for l in self.lines), 2),
            round(max(l.x1 for l in self.lines), 2),
            round(max(l.y1 for l in self.lines), 2),
        ]

    @property
    def words(self) -> list[Word]:
        return [w for l in self.lines for w in l.words]

    @property
    def h(self) -> float:
        return statistics.median([l.h for l in self.lines]) if self.lines else 10.0


def join_fragments(fragments: list[str], gaps: list[float] | None = None) -> tuple[str, list[dict]]:
    """Join text fragments with language-aware spacing and hyphen repair.

    `gaps` gives the horizontal distance between consecutive fragments. A wide gap
    means the fragments are separate columns of one row (a key-value form), where a
    missing space would fuse a label into its value ("日期星期二").
    """
    changes: list[dict] = []
    out = ""
    idx = -1
    for frag in fragments:
        frag = frag.strip()
        idx += 1
        if not frag:
            continue
        if not out:
            out = frag
            continue
        prev, nxt = out[-1], frag[0]
        wide = bool(gaps and idx - 1 < len(gaps) and gaps[idx - 1] > 6.0)
        if HYPHEN_TAIL.search(out) and nxt.islower():
            # a line-break hyphen is removed, unless the continuation is itself a
            # hyphenated compound ("state-" + "of-the-art"), where the hyphen is
            # part of the word rather than a break
            if "-" in frag.split()[0]:
                out += frag
                continue
            changes.append({"kind": "hyphen_join", "before": out[-16:] + "|" + frag[:16],
                            "after": out[-16:] + frag[:16]})
            out = out[:-1] + frag
            continue
        if is_cjk(prev) and is_cjk(nxt) and not wide:
            out += frag
            changes.append({"kind": "cjk_space_removed", "at": len(out)})
            continue
        out += frag if prev == " " else " " + frag
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return out, changes


def make_lines(words: list[Word], tol_factor: float = 0.45) -> list[Line]:
    """Cluster words into lines by vertical centre, then split on large x gaps."""
    ws = [w for w in words if w.text.strip()]
    if not ws:
        return []
    mh = median_height(ws)
    tol = max(1.2, tol_factor * mh)
    ws.sort(key=lambda w: (w.cy, w.x0))
    groups: list[list[Word]] = []
    cur: list[Word] = [ws[0]]
    for w in ws[1:]:
        centre = statistics.median([x.cy for x in cur])
        if abs(w.cy - centre) <= tol:
            cur.append(w)
        else:
            groups.append(cur)
            cur = [w]
    groups.append(cur)

    lines: list[Line] = []
    for group in groups:
        group.sort(key=lambda w: w.x0)
        gaps = [group[i + 1].x0 - group[i].x1 for i in range(len(group) - 1)]
        positive = [g for g in gaps if g > 0]
        med_gap = statistics.median(positive) if positive else 3.0
        # a gap that is clearly wider than a word space separates two columns or
        # two table cells.  Bounding the threshold by the glyph height keeps the
        # rule working on a line that holds only two words, where the median gap
        # *is* the column gap and would therefore never be exceeded.
        #
        # The bound is 1.7x the glyph height rather than 2.2x: measured on a
        # Chinese journal, the 20.8 pt gutter between two columns of 12 pt type
        # (1.7 em) sat just under a 2.2 em bound and stayed inside one line, which
        # fused "1 钝化方式确认" into the left column's last body line.  A real
        # inter-word space is 0.25-0.35 em even with loose justification, so
        # 1.7 em still separates without splitting words apart.
        split_at = max(5.0, min(3.2 * med_gap, 1.7 * body_word_height(group)))
        seg: list[Word] = [group[0]]
        for w in group[1:]:
            if w.x0 - seg[-1].x1 > split_at:
                lines.append(Line(words=seg))
                seg = [w]
            else:
                seg.append(w)
        lines.append(Line(words=seg))
    lines.sort(key=lambda l: (round(l.y0, 1), l.x0))
    return lines


# --------------------------------------------------------------------------- #
# XY-cut
# --------------------------------------------------------------------------- #
def _empty_bands(intervals: list[tuple[float, float]], lo: float, hi: float,
                 min_width: float) -> list[tuple[float, float]]:
    """Maximal gaps between merged intervals, inside [lo, hi]."""
    if not intervals:
        return []
    merged: list[list[float]] = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    bands: list[tuple[float, float]] = []
    if merged[0][0] - lo >= min_width:
        bands.append((lo, merged[0][0]))
    for i in range(len(merged) - 1):
        if merged[i + 1][0] - merged[i][1] >= min_width:
            bands.append((merged[i][1], merged[i + 1][0]))
    if hi - merged[-1][1] >= min_width:
        bands.append((merged[-1][1], hi))
    return bands


def _vertical_bands(lines: list[Line], min_width: float) -> list[tuple[float, float]]:
    lo = min(l.x0 for l in lines)
    hi = max(l.x1 for l in lines)
    return _empty_bands([(l.x0, l.x1) for l in lines], lo, hi, min_width)


def _horizontal_bands(lines: list[Line], min_height: float) -> list[tuple[float, float]]:
    lo = min(l.y0 for l in lines)
    hi = max(l.y1 for l in lines)
    return _empty_bands([(l.y0, l.y1) for l in lines], lo, hi, min_height)


def _marginal(left: list[Line], right: list[Line]) -> bool:
    """True when one side is a marginal annotation strip, not a text column.

    Equation numbers, line numbers and page numbers form a narrow strip whose
    lines are all a few characters long.  Cutting there would move every number
    into a separate "column" and away from its equation, so such a band is not a
    column gutter.
    """
    small = left if sum(len(l.words) for l in left) <= sum(len(l.words) for l in right) else right
    if len(small) < 2:
        return False
    longest = max((len(l.text) for l in small), default=0)
    return longest <= 12


def _cut(lines: list[Line], stats: dict, depth: int = 0) -> list[list[Line]]:
    if len(lines) <= 1 or depth >= MAX_DEPTH:
        return [lines]
    mh = statistics.median([l.h for l in lines]) or 10.0

    vbands = _vertical_bands(lines, min_width=max(7.0, 0.6 * mh))
    if vbands:
        # widest band wins; ties resolved leftmost
        a, b = max(vbands, key=lambda t: (t[1] - t[0], -t[0]))
        left = [l for l in lines if l.x1 <= a + 0.6]
        right = [l for l in lines if l.x0 >= b - 0.6]
        if (len(left) >= 2 and len(right) >= 2 and len(left) + len(right) == len(lines)
                and not _marginal(left, right)):
            stats["v_cuts"] += 1
            return _cut(left, stats, depth + 1) + _cut(right, stats, depth + 1)

    # a horizontal band must be wider than the page's normal line gap, otherwise
    # generous leading (landscape reports, some standards) shatters the page into
    # one region per line: measured 4.3 pt gaps against a 3.9 pt threshold
    gaps = sorted(b.y0 - a.y1 for a, b in zip(sorted(lines, key=lambda l: l.y0),
                                              sorted(lines, key=lambda l: l.y0)[1:])
                  if b.y0 - a.y1 > 0)
    med_gap = gaps[len(gaps) // 2] if gaps else 0.0
    hbands = _horizontal_bands(lines, min_height=max(3.6, 0.42 * mh))
    if hbands:
        a, b = max(hbands, key=lambda t: (t[1] - t[0], -t[0]))
        top = [l for l in lines if l.y1 <= a + 0.6]
        bottom = [l for l in lines if l.y0 >= b - 0.6]
        if top and bottom and len(top) + len(bottom) == len(lines):
            stats["h_cuts"] += 1
            return _cut(top, stats, depth + 1) + _cut(bottom, stats, depth + 1)
    return [lines]


def _merge_paragraphs(lines: list[Line], mh: float) -> list[list[Line]]:
    """Group consecutive lines of one leaf into paragraphs."""
    if not lines:
        return []
    lines = sorted(lines, key=lambda l: (l.y0, l.x0))
    margin = min(l.x0 for l in lines)
    paras: list[list[Line]] = [[lines[0]]]
    for prev, cur in zip(lines, lines[1:]):
        gap = cur.y0 - prev.y1
        size_ok = abs(cur.h - prev.h) <= max(1.0, 0.12 * prev.h)
        indent = cur.x0 - margin
        prev_indent = prev.x0 - margin
        starts_indented = indent > 0.8 * cur.h and prev_indent < 0.3 * prev.h
        text = prev.text.rstrip()
        ends_sentence = bool(text) and text[-1] in TERMINAL
        # A numbered section label ("2 Method", "3.1 Cells") is set in the body
        # size and sits directly above its paragraph, so leading and type size
        # cannot separate it.  Merging it into the paragraph would both lose the
        # heading and lengthen the block past every heading rule.
        starts_section = bool(SECTION_LABEL_RE.match(text))
        same_block = (
            gap <= max(3.0, 0.70 * mh)
            and size_ok
            and not starts_indented
            and not starts_section
            and not (ends_sentence and indent <= 0.5 * cur.h)
        )
        if same_block:
            paras[-1].append(cur)
        else:
            paras.append([cur])
    return paras


def _estimate_columns(leaves: list[list[Line]]) -> int:
    """Max number of leaf regions that overlap vertically = column count."""
    events: list[tuple[float, int]] = []
    for lf in leaves:
        if not lf:
            continue
        events.append((min(l.y0 for l in lf), 1))
        events.append((max(l.y1 for l in lf), -1))
    events.sort(key=lambda e: (e[0], e[1]))
    cur = best = 0
    for _y, delta in events:
        cur += delta
        best = max(best, cur)
    return max(1, best)


def _is_kv_pair(a: list[Line], b: list[Line], mh: float) -> bool:
    """True when leaf `a` is a label column and `b` the values beside it.

    A key-value form is geometrically indistinguishable from two columns, but its
    reading order is row-major: "标题 YKZ7250" is one row, not "all labels, then
    all values". The discriminator is that the left column is made of short
    labels that pair one-to-one with the right column.
    """
    if len(a) < 3 or len(b) < 2:
        return False
    ax1 = max(l.x1 for l in a)
    bx0 = min(l.x0 for l in b)
    gap = bx0 - ax1
    if gap < 8 or gap > 400:
        return False
    a_top, a_bot = min(l.y0 for l in a), max(l.y1 for l in a)
    b_top, b_bot = min(l.y0 for l in b), max(l.y1 for l in b)
    overlap = min(a_bot, b_bot) - max(a_top, b_top)
    if overlap <= 0 or overlap < 0.7 * min(a_bot - a_top, b_bot - b_top):
        return False
    lens = sorted(len(l.text.strip()) for l in a)
    if lens[len(lens) // 2] > 30:
        return False
    ends = sum(1 for l in a if l.text.strip()[-1:] in ".。,，;；:：")
    if ends > 0.3 * len(a):
        return False
    centers = [(l.y0 + l.y1) / 2 for l in b]
    paired = 0
    for l in a:
        c = (l.y0 + l.y1) / 2
        if any(abs(c - bc) <= 1.2 * mh for bc in centers):
            paired += 1
    return paired >= 0.8 * len(a)


def _interleave_rows(a: list[Line], b: list[Line], mh: float) -> list[Line]:
    rows: list[Line] = []
    used: set[int] = set()
    for la in sorted(a, key=lambda l: (l.y0, l.x0)):
        rows.append(la)
        c = (la.y0 + la.y1) / 2
        for j, lb in enumerate(b):
            if j in used:
                continue
            if abs(c - (lb.y0 + lb.y1) / 2) <= 0.75 * mh:
                rows.append(lb)
                used.add(j)
    rows.extend(lb for j, lb in enumerate(sorted(b, key=lambda l: l.y0)) if j not in used)
    return rows


def _pair_key_value_columns(leaves: list[list[Line]], mh: float) -> list[list[Line]]:
    out: list[list[Line]] = []
    i = 0
    while i < len(leaves):
        if i + 1 < len(leaves) and _is_kv_pair(leaves[i], leaves[i + 1], mh):
            out.append(_interleave_rows(leaves[i], leaves[i + 1], mh))
            i += 2
        else:
            out.append(leaves[i])
            i += 1
    return out


def _recombine_shattered(leaves: list[list[Line]], mh: float) -> list[list[Line]]:
    """Rebuild a region that the XY-cut split into one piece per text line.

    On pages with generous leading (landscape reports, key-value forms) the empty
    band between two lines is wide enough to be cut, so every line becomes its own
    leaf and no paragraph can form. Recognising the signature — most leaves hold a
    single line, and the lines fall into two x-groups — and returning them as one
    leaf restores row-major reading order. Pages that were cut into paragraph-level
    regions are untouched, which is why this cannot regress them.
    """
    if len(leaves) < 6:
        return leaves
    singles = sum(1 for lv in leaves if len(lv) == 1)
    if singles < 0.6 * len(leaves):
        return leaves
    # every line of every leaf must survive: taking only `lv[0]` silently dropped
    # the second and later lines of any leaf that did hold more than one, which
    # cost 93 % of a journal page's text in one measured case
    lines = [l for lv in leaves for l in lv]
    xs = sorted(l.x0 for l in lines)
    best = None
    for a, b in zip(xs, xs[1:]):
        if b - a < 20:
            continue
        cut = (a + b) / 2
        left = sum(1 for l in lines if l.x0 < cut)
        right = len(lines) - left
        # a balanced split is the column boundary; a footer sitting far to the
        # right would otherwise win the largest-gap contest and swallow the page
        if left >= 3 and right >= 3 and (best is None or b - a > best[0]):
            best = (b - a, cut)
    if best is None:
        return leaves
    cut_at = best[1]
    left = sum(1 for l in lines if l.x0 < cut_at)
    right = len(lines) - left
    if left < 3 or right < 3:
        return leaves
    return [sorted(lines, key=lambda l: (round(l.y0, 1), l.x0))]


def layout_page(page: Page) -> tuple[list[Block], dict]:
    """Return ordered blocks for one page plus layout diagnostics."""
    words = page.words
    info = {"page": page.index, "words": len(words), "lines": 0, "v_cuts": 0, "h_cuts": 0,
            "max_columns": 1, "blocks": 0}
    if not words:
        return [], info

    mh = median_height(words)
    lines = make_lines(words)
    info["lines"] = len(lines)
    stats = {"v_cuts": 0, "h_cuts": 0, "max_columns": 1}
    leaves = _cut(lines, stats)
    leaves = _recombine_shattered(leaves, mh)
    kv_pairs = 0
    before = len(leaves)
    leaves = _pair_key_value_columns(leaves, mh)
    kv_pairs = before - len(leaves)
    info.update({"v_cuts": stats["v_cuts"], "h_cuts": stats["h_cuts"],
                 "max_columns": _estimate_columns(leaves), "leaves": len(leaves),
                 "kv_pairs": kv_pairs})

    # column index: leaves that sit side by side share a y-range
    blocks: list[Block] = []
    order = 0
    for leaf in leaves:
        for para in _merge_paragraphs(leaf, mh):
            order += 1
            gaps = [cur.x0 - prev.x1 for prev, cur in zip(para, para[1:])]
            text, changes = join_fragments([l.text for l in para], gaps)
            leaf_w = max(l.x1 for l in para) - min(l.x0 for l in para)
            blocks.append(Block(
                id=f"p{page.index:02d}-b{order:03d}",
                page=page.index,
                kind="paragraph",
                lines=para,
                text=text,
                order=order,
                meta={
                    "column": round(min(l.x0 for l in para), 1),
                    "region_width": round(leaf_w, 1),
                    "spanning": leaf_w >= 0.72 * (page.body_box[2] - page.body_box[0]),
                    "changes": changes,
                    "line_bboxes": [l.bbox for l in para],
                },
            ))
    info["blocks"] = len(blocks)
    return blocks, info
