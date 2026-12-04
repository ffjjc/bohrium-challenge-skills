#!/usr/bin/env python3
"""Stage 1b - assign an edit level and an edit budget to every unit.

  python3 policy.py --work /app/work

Reads  work/units.json, work/diagnosis.json, work/spec.json
Writes work/plan.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

LEVEL_BUDGET = {"L0": 0.0, "L1": 0.15, "L2": 0.45, "L3": 0.65}
SECTION_CAP = {"title": "L0", "abstract": "L3", "introduction": "L3", "methods": "L2",
               "results": "L2", "discussion": "L3", "conclusion": "L3",
               "references": "L0", "acknowledgments": "L0"}
LEVEL_ORDER = ["L0", "L1", "L2", "L3"]

GRAMMAR_CRITICAL = {"PUNCT-SPACE-BEFORE", "PUNCT-PAREN", "PUNCT-DOUBLE", "SVA-PLURAL",
                    "SVA-SINGULAR", "SVA-THERE", "MODAL-INFLECT", "TENSE-METHODS"}
STYLE_RULES = {"LONG-SENTENCE", "SEMICOLON-CHAIN", "PASSIVE-CHAIN", "NOMINAL", "REF-THIS",
               "REF-NOUN", "TERM-VARIANT", "ZH-REDUND"}


def cap(level: str, ceiling: str) -> str:
    return level if LEVEL_ORDER.index(level) <= LEVEL_ORDER.index(ceiling) else ceiling


def decide(unit, defects, spec):
    if not unit.get("editable", True):
        return "L0", "只读上下文，不参与润色"
    if unit["kind"] in {"heading"}:
        return "L0", "标题不作为润色对象，除非有明显错误"
    if not defects:
        return "L0", "未发现语言缺陷，保留原文"

    ids = {d["rule_id"].split("-")[0] for d in defects}
    sev = {d["severity"] for d in defects}
    style_count = sum(1 for d in defects if d["category"] in {"style", "discourse"})
    semantic_only = all(d["category"] == "semantic_risk" for d in defects)

    if semantic_only:
        level = "L2"
        reason = "只有科研语义风险标记，需要谨慎处理但不做深度改写"
    elif "critical" in sev:
        level = "L1"
        reason = "存在确定性语言错误，先做最小修正"
    else:
        level = "L2"
        reason = "存在表达与连贯性问题"

    if style_count >= 3 and unit["section"] in {"abstract", "introduction", "discussion", "conclusion"}:
        level = "L3"
        reason = "多处表达问题叠加，允许重排句内信息"
    elif style_count >= 1 and level == "L1":
        level = "L2"

    ceiling = SECTION_CAP.get(unit["section"], "L2")
    if level != cap(level, ceiling):
        reason += f"；受章节上限约束降为 {ceiling}"
        level = cap(level, ceiling)

    requested = (spec.get("intensity") or "").upper()
    if requested in LEVEL_BUDGET:
        if LEVEL_ORDER.index(level) > LEVEL_ORDER.index(requested):
            reason += f"；任务指定强度 {requested}"
            level = requested
    return level, reason


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)
    units = common.load_json(work / "units.json")["units"]
    diagnosis = common.load_json(work / "diagnosis.json")
    spec = common.load_json(work / "spec.json")

    by_unit: dict[str, list] = {}
    for d in diagnosis["defects"]:
        by_unit.setdefault(d["unit_id"], []).append(d)

    plan = []
    counts = {k: 0 for k in LEVEL_BUDGET}
    for u in units:
        defects = by_unit.get(u["unit_id"], [])
        level, reason = decide(u, defects, spec)
        counts[level] += 1
        plan.append({
            "unit_id": u["unit_id"],
            "section": u["section"],
            "kind": u["kind"],
            "level": level,
            "budget": LEVEL_BUDGET[level],
            "defect_ids": [d["rule_id"] for d in defects],
            "attention": [d["rule_id"] for d in defects if d["category"] == "semantic_risk"],
            "reason": reason,
        })

    summary = {"units": len(plan), "by_level": counts,
               "to_edit": sum(v for k, v in counts.items() if k != "L0"),
               "keep": counts["L0"],
               "estimated_batches": max(1, (sum(v for k, v in counts.items() if k != "L0") + 19) // 20)}
    common.dump_json(work / "plan.json", {"summary": summary, "plan": plan})
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
