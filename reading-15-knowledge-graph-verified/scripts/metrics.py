#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 13: self-evaluation metrics (observability, not a benchmark score).

Computes completeness / traceability / consistency statistics over the graph so
the agent (and a human reviewer) can see where the deliverable is thin before
submitting. These are internal quality indicators; they are NOT an official
score and must never be reported as one.

Usage:
  python metrics.py --work /app/work [--out /app/output/metrics.json]
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def _load(path, key):
    p = Path(path)
    if not p.exists():
        return []
    return common.read_json(p).get(key, [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = Path(args.work)

    ents = _load(work / "entities.json", "entities")
    rels = _load(work / "relations.json", "relations")
    aligns = _load(work / "alignments.json", "alignments")
    conflicts = _load(work / "conflicts.json", "conflicts")
    queries = _load(work / "queries_results.json", "queries")
    ev = common.read_json(work / "evidence_report.json") if (work / "evidence_report.json").exists() else {}
    validation = common.read_json(work / "validation.json") if (work / "validation.json").exists() else {}

    ids = [e.get("id") for e in ents]
    dup_ids = [i for i, c in Counter(ids).items() if c > 1]
    ent_with_ev = sum(1 for e in ents if e.get("sources"))
    rel_with_ev = sum(1 for r in rels if r.get("evidence"))

    # relation endpoints must resolve
    id_set = set(ids)
    dangling = [r.get("id") for r in rels
                if r.get("subject") not in id_set or r.get("object") not in id_set]
    self_loops = [r.get("id") for r in rels
                  if r.get("subject") == r.get("object")
                  and r.get("predicate") != "is_a"]

    # quantified relations
    quantified = [r for r in rels if (r.get("qualifiers") or {}).get("value") is not None]
    conditioned = [r for r in rels if (r.get("qualifiers") or {}).get("condition")]
    negated = [r for r in rels if (r.get("qualifiers") or {}).get("negation")]
    with_target = [r for r in rels if (r.get("qualifiers") or {}).get("comparison_target")]

    by_source = Counter()
    for e in ents:
        for s in e.get("sources", []):
            by_source[s.get("source_id", "?")] += 1

    total_ev = ev.get("total", 0)
    miss = ev.get("miss", 0)

    m = {
        "entities": {
            "total": len(ents),
            "by_type": dict(Counter(e.get("entity_type") for e in ents)),
            "type_coverage": len({e.get("entity_type") for e in ents}),
            "with_evidence": ent_with_ev,
            "evidence_rate": round(ent_with_ev / len(ents), 4) if ents else 0.0,
            "surface_variants_total": sum(max(0, len(e.get("surface_forms") or []) - 1)
                                          for e in ents),
            "per_source": dict(by_source),
            "duplicate_ids": dup_ids,
        },
        "relations": {
            "total": len(rels),
            "by_predicate": dict(Counter(r.get("predicate") for r in rels)),
            "predicate_coverage": len({r.get("predicate") for r in rels}),
            "with_evidence": rel_with_ev,
            "evidence_rate": round(rel_with_ev / len(rels), 4) if rels else 0.0,
            "quantified": len(quantified),
            "with_condition": len(conditioned),
            "negated": len(negated),
            "with_comparison_target": len(with_target),
            "dangling_endpoints": dangling,
            "self_loops": self_loops,
            "modality": dict(Counter((r.get("qualifiers") or {}).get("modality") for r in rels)),
        },
        "alignments": {
            "total": len(aligns),
            "decisions": dict(Counter(a.get("decision") for a in aligns)),
        },
        "conflicts": {
            "total": len(conflicts),
            "kinds": dict(Counter(c.get("kind") for c in conflicts)),
            "resolutions": dict(Counter(c.get("resolution") for c in conflicts)),
        },
        "queries": {
            "total": len(queries),
            "types": dict(Counter(q.get("type") for q in queries)),
            "empty_results": sum(1 for q in queries
                                 if isinstance(q.get("result"), dict) and q["result"].get("found") is False),
        },
        "evidence": {
            "checked": total_ev, "hit": ev.get("hit", 0), "miss": miss,
            "hit_rate": round((total_ev - miss) / total_ev, 4) if total_ev else 0.0,
        },
        "validation": {
            "errors": len(validation.get("errors", [])),
            "warnings": len(validation.get("warnings", [])),
        },
        "note": "Internal observability indicators only; not an official score.",
    }

    out = Path(args.out) if args.out else (work / "metrics.json")
    common.write_json(m, out)
    print(json.dumps({
        "entities": m["entities"]["total"], "types": m["entities"]["type_coverage"],
        "relations": m["relations"]["total"], "predicates": m["relations"]["predicate_coverage"],
        "evidence_hit_rate": m["evidence"]["hit_rate"],
        "validation_errors": m["validation"]["errors"], "out": str(out),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
