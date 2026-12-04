"""Layout analysis: columns, reading order, running headers, captions, paragraph blocks.

Usage:
  python layout.py --work /app/work [--max-block-chars 900]

Reads <work>/pages.json, writes <work>/blocks.json and <work>/layout.json.
Block ids are p<page>.b<n> with n counted in reading order within the page, so an
anchor can be rebuilt from the page and the ordinal alone.
"""
from __future__ import annotations

import argparse
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import (CAPTION_RE, PAGE_NO_RE, heading_candidates, norm_space,  # noqa: E402
                      repair_smallcaps, read_json, sentences, write_json)

BANNER_RE = re.compile(
    r"^(arxiv:\S+|doi:\s*10\.|https?://|proceedings of|conference on|journal of|"
    r"vol\.\s*\d+|issn\b|©|copyright\b)", re.IGNORECASE)
SECTION_END = re.compile(r"[.!?\u3002\uff01\uff1f][\"')\]]?$")


def content_width(lines):
    lens = sorted(len(ln) for ln in lines if len(ln.strip()) > 20)
    if not lens:
        return 0
    return lens[int(len(lens) * 0.9)]


def find_gutter(lines, width):
    """Best split column: a whitespace band with text on both sides.

    Among all surviving positions the widest contiguous run wins and its centre is
    returned, so the split falls in the middle of the inter-column gap instead of at
    the first position that happens to be blank.
    """
    if width < 40:
        return None, 0.0
    candidates = [ln.ljust(width) for ln in lines if len(ln.strip()) > 40]
    if len(candidates) < 8:
        return None, 0.0
    valid = []
    for pos in range(20, width - 20):
        frac = sum(1 for ln in candidates if ln[pos] == " ") / len(candidates)
        if frac < 0.9:
            continue
        both = sum(1 for ln in candidates if ln[:pos].strip() and ln[pos + 1:].strip())
        if both < 0.4 * len(candidates):
            continue
        valid.append((pos, frac, both))
    if not valid:
        return None, 0.0
    runs, current = [], [valid[0]]
    for item in valid[1:]:
        if item[0] == current[-1][0] + 1:
            current.append(item)
        else:
            runs.append(current)
            current = [item]
    runs.append(current)
    best_run = max(runs, key=lambda r: (len(r), max(x[1] for x in r), max(x[2] for x in r)))
    centre = best_run[len(best_run) // 2]
    return centre[0], centre[1]


def split_line(line, gutter):
    """Split one physical line at the widest gap near the page gutter.

    Justified two-column text is ragged at the column edge, so a fixed split position
    cuts words on the longest lines. Instead, search for a whitespace run of at least
    three characters within +/-12 of the gutter and cut in its middle; when no such
    run exists the line runs through the gap and is kept as a spanning line.
    """
    if gutter is None or len(line) <= gutter:
        return [(0, line)]
    best = None
    for m in re.finditer(r" {3,}", line):
        start, end = m.start(), m.end()
        mid = (start + end) // 2
        if abs(mid - gutter) > 12:
            continue
        if not line[:start].strip() or not line[end:].strip():
            continue
        if best is None or (end - start) > (best[1] - best[0]):
            best = (start, end)
    if best is None:
        left, right = line[:gutter], line[gutter:]
        if not right.strip():
            return [(0, line)]
        if not left.strip():
            return [(1, right)]
        left_end = len(left.rstrip()) - 1
        right_start = len(right) - len(right.lstrip())
        if left_end >= gutter - 1 and right_start <= 1:
            return [(2, (left.rstrip() + " " + right.lstrip()).strip())]
        return [(0, left), (1, right)]
    start, end = best
    return [(0, line[:start]), (1, line[end:])]


def dedupe_headers(pages):
    """Detect running headers/footers: short lines repeated across pages."""
    freq = {}
    for pg in pages:
        for ln in set(ln.strip() for ln in pg["lines"] if ln.strip()):
            if len(ln) < 90:
                freq[ln] = freq.get(ln, 0) + 1
    threshold = max(3, len(pages) // 3)
    repeated = {ln for ln, n in freq.items() if n >= threshold}
    dropped = {}
    for pg in pages:
        keep = []
        for ln in pg["lines"]:
            s = ln.strip()
            if not s:
                keep.append(ln)
                continue
            if s in repeated or PAGE_NO_RE.match(s) or BANNER_RE.match(s):
                dropped[pg["page"]] = dropped.get(pg["page"], 0) + 1
                continue
            keep.append(ln)
        pg["lines"] = keep
    return repeated, dropped


TAIL_HEAD = re.compile(
    r"^(?P<before>.{20,}?)\s{3,}(?P<head>\d{1,2}(?:\.\d{1,2}){0,2}\.?\s+[A-Z][A-Za-z0-9\-\s]{2,48})$")


def split_tail_heading(text):
    """A heading printed at the end of a figure/table row: '... 256   4. Experiments'."""
    m = TAIL_HEAD.match(text.strip())
    if not m:
        return None
    head = m.group("head").strip()
    if heading_candidates(head) is None:
        return None
    return m.group("before").strip(), head


def assemble(segments, page, max_chars, typical_width):
    """segments: list of (col, band, text) in reading order -> blocks."""
    blocks = []
    para = []
    counter = [0]

    def flush():
        if not para:
            return
        text = " ".join(t for t, _n in para).strip()
        lines = [n for _t, n in para]
        para.clear()
        if not text:
            return
        for chunk in pack(text, max_chars):
            counter[0] += 1
            blocks.append({"id": f"p{page}.b{counter[0]}", "page": page, "kind": "body",
                           "text": chunk, "lines": [min(lines), max(lines)], "section": None})

    def emit_heading(s, head, lineno):
        flush()
        counter[0] += 1
        blocks.append({"id": f"p{page}.b{counter[0]}", "page": page, "kind": "heading",
                       "text": s, "text_clean": repair_smallcaps(s), "level": head[0], "title": head[1],
                       "lines": [lineno, lineno], "section": None})

    for _col, _band, text, lineno in segments:
        s = text.strip()
        if not s:
            flush()
            continue
        tail = split_tail_heading(s)
        if tail:
            before, head_text = tail
            para.append((before, lineno))
            flush()
            emit_heading(head_text, heading_candidates(head_text), lineno)
            continue
        head = heading_candidates(s)
        is_short = len(s) <= max(30, 0.72 * typical_width)
        numbered = bool(re.match(r"^\d{1,2}(?:\.\d{1,2}){0,2}\.?\s+\S", s))
        looks_like_heading = bool(head) and (is_short or numbered) and len(s.split()) <= 12
        if looks_like_heading and not SECTION_END.search(s):
            emit_heading(s, head, lineno)
            continue
        if CAPTION_RE.match(s):
            flush()
            counter[0] += 1
            blocks.append({"id": f"p{page}.b{counter[0]}", "page": page, "kind": "caption",
                           "text": s, "lines": [lineno, lineno], "section": None})
            continue
        para.append((s, lineno))
        if is_short and SECTION_END.search(s):
            flush()
    flush()
    return blocks


def pack(text, max_chars):
    """Split an over-long paragraph at sentence boundaries without losing text."""
    if len(text) <= max_chars:
        return [text]
    out, buf = [], ""
    for sent in sentences(text):
        if buf and len(buf) + len(sent) + 1 > max_chars:
            out.append(buf.strip())
            buf = sent
        else:
            buf = (buf + " " + sent).strip()
    if buf:
        out.append(buf.strip())
    return out or [text[:max_chars]]


def process_material(mat, max_chars, force_single=False):
    pages = [dict(p) for p in mat["pages"]]
    width = max((p["width"] for p in pages), default=0)
    gutters = []
    for pg in pages:
        g, frac = find_gutter(pg["lines"], pg["width"])
        pg["gutter"] = g
        pg["gutter_frac"] = round(frac, 3)
        if g is not None:
            gutters.append(g)
    two_col = False
    gutter = None
    for pg in pages:
        g = pg.get("gutter")
        if g is not None and abs(pg.get("gutter_frac", 0) - 1.0) < 0.1:
            pg["own_gutter"] = g
        else:
            pg["own_gutter"] = None
    own = [pg["own_gutter"] for pg in pages if pg.get("own_gutter")]
    if len(own) >= max(2, int(0.4 * len(pages))):
        med = statistics.median(own)
        close = [g for g in own if abs(g - med) <= 8]
        if len(close) >= max(2, int(0.4 * len(pages))):
            two_col = True
            gutter = int(statistics.median(close))
    for pg in pages:
        if not two_col or force_single:
            pg["gutter"] = None
        else:
            own_g = pg.get("own_gutter")
            pg["gutter"] = own_g if (own_g and abs(own_g - gutter) <= 12) else gutter
    if force_single:
        two_col = False
    repeated, dropped = dedupe_headers(pages)

    blocks = []
    for pg in pages:
        segs = []
        band = 0
        for lineno, ln in enumerate(pg["lines"], 1):
            parts = split_line(ln, pg["gutter"])
            if any(c == 2 for c, _t in parts):
                band += 1
            for col, text in parts:
                segs.append((col, band, text, lineno))
        if pg["gutter"] is None:
            ordered = [(0, 0, t, n) for _c, _b, t, n in segs]
        else:
            # reading order: bands top to bottom; inside a band left column then right
            bands = {}
            for col, b, text, n in segs:
                bands.setdefault(b, {"span": [], 0: [], 1: []})
                bands[b]["span" if col == 2 else col].append((text, n))
            ordered = []
            for b in sorted(bands):
                for text, n in bands[b]["span"]:
                    ordered.append((2, b, text, n))
                for text, n in bands[b][0]:
                    ordered.append((0, b, text, n))
                for text, n in bands[b][1]:
                    ordered.append((1, b, text, n))
        lengths = sorted(len(t.strip()) for _c, _b, t, _n in ordered if len(t.strip()) > 20)
        typical = lengths[int(len(lengths) * 0.8)] if lengths else pg["width"]
        page_blocks = assemble(ordered, pg["page"], max_chars, typical)
        for i, blk in enumerate(page_blocks, 1):
            blk["id"] = f"p{pg['page']}.b{i}"
        blocks.extend(page_blocks)

    # A "heading" whose text recurs is a running header, a table cell or a panel label.
    body_texts = {}
    for b in blocks:
        if b["kind"] != "heading":
            key = re.sub(r"\s+", " ", b["text"]).strip().casefold()
            body_texts[key] = body_texts.get(key, 0) + 1
    heading_counts = {}
    for b in blocks:
        if b["kind"] == "heading":
            key = re.sub(r"\s+", " ", b["text"]).strip().casefold()
            heading_counts[key] = heading_counts.get(key, 0) + 1
    for b in blocks:
        if b["kind"] == "heading":
            key = re.sub(r"\s+", " ", b["text"]).strip().casefold()
            if body_texts.get(key, 0) >= 2 or heading_counts.get(key, 0) >= 3:
                b["kind"] = "body"
                b.pop("level", None)
                b.pop("title", None)

    # Figure/table labels look like headings but are followed only by more labels.
    # A real section heading is followed by running prose within the next few blocks.
    for i, b in enumerate(blocks):
        if b["kind"] != "heading":
            continue
        ahead = [x for x in blocks[i + 1:i + 5] if x["kind"] == "body"]
        if not any(len(x["text"]) >= 120 for x in ahead):
            b["kind"] = "body"
            b.pop("level", None)
            b.pop("title", None)

    return {
        "source": mat["source"],
        "sha256": mat.get("sha256", ""),
        "two_column": two_col,
        "gutter": gutter,
        "pages": len(pages),
        "blocks": blocks,
        "dropped_lines": dropped,
        "repeated_headers": sorted(repeated)[:10],
        "page_width": width,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-block-chars", type=int, default=900)
    ap.add_argument("--single-column", action="store_true",
                    help="ignore column detection and keep the raw line order")
    args = ap.parse_args()

    store = read_json(os.path.join(args.work, "pages.json"))
    if not store or not store.get("materials"):
        print("layout: pages.json missing or empty; run extract.py first")
        return 2
    out = {"materials": [], "counts": {}}
    multi = len(store["materials"]) > 1
    for mi, mat in enumerate(store["materials"]):
        if not mat.get("pages"):
            out["materials"].append({"source": mat["source"], "blocks": [], "error": "no text"})
            continue
        res = process_material(mat, args.max_block_chars, args.single_column)
        if multi:  # keep block ids unique across materials
            prefix = f"m{mi + 1}:"
            for b in res["blocks"]:
                b["id"] = prefix + b["id"]
        out["materials"].append(res)
        kinds = {}
        for b in res["blocks"]:
            kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
        out["counts"][res["source"]] = {"blocks": len(res["blocks"]), "kinds": kinds,
                                        "two_column": res["two_column"], "gutter": res["gutter"]}
        print(f"layout: {res['source']} two_column={res['two_column']} gutter={res['gutter']} "
              f"blocks={len(res['blocks'])} kinds={kinds}")
    write_json(os.path.join(args.work, "blocks.json"), out)

    flat = []
    for m in out["materials"]:
        flat.extend(m.get("blocks", []))
    print("wrote", os.path.join(args.work, "blocks.json"), "total blocks", len(flat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
