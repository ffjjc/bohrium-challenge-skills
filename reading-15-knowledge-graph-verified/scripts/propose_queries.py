#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 10b: propose ≥3 executable queries from the built graph.

The task requires at least three *actually executed* queries with result
subgraphs, supporting evidence and explicit unresolved relations. Hand-writing
them against a fresh graph is error-prone (stale ids), so this generates a
grounded query set from the graph itself:

  1. by_type over the entity type with the most instances (coverage question)
  2. cross_paper over the most connected merged concept (alignment question)
  3. quantified over the strongest quantitative relation (value/condition question)
  4. conflicts (consistency question)
  5. unresolved (honest boundary question)

The agent may edit queries.json afterwards; ids stay valid as long as the graph
is not rebuilt.

Usage:
  python propose_queries.py --work /app/work [--min 3] [--out /app/work/queries.json]
"""
import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--min", type=int, default=3)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    work = Path(args.work)

    def _l(name, key):
        p = work / name
        return common.read_json(p).get(key, []) if p.exists() else []

    entities = _l("entities.json", "entities")
    rels = _l("relations.json", "relations")
    aligns = _l("alignments.json", "alignments")
    conflicts = _l("conflicts.json", "conflicts")
    by_id = {e["id"]: e for e in entities}

    queries = []

    # 1) coverage question over the most frequent entity type
    tcount = Counter(e.get("entity_type") for e in entities)
    if tcount:
        top_type = tcount.most_common(1)[0][0]
        queries.append({
            "id": "q1", "type": "by_type", "entity_type": top_type,
            "natural_language": f"图中包含哪些 {top_type} 类型的实体？（列出全部并回到原文核对）",
            "evidence": [],
        })

    # 2) alignment question over the best-connected merged concept
    deg = defaultdict(int)
    for r in rels:
        deg[r.get("subject")] += 1
        deg[r.get("object")] += 1
    merged_nodes = []
    for a in aligns:
        if a.get("decision") == "merged":
            merged_nodes.extend(a.get("members", []))
    pick = None
    for nid in sorted(merged_nodes, key=lambda x: -deg.get(x, 0)):
        if nid in by_id:
            pick = nid
            break
    if pick is None and deg:
        pick = max(deg, key=deg.get)
    if pick:
        queries.append({
            "id": "q2", "type": "cross_paper", "node": pick,
            "natural_language": (f"“{by_id[pick].get('canonical_name')}”在两篇论文中分别有哪些陈述？"
                                 f"（并列展示，不合并为单一结论）"),
            "evidence": [],
        })

    # 3) quantitative question over the strongest quantified relation
    quant = [r for r in rels if (r.get("qualifiers") or {}).get("value") is not None]
    if quant:
        r = max(quant, key=lambda x: len(x.get("evidence", [])))
        q = r["qualifiers"]
        subj = by_id.get(r["subject"], {}).get("canonical_name", r["subject"])
        obj = by_id.get(r["object"], {}).get("canonical_name", r["object"])
        cond = "；".join(f"{c.get('variable')}={c.get('value')}{c.get('unit', '')}"
                        for c in (q.get("condition") or [])) or "原文未报告条件"
        queries.append({
            "id": "q3", "type": "quantified", "predicate": r.get("predicate"),
            "natural_language": (f"{subj} 相对 {obj} 的 {q.get('metric') or '指标'}是多少？"
                                 f"在什么条件下？"),
            "expected": f"{q.get('value')} {q.get('unit', '')}（{cond}）",
            "evidence": [],
        })

    # 4) consistency question
    queries.append({
        "id": "q4", "type": "conflicts",
        "natural_language": "两篇论文之间存在哪些数值冲突、条件差异或同名不同对象？",
        "evidence": [],
    })

    # 5) boundary question (honest unanswered list)
    queries.append({
        "id": "q5", "type": "unresolved",
        "natural_language": "图谱明确无法确定的关系和未报告的量有哪些？",
        "evidence": [],
    })

    if len(queries) < args.min:
        # last resort: neighbour query on the highest-degree node
        if deg:
            nid = max(deg, key=deg.get)
            queries.append({"id": f"q{len(queries) + 1}", "type": "neighbors",
                            "node": nid, "depth": 1,
                            "natural_language": f"“{by_id.get(nid, {}).get('canonical_name')}”直接关联了哪些节点？",
                            "evidence": []})

    out = Path(args.out) if args.out else (work / "queries.json")
    common.write_json({"queries": queries[:max(args.min, len(queries))]}, out)
    print(f"proposed {len(queries)} queries -> {out}")


if __name__ == "__main__":
    main()
