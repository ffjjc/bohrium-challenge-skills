#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 9: graph structure & schema validation (lightweight SHACL equivalent).

Checks node id uniqueness, entity/relation type legality, endpoint validity,
required-field completeness, evidence link integrity, unit presence, self-loop,
and duplicate detection. Structure conformance does NOT certify scientific
correctness; it only catches mechanical errors.

Usage:
  python validate.py --work /app/work
Exit code: 0 if no errors, 1 if errors present.
"""
import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

SELF_LOOP_ALLOWED = {"part_of", "is_a", "conjunction"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--schema", default=None, help="path to schema.json")
    args = ap.parse_args()
    work = Path(args.work)

    schema_path = Path(args.schema) if args.schema else (Path(__file__).resolve().parent.parent / "schema.json")
    schema = common.read_json(schema_path)
    valid_types = set(schema["entity_types"].keys())
    valid_preds = set(schema["relation_types"].keys())

    entities = common.read_json(work / "entities.json").get("entities", [])
    rels = common.read_json(work / "relations.json").get("relations", [])
    paras = common.read_json(work / "paragraphs.json").get("paragraphs", [])
    para_idx = {(p["source_id"], str(p["paragraph_id"])) for p in paras}

    errors, warnings = [], []
    ids = [e.get("id") for e in entities]

    # id uniqueness
    dup_ids = [k for k, v in Counter(ids).items() if v > 1]
    if dup_ids:
        errors.append(f"duplicate node ids: {dup_ids}")
    node_set = set(ids)

    # entity checks
    for e in entities:
        nid = e.get("id")
        if not e.get("entity_type") in valid_types:
            errors.append(f"node {nid}: illegal entity_type {e.get('entity_type')!r}")
        if not e.get("canonical_name"):
            errors.append(f"node {nid}: missing canonical_name")
        srcs = e.get("sources", [])
        if not srcs:
            warnings.append(f"node {nid}: no source evidence")
        for s in srcs:
            if not s.get("paragraph_id") or not s.get("quote"):
                errors.append(f"node {nid}: source missing paragraph_id/quote")
            if (s.get("source_id"), str(s.get("paragraph_id"))) not in para_idx:
                warnings.append(f"node {nid}: evidence paragraph not found "
                                f"({s.get('source_id')}, {s.get('paragraph_id')})")

    # relation checks
    rel_key = Counter()
    for r in rels:
        rid = r.get("id")
        if r.get("predicate") not in valid_preds:
            errors.append(f"relation {rid}: illegal predicate {r.get('predicate')!r}")
        if r.get("subject") not in node_set:
            errors.append(f"relation {rid}: subject {r.get('subject')!r} not a node")
        if r.get("object") not in node_set:
            errors.append(f"relation {rid}: object {r.get('object')!r} not a node")
        if r.get("subject") == r.get("object") and r.get("predicate") not in SELF_LOOP_ALLOWED:
            warnings.append(f"relation {rid}: self-loop on {r.get('predicate')}")
        if not r.get("evidence") and (r.get("qualifiers") or {}).get("evidence_strength") != "implied":
            warnings.append(f"relation {rid}: no evidence")
        for ev in r.get("evidence", []):
            if (ev.get("source_id"), str(ev.get("paragraph_id"))) not in para_idx:
                warnings.append(f"relation {rid}: evidence paragraph not found "
                                f"({ev.get('source_id')}, {ev.get('paragraph_id')})")
        q = r.get("qualifiers") or {}
        if "value" in q and q["value"] not in (None, "") and "unit" not in q:
            errors.append(f"relation {rid}: quantitative value lacks unit field")
        import json as _json
        rel_key[(r.get("subject"), r.get("predicate"), r.get("object"),
                 _json.dumps(r.get("qualifiers") or {}, sort_keys=True))] += 1

    for k, v in rel_key.items():
        if v > 1:
            warnings.append(f"duplicate relation triple {k} x{v}")

    common.write_json({"errors": errors, "warnings": warnings,
                       "node_count": len(entities), "relation_count": len(rels)},
                      work / "validation.json")
    print(f"validation: {len(errors)} errors, {len(warnings)} warnings")
    for e in errors:
        print("  ERROR:", e)
    for w in warnings:
        print("  WARN :", w)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
