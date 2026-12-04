#!/usr/bin/env python3
"""Score a SciParse-Pro result against a gold annotation.

    python tools/score.py --gold benchmarks/gold/S2.gold.json --pred records/dev/out/S2/result.json

Metrics (all reported separately, never merged into one opaque number):

* `cer`          character error rate of the concatenated text in reading order
* `block_f1`     one-to-one block matching by text similarity
* `order_aoa`    reading-order accuracy: LCS of the matched gold index sequence
                 over the number of matched blocks
* `cell_acc`     table cell text accuracy (exact match after normalisation)
* `eq_recall`    display equations found by number or by text
* `bbox_iou`     mean IoU of matched block boxes (evidence sanity)

This script is also the reference implementation of the benchmark contract
documented in benchmarks/README.md.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00ad", "")
    return re.sub(r"\s+", " ", text).strip().casefold()


def ratio(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def cer(pred: str, gold: str) -> float:
    if not gold:
        return 0.0 if not pred else 1.0
    return round(1.0 - ratio(pred, gold), 4)


def lcs(a: list[int], b: list[int]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, start=1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def iou(a: list[float], b: list[float]) -> float:
    dx = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    dy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = dx * dy
    if inter <= 0:
        return 0.0
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / area if area > 0 else 0.0


SKIP_TYPES = {"running_head", "running_foot", "empty"}


def physical_parts(t: dict) -> list[tuple[int, list[float], int]]:
    """(page, bbox, row_offset) for each physical part of a predicted table.

    A table that continues across pages is one logical table with two parts, so
    gold (which annotates pages separately) must be compared against the part
    that sits on its page, not against the logical table's first box.
    """
    parts = t.get("parts") or []
    if len(parts) > 1:
        return [(p["page"], p["bbox"], p.get("row_offset", 0)) for p in parts]
    return [(t.get("page", 0), t.get("bbox", [0, 0, 0, 0]), 0)]


def score(gold: dict, pred: dict) -> dict:
    g_blocks = [b for b in gold.get("blocks", []) if b.get("type") not in SKIP_TYPES]
    order = gold.get("reading_order") or [b["id"] for b in gold["blocks"]]
    by_id = {b["id"]: b for b in gold.get("blocks", [])}
    g_seq = [by_id[i] for i in order if i in by_id and by_id[i].get("type") not in SKIP_TYPES]

    p_blocks = [b for b in pred.get("blocks", []) if b.get("type") not in SKIP_TYPES]

    pairs: list[tuple[float, int, int]] = []
    for i, pb in enumerate(p_blocks):
        pt = norm(pb.get("text", ""))
        for j, gb in enumerate(g_seq):
            gt = norm(gb.get("text", ""))
            if not pt or not gt:
                continue
            r = ratio(pt, gt)
            if r >= 0.45:
                pairs.append((r, i, j))
    pairs.sort(reverse=True)
    used_p: set[int] = set()
    used_g: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for r, i, j in pairs:
        if i in used_p or j in used_g:
            continue
        used_p.add(i)
        used_g.add(j)
        matches.append((i, j, r))
    matches.sort()

    seq = [j for _i, j, _r in matches]
    ao = lcs(seq, sorted(seq)) / len(seq) if seq else 0.0

    pred_text = " ".join(norm(b.get("text", "")) for b in p_blocks)
    gold_text = " ".join(norm(b.get("text", "")) for b in g_seq)
    matched_pred = " ".join(norm(p_blocks[i].get("text", "")) for i, _j, _r in matches)
    matched_gold = " ".join(norm(g_seq[j].get("text", "")) for _i, j, _r in matches)

    tp = len(matches)
    precision = tp / len(p_blocks) if p_blocks else 0.0
    recall = tp / len(g_seq) if g_seq else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    mean_iou = 0.0
    if matches:
        vals = [iou(p_blocks[i].get("bbox", [0, 0, 0, 0]), g_seq[j].get("bbox", [0, 0, 0, 0]))
                for i, j, _r in matches]
        mean_iou = sum(vals) / len(vals)

    cell_total = cell_ok = 0
    table_recall = 0
    g_tables = gold.get("tables", []) or []
    p_tables = pred.get("tables", []) or []
    flat: list[tuple[int, list[float], int, dict]] = []
    for pt in p_tables:
        for page, bbox, off in physical_parts(pt):
            flat.append((page, bbox, off, pt))
    used_parts: set[int] = set()
    for gt in g_tables:
        best, best_k = 0.0, -1
        for k, (page, bbox, _off, _pt) in enumerate(flat):
            if k in used_parts:
                continue
            if gt.get("page") and page and gt["page"] != page:
                continue
            ov = iou(gt.get("bbox", [0, 0, 0, 0]), bbox)
            if ov > best:
                best, best_k = ov, k
        if best_k >= 0 and best > 0.25:
            used_parts.add(best_k)
            table_recall += 1
            _page, _bbox, off, pt = flat[best_k]
            pcells = {(c["r"] - off, c["c"]): norm(c.get("text", ""))
                      for c in pt.get("cells", []) if c["r"] >= off}
            for gc in gt.get("cells", []):
                cell_total += 1
                key = (gc["r"], gc["c"])
                if key in pcells and pcells[key] == norm(gc.get("text", "")):
                    cell_ok += 1
        else:
            cell_total += sum(1 for _ in gt.get("cells", []))
    cell_acc = cell_ok / cell_total if cell_total else None

    g_eq = gold.get("equations", []) or []
    p_eq = pred.get("equations", []) or []
    p_nums = {norm(e.get("number", "")) for e in p_eq if e.get("number")}
    p_texts = [norm(e.get("text", "")) for e in p_eq]
    eq_hits = 0
    for ge in g_eq:
        num = norm(ge.get("number", ""))
        if num and num in p_nums:
            eq_hits += 1
        elif any(ratio(norm(ge.get("text", "")), t) >= 0.6 for t in p_texts):
            eq_hits += 1
    eq_recall = eq_hits / len(g_eq) if g_eq else None

    return {
        "doc_id": gold.get("doc_id"),
        "pages": {"gold": gold.get("pages"), "pred": pred.get("pages")},
        "blocks": {"gold": len(g_seq), "pred": len(p_blocks), "matched": tp},
        "cer": cer(pred_text, gold_text),
        "cer_matched": cer(matched_pred, matched_gold),
        "block_precision": round(precision, 4),
        "block_recall": round(recall, 4),
        "block_f1": round(f1, 4),
        "order_aoa": round(ao, 4),
        "bbox_iou": round(mean_iou, 4),
        "tables": {"gold": len(g_tables), "pred": len(p_tables), "matched": table_recall,
                   "cell_acc": round(cell_acc, 4) if cell_acc is not None else None},
        "equations": {"gold": len(g_eq), "pred": len(p_eq),
                      "recall": round(eq_recall, 4) if eq_recall is not None else None},
        "status": pred.get("status"),
        "quality": (pred.get("quality") or {}).get("score"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)
    gold = json.loads(Path(args.gold).read_text(encoding="utf-8"))
    pred = json.loads(Path(args.pred).read_text(encoding="utf-8"))
    res = score(gold, pred)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
