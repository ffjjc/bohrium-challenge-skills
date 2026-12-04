"""Adapt the bound notes to the case's real output contract and write result.json.

Usage:
  python contract.py --work /app/work [--input /input] [--case PATH] [--name result]

The contract is discovered, never assumed: any key that looks like an output
specification is collected from case.json, the most specific one wins, and the
result is shaped to its fields. When no contract exists a default schema is used
and reported as such. The five required contents (case id, main result, evidence,
status, uncertainty) are always written; with a strict schema they are kept inside
the allowed properties instead of being appended.

Writes result.json, notes.md and contract_report.json.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import norm_space, read_json, write_json, write_text  # noqa: E402

CONTRACT_KEYS = ("output_contract", "required_fields", "output_schema", "result_schema",
                 "required_output", "expected_output", "output_format", "fields", "schema",
                 "response_format", "answer_schema", "deliverable")
KEY_PRIORITY = {k: i for i, k in enumerate(CONTRACT_KEYS)}

FIELD_MAP = [
    ("case_id", ("case_id", "caseid", "task_id", "sample_id", "instance_id", "record_id")),
    ("answer", ("answer", "conclusion", "summary", "main_result", "result", "findings", "report",
                "response", "output_text", "text", "notes_text", "markdown", "content")),
    ("notes", ("notes", "structured_notes", "note_list", "items", "entries", "claims", "key_points")),
    ("evidence", ("evidence", "citations", "references", "sources", "anchors", "quotes", "support")),
    ("status", ("status", "state", "completion", "outcome")),
    ("uncertainty", ("uncertainty", "limitations", "caveats", "risks", "unknowns", "open_questions")),
    ("paper", ("paper", "metadata", "document", "article", "source_info", "paper_info")),
    ("card", ("card", "data_card", "extraction", "extraction_card", "summary_card")),
]


def find_contract(node, path="", out=None):
    out = out if out is not None else []
    if isinstance(node, dict):
        for key, val in node.items():
            if key.casefold() in CONTRACT_KEYS and isinstance(val, (list, dict, str)):
                out.append((KEY_PRIORITY.get(key.casefold(), 99), f"{path}/{key}", val))
            find_contract(val, f"{path}/{key}", out)
    elif isinstance(node, list):
        for i, val in enumerate(node):
            find_contract(val, f"{path}[{i}]", out)
    return out


def normalize_contract(raw):
    """Turn any of the accepted shapes into {fields: {name: {type, required, desc}}, strict}."""
    fields, strict = {}, False
    if isinstance(raw, str):
        names = re.findall(r"`([A-Za-z_][A-Za-z0-9_]{1,40})`", raw)
        if not names:
            names = re.findall(r"^\s*[-*\d.]+\s*([A-Za-z_][A-Za-z0-9_]{1,40})\s*[:：]", raw, re.M)
        for n in names:
            fields[n] = {"type": "string", "required": True, "desc": ""}
        return {"fields": fields, "strict": False, "raw_type": "text"}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                fields[item] = {"type": "string", "required": True, "desc": ""}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    fields[name] = {"type": item.get("type", "string"),
                                    "required": bool(item.get("required", True)),
                                    "desc": item.get("description") or item.get("desc") or ""}
        return {"fields": fields, "strict": False, "raw_type": "list"}
    if isinstance(raw, dict):
        for wrapper in ("required_fields", "fields", "expected_fields", "required_output_fields"):
            if wrapper in raw and isinstance(raw[wrapper], (list, dict)):
                inner = normalize_contract(raw[wrapper])
                if raw.get("additionalProperties") is False:
                    inner["strict"] = True
                return inner
        if "properties" in raw and isinstance(raw["properties"], dict):
            req = set(raw.get("required") or [])
            for name, spec in raw["properties"].items():
                spec = spec if isinstance(spec, dict) else {}
                fields[name] = {"type": spec.get("type", "string"),
                                "required": (name in req) if req else True,
                                "desc": spec.get("description", ""),
                                "enum": spec.get("enum")}
            strict = raw.get("additionalProperties") is False
            return {"fields": fields, "strict": strict, "raw_type": "json_schema"}
        for name, spec in raw.items():
            if isinstance(spec, dict) and ("type" in spec or "description" in spec or "required" in spec):
                fields[name] = {"type": spec.get("type", "string"),
                                "required": bool(spec.get("required", True)),
                                "desc": spec.get("description", ""), "enum": spec.get("enum")}
            elif isinstance(spec, str):
                fields[name] = {"type": "string", "required": True, "desc": spec}
            else:
                fields[name] = {"type": "string", "required": True, "desc": ""}
        return {"fields": fields, "strict": False, "raw_type": "mapping"}
    return {"fields": {}, "strict": False, "raw_type": "empty"}


def card_text(card, key):
    val = card.get(key)
    if isinstance(val, list):
        return "; ".join(str(v) for v in val if v)
    return str(val or "")


def summary_text(notes_doc, limit=4000):
    card = notes_doc.get("card") or {}
    parts = []
    if card.get("question"):
        parts.append(f"研究问题：{card_text(card, 'question')}")
    if card.get("data"):
        parts.append(f"数据：{card_text(card, 'data')}")
    if card.get("method"):
        parts.append(f"方法：{card_text(card, 'method')}")
    if card.get("metrics"):
        parts.append(f"指标：{card_text(card, 'metrics')}")
    results = card.get("results") or []
    if results:
        rows = []
        for r in results[:8]:
            if isinstance(r, dict):
                rows.append("，".join(str(r[k]) for k in ("metric", "value", "condition") if r.get(k)))
            else:
                rows.append(str(r))
        parts.append("主要结果：" + "；".join(rows))
    if card.get("conclusion"):
        parts.append(f"结论：{card_text(card, 'conclusion')}")
    if card.get("limitations"):
        parts.append(f"局限：{card_text(card, 'limitations')}")
    text = "。 ".join(p for p in parts if p)
    high = [n for n in notes_doc.get("notes", []) if n.get("verified")]
    if high:
        bullets = "\n".join(f"- [{n['section']}] {n['claim']}" for n in high[:12])
        text += "\n\n关键结论与证据：\n" + bullets
    return text[:limit]


def notes_array(notes_doc, limit=40):
    out = []
    for n in notes_doc.get("notes", [])[:limit]:
        out.append({
            "id": n["id"], "section": n.get("section"), "claim": n.get("claim"),
            "state": n.get("state"), "conditions": n.get("conditions") or [],
            "evidence": [{"page": a.get("page"), "block": a.get("block"), "quote": a.get("quote")}
                         for a in n.get("evidence", []) if a.get("verified")],
        })
    return out


def evidence_array(notes_doc):
    out, seen = [], set()
    for n in notes_doc.get("notes", []):
        for a in n.get("evidence", []):
            key = (a.get("block"), (a.get("quote") or "")[:60])
            if key in seen or not a.get("verified"):
                continue
            seen.add(key)
            out.append({"page": a.get("page"), "block": a.get("block"),
                        "section": a.get("section"), "quote": a.get("quote"),
                        "supports": n["id"]})
    for ans in notes_doc.get("answers", []):
        for a in ans.get("evidence", []):
            key = (a.get("block"), (a.get("quote") or "")[:60])
            if key in seen or not a.get("verified"):
                continue
            seen.add(key)
            out.append({"page": a.get("page"), "block": a.get("block"),
                        "section": a.get("section"), "quote": a.get("quote"),
                        "supports": ans.get("id")})
    return out


def decide_status(notes_doc, audit):
    notes = notes_doc.get("notes", [])
    if not notes:
        return "undetermined"
    blocking = (audit or {}).get("blocking", 0)
    unverified = [n["id"] for n in notes if not n.get("verified")]
    if blocking or unverified:
        return "partial"
    return "success"


def match_target(name):
    """Which canonical content a contract field name refers to (None if unknown)."""
    low = name.casefold().strip().replace("-", "_").replace(" ", "_")
    for target, aliases in FIELD_MAP:
        if low in aliases:
            return target
    for target, aliases in FIELD_MAP:
        if any(len(a) >= 4 and (low.startswith(a) or a in low) for a in aliases):
            return target
    return None


def value_for(field, ftype, notes_doc, case, status):
    target = match_target(field)
    if target:
        if target == "case_id":
            return (case.get("case_id") or case.get("id") or case.get("task_id")
                    or notes_doc.get("case_id") or "")
        if target == "answer":
            return summary_text(notes_doc)
        if target == "notes":
            return notes_array(notes_doc)
        if target == "evidence":
            return evidence_array(notes_doc)
        if target == "status":
            return status
        if target == "uncertainty":
            unc = notes_doc.get("uncertainty") or []
            lim = (notes_doc.get("card") or {}).get("limitations")
            items = list(unc)
            if lim:
                items.append(lim if isinstance(lim, str) else "; ".join(lim))
            return items
        if target == "paper":
            return notes_doc.get("paper") or {}
        if target == "card":
            return notes_doc.get("card") or {}
    if ftype in ("array", "list"):
        return notes_array(notes_doc)
    if ftype in ("object", "dict"):
        return notes_doc.get("card") or {}
    return summary_text(notes_doc)


def build_result(contract, notes_doc, case, audit):
    status = decide_status(notes_doc, audit)
    fields = contract.get("fields") or {}
    explicit = (notes_doc.get("output") or {}) if isinstance(notes_doc.get("output"), dict) else {}
    result, mapping = {}, {}
    written_targets = set()
    for name, spec in fields.items():
        if not spec.get("required", True) and name not in explicit:
            continue
        if name in explicit:
            result[name] = explicit[name]
            mapping[name] = "draft.output"
            continue
        result[name] = value_for(name, spec.get("type", "string"), notes_doc, case, status)
        mapping[name] = "generated"
        target = match_target(name)
        if target:
            written_targets.add(target)
    if not fields:  # no contract: default schema
        result = {
            "case_id": case.get("case_id") or case.get("id") or notes_doc.get("case_id") or "",
            "answer": summary_text(notes_doc),
            "notes": notes_array(notes_doc),
            "evidence": evidence_array(notes_doc),
            "status": status,
            "uncertainty": notes_doc.get("uncertainty") or [],
            "card": notes_doc.get("card") or {},
        }
        mapping = {k: "default_schema" for k in result}
        contract = {"fields": {k: {"type": "string", "required": True} for k in result},
                    "strict": False, "raw_type": "none"}
    for key in ("case_id", "answer", "evidence", "status", "uncertainty"):
        if key in result:
            continue
        if contract.get("strict"):
            continue
        if match_target(key) in written_targets:
            continue
        result[key] = value_for(key, "string", notes_doc, case, status)
        mapping[key] = "mandatory_extra"
    if "case_id" in result and not result["case_id"]:
        result["case_id"] = case.get("case_id") or case.get("id") or ""
    return result, mapping, status


def render_markdown(notes_doc, status):
    card = notes_doc.get("card") or {}
    paper = notes_doc.get("paper") or {}
    lines = []
    title = paper.get("title") or "(title not extracted)"
    lines.append(f"# {title}")
    lines.append("")
    meta = [f"{k}: {paper[k]}" for k in ("authors", "year", "venue", "doi") if paper.get(k)]
    if meta:
        lines.append(" · ".join(str(m) for m in meta))
        lines.append("")
    lines.append(f"- status: {status}")
    if notes_doc.get("case_id"):
        lines.append(f"- case_id: {notes_doc['case_id']}")
    lines.append("")
    q = notes_doc.get("answers") or notes_doc.get("questions") or []
    if q:
        lines.append("## 与本问题的相关性")
        for item in q:
            lines.append(f"- 问题：{item.get('question')}")
            lines.append(f"  - 回应：{item.get('answer')}")
            for a in item.get("evidence", [])[:3]:
                lines.append(f"  - 证据 [{a.get('block')} · p{a.get('page')}]：{a.get('quote')}")
        lines.append("")
    ordered = ["question", "data", "method", "metrics", "results", "premises", "conclusion",
               "contributions", "limitations", "reproducibility"]
    labels = {"question": "研究问题", "data": "数据", "method": "方法与参数", "metrics": "评价指标",
              "results": "实验与结果", "premises": "前提与假设", "conclusion": "结论",
              "contributions": "贡献", "limitations": "局限", "reproducibility": "可复现性"}
    lines.append("## 结构化笔记")
    for key in ordered:
        val = card.get(key)
        if not val:
            continue
        lines.append(f"### {labels[key]}")
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    lines.append("- " + "；".join(f"{k}: {v}" for k, v in item.items() if v))
                else:
                    lines.append(f"- {item}")
        else:
            lines.append(str(val))
        lines.append("")
    lines.append("## 结论—证据对照")
    lines.append("")
    lines.append("| 主张 | 状态 | 页码 | 原文 |")
    lines.append("|-|-|-|-|")
    for n in notes_doc.get("notes", []):
        for a in n.get("evidence", []):
            quote = (a.get("quote") or "").replace("|", "/")[:160]
            lines.append(f"| {n['claim'][:90]} | {n.get('state')} | p{a.get('page')} | {quote} |")
    lines.append("")
    if notes_doc.get("uncertainty"):
        lines.append("## 不确定与未报告项")
        for u in notes_doc["uncertainty"]:
            lines.append(f"- {u}")
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--case", default=None)
    ap.add_argument("--output", default=None)
    args = ap.parse_args()

    notes_doc = read_json(os.path.join(args.work, "notes.json"))
    if not notes_doc:
        print("contract: notes.json missing; run evidence.py first")
        return 2
    audit = read_json(os.path.join(args.work, "audit.json")) or {}
    case_path = args.case or os.path.join(args.input, "case.json")
    case = read_json(case_path) or {} if os.path.exists(case_path) else {}

    candidates = sorted(find_contract(case), key=lambda c: c[0])
    contract_source, raw = "none", None
    for _prio, path, val in candidates:
        spec = normalize_contract(val)
        if spec["fields"]:
            contract_source, raw = path, spec
            break
    if raw is None:
        raw = {"fields": {}, "strict": False, "raw_type": "none"}

    result, mapping, status = build_result(raw, notes_doc, case, audit)
    out_dir = args.output or os.path.join(args.work, "output")
    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "result.json"), result)
    write_text(os.path.join(out_dir, "notes.md"), render_markdown(notes_doc, status))
    missing = [k for k, v in (raw.get("fields") or {}).items()
               if v.get("required", True) and not result.get(k)]
    report = {
        "contract_source": contract_source,
        "contract_type": raw.get("raw_type"),
        "strict": raw.get("strict", False),
        "fields_required": [k for k, v in (raw.get("fields") or {}).items() if v.get("required", True)],
        "fields_written": list(result),
        "mapping": mapping,
        "missing_values": missing,
        "status": status,
        "case_json": case_path if os.path.exists(case_path) else None,
    }
    write_json(os.path.join(out_dir, "contract_report.json"), report)
    print(f"contract: source={contract_source} type={raw.get('raw_type')} strict={raw.get('strict')} "
          f"fields={len(result)} status={status}")
    if missing:
        print("   missing values for required fields:", missing)
    print("wrote", os.path.join(out_dir, "result.json"))
    return 0 if not missing else 4


if __name__ == "__main__":
    raise SystemExit(main())
