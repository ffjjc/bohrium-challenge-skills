#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 12: assemble the official result.json.

Merges all intermediates into the output contract: case_id, honest status,
input manifest, graph (nodes/edges), alignments, conflicts, queries,
uncertainty, change records, and evidence verification stats.

Usage:
  python assemble.py --work /app/work --out /app/output [--status success|partial|unable|rejected]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def _load_opt(path, key, default):
    p = Path(path)
    if not p.exists():
        return default
    d = common.read_json(p)
    return d.get(key, default)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--status", default=None)
    ap.add_argument("--status-reason", default="")
    args = ap.parse_args()
    work = Path(args.work)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    meta = common.read_json(work / "meta.json")
    papers = common.read_json(work / "papers.json").get("papers", [])
    entities = _load_opt(work / "entities.json", "entities", [])
    rels = _load_opt(work / "relations.json", "relations", [])
    aligns = _load_opt(work / "alignments.json", "alignments", [])
    conflicts = _load_opt(work / "conflicts.json", "conflicts", [])
    queries = _load_opt(work / "queries_results.json", "queries", [])
    validation = common.read_json(work / "validation.json")
    ev = common.read_json(work / "evidence_report.json")

    # honest status
    status = args.status
    if not status:
        if validation.get("errors"):
            status = "partial"
        elif len(queries) >= 3 and entities and rels:
            status = "success"
        else:
            status = "partial"
    reason = args.status_reason or (
        "validation errors present" if validation.get("errors") else
        (f"completed: {len(entities)} nodes, {len(rels)} relations, {len(queries)} queries"))

    # uncertainty: undecided alignments + pending conflicts + evidence misses
    uncertainty = []
    for a in aligns:
        if a.get("decision") == "undecided":
            uncertainty.append({"kind": "alignment_undecided", "item": a})
    for c in conflicts:
        if c.get("resolution") in ("pending", "review"):
            uncertainty.append({"kind": "conflict_unresolved", "item": c})
    for m in ev.get("items", []):
        if not m.get("ok"):
            uncertainty.append({"kind": "evidence_miss", "item": m})

    # change records: from changes.json if the agent wrote one, else auto-summary
    changes = _load_opt(work / "changes.json", "changes", [])
    if not changes:
        changes = [{"step": "evidence_verification",
                    "note": f"checked={ev.get('total')} hit={ev.get('hit')} miss={ev.get('miss')}"},
                   {"step": "validation",
                    "note": f"errors={len(validation.get('errors', []))} warnings={len(validation.get('warnings', []))}"}]

    result = {
        "case_id": meta.get("case_id", ""),
        "status": status,
        "status_reason": reason,
        "input_manifest": {"papers": papers},
        "graph": {"nodes": entities, "edges": rels},
        "alignments": aligns,
        "conflicts": conflicts,
        "queries": queries,
        "uncertainty": uncertainty,
        "change_records": changes,
        "evidence": {
            "verified": ev.get("hit", 0),
            "miss": ev.get("miss", 0),
            "total": ev.get("total", 0),
            "unverified": [m for m in ev.get("items", []) if not m.get("ok")],
        },
    }

    # if the official case declared explicit output_contract fields, guarantee
    # they are present (filled with null when unknown) to satisfy the contract.
    oc = meta.get("output_contract")
    if isinstance(oc, list):
        for field in oc:
            result.setdefault(field, None)

    common.write_json(result, out / "result.json")
    print(f"assembled result.json -> {out / 'result.json'} (status={status}, "
          f"nodes={len(entities)}, edges={len(rels)}, queries={len(queries)})")


if __name__ == "__main__":
    main()
