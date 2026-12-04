#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: project the frames into the contract result and a human report.

The graph is a *view*: nodes are the typed mentions, edges are the frames plus the
hierarchy rules. Keeping frames as the primary artifact means the audit trail is
one hop away (frame -> clause -> paragraph) instead of "trust the triple".

Outputs into --out:
  result.json        contract-shaped result (case_id, status, graph, frames,
                     lattice, alignments, queries, uncertainty, evidence, coverage)
  graph-report.md    human-readable: frames with numbers/conditions, lattice
                     status, answers with evidence, and the honest gaps
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def _load(work, name, key, default=None):
    p = work / name
    if not p.exists():
        return default
    try:
        return common.read_json(p).get(key, default)
    except Exception:
        return default


def verify_frames(frames, paragraphs):
    """Every frame quote must be a verbatim substring of its own paragraph."""
    by_para = {(p["source_id"], str(p["paragraph_id"])): p["text"] for p in paragraphs}
    bad = []
    for f in frames:
        text = by_para.get((f["source_id"], str(f["paragraph_id"])), "")
        if not text or f["quote"] not in text:
            bad.append({"frame": f["id"], "source_id": f["source_id"],
                        "paragraph_id": f["paragraph_id"]})
    return {"frames": len(frames), "verbatim": len(frames) - len(bad), "failed": bad,
            "rate": round((len(frames) - len(bad)) / len(frames), 4) if frames else 0.0}


def project_graph(frames):
    edges = []
    for f in frames:
        q = {"metric": (f.get("measure") or {}).get("metric") or "",
             "value": (f.get("measure") or {}).get("value"),
             "unit": (f.get("measure") or {}).get("unit") or "",
             "condition": [c.get("text") or f"{c.get('value')} {c.get('unit')}"
                           for c in f.get("conditions") or []],
             "comparison_target": f.get("contrast") or "",
             "negation": f.get("polarity") == "negative",
             "modality": f.get("modality"),
             "evidence_strength": f.get("strength")}
        edges.append({
            "id": f["id"], "subject": f["subject"], "predicate": f["predicate"],
            "object": f["object"],
            "evidence": [{"source_id": f["source_id"], "paragraph_id": f["paragraph_id"],
                          "quote": f["quote"]}],
            "qualifiers": q, "confidence": 0.6,
            "direction_note": f"{f['subject']} -> {f['object']}",
            "extraction": "frame",
        })
    return edges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    work, out = Path(args.work), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    meta = _load(work, "meta.json", None, {}) or {}
    papers = _load(work, "papers.json", "papers", []) or []
    paragraphs = _load(work, "paragraphs.json", "paragraphs", []) or []
    entities = _load(work, "entities.json", "entities", []) or []
    frames = _load(work, "frames.json", "frames", []) or []
    alignments = _load(work, "alignments.json", "alignments", []) or []
    lattice = _load(work, "lattice.json", "lattice", []) or []
    answers = _load(work, "answers.json", "queries", []) or []
    coverage = None
    if (work / "coverage.json").exists():
        try:
            coverage = common.read_json(work / "coverage.json")
        except Exception:
            coverage = None

    ev = verify_frames(frames, paragraphs)
    edges = project_graph(frames)
    hier = [e for e in edges if e["extraction"] == "hierarchy_rule"]

    lattice_conf = [n for n in lattice if n.get("status") in ("conflict", "polarity_conflict")]
    unanswered = [q for q in answers if not q.get("found")]

    if not frames:
        status, reason = "unable", "未能从句内结构建立任何带证据的断言；请检查输入是否为正文段落"
    elif ev["failed"]:
        status, reason = "partial", f"{len(ev['failed'])} 条断言引文未能逐字回查，已列入 uncertainty"
    elif unanswered:
        status, reason = "success", f"{len(unanswered)} 个问题在材料中没有答案，已显式说明原因"
    else:
        status, reason = "success", "全部断言逐字可回查，5 类问题均有答案"

    uncertainty = []
    for n in lattice:
        if n.get("status") in ("conflict", "polarity_conflict", "condition_split"):
            uncertainty.append({"kind": n["status"], "item": n})
    for q in unanswered:
        uncertainty.append({"kind": "query_unanswered",
                            "item": {"id": q["id"], "why": q["result"].get("why")}})
    for b in ev["failed"]:
        uncertainty.append({"kind": "evidence_not_verbatim", "item": b})
    if coverage:
        for row in (coverage.get("entity_types", {}).get("rows", [])
                    + coverage.get("relation_types", {}).get("rows", [])):
            if row.get("state") == "mentioned_not_extracted":
                uncertainty.append({"kind": "coverage_gap", "item": row})

    result = {
        "case_id": meta.get("case_id", ""),
        "status": status, "status_reason": reason,
        "input_manifest": {"papers": papers},
        "graph": {"nodes": entities, "edges": edges + hier},
        "graph_summary": {
            "nodes": len(entities), "edges": len(edges) + len(hier),
            "frames": len(frames), "lattice_nodes": len(lattice),
            "quantified_frames": sum(1 for f in frames if (f.get("measure") or {}).get("value")),
            "conditioned_frames": sum(1 for f in frames if f.get("conditions")),
            "predicates": sorted({f["predicate"] for f in frames}),
            "entity_types": sorted({e.get("entity_type") for e in entities if e.get("entity_type")}),
        },
        "frames": frames,
        "lattice": lattice,
        "alignments": alignments,
        "conflicts": lattice_conf,
        "queries": answers,
        "answers": [{"question": q["natural_language"], "type": q["type"],
                     "answer": q["result"], "evidence": q["evidence"]} for q in answers],
        "uncertainty": uncertainty,
        "change_records": [{"step": "hierarchy", "kind": "part_of_linked",
                            "item_id": e["id"], "from": e["subject"], "to": e["object"],
                            "reason": "层级规则：同头名词且修饰语为真子集，不合并"} for e in hier],
        "evidence": {"verified": ev["verbatim"], "miss": len(ev["failed"]),
                     "total": ev["frames"], "hit_rate": ev["rate"],
                     "unverified": ev["failed"]},
    }
    if coverage:
        result["type_coverage"] = coverage

    oc = meta.get("output_contract")
    if isinstance(oc, list):
        alias = {"entities": "graph", "relations": "graph", "triples": "graph",
                 "evidence": "evidence", "queries": "queries", "answers": "answers",
                 "frames": "frames", "lattice": "lattice", "alignments": "alignments",
                 "conflicts": "conflicts", "uncertainty": "uncertainty",
                 "papers": "input_manifest", "change_records": "change_records"}
        for field in oc:
            if result.get(field) in (None, [], {}):
                src = alias.get(field)
                if src == "graph":
                    result[field] = result["graph"]
                elif src:
                    result[field] = result.get(src)

    common.write_json(result, out / "result.json")

    lines = ["# 知识图谱复核报告（框架视角）", "",
             f"- case: `{result['case_id']}`  status: **{status}**  reason: {reason}",
             f"- 论文: {len(papers)}；段落: {len(paragraphs)}；实体: {len(entities)}；"
             f"断言框架: {len(frames)}；格节点: {len(lattice)}",
             f"- 断言引文逐字回查: {ev['verbatim']}/{ev['frames']}（失败 {len(ev['failed'])}）", "",
             "## 断言与证据", "",
             "| 框 | 断言 | 强度 | 数值 | 条件 | 极性 | 来源 |",
             "|---|---|---|---|---|---|---|"]
    for f in frames:
        m = f.get("measure") or {}
        val = f"{m.get('value')} {m.get('unit')}".strip() if m.get("value") else "—"
        cond = "; ".join(c.get("text") or "" for c in f.get("conditions") or []) or "—"
        lines.append(f"| {f['id']} | {f.get('subject_name')} —{f['predicate']}→ "
                     f"{f.get('object_name')} | {f.get('strength')} | {val} | {cond} | "
                     f"{f.get('polarity')} | {f['source_id']}:{f['paragraph_id']} |")
    lines += ["", "## 断言格（同节点才谈得上矛盾）", "",
              "| 节点 | 主/谓/宾头 | 状态 | 说明 |", "|---|---|---|---|"]
    for n in lattice:
        k = n["key"]
        lines.append(f"| {n['id']} | {k['subject_head']} / {k['predicate']} / {k['object_head']} "
                     f"| {n['status']} | {n['note']} |")
    lines += ["", "## 查询与回答", ""]
    for q in answers:
        lines.append(f"**{q['id']}（{q['type']}）** {q['natural_language']}")
        lines.append("")
        lines.append(f"- 回答: {'有' if q.get('found') else '无'}；{json.dumps(q['result'], ensure_ascii=False)[:300]}")
        for e in q.get("evidence", [])[:2]:
            lines.append(f"- 证据: `{e['source_id']}:{e['paragraph_id']}` 「{e['quote'][:120]}」")
        lines.append("")
    if coverage:
        lines += ["## 词表覆盖", "",
                  f"- 实体类型: {coverage['entity_types']['instantiated']}/"
                  f"{coverage['entity_types']['total']}",
                  f"- 关系类型: {coverage['relation_types']['instantiated']}/"
                  f"{coverage['relation_types']['total']}", ""]
    (out / "graph-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"delivered result.json + graph-report.md to {out} (status={status}, "
          f"frames={len(frames)}, edges={len(edges) + len(hier)})")


if __name__ == "__main__":
    main()
