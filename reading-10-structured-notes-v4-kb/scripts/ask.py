"""Answer a question from the knowledge base, always with citations.

Usage:
  python ask.py --kb kb.jsonl --query "..." [--top 5] [--json]

Scoring is a light BM25 over the token index, so it runs with the standard library and
stays deterministic. Every returned answer carries the page/block/quote of the units
it was built from; a question with no matching unit returns an explicit "no evidence"
answer instead of a guess.
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import tokenize  # noqa: E402


def load_units(path):
    units = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                units.append(json.loads(line))
    return units


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    units = load_units(args.kb)
    if not units:
        print("no units in kb")
        return 2
    q = tokenize(args.query)
    if not q:
        print("empty query")
        return 2
    df = {}
    doc_tokens = []
    for u in units:
        toks = tokenize(u["text"] + " " + (u.get("section") or ""))
        doc_tokens.append(toks)
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n = len(units)
    avg = sum(len(t) for t in doc_tokens) / n
    scored = []
    for u, toks in zip(units, doc_tokens):
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for term in q:
            if term not in tf:
                continue
            idf = math.log(1 + (n - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            s += idf * (tf[term] * 2.2) / (tf[term] + 1.2 * (0.25 + 0.75 * len(toks) / max(avg, 1)))
        if s > 0:
            scored.append((s, u))
    scored.sort(key=lambda x: -x[0])
    top = scored[:args.top]

    result = {"query": args.query, "hits": [], "answer": "", "evidence": []}
    for s, u in top:
        result["hits"].append({"score": round(s, 3), "id": u["id"], "paper": u.get("paper"),
                               "text": u["text"], "anchors": u.get("anchors", [])[:1]})
        for a in u.get("anchors", [])[:1]:
            result["evidence"].append({"block": a.get("block"), "page": a.get("page"),
                                       "quote": a.get("quote"), "unit": u["id"]})
    if top:
        result["answer"] = "；".join(u["text"] for _, u in top[:3])
    else:
        result["answer"] = "知识库中没有与该问题直接对应的条目，无法回答。"

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("Q:", args.query)
        print("A:", result["answer"])
        for h in result["hits"]:
            print(f"  [{h['score']}] {h['id']} {h['text'][:60]}")
    return 0 if top else 3


if __name__ == "__main__":
    raise SystemExit(main())
