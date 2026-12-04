#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 6 (evidence half): verify that every claimed quote is actually present
in the referenced paragraph. Prevents hallucinated evidence.

Reads paragraphs.json + entities.json + relations.json, writes
evidence_report.json. Exit code 0 = all evidence verified; 1 = some misses.

Usage:
  python verify_evidence.py --work /app/work
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def build_index(paragraphs):
    idx = {}
    for p in paragraphs:
        idx[(p.get("source_id"), str(p.get("paragraph_id")))] = p.get("text", "")
    return idx


def check_quote(idx, source_id, paragraph_id, quote):
    text = idx.get((source_id, str(paragraph_id)), "")
    if not text:
        return False, "paragraph not found"
    hit, _ = common.find_best_quote(quote, text)
    return hit, (None if hit else "quote not found verbatim/tokens")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work)

    paragraphs = common.read_json(work / "paragraphs.json")["paragraphs"]
    idx = build_index(paragraphs)

    report = {"total": 0, "hit": 0, "miss": 0, "items": []}
    all_hit = True

    entities = []
    if (work / "entities.json").exists():
        entities = common.read_json(work / "entities.json").get("entities", [])
    relations = []
    if (work / "relations.json").exists():
        relations = common.read_json(work / "relations.json").get("relations", [])

    for ent in entities:
        for src in ent.get("sources", []):
            q = src.get("quote", "")
            if not q:
                continue
            report["total"] += 1
            ok, why = check_quote(idx, src.get("source_id"), src.get("paragraph_id"), q)
            report["hit" if ok else "miss"] += 1
            if not ok:
                all_hit = False
            report["items"].append({
                "kind": "entity", "id": ent.get("id"),
                "source_id": src.get("source_id"), "paragraph_id": src.get("paragraph_id"),
                "ok": ok, "why": why, "quote": q[:200],
            })

    for rel in relations:
        for ev in rel.get("evidence", []):
            q = ev.get("quote", "")
            if not q:
                continue
            report["total"] += 1
            ok, why = check_quote(idx, ev.get("source_id"), ev.get("paragraph_id"), q)
            report["hit" if ok else "miss"] += 1
            if not ok:
                all_hit = False
            report["items"].append({
                "kind": "relation", "id": rel.get("id"),
                "source_id": ev.get("source_id"), "paragraph_id": ev.get("paragraph_id"),
                "ok": ok, "why": why, "quote": q[:200],
            })

    common.write_json(report, work / "evidence_report.json")
    print(f"evidence checked={report['total']} hit={report['hit']} miss={report['miss']}")
    sys.exit(0 if all_hit else 1)


if __name__ == "__main__":
    main()
