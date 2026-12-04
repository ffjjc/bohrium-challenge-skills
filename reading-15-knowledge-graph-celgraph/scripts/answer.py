#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: question-driven answering over the lattice.

The task asks for at least three real queries with results *and* evidence, plus
an explicit statement about what cannot be determined. This module generates and
answers five question classes from the frames themselves, so the questions a
reviewer sees are the questions this graph can actually support:

1. ``quantified``  – which claims report a number, and under what conditions
2. ``compare``     – do two objects get compared to each other, and in which direction
3. ``mechanism``   – which claims say X affects Y, and how strong is the evidence
4. ``across``      – what does each paper say about the same concept (never merged)
5. ``gap``         – which questions the material cannot answer, and why

Each answer carries the frames it came from. An answer that has no frame returns
``answered: false`` with ``why`` filled in — never an empty object pretending to
be a result.
"""
import re


def _frame_view(f, by_id):
    return {
        "frame": f["id"],
        "claim": f"{by_id.get(f['subject'], {}).get('canonical_name', f['subject'])} "
                 f"--{f['predicate']}--> "
                 f"{by_id.get(f['object'], {}).get('canonical_name', f['object'])}",
        "subject": by_id.get(f["subject"], {}).get("canonical_name", f["subject"]),
        "object": by_id.get(f["object"], {}).get("canonical_name", f["object"]),
        "measure": f.get("measure") or {},
        "conditions": [c.get("text") or f"{c.get('value')} {c.get('unit')}"
                       for c in f.get("conditions") or []],
        "polarity": f.get("polarity"), "modality": f.get("modality"),
        "strength": f.get("strength"),
        "evidence": [{"source_id": f["source_id"], "paragraph_id": f["paragraph_id"],
                      "quote": f["quote"]}],
    }


def propose(frames, entities, paragraphs):
    """Build a small, material-grounded question set."""
    by_id = {e["id"]: e for e in entities}
    qs = []

    quant = [f for f in frames if (f.get("measure") or {}).get("value")]
    if quant:
        qs.append({"id": "q1", "type": "quantified",
                   "natural_language": "哪些结论报告了具体数值？各自在什么条件下测得？",
                   "parameters": {"predicate": None}})

    pairs = {}
    for f in frames:
        if f["predicate"] == "outperforms":
            pairs.setdefault((f["subject"], f["object"]), []).append(f)
    if pairs:
        (s, o) = sorted(pairs)[0]
        qs.append({"id": "q2", "type": "compare",
                   "natural_language": f"「{by_id.get(s, {}).get('canonical_name', s)}」是否优于"
                                       f"「{by_id.get(o, {}).get('canonical_name', o)}」？依据是什么？",
                   "parameters": {"subject": s, "object": o}})

    mech = [f for f in frames if f["predicate"] in ("affects", "depends_on", "reduces", "increases")]
    if mech:
        qs.append({"id": "q3", "type": "mechanism",
                   "natural_language": "材料里哪些因素被认为会改变结果？证据强度如何？",
                   "parameters": {"predicate": None}})

    by_src = {}
    for f in frames:
        by_src.setdefault(f["source_id"], set()).update({f["subject"], f["object"]})
    shared = set.intersection(*by_src.values()) if len(by_src) > 1 else set()
    target = sorted(shared)[0] if shared else None
    if target:
        qs.append({"id": "q4", "type": "across",
                   "natural_language": f"两篇论文分别怎样陈述「{by_id.get(target, {}).get('canonical_name', target)}」？",
                   "parameters": {"node": target}})
    else:
        qs.append({"id": "q4", "type": "across",
                   "natural_language": "两篇论文是否讨论了同一个对象？若无共享对象请说明。",
                   "parameters": {"node": None}})

    qs.append({"id": "q5", "type": "gap",
               "natural_language": "材料中哪些信息不足以回答一个具体的比较性问题？",
               "parameters": {}})
    return qs


def answer(qs, frames, entities, lattice):
    by_id = {e["id"]: e for e in entities}
    out = []
    for q in qs:
        t = q["type"]
        res, ev = {"answered": False, "why": ""}, []
        if t == "quantified":
            hits = [f for f in frames if (f.get("measure") or {}).get("value")]
            if hits:
                res = {"answered": True, "count": len(hits),
                       "items": [_frame_view(f, by_id) for f in hits]}
                ev = [e for f in hits for e in _frame_view(f, by_id)["evidence"]]
            else:
                res["why"] = "没有任何句子同时给出对象、指标与数值"
        elif t == "compare":
            s, o = q["parameters"].get("subject"), q["parameters"].get("object")
            hits = [f for f in frames
                    if {f["subject"], f["object"]} == {s, o}
                    and f["predicate"] in ("outperforms", "compares", "reduces", "increases")]
            if hits:
                top = max(hits, key=lambda f: len(str((f.get("measure") or {}).get("value") or "")))
                res = {"answered": True, "direction": f"{top['subject']} -> {top['object']}",
                       "items": [_frame_view(f, by_id) for f in hits]}
                ev = [e for f in hits for e in _frame_view(f, by_id)["evidence"]]
            else:
                res["why"] = "两对象在同一子句中没有出现比较类谓词"
        elif t == "mechanism":
            hits = [f for f in frames
                    if f["predicate"] in ("affects", "depends_on", "reduces", "increases")]
            if hits:
                res = {"answered": True, "count": len(hits),
                       "items": [_frame_view(f, by_id) for f in hits]}
                ev = [e for f in hits for e in _frame_view(f, by_id)["evidence"]]
            else:
                res["why"] = "材料未用影响/依赖类谓词陈述因果或依赖关系"
        elif t == "across":
            node = q["parameters"].get("node")
            if node:
                hits = [f for f in frames if node in (f["subject"], f["object"])]
                per = {}
                for f in hits:
                    per.setdefault(f["source_id"], []).append(_frame_view(f, by_id))
                res = {"answered": bool(hits), "by_source": per}
                ev = [e for f in hits for e in _frame_view(f, by_id)["evidence"]]
                if not hits:
                    res["why"] = "该对象没有出现在任何带证据的断言中"
            else:
                res = {"answered": False,
                       "why": "两篇材料没有共享的实体，跨篇只能并列不能合并"}
        elif t == "gap":
            no_num = [f for f in frames if not (f.get("measure") or {}).get("value")
                      and f["predicate"] in ("outperforms", "reduces", "increases")]
            res = {"answered": bool(no_num), "count": len(no_num),
                   "why": "比较类断言未报告数值，无法量化差距" if no_num
                          else "比较类断言均报告了数值",
                   "items": [_frame_view(f, by_id) for f in no_num]}
            ev = [e for f in no_num for e in _frame_view(f, by_id)["evidence"]]
        out.append({"id": q["id"], "natural_language": q["natural_language"], "type": t,
                    "parameters": q.get("parameters", {}),
                    "result": res, "evidence": ev,
                    "found": bool(res.get("answered"))})
    return out
