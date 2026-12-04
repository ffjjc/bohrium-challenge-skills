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


def _count_sources(entities):
    counts = {}
    for e in entities:
        for s in e.get("sources", []):
            sid = s.get("source_id") or "?"
            counts[sid] = counts.get(sid, 0) + 1
    return counts


# contract field name -> how to answer it from what the run already produced
_CONTRACT_ALIASES = {
    "nodes": "graph_nodes", "entities": "graph_nodes", "entity": "graph_nodes",
    "edges": "graph_edges", "relations": "graph_edges", "triples": "graph_edges",
    "relation": "graph_edges", "graph": "graph_both",
    "evidence": "evidence", "sources": "evidence", "citations": "evidence",
    "queries": "queries", "qa": "answers", "questions": "answers",
    "answers": "answers", "answer": "answers",
    "alignment": "alignments", "alignments": "alignments", "merges": "alignments",
    "conflicts": "conflicts", "contradictions": "conflicts",
    "uncertainty": "uncertainty", "limitations": "uncertainty",
    "unresolved": "uncertainty", "change_records": "change_records",
    "changes": "change_records", "summary": "summary",
    "papers": "papers", "input_manifest": "papers", "sources_used": "papers",
    "status": "status", "status_reason": "status_reason", "case_id": "case_id",
}


def _contract_value(field, result):
    """Map a declared output_contract name onto real content, else null.

    Only existing artifacts are reused; an unknown field stays null rather than
    being filled with an invented value.
    """
    key = _CONTRACT_ALIASES.get(str(field).strip().lower())
    if key is None:
        return result.get(field)
    if key == "graph_nodes":
        return result["graph"]["nodes"]
    if key == "graph_edges":
        return result["graph"]["edges"]
    if key == "graph_both":
        return result["graph"]
    if key == "summary":
        g = result.get("graph_summary", {})
        return (f"{g.get('nodes', 0)} nodes / {g.get('edges', 0)} edges across "
                f"{len(result.get('input_manifest', {}).get('papers', []))} papers; "
                f"{len(result.get('queries', []))} queries; "
                f"evidence verified {result.get('evidence', {}).get('verified', 0)}"
                f"/{result.get('evidence', {}).get('total', 0)}.")
    if key == "papers":
        return result.get("input_manifest", {}).get("papers", [])
    return result.get(key)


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
    # unreported qualifier slots recorded by qualify.py
    ui = _load_opt(work / "uncertainty_items.json", "items", [])
    for item in ui:
        uncertainty.append({"kind": item.get("kind", "qualifier_unreported"), "item": item})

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
        "graph_summary": {
            "nodes": len(entities),
            "edges": len(rels),
            "entity_types": sorted({e.get("entity_type") for e in entities if e.get("entity_type")}),
            "predicates": sorted({r.get("predicate") for r in rels if r.get("predicate")}),
            "nodes_by_source": _count_sources(entities),
            "quantified_relations": sum(1 for r in rels
                                        if (r.get("qualifiers") or {}).get("value") is not None),
            "conditioned_relations": sum(1 for r in rels
                                         if (r.get("qualifiers") or {}).get("condition")),
        },
        "alignments": aligns,
        "conflicts": conflicts,
        "queries": queries,
        "uncertainty": uncertainty,
        "change_records": changes,
        "evidence": {
            "verified": ev.get("hit", 0),
            "miss": ev.get("miss", 0),
            "total": ev.get("total", 0),
            "hit_rate": (round(ev.get("hit", 0) / ev.get("total"), 4)
                         if ev.get("total") else 0.0),
            "unverified": [m for m in ev.get("items", []) if not m.get("ok")],
        },
    }

    cov = None
    _cov_path = work / "coverage.json"
    if _cov_path.exists():
        try:
            cov = common.read_json(_cov_path)
        except Exception:
            cov = None
    if isinstance(cov, dict):
        result["type_coverage"] = cov
        result.setdefault("evidence", {})["minimal_span"] = cov.get("minimal_evidence", {})

    # a generic "answers" view is useful for Q&A-style contracts and costs nothing
    result.setdefault("answers", [
        {"question": q.get("natural_language"), "type": q.get("type"),
         "answer": q.get("result"), "evidence": q.get("evidence", [])}
        for q in queries])

    # if the official case declared explicit output_contract fields, guarantee
    # they are present. Known names are mapped to the real content instead of
    # being left null, so a contract check sees substance, not placeholders.
    oc = meta.get("output_contract")
    if isinstance(oc, list):
        for field in oc:
            if field in result and result[field] not in (None, [], {}):
                continue
            result[field] = _contract_value(field, result)

    common.write_json(result, out / "result.json")
    print(f"assembled result.json -> {out / 'result.json'} (status={status}, "
          f"nodes={len(entities)}, edges={len(rels)}, queries={len(queries)})")


if __name__ == "__main__":
    main()
