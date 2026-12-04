#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: claim lattice and hierarchy-aware alignment.

Two ideas that an entity-table graph cannot express:

**Hierarchy instead of forced merging.** ``TiO2``, ``anatase TiO2`` and
``Pt/anatase TiO2`` are not synonyms: they differ in phase and in decoration. A
flat aligner either merges them (wrong: loses the sample distinction the task
warns about) or leaves them unrelated (wrong: loses the fact that the last two
*are* TiO2 samples). Here the head noun decides: same head + one strict subset of
modifiers becomes ``part_of`` (sample of the same material family); equal
normalised head with no extra modifier becomes ``merged``; different heads stay
``distinct``.

**Lattice instead of a flat edge list.** Frames are grouped into lattice nodes by
(subject head, predicate, object head). Inside a node, claims are ordered by
evidential strength (quantified > comparative > qualitative) and contradictions
are located at the same node — which is the only place a contradiction is
meaningful. A node reports whether the claims agree, differ only in condition, or
genuinely conflict.

Outputs ``lattice.json`` and ``alignments.json`` (same decision vocabulary as the
platform rubric: merged / distinct / conflict / undecided).
"""
import re

STOP_MOD = {"the", "a", "an", "this", "these", "those", "its", "their"}

RANK = {"quantified": 3, "comparative": 2, "qualitative": 1}


def head_noun(name):
    toks = [t for t in re.split(r"[\s/]+", (name or "").strip().lower()) if t and t not in STOP_MOD]
    if not toks:
        return ""
    return toks[-1].strip(".,;:()")


def modifiers(name):
    toks = [t for t in re.split(r"[\s/]+", (name or "").strip().lower()) if t and t not in STOP_MOD]
    return set(toks[:-1]) if len(toks) > 1 else set()


def align(entities):
    """Hierarchy-aware decisions over entity pairs sharing a head noun."""
    by_id = {e["id"]: e for e in entities}
    out = []
    ids = sorted(by_id)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ea, eb = by_id[a], by_id[b]
            na, nb = ea.get("canonical_name", ""), eb.get("canonical_name", "")
            ha, hb = head_noun(na), head_noun(nb)
            if not ha or not hb:
                continue
            ma, mb = modifiers(na), modifiers(nb)
            if ha == hb and ma == mb:
                decision = "merged"
                why = "同一规范头名词且修饰语相同"
            elif ha == hb and (ma < mb or mb < ma):
                decision = "part_of"
                why = f"同属「{ha}」家族，修饰语为真子集（样本/晶型/负载差异），不合并"
            elif ha == hb:
                decision = "undecided"
                why = f"同头名词「{ha}」但修饰语互不包含，无法判定同指"
            else:
                continue  # unrelated heads: no pairwise judgement is needed
            out.append({
                "id": f"a{len(out) + 1}",
                "canonical_id": a if decision != "part_of" else a,
                "decision": decision if decision != "part_of" else "distinct",
                "hierarchy": "part_of" if decision == "part_of" else None,
                "members": [a, b],
                "names": [na, nb],
                "basis": {"head_noun": ha, "modifiers_left": sorted(ma),
                          "modifiers_right": sorted(mb), "rationale": why},
            })
    return out


def hierarchy_edges(alignments, entities):
    """Turn part_of decisions into explicit graph edges (sample -> family)."""
    by_id = {e["id"]: e for e in entities}
    edges = []
    for a in alignments:
        if a.get("hierarchy") != "part_of":
            continue
        left, right = a["members"]
        nl, nr = by_id[left]["canonical_name"], by_id[right]["canonical_name"]
        sub, sup = (left, right) if len(modifiers(nl)) > len(modifiers(nr)) else (right, left)
        edges.append({
            "id": f"h{len(edges) + 1}", "subject": sub, "predicate": "part_of", "object": sup,
            "evidence": [], "qualifiers": {"evidence_strength": "structural"},
            "confidence": 0.7, "direction_note": f"{by_id[sub]['canonical_name']} ⊂ "
                                                f"{by_id[sup]['canonical_name']}",
            "extraction": "hierarchy_rule",
        })
    return edges


def build_lattice(frames, entities):
    by_id = {e["id"]: e for e in entities}
    nodes = {}
    for f in frames:
        key = (head_noun(f.get("subject_name", "")), f["predicate"],
               head_noun(f.get("object_name", "")))
        nodes.setdefault(key, []).append(f)

    lattice = []
    for key, claims in nodes.items():
        claims = sorted(claims, key=lambda c: (-RANK.get(c.get("strength"), 0), c["id"]))
        values = {(c.get("measure") or {}).get("value") for c in claims
                  if (c.get("measure") or {}).get("value")}
        conditions = {tuple(sorted(str(x.get("text")) for x in c.get("conditions") or []))
                      for c in claims}
        if len(values) > 1 and len(conditions) <= 1:
            status, note = "conflict", "同一节点下出现不同数值且条件相同"
        elif len(values) > 1:
            status, note = "condition_split", "数值不同但测量条件不同，保留并列不做合成"
        elif len({c["polarity"] for c in claims}) > 1:
            status, note = "polarity_conflict", "同节点下正负极性不一致"
        else:
            status, note = "consistent", "同节点内无矛盾"
        lattice.append({
            "id": f"l{len(lattice) + 1}",
            "key": {"subject_head": key[0], "predicate": key[1], "object_head": key[2]},
            "status": status, "note": note,
            "strength_top": claims[0].get("strength") if claims else None,
            "claims": [{"frame": c["id"], "strength": c.get("strength"),
                        "polarity": c.get("polarity"), "source_id": c["source_id"],
                        "measure": c.get("measure") or {},
                        "conditions": c.get("conditions") or [],
                        "quote": c["quote"]} for c in claims],
            "entities": sorted({c["subject"] for c in claims} | {c["object"] for c in claims}),
            "names": sorted({by_id.get(c["subject"], {}).get("canonical_name", c["subject"])
                             for c in claims}),
        })
    return lattice
