#!/usr/bin/env python3
"""Write work/qa_report.md - a human-readable verification sheet.

  python3 report.py --work /app/work

Summarises what was changed, what was checked, what was rolled back and what
still needs the author's decision. It is generated from the same records the
machine-readable outputs use, so the two cannot disagree.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def load(path: Path, default=None):
    try:
        return common.load_json(path)
    except Exception:  # noqa: BLE001
        return default if default is not None else {}


def clip(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)

    spec = load(work / "spec.json")
    ledger = load(work / "ledger.json")
    verdicts = load(work / "verdicts.json")
    selfcheck = load(work / "selfcheck.json")

    units = ledger.get("units", [])
    edited = [u for u in units if u.get("status") != "kept"]
    summary = verdicts.get("summary", {})
    lines = [
        "# 润色质量报告",
        "",
        f"- 案例：`{spec.get('case_id', 'unknown')}`",
        f"- 语言 / 体裁：{spec.get('language', 'und')} / {spec.get('genre', 'journal_article')}",
        f"- 单元：{len(units)}，改写：{len(edited)}，保留：{len(units) - len(edited)}",
        f"- 硬违规：{summary.get('hard_violations', 0)}；软违规：{summary.get('soft_violations', 0)}；"
        f"回滚：{summary.get('rollback_units', 0)}",
        f"- 平均编辑距离：{summary.get('mean_edit_ratio', 0)}",
        f"- 自检：{(selfcheck.get('status') or 'n/a')}",
        "",
        "## 逐条修改",
        "",
        "| 单元 | 章节 | 级别 | 修改类型 | 原文 | 改文 | 理由 | 校验 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for u in edited:
        lines.append(
            "| {uid} | {sec} | {lvl} | {typ} | {before} | {after} | {why} | {ver} |".format(
                uid=u.get("unit_id", ""),
                sec=u.get("section", ""),
                lvl=u.get("level", ""),
                typ=(u.get("change_types") or "").replace("|", "/"),
                before=clip(u.get("before", "")).replace("|", "\\|"),
                after=clip(u.get("after", "")).replace("|", "\\|"),
                why=clip(u.get("reason", ""), 120).replace("|", "\\|"),
                ver=u.get("verified", ""),
            )
        )
    if not edited:
        lines.append("| — | — | — | — | 原文无需要修改的缺陷 | — | — | — |")

    rolled = [v for v in verdicts.get("verdicts", []) if v.get("status") == "rollback"]
    if rolled:
        lines += ["", "## 已回滚", ""]
        for v in rolled:
            detail = "; ".join(x.get("detail", "") for x in v.get("violations", []))
            lines.append(f"- `{v.get('unit_id')}`：{detail}；已保留原文。")

    flags_path = work / "flags.json"
    if flags_path.exists():
        flags = (load(flags_path).get("flags") or [])
        if flags:
            lines += ["", "## 需要作者确认", ""]
            for f in flags:
                lines.append(f"- `{f.get('unit_id', '')}`：{f.get('detail', '')}")

    notes = spec.get("notes") or []
    if notes:
        lines += ["", "## 输入处理说明", ""]
        lines += [f"- {n}" for n in notes]

    lines += ["", "## 复核方法", "",
              "1. `changes.csv` 与 `ledger.json` 为逐条机器记录；本表与之同源。",
              "2. `verify.py` 对每处改动执行硬不变量检查（数值、单位、引用、公式、情态、因果、否定、范围、比较方向、实体、结合域、术语）。",
              "3. 回滚单元保留原文，不做第二次覆盖式改写。",
              ""]
    (work / "qa_report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(json.dumps({"qa_report": str(work / "qa_report.md"), "edited": len(edited)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
