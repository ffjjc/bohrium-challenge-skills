#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 4 (core innovation A): multi-level entity disambiguation & fusion.

Computes four alignment signals (type gate, alias/name, context semantics,
neighborhood structure) for same-type entity pairs, then applies a
CONSERVATIVE decision rule. Borderline cases are emitted for LLM review.

Outputs:
  align_signals.json - all candidate pairs + scores (for review)
  alignments.json    - final decisions {canonical_id, decision, members, basis}

Usage:
  python align.py --work /app/work
"""
import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def acronym_of(short, long):
    s = re.sub(r"[^a-z0-9]", "", short.lower())
    if len(s) < 3:
        return False  # avoid 2-letter false positives (e.g. Pt vs P25 TiO2)
    words = re.findall(r"[A-Za-z][A-Za-z0-9]*", long)
    initials = "".join(w[0] for w in words).lower()
    if not initials:
        return False
    return s == initials or s in initials


def surface_pairs(e):
    forms = e.get("surface_forms") or [e.get("canonical_name", "")]
    return [common.norm_name(x) for x in forms if x]


def exact_form_match(e1, e2):
    """Identical normalized surface form (including a shared abbreviation).

    "Titanium dioxide" carries the surface form "TiO2", so it coincides exactly
    with the node named "TiO2". This is direct co-reference, stronger evidence
    than an acronym inference and safe to merge within the same entity type.
    """
    f1, f2 = set(surface_pairs(e1)), set(surface_pairs(e2))
    return bool(f1 & f2)


def alias_match(e1, e2):
    for a in surface_pairs(e1):
        for b in surface_pairs(e2):
            if not a or not b:
                continue
            if a == b:
                return True
            if acronym_of(a, b) or acronym_of(b, a):
                return True
    return False


def _has_author(e):
    return any(s.get("attribution", "author_asserted") == "author_asserted"
               for s in e.get("sources", []))


def context_tokens(e, extra_quotes=None):
    toks = []
    for s in e.get("sources", []):
        toks += common.tokens(s.get("quote", ""))
    for q in (extra_quotes or []):
        toks += common.tokens(q)
    return toks


def neighbors(eid, rel_index):
    return rel_index.get(eid, set())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work)

    ent_data = common.read_json(work / "entities.json")
    entities = ent_data.get("entities", [])
    by_id = {e["id"]: e for e in entities}

    rel_path = work / "relations.json"
    rels = common.read_json(rel_path).get("relations", []) if rel_path.exists() else []
    rel_index = defaultdict(set)
    rel_texts = defaultdict(list)
    for r in rels:
        s, o = r.get("subject"), r.get("object")
        rel_index[s].add(o)
        rel_index[o].add(s)
        for ev in r.get("evidence", []):
            q = ev.get("quote", "")
            if q:
                rel_texts[s].append(q)
                rel_texts[o].append(q)

    # group by entity_type (type gate)
    by_type = defaultdict(list)
    for e in entities:
        by_type[e.get("entity_type")].append(e)

    signals = []
    for etype, group in by_type.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                am = alias_match(a, b)
                exact = exact_form_match(a, b)
                ctx = common.jaccard(context_tokens(a, rel_texts.get(a["id"])),
                                     context_tokens(b, rel_texts.get(b["id"])))
                nb = common.jaccard(neighbors(a["id"], rel_index), neighbors(b["id"], rel_index))
                # source separation (cross-paper vs intra-paper)
                sa = {s.get("source_id") for s in a.get("sources", [])}
                sb = {s.get("source_id") for s in b.get("sources", [])}
                cross = bool(sa - sb) and bool(sb - sa)
                signals.append({
                    "a": a["id"], "b": b["id"], "entity_type": etype,
                    "alias_match": am, "exact_form_match": exact,
                    "context_sim": round(ctx, 3),
                    "neighborhood_overlap": round(nb, 3), "cross_source": cross,
                    "name_a": a.get("canonical_name"), "name_b": b.get("canonical_name"),
                    "has_author_a": _has_author(a), "has_author_b": _has_author(b),
                })

    # independent pairwise decisions (every pair is recorded for auditability)
    decisions = []
    for s in signals:
        am, ctx, nb = s["alias_match"], s["context_sim"], s["neighborhood_overlap"]
        exact = s.get("exact_form_match")
        both_author = s.get("has_author_a") and s.get("has_author_b")
        if exact and both_author:
            # identical surface form under the same type = straight co-reference
            decision = "merged"
        elif exact:
            decision = "undecided"   # one side is a transferred/cited mention only
        elif am and (ctx >= 0.20 or nb >= 0.20):
            decision = "merged"
        elif am and both_author and ctx < 0.15 and s["cross_source"]:
            decision = "conflict"    # same name, both author-asserted, different context
        elif am:
            decision = "undecided"
        elif ctx >= 0.4 and s["cross_source"]:
            decision = "undecided"
        else:
            decision = "distinct"
        decisions.append((s, decision))

    # union-find over merged pairs -> canonical groups
    parent = {e["id"]: e["id"] for e in entities}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for s, d in decisions:
        if d == "merged":
            union(s["a"], s["b"])

    alignments = []
    for s, d in decisions:
        am, ctx, nb = s["alias_match"], s["context_sim"], s["neighborhood_overlap"]
        alignments.append({
            "canonical_id": find(s["a"]),
            "decision": d,
            "members": [s["a"], s["b"]],
            "basis": {
                "signals": {"alias_match": am,
                            "exact_form_match": s.get("exact_form_match"),
                            "context_sim": s["context_sim"],
                            "neighborhood_overlap": s["neighborhood_overlap"],
                            "cross_source": s["cross_source"]},
                "rationale": (f"type={s['entity_type']} exact={s.get('exact_form_match')} "
                              f"alias={am} ctx={ctx:.2f} nb={nb:.2f}"),
                "evidence": [],
            },
            "confidence": round(max(ctx, nb if am else 0.0), 3),
        })

    common.write_json({"signals": signals}, work / "align_signals.json")
    common.write_json({"alignments": alignments}, work / "alignments.json")
    print(f"alignments: {len(alignments)} pairs, "
          f"merged={sum(1 for a in alignments if a['decision']=='merged')}, "
          f"undecided={sum(1 for a in alignments if a['decision']=='undecided')}, "
          f"conflict={sum(1 for a in alignments if a['decision']=='conflict')}")


if __name__ == "__main__":
    main()
