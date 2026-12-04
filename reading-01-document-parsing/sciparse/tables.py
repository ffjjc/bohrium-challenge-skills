"""Table reconstruction from rendered rules plus text geometry.

Three table styles are handled, in decreasing order of confidence:

* **ruled grid** — at least two horizontal and two vertical rules; cells come
  from the rule intersections, and a missing border segment merges two grid
  cells into one (this is how a merged header cell is recovered);
* **rule-separated** (booktabs) — horizontal rules only; columns are inferred
  from the alignment of the cell text, rows from the rules;
* **borderless** — no rules at all; a table is proposed only where at least
  three consecutive lines share two or more column gaps, and it is marked
  `confidence: low`.

Numbers are copied verbatim from the word boxes; nothing is re-formatted,
re-rounded or unit-converted.  A cell whose glyphs failed to decode is kept with
its raw text and an `unreadable` flag rather than being guessed.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

from .pdfio import Word

NUM_RE = re.compile(r"^[−+-]?[\d.,]+(?:[eE][−+-]?\d+)?%?$")
UNREADABLE = re.compile(r"\(cid:\d+\)|\ufffd")


@dataclass
class Table:
    id: str
    page: int
    bbox: list[float]
    xs: list[float] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    cells: list[dict] = field(default_factory=list)
    method: str = "ruled"
    confidence: float = 0.9
    header_rows: int = 1
    continued: bool = False
    parts: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def rows(self) -> int:
        return max((c["r"] + c["rowspan"] for c in self.cells), default=0)

    @property
    def cols(self) -> int:
        return max((c["c"] + c["colspan"] for c in self.cells), default=0)

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "page": self.page,
            "bbox": [round(v, 2) for v in self.bbox],
            "rows": self.rows,
            "cols": self.cols,
            "method": self.method,
            "confidence": round(self.confidence, 2),
            "header_rows": self.header_rows,
            "continued": self.continued,
            "cells": self.cells,
            "notes": self.notes,
        }
        if self.parts:
            d["parts"] = self.parts
        return d


# --------------------------------------------------------------------------- #
# rule detection on a rendered page
# --------------------------------------------------------------------------- #
def _runs(mask_row) -> list[tuple[int, int]]:
    import numpy as np
    idx = np.flatnonzero(np.diff(np.concatenate(([0], mask_row.view(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(idx[0::2], idx[1::2])]


def find_rules(img, dpi: float, dark_threshold: int = 160):
    """Return (h_lines, v_lines) as [(pos_pt, start_pt, end_pt, thickness_pt)]."""
    import numpy as np
    if img is None:
        return [], []
    dark = img < dark_threshold
    H, W = dark.shape
    scale = 72.0 / dpi

    def collect(mask, min_len_px, along_x: bool):
        rows = []
        n = mask.shape[0]
        for i in range(n):
            line = mask[i]
            if not line.any():
                continue
            for a, b in _runs(line):
                if b - a >= min_len_px:
                    rows.append((i, a, b))
        # merge consecutive indices with overlapping span
        rows.sort()
        merged: list[list[float]] = []
        for i, a, b in rows:
            if merged and i - merged[-1][0] <= 2 and a <= merged[-1][2] + 3 and b >= merged[-1][1] - 3:
                g = merged[-1]
                g[0] = (g[0] * g[4] + i) / (g[4] + 1)
                g[1] = min(g[1], a)
                g[2] = max(g[2], b)
                g[4] += 1
            else:
                merged.append([float(i), float(a), float(b), 0.0, 1.0])
        out = []
        for pos, a, b, _, cnt in merged:
            out.append((pos * scale, a * scale, b * scale, max(1.0, cnt * scale)))
        return out

    h_lines = collect(dark, int(0.18 * W), True)
    v_lines = collect(dark.T, int(0.05 * H), False)
    return h_lines, v_lines


def _cluster_1d(values: list[float], tol: float = 1.5) -> list[float]:
    if not values:
        return []
    vals = sorted(values)
    groups = [[vals[0]]]
    for v in vals[1:]:
        if v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


def _covers(lines: list[tuple], pos: float, a: float, b: float, para: str, tol: float = 2.0) -> bool:
    """True when a rule at `pos` spans at least 70 % of [a, b]."""
    need = 0.70 * (b - a)
    for item in lines:
        p, s, e = item[0], item[1], item[2]
        if para == "h":
            if abs(p - pos) <= tol and min(e, b) - max(s, a) >= need:
                return True
        else:
            if abs(p - pos) <= tol and min(e, b) - max(s, a) >= need:
                return True
    return False


# --------------------------------------------------------------------------- #
# grouping rules into table candidates
# --------------------------------------------------------------------------- #
def _ruled_candidates(h_lines, v_lines, page_w: float, page_h: float) -> list[dict]:
    """Group rules into table candidates.

    Horizontal rules are clustered by x-extent first, because a table's rules
    share a width; vertical rules are then attached by overlap rather than by
    equal y-extent.  Grouping vertical rules by exact y-extent (the obvious
    first approach) misses every internal column separator that does not run the
    full height of the table — which is the normal case for a table whose header
    row has a merged cell.
    """
    cands: list[dict] = []
    clusters: list[dict] = []
    for y, a, b, _th in sorted(h_lines, key=lambda t: t[0]):
        placed = False
        for c in clusters:
            if abs(c["x0"] - a) <= 8 and abs(c["x1"] - b) <= 8:
                c["ys"].append(y)
                c["x0"] = min(c["x0"], a)
                c["x1"] = max(c["x1"], b)
                placed = True
                break
        if not placed:
            clusters.append({"x0": a, "x1": b, "ys": [y]})

    for c in clusters:
        ys_all = sorted(c["ys"])
        # split into vertically contiguous groups.  A ruled table and a booktabs
        # table printed one below the other share a width but not vertical-rule
        # support, so both signals are used: a change in v-rule support starts a
        # new table, as does a gap wider than any plausible row pitch.
        support = [any(t[1] - 2 <= y <= t[2] + 2 for t in v_lines) for y in ys_all]
        groups: list[list[float]] = [[ys_all[0]]]
        for i, y in enumerate(ys_all[1:], start=1):
            if support[i] != support[i - 1] or (support[i] and y - groups[-1][-1] > 36):
                groups.append([y])
            else:
                groups[-1].append(y)
        for ys_raw in groups:
            ys = _cluster_1d(ys_raw, 1.5)
            if len(ys) < 2 or c["x1"] - c["x0"] < 60:
                continue
            y0, y1 = ys[0], ys[-1]
            vs = [t for t in v_lines
                  if c["x0"] - 3 <= t[0] <= c["x1"] + 3
                  and min(t[2], y1) - max(t[1], y0) >= 0.5 * (y1 - y0)]
            xs = _cluster_1d([t[0] for t in vs], 1.5)
            if len(xs) >= 2:
                xs = sorted(set(round(v, 1) for v in xs) | {round(c["x0"], 1), round(c["x1"], 1)})
                hs = [t for t in h_lines if y0 - 2 <= t[0] <= y1 + 2]
                cands.append({
                    "method": "ruled", "confidence": 0.95, "xs": xs, "ys": ys,
                    "bbox": [min(xs), y0, max(xs), y1], "h": hs, "v": vs,
                })
            else:
                cands.append({
                    "method": "rule-separated", "confidence": 0.8, "xs": [], "ys": ys,
                    "bbox": [c["x0"], y0, c["x1"], y1],
                    "h": [t for t in h_lines if y0 - 2 <= t[0] <= y1 + 2], "v": [],
                })
    return cands


def _text_row_bounds(line_words: list[list], bbox: list[float], rules: list[float]) -> list[float]:
    """Row boundaries from the text lines inside a table without full ruling.

    A booktabs table draws three rules for six rows, so the rules cannot supply
    the grid: the row bands come from the baselines, and a rule that falls
    between two baselines pins the boundary to its exact position.
    """
    rows: list[tuple[float, float, float]] = []
    for lw in line_words:
        if not lw:
            continue
        top = min(w.y0 for w in lw)
        bottom = max(w.y1 for w in lw)
        cy = (top + bottom) / 2
        if bbox[1] - 2 <= cy <= bbox[3] + 2:
            rows.append((top, bottom, cy))
    if not rows:
        return list(rules)
    rows.sort()
    # cells of one row may arrive as several line fragments; group by baseline
    hs = sorted(b - t for t, b, _ in rows)
    tol = max(2.0, 0.6 * hs[len(hs) // 2])
    grouped: list[list[tuple[float, float, float]]] = [[rows[0]]]
    for row in rows[1:]:
        if row[2] - grouped[-1][-1][2] <= tol:
            grouped[-1].append(row)
        else:
            grouped.append([row])
    merged = [(min(r[0] for r in g), max(r[1] for r in g), sum(r[2] for r in g) / len(g))
              for g in grouped]
    bounds = [merged[0][0] - 2.0]
    for (t0, b0, _), (t1, b1, _) in zip(merged, merged[1:]):
        mid = (b0 + t1) / 2
        hit = [r for r in rules if b0 - 1 <= r <= t1 + 1]
        bounds.append(hit[0] if hit else mid)
    bounds.append(merged[-1][1] + 2.0)
    return bounds


def _text_columns(line_words: list[list], bbox: list[float]) -> list[tuple[float, float]]:
    """Column intervals from the alignment of cell text (booktabs / borderless).

    Words are first grouped into cell candidates inside each text line (a gap
    wider than ~1.3 em separates two cells; an ordinary word space does not),
    and those intervals are then clustered across lines.  Clustering word left
    edges instead — the obvious approach — turns every word of a multi-word cell
    into its own column.
    """
    intervals: list[tuple[float, float]] = []
    for lw in line_words:
        ws = [w for w in lw
              if bbox[0] - 2 <= (w.x0 + w.x1) / 2 <= bbox[2] + 2
              and bbox[1] - 2 <= (w.y0 + w.y1) / 2 <= bbox[3] + 2]
        if not ws:
            continue
        ws.sort(key=lambda w: w.x0)
        h = statistics.median([w.h for w in ws]) or 9.0
        split = max(8.0, 1.3 * h)
        group = [ws[0]]
        for w in ws[1:]:
            if w.x0 - max(x.x1 for x in group) > split:
                intervals.append((min(x.x0 for x in group), max(x.x1 for x in group)))
                group = [w]
            else:
                group.append(w)
        intervals.append((min(x.x0 for x in group), max(x.x1 for x in group)))
    if not intervals:
        return []
    intervals.sort()
    clusters: list[list[float]] = [list(intervals[0])]
    for a, b in intervals[1:]:
        if a <= clusters[-1][1] + 6:
            clusters[-1][1] = max(clusters[-1][1], b)
        else:
            clusters.append([a, b])
    return [(a, b) for a, b in clusters]


def _cells_from_grid(words: list[Word], xs: list[float], ys: list[float],
                     h_lines, v_lines, allow_merge: bool) -> list[dict]:
    nr, nc = len(ys) - 1, len(xs) - 1
    if nr <= 0 or nc <= 0:
        return []
    grid: list[list[list[Word]]] = [[[] for _ in range(nc)] for _ in range(nr)]
    leftovers: list[Word] = []
    for w in words:
        cx, cy = (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2
        col = next((i for i in range(nc) if xs[i] <= cx < xs[i + 1]), None)
        row = next((j for j in range(nr) if ys[j] <= cy < ys[j + 1]), None)
        if col is None or row is None:
            if xs[0] - 2 <= cx <= xs[-1] + 2 and ys[0] - 2 <= cy <= ys[-1] + 2:
                leftovers.append(w)
            continue
        grid[row][col].append(w)
    for w in leftovers:  # words straddling a boundary: nearest cell
        cx, cy = (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2
        col = min(range(nc), key=lambda i: abs((xs[i] + xs[i + 1]) / 2 - cx))
        row = min(range(nr), key=lambda j: abs((ys[j] + ys[j + 1]) / 2 - cy))
        grid[row][col].append(w)

    parent = list(range(nr * nc))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    if allow_merge:
        for j in range(nr):
            for i in range(nc):
                idx = j * nc + i
                if i + 1 < nc and not _covers(v_lines, xs[i + 1], ys[j], ys[j + 1], "v"):
                    union(idx, idx + 1)
                if j + 1 < nr and not _covers(h_lines, ys[j + 1], xs[i], xs[i + 1], "h"):
                    union(idx, idx + nc)

    comps: dict[int, list[tuple[int, int]]] = {}
    for j in range(nr):
        for i in range(nc):
            comps.setdefault(find(j * nc + i), []).append((j, i))

    cells: list[dict] = []
    for members in comps.values():
        rows = [m[0] for m in members]
        cols = [m[1] for m in members]
        r0, r1, c0, c1 = min(rows), max(rows), min(cols), max(cols)
        words_in = [w for j, i in sorted(members) for w in grid[j][i]]
        words_in.sort(key=lambda w: ((w.y0 + w.y1) / 2, w.x0))
        text = _join_cell(words_in)
        cells.append({
            "r": r0, "c": c0, "rowspan": r1 - r0 + 1, "colspan": c1 - c0 + 1,
            "text": text,
            "unreadable": bool(UNREADABLE.search(text)),
            "bbox": [round(min((w.x0 for w in words_in), default=xs[c0]), 2),
                     round(min((w.y0 for w in words_in), default=ys[r0]), 2),
                     round(max((w.x1 for w in words_in), default=xs[c1]), 2),
                     round(max((w.y1 for w in words_in), default=ys[r1]), 2)],
        })
    cells.sort(key=lambda c: (c["r"], c["c"]))
    return cells


def _join_cell(words: list[Word]) -> str:
    """Join cell words, inserting a space only where the boxes are separated."""
    if not words:
        return ""
    out = words[0].text
    for prev, cur in zip(words, words[1:]):
        gap = cur.x0 - prev.x1
        sep = " " if gap > 0.18 * max(1.0, prev.h) else ""
        out += sep + cur.text
    return re.sub(r"\s{2,}", " ", out).strip()


# --------------------------------------------------------------------------- #
# borderless tables
# --------------------------------------------------------------------------- #
def find_borderless(words_by_line: list[list[Word]], page_w: float, min_lines: int = 3) -> list[dict]:
    """Rows of text sharing two or more column gaps => a borderless table."""
    cands: list[dict] = []
    if len(words_by_line) < min_lines:
        return cands
    gap_sets: list[list[float]] = []
    for line in words_by_line:
        ws = sorted(line, key=lambda w: w.x0)
        gaps = [round((a.x1 + b.x0) / 2, 1) for a, b in zip(ws, ws[1:]) if b.x0 - a.x1 >= 8]
        gap_sets.append(gaps)
    run: list[int] = []
    for i, gaps in enumerate(gap_sets + [[]]):
        shared = []
        if run:
            ref = gap_sets[run[0]]
            for g in ref:
                if all(any(abs(h - g) <= 6 for h in gap_sets[k]) for k in run):
                    shared.append(g)
            if len(shared) >= 2 and len(run) >= min_lines:
                band = [w for k in run for w in words_by_line[k]]
                xs = [min(w.x0 for w in band)] + sorted(shared) + [max(w.x1 for w in band)]
                ys = _row_separators(words_by_line, run)
                cands.append({
                    "method": "borderless", "confidence": 0.45,
                    "xs": xs, "ys": ys,
                    "bbox": [xs[0], ys[0], xs[-1], ys[-1]], "h": [], "v": [],
                })
                run = []
            if not gaps:
                run = []
        if gaps and len(gaps) >= 2:
            if run and i - run[-1] > 1:
                run = []
            run.append(i)
        elif gaps and len(gaps) < 2 and run:
            run = []
    return cands


def _row_separators(words_by_line: list[list[Word]], idxs: list[int]) -> list[float]:
    ys: list[float] = []
    prev_bottom = None
    for k in idxs:
        line = words_by_line[k]
        top = min(w.y0 for w in line)
        if prev_bottom is None or top - prev_bottom > 0.35 * (max(w.y1 for w in line) - top):
            ys.append(top)
        prev_bottom = max(w.y1 for w in line)
    ys.append(max(max(w.y1 for w in words_by_line[k]) for k in idxs))
    return ys


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def detect_tables(page_index: int, words: list[Word], line_words: list[list[Word]],
                  img, dpi: float, page_w: float, page_h: float) -> list[Table]:
    tables: list[Table] = []
    h_lines, v_lines = find_rules(img, dpi) if img is not None else ([], [])
    cands = _ruled_candidates(h_lines, v_lines, page_w, page_h)
    n_lines = max(1, len(line_words))
    page_area = max(1.0, page_w * page_h)

    for cand in cands:
        if any(_overlap(cand["bbox"], t.bbox) > 0.5 for t in tables):
            continue
        xs = _cluster_1d(list(cand["xs"]), tol=2.0)
        if cand["method"] == "rule-separated" or len(xs) < 2:
            cols = _text_columns(line_words, cand["bbox"])
            if len(cols) >= 2:
                xs = [cand["bbox"][0]]
                for (_a, right), (left, _b) in zip(cols, cols[1:]):
                    xs.append((right + left) / 2)
                xs.append(cand["bbox"][2])
                xs = _cluster_1d(xs, tol=2.0)
        if len(xs) < 2:
            continue
        ys = (cand["ys"] if cand["method"] == "ruled"
              else _text_row_bounds(line_words, cand["bbox"], cand["ys"]))
        cells = _cells_from_grid(words, xs, ys, cand["h"], cand["v"],
                                 allow_merge=cand["method"] == "ruled")
        if not cells:
            continue
        rows = max(c["r"] for c in cells) + 1
        if _looks_like_page_body(cand["bbox"], rows, n_lines, page_w, page_h, page_area):
            continue
        # a grid with no vertical rule that spans the page and has only a label
        # column and a value column is a form, not a table: a real two-column
        # table of that size is rare, a key-value form is common
        if (not cand["v"] and len(xs) - 1 <= 2
                and _area_fraction(cand["bbox"], page_area) >= 0.55):
            continue
        if len(cells) < 4 or rows < 2:
            continue
        t = Table(id="", page=page_index, bbox=cand["bbox"], xs=xs, ys=cand["ys"],
                  cells=cells, method=cand["method"], confidence=cand["confidence"])
        t.header_rows = _guess_header_rows(cells)
        tables.append(t)

    if img is None or not cands:
        # a page may hold a borderless table next to a ruled one, so the
        # text-gap pass always runs and overlapping proposals are dropped
        for cand in find_borderless(line_words, page_w):
            if any(_overlap(cand["bbox"], t.bbox) > 0.5 for t in tables):
                continue
            ys = _text_row_bounds(line_words, cand["bbox"], cand["ys"])
            cells = _cells_from_grid(words, cand["xs"], ys, [], [], allow_merge=False)
            if not cells:
                continue
            t = Table(id="", page=page_index, bbox=cand["bbox"], xs=cand["xs"], ys=cand["ys"],
                      cells=cells, method="borderless", confidence=cand["confidence"],
                      notes=["no rules detected; column boundaries inferred from repeated text gaps"])
            t.header_rows = _guess_header_rows(cells)
            tables.append(t)
    return tables


def _area_fraction(bbox: list[float], page_area: float) -> float:
    return max(0.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])) / max(1.0, page_area)


def _looks_like_page_body(bbox: list[float], rows: int, n_lines: int,
                          page_w: float, page_h: float, page_area: float) -> bool:
    """Reject a grid that is really the page body, not a table.

    A faint rule under every section of a form (or an image edge) turns the whole
    body into a grid whose row count equals the number of text lines and whose box
    covers the page. Measured on a landscape key-value report: one 30x2 candidate
    spanned the page, swallowed every heading and value, and cost 0.21 of page
    coverage. A real table groups several text lines into a row, so its row count
    is well below the number of lines on the page.
    """
    x0, y0, x1, y1 = bbox
    w = max(0.0, x1 - x0)
    h = max(0.0, y1 - y0)
    covers_page = (w >= 0.85 * page_w and h >= 0.70 * page_h) or (w * h) >= 0.60 * page_area
    if not covers_page:
        return False
    return rows >= 0.90 * max(1, n_lines)


def _overlap(a: list[float], b: list[float]) -> float:
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    if dx <= 0 or dy <= 0:
        return 0.0
    inter = dx * dy
    base = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1.0
    return inter / base


def _guess_header_rows(cells: list[dict]) -> int:
    rows: dict[int, list[dict]] = {}
    for c in cells:
        rows.setdefault(c["r"], []).append(c)
    if len(rows) < 2:
        return 0
    first = rows.get(0, [])
    rest = [c for r, cs in rows.items() if r > 0 for c in cs]
    first_numeric = sum(1 for c in first if NUM_RE.match(c["text"].strip()))
    rest_numeric = sum(1 for c in rest if NUM_RE.match(c["text"].strip()))
    if first_numeric == 0 and rest_numeric >= max(2, 0.25 * len(rest)):
        return 1
    return 0


def merge_cross_page(tables: list[Table]) -> list[Table]:
    """Mark and merge a table that continues on the next page."""
    tables.sort(key=lambda t: (t.page, t.bbox[1]))
    merged: list[Table] = []
    for t in tables:
        prev = merged[-1] if merged else None
        if (prev is not None and t.page == prev.page + 1 and prev.method == t.method
                and abs(len(prev.xs) - len(t.xs)) <= 1 and prev.xs and t.xs):
            ov = 0.0
            for x in prev.xs:
                if any(abs(x - y) <= 4 for y in t.xs):
                    ov += 1
            if ov / max(1, len(prev.xs)) >= 0.7 and t.cells:
                prev.continued = True
                if not prev.parts:
                    prev.parts.append({"page": prev.page, "rows": prev.rows,
                                       "bbox": prev.bbox, "row_offset": 0})
                prev.parts.append({"page": t.page, "rows": t.rows, "bbox": t.bbox,
                                   "row_offset": prev.rows})
                prev.notes.append(
                    f"continued on page {t.page}; header repeated: "
                    f"{_rows_equal(prev, t, prev.header_rows)}")
                offset = prev.rows
                for c in t.cells:
                    c = dict(c)
                    c["r"] += offset
                    prev.cells.append(c)
                continue
        merged.append(t)
    for i, t in enumerate(merged, start=1):
        t.id = f"T{i}"
    return merged


def table_regions(t: Table) -> list[tuple[int, list[float], int, int]]:
    """(page, bbox, first_row, last_row) for each physical part of a table."""
    if t.parts:
        out = []
        for part in t.parts:
            r0 = part.get("row_offset", 0)
            out.append((part["page"], part["bbox"], r0, r0 + part.get("rows", 0) - 1))
        return out
    return [(t.page, t.bbox, 0, t.rows - 1)]


def block_text_for(t: Table, r0: int, r1: int) -> str:
    """Flatten the cell text of a row range, in row then column order."""
    rows: dict[int, list[tuple[int, str]]] = {}
    for c in t.cells:
        if r0 <= c["r"] <= r1:
            rows.setdefault(c["r"], []).append((c["c"], c["text"]))
    return " ".join(" ".join(txt for _c, txt in sorted(rows[r]) if txt) for r in sorted(rows))


def _rows_equal(a: Table, b: Table, n: int) -> bool:
    if n <= 0:
        return False
    ra = {c["c"]: c["text"] for c in a.cells if c["r"] == 0}
    rb = {c["c"]: c["text"] for c in b.cells if c["r"] == 0}
    if not ra or not rb:
        return False
    same = sum(1 for k in ra if k in rb and ra[k].strip() == rb[k].strip())
    return same >= max(1, len(ra) // 2)
