"""Risk-driven local repair of a draft: fix what is mechanical, brief the rest.

Usage:
  python repair.py --work /app/work [--round 1] [--max-rounds 2] [--max-items 8] [--apply]

Splits audit findings into
  auto   - repairs with no interpretive risk (section attribution, stale declared
           numbers, duplicated notes, a unit that the source spells differently)
  model  - repairs that need judgement (a number or quote that does not match, a
           polarity/modality shift, a missing section) and are written to
           repair_brief.md as per-note instructions
Only the affected parts of the draft are touched; untouched notes are left byte for
byte. `--apply` rewrites draft.json, otherwise the proposed auto edits are reported
only. A repair log is appended to repairs.json so revision count and stop reason are
auditable.
"""
from __future__ import annotations

import argparse
import copy
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import numbers_in, read_json, write_json, write_text  # noqa: E402

AUTO_CODES = {"E_ATTR", "E_NUM_UNQUOTED", "E_UNIT", "E_DUP"}
MODEL_CODES = {"E_NUM_MISSING", "E_QUOTE", "E_POL", "E_MODAL", "E_SIG", "E_CAUSAL", "E_HYPO",
               "E_NO_EVIDENCE", "E_STATE_REASON", "E_COVERAGE", "E_CONFLICT", "E_BLOCK",
               "E_STATE", "E_CARD"}
INSTRUCTION = {
    "E_NUM_MISSING": "把主张中的数字改成原文的数字，或补一条包含该数字的引文；两者都做不到时删掉数字并降级为 undetermined。",
    "E_QUOTE": "引文在原文中找不到。用 blocks.json 中该 block 的原文重写引文（必须是原文子串），或改引到真正包含该句的 block。",
    "E_POL": "主张与引文的增减方向相反。以引文为准改写主张，或换一条方向一致的引文。",
    "E_MODAL": "主张的语气强于引文。加限定词（如“可能/在给定设置下/作者认为”），或改引更强的原句。",
    "E_SIG": "显著性表述与原文不符。删去“显著”类措辞，或补引报告显著性的原句。",
    "E_CAUSAL": "主张写成因果，引文只是相关。改为“与…相关/伴随”，或补引给出因果论证的原句。",
    "E_HYPO": "原文是假设或推测，主张写成已证事实。改为“作者假设/推测”，并把 state 改为 author_interpretation 并写 reason。",
    "E_NO_EVIDENCE": "该主张没有可核对的引文。补一条引文，或把 state 改为 agent_inference 并写 reason。",
    "E_STATE_REASON": "非 reported 状态必须写 reason（说明是作者解释、本文推断还是未知）。",
    "E_COVERAGE": "该章节没有任何笔记。补一条该章节的主张与引文；不打算覆盖时在 uncertainty 中说明原因。",
    "E_CONFLICT": "两条笔记对同一事实给出不同数值。对照原文统一，或注明两条各自的设置条件。",
    "E_CARD": "笔记卡有必填项为空。依据已有笔记填写，确实没有就写 not_reported。",
    "E_BLOCK": "引用的 block 不存在。改用 blocks.json 中真实存在的 block id。",
}


def apply_auto(draft, finding, log):
    """Return True when the draft was changed."""
    notes = {n.get("id"): n for n in draft.get("notes", [])}
    note = notes.get(finding.get("note"))
    code = finding["code"]

    if code == "E_ATTR" and note is not None:
        target = finding.get("quote_section")
        if target and note.get("section") != target:
            log.append({"action": "move_section", "note": note["id"],
                        "from": note.get("section"), "to": target})
            note["section"] = target
            return True
        return False

    if code == "E_NUM_UNQUOTED" and note is not None:
        quoted = set()
        for a in note.get("evidence", []):
            for n in numbers_in(a.get("quote") or ""):
                quoted.add(round(n["value"], 6))
        before = list(note.get("numbers") or [])
        after = [x for x in before if round(float(x), 6) in quoted]
        if after != before:
            note["numbers"] = after
            log.append({"action": "drop_unquoted_numbers", "note": note["id"],
                        "dropped": [x for x in before if x not in after]})
            return True
        return False

    if code == "E_UNIT" and note is not None:
        value = finding.get("value")
        wrong_unit = finding.get("claim_unit")
        right = (finding.get("quote_units") or [None])[0]
        if not (value and wrong_unit and right):
            m = re.search(r"value\s+(.+?)\s+cites unit\s+'([^']*)'\s+but the quote uses\s+\[(.*?)\]",
                          finding.get("message", ""))
            if not m:
                return False
            value = re.match(r"[\d.,]+", m.group(1)).group(0) if re.match(r"[\d.,]+", m.group(1)) else None
            wrong_unit = m.group(2)
            right = m.group(3).split(",")[0].strip().strip("'\" ")
            if not (value and right):
                return False
        pattern = re.compile(r"(" + re.escape(value) + r"\s*)" + re.escape(wrong_unit))
        if pattern.search(note.get("claim") or ""):
            note["claim"] = pattern.sub(r"\g<1>" + right, note["claim"], count=1)
            log.append({"action": "fix_unit", "note": note["id"], "unit": f"{wrong_unit}->{right}"})
            return True
        return False

    if code == "E_DUP" and note is not None:
        keeper = finding.get("keeper")
        if keeper and keeper != note["id"]:
            draft["notes"] = [n for n in draft["notes"] if n.get("id") != note["id"]]
            log.append({"action": "drop_duplicate", "note": note["id"], "kept": keeper})
            return True
        return False
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--max-rounds", type=int, default=2)
    ap.add_argument("--max-items", type=int, default=8)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    draft_path = os.path.join(args.work, "draft.json")
    audit = read_json(os.path.join(args.work, "audit.json"))
    draft = read_json(draft_path)
    if not audit or not draft:
        print("repair: need draft.json and audit.json (run evidence.py and audit.py first)")
        return 2

    findings = audit.get("findings", [])
    notes = {n.get("id"): n for n in draft.get("notes", [])}
    blocks_store = read_json(os.path.join(args.work, "blocks.json")) or {"materials": []}
    block_section = {}
    for mat in blocks_store.get("materials", []):
        for b in mat.get("blocks", []):
            block_section[b["id"]] = b.get("section")

    auto_log = []
    working = copy.deepcopy(draft)
    for f in findings:
        if f["code"] not in AUTO_CODES:
            continue
        if len(auto_log) >= args.max_items:
            break
        try:
            apply_auto(working, f, auto_log)
        except (KeyError, TypeError, ValueError) as exc:  # keep the loop alive
            auto_log.append({"action": "error", "code": f["code"], "message": str(exc)})

    model_tasks = []
    seen = set()
    for f in findings:
        if f.get("severity") == "info":  # advisory only, never blocks delivery
            continue
        if f["code"] not in MODEL_CODES:
            continue
        key = (f.get("note"), f["code"])
        if key in seen:
            continue
        seen.add(key)
        note = notes.get(f.get("note")) or {}
        model_tasks.append({
            "note": f.get("note"), "code": f["code"], "problem": f["message"],
            "instruction": INSTRUCTION.get(f["code"], "按原文修正该处。"),
            "claim": (note.get("claim") or "")[:300],
            "quotes": [(a.get("block"), (a.get("verbatim") or a.get("quote") or "")[:200])
                       for a in note.get("evidence", [])],
        })
        if len(model_tasks) >= args.max_items:
            break

    log_path = os.path.join(args.work, "repairs.json")
    history = read_json(log_path) or {"rounds": []}
    stop_reason = "clean" if not findings else (
        "budget" if args.round >= args.max_rounds else
        "model_tasks" if model_tasks else "auto_only")
    history["rounds"].append({"round": args.round, "findings": len(findings),
                              "auto": auto_log, "model_tasks": len(model_tasks),
                              "applied": bool(args.apply), "stop_reason": stop_reason})
    write_json(log_path, history)

    if args.apply and auto_log:
        write_json(draft_path, working)
        print(f"repair: applied {len(auto_log)} automatic fix(es) to draft.json")
        for entry in auto_log:
            print("   ", entry)

    lines = [f"# Repair brief (round {args.round})", ""]
    if not model_tasks:
        lines.append("No judgement-level repair is pending.")
    else:
        lines.append("Fix only the notes listed below; leave every other note unchanged.")
        lines.append("After editing draft.json, re-run: evidence.py -> audit.py. "
                     "If a problem cannot be fixed from the source, set state=undetermined "
                     "with a reason and add a line to uncertainty.")
        lines.append("")
        for t in model_tasks:
            lines.append(f"## {t['note']} · {t['code']}")
            lines.append(f"- problem: {t['problem']}")
            lines.append(f"- instruction: {t['instruction']}")
            if t["claim"]:
                lines.append(f"- current claim: {t['claim']}")
            for block, quote in t["quotes"]:
                lines.append(f"- current quote [{block}]: {quote}")
            lines.append("")
    write_text(os.path.join(args.work, "repair_brief.md"), "\n".join(lines) + "\n")

    remaining = len(model_tasks)
    print(f"repair: round={args.round} findings={len(findings)} auto={len(auto_log)} "
          f"model_tasks={remaining} stop_reason={stop_reason}")
    if stop_reason == "budget" and remaining:
        print("   repair budget reached: keep remaining issues as declared uncertainty")
    return 0 if not remaining else 3


if __name__ == "__main__":
    raise SystemExit(main())
