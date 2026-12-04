#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 10: knowledge-graph querying.

Every answer carries the evidence of the nodes/edges it used, so a reviewer can
trace a result back to the paragraph and quote. Multi-hop paths are reported as
paths and never promoted to causal inference. Queries with no answer return
`found: false` plus a reason instead of an empty object.

Supported types
  by_type              entities of one entity_type
  neighbors            entities within N hops (direction: out/in/both)
  path                 shortest path between two entities
  cross_paper          all statements about one concept across papers (via alignment)
  supported_relation   is there an evidenced relation subject -> object
  supporting_sources   every relation between subject and object, with evidence
  quantified           relations with a numeric value (optionally filtered)
  conflicts            detected conflicts (optionally filtered by kind)
  fulltext             entities/relations whose evidence quote matches a keyword
  unresolved           what the graph cannot answer, and why

Usage:
  python query.py --work /app/work --query-file /app/work/queries.json
  python query.py --work /app/work --type by_type --entity_type material
"""
import argparse
import json
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def load_graph(work):
    def _l(name, key):
        p = work / name
        return common.read_json(p).get(key, []) if p.exists() else []
    entities = _l("entities.json", "entities")
    rels = _l("relations.json", "relations")
    aligns = _l("alignments.json", "alignments")
    conflicts = _l("conflicts.json", "conflicts")
    by_id = {e["id"]: e for e in entities}
    out_adj, in_adj = defaultdict(list), defaultdict(list)
    for r in rels:
        out_adj[r.get("subject")].append(r)
        in_adj[r.get("object")].append(r)
    return entities, rels, by_id, out_adj, in_adj, aligns, conflicts


def _evidence_of_edges(edges):
    out = []
    for r in edges:
        for ev in r.get("evidence", []):
            out.append({"relation_id": r.get("id"),
                        "source_id": ev.get("source_id"),
                        "paragraph_id": ev.get("paragraph_id"),
                        "quote": ev.get("quote")})
    return out


def neighbors(out_adj, in_adj, node, depth=1, direction="out"):
    seen = {node}
    nodes, edges = [node], []
    q = deque([(node, 0)])
    while q:
        cur, d = q.popleft()
        if d >= depth:
            continue
        pool = []
        if direction in ("out", "both"):
            pool += out_adj.get(cur, [])
        if direction in ("in", "both"):
            pool += in_adj.get(cur, [])
        for r in pool:
            nb = r.get("object") if r in out_adj.get(cur, []) else r.get("subject")
            if nb and nb not in seen:
                seen.add(nb)
                nodes.append(nb)
                q.append((nb, d + 1))
            if r not in edges:
                edges.append(r)
    return nodes, edges


def shortest_path(out_adj, src, dst):
    prev = {src: None}
    q = deque([src])
    while q:
        cur = q.popleft()
        if cur == dst:
            break
        for r in out_adj.get(cur, []):
            nb = r.get("object")
            if nb and nb not in prev:
                prev[nb] = (cur, r)
                q.append(nb)
    if dst not in prev:
        return []
    chain, cur = [], dst
    while prev[cur] is not None:
        cur, r = prev[cur]
        chain.append(r)
    return list(reversed(chain))


def merged_group(aligns, node_id):
    for a in aligns:
        if a.get("decision") == "merged" and node_id in (a.get("members") or []):
            return a
    return None


def run_query(q, entities, rels, by_id, out_adj, in_adj, aligns, conflicts, paragraphs):
    t = q.get("type")

    if t == "by_type":
        etype = q.get("entity_type")
        hits = [e for e in entities if e.get("entity_type") == etype]
        return {"found": bool(hits),
                "nodes": [e["id"] for e in hits],
                "names": [e.get("canonical_name") for e in hits],
                "count": len(hits),
                "reason": None if hits else f"图中没有 entity_type={etype} 的节点"}

    if t == "neighbors":
        if q.get("node") not in by_id:
            return {"found": False, "reason": f"节点 {q.get('node')} 不存在"}
        nodes, edges = neighbors(out_adj, in_adj, q.get("node"),
                                 int(q.get("depth", 1) or 1),
                                 q.get("direction", "out"))
        return {"found": len(nodes) > 1,
                "nodes": nodes, "edges": [e["id"] for e in edges],
                "evidence": _evidence_of_edges(edges),
                "reason": None if len(nodes) > 1 else "该节点没有邻居"}

    if t == "path":
        chain = shortest_path(out_adj, q.get("from"), q.get("to"))
        return {"found": bool(chain), "path": [e["id"] for e in chain],
                "hops": len(chain),
                "evidence": _evidence_of_edges(chain),
                "reason": None if chain else "两节点之间没有有向路径（图谱不断言间接因果）"}

    if t == "cross_paper":
        nid = q.get("node")
        if nid not in by_id:
            return {"found": False, "reason": f"节点 {nid} 不存在"}
        g = merged_group(aligns, nid)
        members = g["members"] if g else [nid]
        related = [r for r in rels
                   if r.get("subject") in members or r.get("object") in members]
        sources = sorted({ev.get("source_id") for r in related
                          for ev in r.get("evidence", [])})
        return {"found": bool(related), "members": members,
                "group_decision": (g or {}).get("decision"),
                "relations": [r["id"] for r in related],
                "source_ids": sources,
                "evidence": _evidence_of_edges(related),
                "note": "同一概念在不同论文中的陈述并列展示，未合并为单一结论。",
                "reason": None if related else "该概念没有已建关系"}

    if t == "supported_relation":
        subj, obj = q.get("subject"), q.get("object")
        hits = [r for r in rels
                if r.get("subject") == subj and r.get("object") == obj and r.get("evidence")]
        return {"found": bool(hits), "relations": [r["id"] for r in hits],
                "predicates": [r["predicate"] for r in hits],
                "evidence": _evidence_of_edges(hits),
                "reason": None if hits else "两实体之间没有带证据的关系"}

    if t == "supporting_sources":
        subj, obj = q.get("subject"), q.get("object")
        hits = [r for r in rels if r.get("subject") == subj and r.get("object") == obj]
        return {"found": bool(hits), "count": len(hits),
                "relations": [{"id": r.get("id"), "predicate": r.get("predicate"),
                               "evidence": r.get("evidence", [])} for r in hits],
                "reason": None if hits else "无关系"}

    if t == "quantified":
        pred = q.get("predicate")
        hits = [r for r in rels
                if (r.get("qualifiers") or {}).get("value") is not None
                and (pred is None or r.get("predicate") == pred)]
        return {"found": bool(hits), "relations": [r["id"] for r in hits],
                "results": [{"id": r["id"], "predicate": r["predicate"],
                             "subject": by_id.get(r["subject"], {}).get("canonical_name"),
                             "object": by_id.get(r["object"], {}).get("canonical_name"),
                             "metric": r["qualifiers"].get("metric"),
                             "value": r["qualifiers"].get("value"),
                             "unit": r["qualifiers"].get("unit"),
                             "condition": r["qualifiers"].get("condition"),
                             "comparison_target": r["qualifiers"].get("comparison_target"),
                             "evidence": r.get("evidence", [])} for r in hits],
                "reason": None if hits else "没有带定量值的关系"}

    if t == "conflicts":
        kind = q.get("kind")
        hits = [c for c in conflicts if kind is None or c.get("kind") == kind]
        return {"found": bool(hits), "conflicts": [c.get("id") for c in hits],
                "items": hits,
                "reason": None if hits else "未检出该类冲突"}

    if t == "fulltext":
        kw = (q.get("keyword") or "").strip().lower()
        if not kw:
            return {"found": False, "reason": "缺少 keyword"}
        rel_hits = [r for r in rels
                    if any(kw in (ev.get("quote") or "").lower()
                           for ev in r.get("evidence", []))]
        ent_hits = [e for e in entities
                    if any(kw in (s.get("quote") or "").lower()
                           for s in e.get("sources", []))]
        return {"found": bool(rel_hits or ent_hits),
                "entities": [e["id"] for e in ent_hits],
                "relations": [r["id"] for r in rel_hits],
                "evidence": _evidence_of_edges(rel_hits),
                "reason": None if (rel_hits or ent_hits) else f"没有原文证据包含 {kw!r}"}

    if t == "unresolved":
        items = []
        for r in rels:
            ql = r.get("qualifiers") or {}
            if ql.get("value") is None and r.get("predicate") in ("outperforms", "reduces"):
                items.append({"kind": "missing_quantitative_value", "relation_id": r["id"]})
        for c in conflicts:
            if c.get("resolution") in ("pending", "review", None):
                items.append({"kind": "conflict_unresolved", "conflict_id": c.get("id")})
        for a in aligns:
            if a.get("decision") == "undecided":
                items.append({"kind": "alignment_undecided", "canonical_id": a.get("canonical_id")})
        return {"found": bool(items), "items": items,
                "note": "这些是图谱明确无法确定的部分，未用推测填补。"}

    return {"found": False, "reason": f"unknown query type {t!r}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--query-file", default=None)
    ap.add_argument("--type", default=None)
    ap.add_argument("--node", default=None)
    ap.add_argument("--from", dest="from_", default=None)
    ap.add_argument("--to", default=None)
    ap.add_argument("--subject", default=None)
    ap.add_argument("--object", default=None)
    ap.add_argument("--entity_type", default=None)
    ap.add_argument("--keyword", default=None)
    args = ap.parse_args()
    work = Path(args.work)

    entities, rels, by_id, out_adj, in_adj, aligns, conflicts = load_graph(work)
    paragraphs = common.read_json(work / "paragraphs.json").get("paragraphs", []) \
        if (work / "paragraphs.json").exists() else []

    if args.query_file:
        specs = common.read_json(args.query_file).get("queries", [])
        out_name = "queries_results.json"
    elif args.type:
        specs = [{"id": "ad-hoc", "type": args.type, "node": args.node,
                  "from": args.from_, "to": args.to, "subject": args.subject,
                  "object": args.object, "entity_type": args.entity_type,
                  "keyword": args.keyword}]
        # an ad-hoc probe must not clobber the deliverable query set
        out_name = "query_adhoc.json"
    else:
        common.fail("provide --query-file or --type")

    results = []
    for q in specs:
        res = run_query(q, entities, rels, by_id, out_adj, in_adj,
                        aligns, conflicts, paragraphs)
        results.append({
            "id": q.get("id"),
            "natural_language": q.get("natural_language", ""),
            "type": q.get("type"),
            "parameters": {k: q.get(k) for k in
                           ("node", "from", "to", "subject", "object",
                            "entity_type", "keyword", "predicate", "kind")
                           if q.get(k) is not None},
            "result": res,
            "evidence": q.get("evidence", []) or res.get("evidence", []),
        })

    common.write_json({"queries": results}, work / out_name)
    answered = sum(1 for r in results if r["result"].get("found"))
    print(f"executed {len(results)} queries ({answered} answered, "
          f"{len(results) - answered} explicitly unanswered) -> {out_name}")


if __name__ == "__main__":
    main()
