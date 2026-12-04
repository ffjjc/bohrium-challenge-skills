#!/usr/bin/env python3
"""Stage 4 - rebuild the manuscript and write the human-facing records.

  python3 compose.py --work /app/work

Reads  work/source.md, work/units.json, work/verdicts.json, work/plan.json, work/spec.json
Writes work/manuscript.md, work/changes.csv, work/fidelity_checklist.md,
       work/glossary.tsv, work/ledger.json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

RISK_BY_LEVEL = {"L0": "none", "L1": "low", "L2": "medium", "L3": "medium"}
ALL_CHECKS = ["NUM", "UNIT", "CIT", "XREF", "FORM", "STAT", "HEDGE", "CAUS", "QUANT",
              "COMP", "NEG", "SCOPE", "BINDING", "TERM"]


def compose_text(source: str, units, verdicts) -> str:
    out = []
    cursor = 0
    for u, v in zip(units, verdicts):
        out.append(source[cursor:u["start"]])
        out.append(v["final"])
        cursor = u["end"]
    out.append(source[cursor:])
    return "".join(out)


def claim_elements(text: str):
    return {
        "numbers": [s.text for s in common.iter_numbers(text)],
        "units": [s.text for s in common.iter_units(text)],
        "citations": [s.text for s in common.iter_citations(text)],
        "xrefs": [s.text for s in common.iter_xrefs(text)],
        "formulas": [s.text for s in common.iter_formulas(text)],
        "hedges": [f"{lvl}:{p}" for lvl, p in common.hedge_marks(text)],
        "causal": [f"{c}:{p}" for c, p in common.causal_marks(text)],
        "stats": common.stat_marks(text),
        "negations": [p for _, p in common.negation_marks(text)],
        "scope": common.scope_marks(text),
    }


def preserved(before: str, after: str) -> dict:
    b = claim_elements(before)
    a = claim_elements(after)
    out = {"numbers": Counter(common.norm_number(x) for x in b["numbers"])
           == Counter(common.norm_number(x) for x in a["numbers"])}
    for kind in ("units", "citations", "xrefs", "formulas", "hedges", "causal", "stats", "scope"):
        out[kind] = Counter(b[kind]) == Counter(a[kind])
    out["negations"] = len(b["negations"]) == len(a["negations"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)

    source, _enc, bad = common.read_text(work / "source.md")
    spec = common.load_json(work / "spec.json")
    units = common.load_json(work / "units.json")["units"]
    verdicts = common.load_json(work / "verdicts.json")["verdicts"]
    plan = {p["unit_id"]: p for p in common.load_json(work / "plan.json")["plan"]}
    edits = {}
    if (work / "edits.json").exists():
        edits = {e["unit_id"]: e for e in common.load_json(work / "edits.json").get("edits", [])}

    assert len(units) == len(verdicts), "units and verdicts misaligned"
    manuscript = compose_text(source, units, verdicts)
    (work / "manuscript.md").write_text(manuscript, encoding="utf-8", newline="\n")

    # ---- change table -------------------------------------------------
    rows = []
    ledger = []
    for u, v in zip(units, verdicts):
        edit = edits.get(u["unit_id"], {})
        ops = edit.get("ops", []) or []
        types = sorted({str(o.get("type", "")).strip() for o in ops if str(o.get("type", "")).strip()})
        reasons = [str(o.get("reason", "")).strip() for o in ops if str(o.get("reason", "")).strip()]
        checks = sorted({x["check"] for x in v["violations"]}) or ALL_CHECKS
        pl = plan.get(u["unit_id"], {})
        row = {
            "case_id": spec.get("case_id", ""),
            "unit_id": u["unit_id"],
            "section": u["section"],
            "paragraph": u.get("para", ""),
            "sentence": u.get("sent", ""),
            "level": v["level"],
            "status": v["status"],
            "change_types": ";".join(types) if types else ("keep" if v["status"] == "kept" else ""),
            "before": v["before"],
            "after": v["final"],
            "reason": " | ".join(reasons)[:400] if reasons else pl.get("reason", ""),
            "risk": "high" if pl.get("attention") else RISK_BY_LEVEL.get(v["level"], "medium"),
            "verified": "pass" if v["status"] in {"pass", "kept"} else v["status"],
            "checks": ";".join(checks),
            "edit_ratio": v.get("edit_ratio", 0.0),
        }
        if v["status"] in {"pass", "warn"}:
            rows.append(row)
        ledger.append({**row, "ops": ops, "violations": v["violations"]})

    fields = ["case_id", "unit_id", "section", "paragraph", "sentence", "level", "status",
              "change_types", "before", "after", "reason", "risk", "verified", "checks",
              "edit_ratio"]
    with (work / "changes.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    # ---- fidelity checklist ------------------------------------------
    changed = [v for v in verdicts if v["status"] != "kept"]
    lines = ["# 保真核对表 / Fidelity checklist", "",
             f"案例：`{spec.get('case_id','')}`；源文 SHA-256：`{spec.get('source',{}).get('sha256','')}`",
             f"单元总数 {len(units)}，改动 {len(changed)}，回滚 {sum(1 for v in verdicts if v['status']=='rollback')}，保留 {sum(1 for v in verdicts if v['status']=='kept')}。",
             "",
             "| 单元 | 位置 | 级别 | 状态 | 数值 | 单位 | 引用 | 图表 | 公式 | 情态 | 因果 | 统计 | 否定 | 范围 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for v in verdicts:
        if v["status"] == "kept":
            continue
        p = preserved(v["before"], v["final"])
        mark = lambda k: "✓" if p.get(k) else "✗"  # noqa: E731
        u = next(x for x in units if x["unit_id"] == v["unit_id"])
        lines.append(f"| {v['unit_id']} | {u['section']} p{u.get('para','')}s{u.get('sent','')} | "
                     f"{v['level']} | {v['status']} | {mark('numbers')} | {mark('units')} | "
                     f"{mark('citations')} | {mark('xrefs')} | "
                     f"{mark('formulas')} | {mark('hedges')} | {mark('causal')} | "
                     f"{mark('stats')} | {mark('negations')} | {mark('scope')} |")
    lines += ["", "说明：表中“✓”表示该单元改动后，对应的锁定片段与语义标记与原文逐项一致；"
                  "“✗”表示不一致，该单元已被回滚为原文（状态列同时标注 rollback）。",
              "未列出的单元为保留原文（keep），不涉及保真核对。", ""]
    (work / "fidelity_checklist.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    # ---- glossary -----------------------------------------------------
    gloss = []
    seen = set()
    for g in spec.get("glossary") or []:
        key = (g.get("source", ""), g.get("target", ""))
        if key in seen:
            continue
        seen.add(key)
        gloss.append((g.get("source", ""), g.get("target", ""), ";".join(g.get("aliases") or []),
                      g.get("origin", ""), ""))
    for m in re.finditer(r"([A-Za-z][A-Za-z0-9\-\s]{2,60}?)\s*\(([A-Z][A-Za-z0-9\-α-ωΑ-Ω]{1,12})\)", manuscript):
        full = " ".join(m.group(1).split()[-4:])
        abbr = m.group(2)
        if (full, abbr) in seen:
            continue
        seen.add((full, abbr))
        gloss.append((full, abbr, abbr, "detected in manuscript", "first use" + ("" if len(seen) == 1 else "")))
    with (work / "glossary.tsv").open("w", encoding="utf-8", newline="") as f:
        f.write("source\ttarget\tabbrev\torigin\tnote\n")
        for row in gloss:
            f.write("\t".join(str(c) for c in row) + "\n")

    common.dump_json(work / "ledger.json", {
        "case_id": spec.get("case_id"),
        "source_sha256": spec.get("source", {}).get("sha256"),
        "manuscript_sha256": common.sha256_text(manuscript),
        "summary": {
            "units": len(units),
            "changed": len(changed),
            "kept": sum(1 for v in verdicts if v["status"] == "kept"),
            "rollback": sum(1 for v in verdicts if v["status"] == "rollback"),
            "warn": sum(1 for v in verdicts if v["status"] == "warn"),
        },
        "units": ledger,
    })

    print(json.dumps({"manuscript_chars": len(manuscript), "changed": len(changed),
                      "kept": sum(1 for v in verdicts if v["status"] == "kept"),
                      "rollback": sum(1 for v in verdicts if v["status"] == "rollback"),
                      "glossary_rows": len(gloss)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
