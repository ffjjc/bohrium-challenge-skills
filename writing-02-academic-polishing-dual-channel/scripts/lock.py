#!/usr/bin/env python3
"""Stage 2 - mask immutable spans so the editor cannot silently change facts.

  python3 lock.py --work /app/work

Reads  work/units.json, work/spec.json, work/plan.json (optional)
Writes work/masked.json, work/locks.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

PREFIX = {"num": "N", "unit": "U", "cit": "C", "xref": "X", "form": "M", "url": "W", "quote": "Q"}
PLACEHOLDER_RE = re.compile(r"⟦([NUCXMWQ])(\d+)⟧")


def collect_spans(text: str):
    """Return non-overlapping spans, most specific first. Numbers absorb a following unit."""
    forms = common.iter_formulas(text)
    cits = common.iter_citations(text)
    xrefs = common.iter_xrefs(text)
    urls = common.iter_urls(text)
    quotes = common.iter_quotes(text)
    nums = common.iter_numbers(text)
    units = common.iter_units(text)

    spans = []
    taken: list[tuple[int, int]] = []

    def add(kind, start, end):
        if any(start < b and a < end for a, b in taken):
            return False
        taken.append((start, end))
        spans.append((start, end, kind))
        return True

    for s in forms:
        add("form", s.start, s.end)
    for s in cits:
        add("cit", s.start, s.end)
    for s in xrefs:
        add("xref", s.start, s.end)
    for s in urls:
        add("url", s.start, s.end)

    for s in nums:
        end = s.end
        tail = text[end:end + 4]
        m = re.match(r"\s{0,2}((?:mg|g|kg|µg|μg|ng|mL|ml|L|µL|μL|nM|µM|μM|mM|M|mol|mmol|%|"
                     r"Pa|kPa|MPa|Hz|kHz|MHz|eV|keV|W|kW|J|kJ|V|mV|K|°C|°F|s|ms|min|h|d|wk|yr|"
                     r"kDa|bp|kb|rpm|mpH/min)(?![A-Za-z]))", tail)
        if m:
            end += m.end()
        add("num", s.start, end)

    for s in units:
        add("unit", s.start, s.end)
    for s in quotes:
        add("quote", s.start, s.end)

    spans.sort()
    return spans


def mask_unit(text: str):
    spans = collect_spans(text)
    locks = []
    out = []
    cursor = 0
    counters: dict[str, int] = {}
    for start, end, kind in spans:
        if start < cursor:
            continue
        prefix = PREFIX[kind]
        counters[prefix] = counters.get(prefix, 0) + 1
        pid = f"{prefix}{counters[prefix]}"
        original = text[start:end]
        out.append(text[cursor:start])
        out.append(f"⟦{pid}⟧")
        locks.append({"id": pid, "kind": kind, "original": original,
                      "start": start, "end": end})
        cursor = end
    out.append(text[cursor:])
    return "".join(out), locks


def unmask(text: str, locks) -> tuple[str, list[str]]:
    """Restore original spans; returns (text, problems)."""
    problems = []
    by_id = {l["id"]: l for l in locks}
    seen = set()

    def repl(m):
        pid = m.group(1) + m.group(2)
        if pid not in by_id:
            problems.append(f"unknown placeholder {pid}")
            return m.group(0)
        seen.add(pid)
        return by_id[pid]["original"]

    restored = PLACEHOLDER_RE.sub(repl, text)
    missing = [l["id"] for l in locks if l["id"] not in seen]
    if missing:
        problems.append("missing placeholders: " + ",".join(missing))
    if "⟦" in restored or "⟧" in restored:
        problems.append("malformed placeholder left in text")
    return restored, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)

    units = common.load_json(work / "units.json")["units"]
    spec = common.load_json(work / "spec.json")
    plan = {}
    if (work / "plan.json").exists():
        plan = {p["unit_id"]: p for p in common.load_json(work / "plan.json").get("plan", [])}

    masked_units = []
    all_locks = {}
    total = 0
    for u in units:
        masked, locks = mask_unit(u["text"])
        uid = u["unit_id"]
        all_locks[uid] = {"unit_id": uid, "locks": locks}
        total += len(locks)
        entry = {
            "unit_id": uid,
            "section": u["section"],
            "kind": u["kind"],
            "editable": u.get("editable", True),
            "level": plan.get(uid, {}).get("level", "L2" if u.get("editable", True) else "L0"),
            "budget": plan.get(uid, {}).get("budget", 0.30),
            "masked": masked,
            "locks": [{"id": l["id"], "kind": l["kind"], "original": l["original"]} for l in locks],
        }
        masked_units.append(entry)

    common.dump_json(work / "masked.json", {"units": masked_units, "placeholder_format": "⟦N1⟧"})
    common.dump_json(work / "locks.json", {"source_sha256": spec["source"]["sha256"],
                                           "units": all_locks})

    # Human/agent-readable brief: only the units that need work.
    diag = {}
    if (work / "diagnosis.json").exists():
        for d in common.load_json(work / "diagnosis.json").get("defects", []):
            diag.setdefault(d["unit_id"], []).append(d)
    lines = ["# 编辑简报 / Editing brief", "",
             f"案例 `{spec.get('case_id')}`，语言 {spec.get('language')}，体裁 {spec.get('genre')}，"
             f"共 {len(masked_units)} 个单元，其中需处理 "
             f"{sum(1 for u in masked_units if u['level'] != 'L0')} 个。", "",
             "## 规则", "",
             "1. 只改写 `level` 不为 L0 且 `editable` 为 true 的单元；其余原样保留。",
             "2. 输出整句，不能只给片段。锁定片段以占位符出现，必须原样保留、各出现一次。",
             "3. 不改动科学内容：数值、单位、引用、图表指针、公式、情态强度、因果强度、否定、范围。",
             "4. 修改幅度不得超过 `budget`（归一化编辑距离）；无必要时不改。",
             "5. 每个单元给出 1—3 条 `ops`，写明类型、理由与对应规则。", "",
             "## 待处理单元", ""]
    for u in masked_units:
        if u["level"] == "L0":
            continue
        lines.append(f"### {u['unit_id']}（{u['level']}，budget {u['budget']}，{u['section']}）")
        lines.append("")
        if diag.get(u["unit_id"]):
            for d in diag[u["unit_id"]]:
                lines.append(f"- {d['rule_id']}（{d['severity']}）：{d['message']} → {d['suggestion']}")
            lines.append("")
        lines.append("```text")
        lines.append(u["masked"])
        lines.append("```")
        if u["locks"]:
            lines.append("")
            lines.append("锁定：" + "，".join(f"{l['id']}={l['original']!r}" for l in u["locks"]))
        lines.append("")
    lines += ["## 产出格式（edits.json）", "",
              "```json",
              '{"case_id": "...", "edits": [{"unit_id": "...", "level": "L2",',
              '  "after": "改写后的整句（含占位符）",',
              '  "ops": [{"type": "grammar", "before": "...", "after": "...",',
              '           "reason": "...", "rule_id": "SVA-PLURAL"}]}]}',
              "```", "",
              "## 保留但需作者确认的问题（可选，写入 flags.json）", "",
              '`{"flags": [{"unit_id": "...", "issue": "overclaim_kept", "detail": "...", "option": "..."}]}`', "",
              "第二步：`python3 verify.py --work <work>` → `compose.py` → `assemble.py` → `selfcheck.py`，"
              "或用 `run_all.py` 一次跑完。", ""]
    (work / "editing_brief.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    print(json.dumps({"units": len(masked_units), "locked_spans": total,
                      "locked_units": sum(1 for m in masked_units if m["locks"])},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
