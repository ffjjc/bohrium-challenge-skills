#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 14: human-readable graph report.

Writes /app/output/graph-report.md — the reviewable artefact that makes the
deliverable auditable without reading JSON: entity table by type, relation table
with qualifiers and verbatim evidence, cross-paper alignment decisions, conflicts,
query results, coverage statistics and explicit limitations.

Usage:
  python report.py --work /app/work --out /app/output
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def _load(path, key):
    p = Path(path)
    if not p.exists():
        return []
    return common.read_json(p).get(key, [])


def _esc(s, limit=160):
    s = (s or "").replace("|", "\\|").replace("\n", " ").strip()
    return s if len(s) <= limit else s[:limit] + "…"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    work = Path(args.work)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    papers = _load(work / "papers.json", "papers")
    ents = _load(work / "entities.json", "entities")
    rels = _load(work / "relations.json", "relations")
    aligns = _load(work / "alignments.json", "alignments")
    conflicts = _load(work / "conflicts.json", "conflicts")
    queries = _load(work / "queries_results.json", "queries")
    changes = _load(work / "changes.json", "changes")
    metrics = common.read_json(work / "metrics.json") if (work / "metrics.json").exists() else {}
    meta = common.read_json(work / "meta.json") if (work / "meta.json").exists() else {}

    by_id = {e["id"]: e for e in ents}
    L = []
    L.append(f"# 文献知识图谱报告 · {meta.get('case_id', '')}")
    L.append("")
    L.append("> 本报告由 SciGraph-Pro 自动生成，用于人工复核。所有节点/边均携带原文证据，")
    L.append("> 位置为组织方 JATS 段落 ID（非 PDF 页码）。")
    L.append("")

    L.append("## 1 输入文献")
    L.append("")
    L.append("| source_id | 标题 | DOI | 许可证 | 角色 |")
    L.append("|-|-|-|-|-|")
    for p in papers:
        L.append(f"| `{_esc(p.get('source_id'), 24)}` | {_esc(p.get('title'), 90)} | "
                 f"{_esc(p.get('doi'), 40)} | {_esc(p.get('license'), 24)} | {_esc(p.get('role'), 24)} |")
    L.append("")

    if metrics:
        L.append("## 2 覆盖统计")
        L.append("")
        e = metrics.get("entities", {})
        r = metrics.get("relations", {})
        ev = metrics.get("evidence", {})
        L.append("| 指标 | 值 |")
        L.append("|-|-|")
        L.append(f"| 实体总数 | {e.get('total', 0)}（覆盖 {e.get('type_coverage', 0)} 类） |")
        L.append(f"| 关系总数 | {r.get('total', 0)}（覆盖 {r.get('predicate_coverage', 0)} 种谓词） |")
        L.append(f"| 带证据实体 / 关系 | {e.get('with_evidence', 0)} / {r.get('with_evidence', 0)} |")
        L.append(f"| 定量关系 / 带条件 | {r.get('quantified', 0)} / {r.get('with_condition', 0)} |")
        L.append(f"| 证据回查命中率 | {ev.get('hit_rate', 0):.2%}（{ev.get('hit', 0)}/{ev.get('checked', 0)}） |")
        L.append(f"| 结构校验错误 | {metrics.get('validation', {}).get('errors', 0)} |")
        L.append("")

    L.append("## 3 实体（按类型）")
    L.append("")
    types = {}
    for e in ents:
        types.setdefault(e.get("entity_type", "other"), []).append(e)
    for t in sorted(types):
        L.append(f"### 3.{list(sorted(types)).index(t) + 1} {t}（{len(types[t])}）")
        L.append("")
        L.append("| id | 规范名 | 表面形式 | 证据 |")
        L.append("|-|-|-|-|")
        for e in types[t]:
            src = (e.get("sources") or [{}])[0]
            ev_txt = f"{src.get('source_id', '')}:{src.get('paragraph_id', '')} 「{_esc(src.get('quote'), 90)}」"
            forms = ", ".join((e.get("surface_forms") or [])[1:4])
            L.append(f"| `{e['id']}` | {_esc(e.get('canonical_name'), 70)} | {_esc(forms, 60)} | {ev_txt} |")
        L.append("")

    L.append("## 4 关系（含限定槽与证据）")
    L.append("")
    L.append("| id | 主语 → 谓语 → 宾语 | 指标 / 值 / 单位 | 条件 | 比较对象 | 否定 | 证据 |")
    L.append("|-|-|-|-|-|-|-|")
    for r in rels:
        q = r.get("qualifiers") or {}
        subj = by_id.get(r.get("subject"), {}).get("canonical_name", r.get("subject"))
        obj = by_id.get(r.get("object"), {}).get("canonical_name", r.get("object"))
        val = "" if q.get("value") is None else f"{q.get('value')} {q.get('unit', '')}".strip()
        cond = "; ".join(f"{c.get('variable')}={c.get('value')}{c.get('unit', '')}"
                         for c in (q.get("condition") or []))
        ev = (r.get("evidence") or [{}])[0]
        L.append(f"| `{r['id']}` | {_esc(subj, 40)} → **{r.get('predicate')}** → {_esc(obj, 40)} | "
                 f"{_esc(q.get('metric'), 40)} / {_esc(val, 24)} | {_esc(cond, 60)} | "
                 f"{_esc(q.get('comparison_target'), 30)} | {q.get('negation')} | "
                 f"{ev.get('source_id', '')}:{ev.get('paragraph_id', '')} 「{_esc(ev.get('quote'), 90)}」 |")
    L.append("")

    L.append("## 5 跨篇对齐决策")
    L.append("")
    if not aligns:
        L.append("（无候选对，或未运行 align.py）")
    else:
        L.append("| canonical | 决策 | 成员 | 依据 |")
        L.append("|-|-|-|-|")
        for a in aligns:
            basis = (a.get("basis") or {}).get("rationale", "")
            L.append(f"| `{a.get('canonical_id', '')}` | **{a.get('decision', '')}** | "
                     f"{', '.join(a.get('members', []))} | {_esc(basis, 110)} |")
    L.append("")

    L.append("## 6 冲突与不同对象")
    L.append("")
    if not conflicts:
        L.append("（未检出跨篇冲突，或未运行 detect_conflict.py）")
    else:
        L.append("| id | 类型 | 涉及 | 处置 | 说明 |")
        L.append("|-|-|-|-|-|")
        for c in conflicts:
            L.append(f"| `{c.get('id', '')}` | {c.get('kind', '')} | "
                     f"{_esc(str(c.get('involved', '')), 70)} | {c.get('resolution', '')} | "
                     f"{_esc(c.get('note', ''), 90)} |")
    L.append("")

    L.append("## 7 查询")
    L.append("")
    for q in queries:
        L.append(f"### {q.get('id', '')}　{_esc(q.get('natural_language'), 120)}")
        L.append("")
        L.append(f"- 类型：`{q.get('type')}`")
        res = q.get("result")
        if isinstance(res, dict):
            for k, v in res.items():
                L.append(f"- {k}：{_esc(str(v), 200)}")
        L.append("")

    L.append("## 8 变更记录")
    L.append("")
    if not changes:
        L.append("（无）")
    else:
        for c in changes:
            L.append(f"- `{c.get('step', '')}` / {c.get('kind', '')} / {c.get('item_id', '')}："
                     f"{_esc(c.get('reason', ''), 140)}")
    L.append("")

    L.append("## 9 局限与不确定")
    L.append("")
    L.append("- 位置为 JATS 段落 ID，本包不提供 PDF 页码，未伪造页码。")
    L.append("- 正文行内公式/上下标已线性化；quote 回查按线性化文本匹配。")
    L.append("- 未报告的量在 `result.json` 中保持 null/空，并记入 `uncertainty`。")
    L.append("- 跨篇数值/条件不作合成；冲突保留双方来源。")
    L.append("")

    path = out / "graph-report.md"
    path.write_text("\n".join(L), encoding="utf-8")
    print(f"report -> {path} ({len(L)} lines)")


if __name__ == "__main__":
    main()
