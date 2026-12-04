#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 8 (core innovation C): conflict detection & consistency audit.

Deterministic checks over entities/relations/alignments. Outputs conflicts.json
with {kind, canonical_id, involved, resolution, evidence}. Does NOT delete any
finding; it only flags and recommends a resolution (kept_distinct / review /
pending). The agent applies local correction within a bounded revision budget.

Usage:
  python detect_conflict.py --work /app/work
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

# Lightweight domain/range sanity: allowed subject/object entity types per predicate.
# Only predicates listed here get a direction check; both endpoint types must be known.
DOMAIN_RANGE = {
    "reports": ({"paper", "researcher", "material", "method", "model", "equipment",
                 "metric", "result", "concept"},
                {"result", "metric", "concept", "material", "research_question"}),
    "outperforms": ({"material", "method", "model", "equipment"},
                    {"material", "method", "model", "equipment"}),
    "reduces": ({"material", "method", "model", "condition"}, {"metric", "result"}),
    "affects": ({"material", "method", "model", "condition", "concept"}, {"metric", "result", "concept"}),
    "is_a": ({"material", "method", "model", "concept", "result", "metric"},
             {"concept", "material", "metric"}),
    "part_of": ({"material", "concept", "equipment"}, {"material", "concept", "equipment"}),
    "supports": ({"result", "metric", "concept", "method", "equipment", "material"},
                 {"concept", "result", "research_question", "material", "metric"}),
    "contradicts": ({"result", "metric", "concept"}, {"result", "metric", "concept"}),
    "uses": ({"material", "method", "model", "equipment", "dataset", "researcher", "paper"},
             {"material", "method", "model", "equipment", "dataset", "condition", "concept", "metric"}),
}


def _q(rel, key, default=None):
    return (rel.get("qualifiers") or {}).get(key, default)


def _cond_key(cond):
    if not cond:
        return "()"
    items = sorted((c.get("variable", "?"), str(c.get("value", "?")), c.get("unit", "")) for c in cond)
    return str(items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work)

    entities = common.read_json(work / "entities.json").get("entities", [])
    by_id = {e["id"]: e for e in entities}
    rels = common.read_json(work / "relations.json").get("relations", [])
    aligns = common.read_json(work / "alignments.json").get("alignments", [])

    conflicts = []

    # 1) duplicate nodes: same source + normalized type/name -> multiple ids
    key_nodes = defaultdict(list)
    for e in entities:
        key_nodes[(tuple(sorted({s.get("source_id") for s in e.get("sources", [])})),
                   e.get("entity_type"), common.norm_name(e.get("canonical_name", "")))].append(e["id"])
    for k, ids in key_nodes.items():
        if len(set(ids)) > 1:
            conflicts.append({"kind": "duplicate_node", "canonical_id": min(ids),
                              "involved": ids, "resolution": "review",
                              "evidence": [{"note": "same source+type+name, multiple ids"}]})

    # 2) duplicate relations (qualifier-aware: same triple but different
    #    condition/negation is NOT a duplicate)
    key_rel = defaultdict(list)
    for r in rels:
        key_rel[(r.get("subject"), r.get("predicate"), r.get("object"),
                 json.dumps(r.get("qualifiers") or {}, sort_keys=True))].append(r.get("id"))
    for k, ids in key_rel.items():
        if len(ids) > 1:
            conflicts.append({"kind": "duplicate_relation", "canonical_id": ids[0],
                              "involved": ids, "resolution": "review",
                              "evidence": [{"note": f"duplicate triple {k}"}]})

    # 3) unsupported relation (no evidence, not marked implied)
    for r in rels:
        if not r.get("evidence") and _q(r, "evidence_strength") != "implied":
            conflicts.append({"kind": "unsupported_relation", "canonical_id": r.get("id"),
                              "involved": [r.get("id")], "resolution": "review",
                              "evidence": [{"note": "relation has no evidence and is not implied"}]})

    # 4) missing condition on any quantified relation (value present, condition absent)
    for r in rels:
        if _q(r, "value") not in (None, "") and not _q(r, "condition"):
            conflicts.append({"kind": "missing_condition", "canonical_id": r.get("id"),
                              "involved": [r.get("id")], "resolution": "review",
                              "evidence": [{"note": "quantified relation lacks experimental condition"}]})

    # 5) numeric/unit inconsistency across merged entities
    align_merged = [a for a in aligns if a.get("decision") == "merged"]
    group_of = {}
    for a in align_merged:
        for m in a["members"]:
            group_of[m] = a["canonical_id"]
    # collect quantitative facts per relation of member nodes
    facts = defaultdict(lambda: defaultdict(set))
    for r in rels:
        subj = r.get("subject")
        if subj not in group_of:
            continue
        q = r.get("qualifiers") or {}
        metric, unit, val = q.get("metric"), q.get("unit"), q.get("value")
        if metric and val not in (None, ""):
            facts[group_of[subj]][(metric, unit, _cond_key(q.get("condition")))].add(str(val))
    for g, by_metric in facts.items():
        for (metric, unit, cond), vals in by_metric.items():
            if len(vals) > 1:
                conflicts.append({"kind": "numeric_inconsistency", "canonical_id": g,
                                  "involved": sorted(vals), "resolution": "kept_distinct",
                                  "evidence": [{"metric": metric, "unit": unit,
                                                "condition": cond, "values": sorted(vals),
                                                "note": "same metric+unit+condition, different values"}]})

    # 6) supports vs contradicts targeting same claim from different sources
    target = defaultdict(lambda: {"supports": [], "contradicts": []})
    for r in rels:
        if r.get("predicate") in ("supports", "contradicts"):
            target[(r.get("object"),)][r.get("predicate")].append(r)
    for (obj,), pol in target.items():
        if pol["supports"] and pol["contradicts"]:
            conflicts.append({"kind": "source_contradiction", "canonical_id": obj,
                              "involved": [x["id"] for x in pol["supports"] + pol["contradicts"]],
                              "resolution": "pending",
                              "evidence": [{"note": "same claim supported and contradicted"}]})

    # 7) same-name-different-entity from alignment conflict decision
    for a in aligns:
        if a.get("decision") == "conflict":
            conflicts.append({"kind": "same_name_different_entity", "canonical_id": a["canonical_id"],
                              "involved": a["members"], "resolution": "kept_distinct",
                              "evidence": [{"note": a["basis"]["rationale"]}]})

    # 8) direction sanity (domain/range) + causal/correlation confusion
    for r in rels:
        pred = r.get("predicate")
        st = (r.get("qualifiers") or {}).get("statistical_type")
        if pred == "affects" and st == "correlational":
            conflicts.append({"kind": "causal_correlation_confusion", "canonical_id": r.get("id"),
                              "involved": [r.get("id")], "resolution": "review",
                              "evidence": [{"note": "affects implies causal but statistical_type=correlational"}]})
        if pred == "correlates" and st == "causal":
            conflicts.append({"kind": "causal_correlation_confusion", "canonical_id": r.get("id"),
                              "involved": [r.get("id")], "resolution": "review",
                              "evidence": [{"note": "correlates implies association but statistical_type=causal"}]})
        dr = DOMAIN_RANGE.get(pred)
        if not dr:
            continue
        s_type = by_id.get(r.get("subject"), {}).get("entity_type")
        o_type = by_id.get(r.get("object"), {}).get("entity_type")
        if s_type and o_type and (s_type not in dr[0] or o_type not in dr[1]):
            conflicts.append({"kind": "direction_error", "canonical_id": r.get("id"),
                              "involved": [r.get("id")], "resolution": "review",
                              "evidence": [{"note": f"{pred}: subject={s_type}, object={o_type} violates domain/range"}]})

    # 9) unsubstantiated merge: a merged pair has no positive alias signal
    sig_path = work / "align_signals.json"
    if sig_path.exists():
        alias_true = {tuple(sorted((s.get("a"), s.get("b"))))
                      for s in common.read_json(sig_path).get("signals", [])
                      if s.get("alias_match")}
        for a in aligns:
            if a.get("decision") != "merged":
                continue
            mem = a.get("members", [])
            pairs = [tuple(sorted((mem[i], mem[j]))) for i in range(len(mem)) for j in range(i + 1, len(mem))]
            if pairs and not any(p in alias_true for p in pairs):
                conflicts.append({"kind": "unsubstantiated_merge", "canonical_id": a.get("canonical_id"),
                                  "involved": mem, "resolution": "review",
                                  "evidence": [{"note": "merged pair has no positive alias signal"}]})

    common.write_json({"conflicts": conflicts}, work / "conflicts.json")
    print(f"conflicts detected: {len(conflicts)}")
    for c in conflicts:
        print(f"  - {c['kind']}: {c['involved']} -> {c['resolution']}")


if __name__ == "__main__":
    main()
