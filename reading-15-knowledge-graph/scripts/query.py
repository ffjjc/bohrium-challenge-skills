#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 10: knowledge graph querying.

Runs structured queries over the extracted graph and returns result subgraphs
with evidence. Multi-hop paths are reported as paths, never silently promoted
to causal inference.

Usage:
  python query.py --work /app/work --query-file queries.json
  # ad-hoc single query:
  python query.py --work /app/work --type neighbors --node N1
"""
import argparse
import json
import sys
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def load_graph(work):
    entities = common.read_json(work / "entities.json").get("entities", [])
    rels = common.read_json(work / "relations.json").get("relations", [])
    aligns = common.read_json(work / "alignments.json").get("alignments", [])
    conflicts = common.read_json(work / "conflicts.json").get("conflicts", [])
    by_id = {e["id"]: e for e in entities}
    adj = defaultdict(list)
    for r in rels:
        adj[r.get("subject")].append(r)
    return by_id, rels, adj, aligns, conflicts


def neighbors(by_id, adj, node, depth=1):
    seen, out_nodes, out_edges = set(), [], []
    q = deque([(node, 0)])
    seen.add(node)
    while q:
        cur, d = q.popleft()
        out_nodes.append(cur)
        if d >= depth:
            continue
        for r in adj.get(cur, []):
            nb = r.get("object")
            if nb not in seen:
                seen.add(nb)
                q.append((nb, d + 1))
            if (r.get("id"), r) not in [(e.get("id"), e) for e in out_edges]:
                out_edges.append(r)
    return out_nodes, out_edges


def path(adj, src, dst):
    prev = {src: None}
    q = deque([src])
    while q:
        cur = q.popleft()
        if cur == dst:
            break
        for r in adj.get(cur, []):
            nb = r.get("object")
            if nb not in prev:
                prev[nb] = (cur, r)
                q.append(nb)
    if dst not in prev:
        return []
    chain = []
    cur = dst
    while prev[cur] is not None:
        cur, r = prev[cur]
        chain.append(r)
    return list(reversed(chain))


def merged_group(aligns, node_id):
    for a in aligns:
        if a.get("decision") == "merged" and node_id in a.get("members", []):
            return a
    return None


def cross_paper_statements(by_id, rels, node_id, aligns):
    g = merged_group(aligns, node_id)
    members = g["members"] if g else [node_id]
    out = []
    for r in rels:
        if r.get("subject") in members or r.get("object") in members:
            out.append(r)
    return {"group": g, "members": members, "relations": out}


def run_query(q, by_id, rels, adj, aligns, conflicts):
    t = q.get("type")
    if t == "neighbors":
        nodes, edges = neighbors(by_id, adj, q.get("node"))
        return {"nodes": nodes, "edges": [e["id"] for e in edges]}
    if t == "path":
        chain = path(adj, q.get("from"), q.get("to"))
        return {"path": [e["id"] for e in chain], "found": bool(chain)}
    if t == "by_type":
        etype = q.get("entity_type")
        return {"nodes": [e["id"] for e in by_id.values() if e.get("entity_type") == etype]}
    if t == "cross_paper":
        return cross_paper_statements(by_id, rels, q.get("node"), aligns)
    if t == "conflicts":
        return {"conflicts": conflicts}
    if t == "supported_relation":
        subj, obj = q.get("subject"), q.get("object")
        hits = [r["id"] for r in rels
                if r.get("subject") == subj and r.get("object") == obj and r.get("evidence")]
        return {"relations": hits, "found": bool(hits)}
    if t == "supporting_sources":
        subj, obj = q.get("subject"), q.get("object")
        hits = [{"id": r.get("id"), "predicate": r.get("predicate"), "evidence": r.get("evidence", [])}
                for r in rels if r.get("subject") == subj and r.get("object") == obj]
        return {"relations": hits, "count": len(hits)}
    return {"error": f"unknown query type {t!r}"}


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
    args = ap.parse_args()
    work = Path(args.work)

    by_id, rels, adj, aligns, conflicts = load_graph(work)

    if args.query_file:
        specs = common.read_json(args.query_file).get("queries", [])
    elif args.type:
        specs = [{"id": "ad-hoc", "type": args.type, "node": args.node,
                  "from": args.from_, "to": args.to, "subject": args.subject,
                  "object": args.object, "entity_type": args.entity_type}]
    else:
        common.fail("provide --query-file or --type")

    results = []
    for q in specs:
        res = run_query(q, by_id, rels, adj, aligns, conflicts)
        entry = {"id": q.get("id"), "natural_language": q.get("natural_language", ""),
                 "type": q.get("type"), "result": res,
                 "evidence": q.get("evidence", [])}
        results.append(entry)

    common.write_json({"queries": results}, work / "queries_results.json")
    print(json.dumps({"queries": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
