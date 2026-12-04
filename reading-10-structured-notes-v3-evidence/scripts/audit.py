"""Deterministic consistency audit of a bound note set.

Usage:
  python audit.py --work /app/work [--max-repairs 8]

Reads notes.json, blocks.json, outline.json, index.json and writes audit.json plus
review_checklist.md. Checks fall in three groups: quantitative fidelity (numbers,
units, polarity, significance), epistemic strength (modality, causality, hypothesis,
attribution) and coverage/structure (missing evidence, missing sections, duplicates,
conflicting values, thin card).

Exit codes: 0 = no high/medium finding, 3 = findings that block delivery, 2 = inputs missing.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import (CAUSAL_WORDS, CORREL_WORDS, DIR_ZH_DOWN, DIR_ZH_UP,  # noqa: E402
                      DOWN_WORDS, HYPOTHESIS_WORDS, NONSIG_WORDS, SIG_WORDS, UP_WORDS,
                      contains_any, has_cjk, jaccard, modality_level, negation_present, norm_match,
                      numbers_in, read_json, tokenize, write_json, write_text)

SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
CARD_FIELDS = ["question", "data", "method", "metrics", "results", "limitations", "conclusion",
               "contributions"]
CHECKED_ROLES = ("results", "method", "discussion", "conclusion", "limitation")


def add(findings, code, severity, message, note=None, section=None, block=None, hint="", **extra):
    finding = {"code": code, "severity": severity, "note": note, "section": section,
               "block": block, "message": message, "hint": hint}
    finding.update(extra)
    findings.append(finding)


def quote_text(note):
    return " ".join(a.get("verbatim") or a.get("quote") or "" for a in note.get("evidence", [])
                    if a.get("verified"))


def check_numbers(note, findings):
    quoted = quote_text(note)
    q_nums = numbers_in(quoted)
    q_by_value = {}
    for n in q_nums:
        q_by_value.setdefault(round(n["value"], 6), []).append(n)
    declared = {round(n, 6) for n in (note.get("numbers") or []) if isinstance(n, (int, float))}
    for n in numbers_in(note.get("claim") or ""):
        val = round(n["value"], 6)
        if n["unit"] in ("", "%") and val < 2 and n["raw"].startswith("0"):
            continue  # "0.5" style constants are rarely results
        if val in q_by_value or val in declared:
            if n["unit"] and val in q_by_value:
                units = {x["unit_key"] for x in q_by_value[val] if x["unit_key"]}
                if units and n["unit_key"] not in units:
                    add(findings, "E_UNIT", "medium",
                        f"value {n['raw']} cites unit {n['unit']!r} but the quote uses {sorted(units)}",
                        note["id"], note.get("section"), hint="copy the unit from the source or drop the number",
                        value=re.match(r"[\d.,]+", n["raw"]).group(0), claim_unit=n["unit"],
                        quote_units=sorted(units))
            continue
        add(findings, "E_NUM_MISSING", "high",
            f"number {n['raw']} in the claim does not occur in any cited quote",
            note["id"], note.get("section"),
            hint="quote the sentence that contains the number, or declare the number as computed")
    if declared - {round(x["value"], 6) for x in q_nums}:
        missing = sorted(declared - {round(x["value"], 6) for x in q_nums})
        add(findings, "E_NUM_UNQUOTED", "medium",
            f"numbers declared without a quoted source: {missing}", note["id"], note.get("section"))


def _direction(text):
    """Increase/decrease cues, including the Chinese comparative form '高 0.21'."""
    up = contains_any(text, UP_WORDS) or bool(DIR_ZH_UP.search(text))
    down = contains_any(text, DOWN_WORDS) or bool(DIR_ZH_DOWN.search(text))
    return up, down


def check_polarity(note, findings):
    claim, quoted = note.get("claim") or "", quote_text(note)
    if not quoted:
        return
    c_up, c_down = _direction(claim)
    q_up, q_down = _direction(quoted)
    c_neg, q_neg = negation_present(claim), negation_present(quoted)
    if c_up and not c_down and q_down and not q_up:
        add(findings, "E_POL", "high", "claim states an increase; the cited quote states a decrease",
            note["id"], note.get("section"), hint="re-read the direction in the source sentence")
    if c_down and not c_up and q_up and not q_down:
        add(findings, "E_POL", "high", "claim states a decrease; the cited quote states an increase",
            note["id"], note.get("section"))
    if c_neg != q_neg and (c_up or c_down or q_up or q_down) and has_cjk(claim) == has_cjk(quoted):
        add(findings, "E_POL", "medium", "negation differs between claim and quote",
            note["id"], note.get("section"))
        return
    # A quote can contain both directions (e.g. "decrease ... higher HbA1c").
    # Compare the direction words next to the same number in claim and quote.
    for m in re.finditer(r"(?<![A-Za-z])\d+(?:\.\d+)?(?![A-Za-z])", claim):
        lit = m.group(0)
        # "1 h", "6.5 h", "3 件" carry duration or count, not an effect direction
        if re.match(r"\s*(?:h|hrs?|hours?|min|s|days?|次|根|件|岁|years?|周|周)", claim[m.end():m.end() + 6]):
            continue
        qpos = quoted.find(lit)
        if qpos < 0:
            continue
        c_up_n, c_dn_n = _nearest(claim, m.start(), m.end())
        q_up_n, q_dn_n = _nearest(quoted, qpos, qpos + len(lit))
        if (c_up_n and q_dn_n and not c_dn_n and not q_up_n) or (c_dn_n and q_up_n and not c_up_n and not q_dn_n):
            add(findings, "E_POL", "high",
                f"number {lit} is stated with the opposite direction to the quote",
                note["id"], note.get("section"), hint="check increase/decrease next to the number")
            return


def _nearest(text, start, end, span=30):
    win = text[max(0, start - span):end + span]
    up = contains_any(win, UP_WORDS) or bool(DIR_ZH_UP.search(win))
    down = contains_any(win, DOWN_WORDS) or bool(DIR_ZH_DOWN.search(win))
    return bool(up), bool(down)


def check_strength(note, findings):
    claim, quoted = note.get("claim") or "", quote_text(note)
    if not quoted:
        return
    c_mod, q_mod = modality_level(claim), modality_level(quoted)
    if c_mod - q_mod >= 2:
        add(findings, "E_MODAL", "high",
            f"claim strength {c_mod} exceeds the quoted strength {q_mod}",
            note["id"], note.get("section"), hint="hedge the claim or quote the stronger sentence")
    if contains_any(claim, CAUSAL_WORDS) and contains_any(quoted, CORREL_WORDS) and not contains_any(quoted, CAUSAL_WORDS):
        add(findings, "E_CAUSAL", "medium",
            "claim states causation; the quote only reports an association",
            note["id"], note.get("section"))
    if contains_any(quoted, HYPOTHESIS_WORDS) and not contains_any(claim, HYPOTHESIS_WORDS) and note.get("state") == "reported":
        add(findings, "E_HYPO", "medium",
            "the quote frames this as a hypothesis; the claim reports it as a finding",
            note["id"], note.get("section"))
    if contains_any(claim, SIG_WORDS) and not (contains_any(quoted, SIG_WORDS) or re.search(r"p\s*[<=>]\s*0?\.\d", quoted)):
        add(findings, "E_SIG", "medium",
            "claim asserts significance that the quote does not report",
            note["id"], note.get("section"))
    if contains_any(quoted, NONSIG_WORDS) and not contains_any(claim, NONSIG_WORDS):
        add(findings, "E_SIG", "high",
            "quote reports a non-significant result; the claim does not",
            note["id"], note.get("section"))


def check_structure(notes, findings, blocks, sections):
    seen = []
    for n in notes:
        if n.get("state") in ("reported", "author_interpretation"):
            if not any(a.get("verified") for a in n.get("evidence", [])):
                add(findings, "E_NO_EVIDENCE", "high", "claim has no verified quote",
                    n["id"], n.get("section"))
        if n.get("state") != "reported" and not (n.get("reason") or "").strip():
            add(findings, "E_STATE_REASON", "high",
                f"state={n.get('state')} requires a reason", n["id"], n.get("section"))
        for a in n.get("evidence", []):
            if a.get("section") and n.get("section") and a["section"] != n["section"]:
                add(findings, "E_ATTR", "medium",
                    f"claim is filed under {n['section']} but the quote sits in {a['section']}",
                    n["id"], n.get("section"), a.get("block"),
                    hint="cross-reference the note or move it to the section that contains the quote",
                    quote_section=a["section"])
        claim_text = n.get("claim") or ""
        for other, other_claim in seen:
            if jaccard(claim_text, other_claim) >= 0.85:
                add(findings, "E_DUP", "low", f"claim duplicates note {other}", n["id"],
                    n.get("section"), keeper=other)
        seen.append((n["id"], claim_text))
    # conflicting values: two notes that say the same thing with different numbers,
    # or two card results that carry the same metric label
    short = [(n, numbers_in(n.get("claim") or "")) for n in notes]
    for i, (n, nums) in enumerate(short):
        if len(nums) != 1:
            continue
        for n2, nums2 in short[i + 1:]:
            if len(nums2) != 1:
                continue
            if jaccard(n.get("claim") or "", n2.get("claim") or "") >= 0.5:
                if round(nums[0]["value"], 6) != round(nums2[0]["value"], 6):
                    add(findings, "E_CONFLICT", "medium",
                        f"notes {n['id']} and {n2['id']} make the same statement with "
                        f"{nums[0]['raw']} vs {nums2[0]['raw']}", n["id"], n.get("section"))

    covered = {}
    for n in notes:
        covered.setdefault(n.get("section"), 0)
        covered[n.get("section")] += 1
    parent_of = {s["id"]: s.get("parent") for s in sections}
    by_id = {s["id"]: s for s in sections}

    def covered_by_family(sec_id):
        if covered.get(sec_id):
            return True
        return any(covered.get(sid) for sid, pid in parent_of.items() if pid == sec_id)

    for sec in sections:
        if sec["role"] in CHECKED_ROLES and sec.get("chars", 0) > 400 and not covered_by_family(sec["id"]):
            add(findings, "E_COVERAGE", "medium",
                f"section without notes: {sec['title'][:40]} ({sec['role']})", None, sec["id"])


def check_card(card, findings, status="success"):
    """Card completeness is required only when the run claims success.

    A scanned or near-empty document has nothing to fill in; demanding a full card
    there would force the model to invent content. For partial/undetermined/refused
    runs only the research question is expected.
    """
    required = CARD_FIELDS if status == "success" else ["question"]
    severity = "high" if status == "success" else "info"
    for field in required:
        val = card.get(field)
        empty = val in (None, "", [], {})
        if empty:
            add(findings, "E_CARD", severity, f"card field {field!r} is empty", None, None,
                hint="fill it from the notes or mark it not_reported")
    if isinstance(card.get("results"), list):
        seen_metrics = {}
        for i, r in enumerate(card["results"]):
            if not isinstance(r, dict) or not (r.get("value") or r.get("metric")):
                add(findings, "E_CARD", "medium", f"card.results[{i}] lacks metric/value", None, None)
                continue
            key = str(r.get("metric")).casefold().strip()
            val = str(r.get("value")).strip()
            if key in seen_metrics and seen_metrics[key] != val:
                add(findings, "E_CONFLICT", "high",
                    f"card.results lists {key!r} twice with {seen_metrics[key]!r} and {val!r}", None, None)
            seen_metrics[key] = val


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-repairs", type=int, default=8)
    args = ap.parse_args()

    notes_file = read_json(os.path.join(args.work, "notes.json"))
    blocks = read_json(os.path.join(args.work, "blocks.json"))
    outline = read_json(os.path.join(args.work, "outline.json"))
    if not notes_file or not blocks or not outline:
        print("audit: need notes.json, blocks.json and outline.json")
        return 2
    sections = [s for m in outline["materials"] for s in m["sections"]]
    notes = notes_file.get("notes", [])
    findings = []

    for note in notes:
        check_numbers(note, findings)
        check_polarity(note, findings)
        check_strength(note, findings)
    check_structure(notes, findings, blocks, sections)
    check_card(notes_file.get("card") or {}, findings,
               status=str(notes_file.get("status") or "success").lower())
    for err in notes_file.get("evidence_errors", []):
        sev = "high" if err.get("code") in ("E_QUOTE", "E_BLOCK", "E_NO_EVIDENCE") else "medium"
        add(findings, err["code"], sev, err.get("message", ""), err.get("item"), None, err.get("block"))

    findings.sort(key=lambda f: (SEV_ORDER[f["severity"]], str(f.get("note")), f["code"]))
    summary = {}
    for f in findings:
        summary[f["severity"]] = summary.get(f["severity"], 0) + 1
    blocking = [f for f in findings if f["severity"] in ("high", "medium")]
    queue = []
    for f in blocking[:args.max_repairs]:
        queue.append({"note": f.get("note"), "code": f["code"], "fix": f.get("hint") or f["message"]})
    out = {"findings": findings, "summary": summary, "blocking": len(blocking),
           "repair_queue": queue, "auto_pass": not blocking}
    write_json(os.path.join(args.work, "audit.json"), out)

    lines = ["# Semantic review checklist", "",
             "For each note: read the claim, then the quoted source, then answer the three questions.",
             "Record `ok` or the corrected wording in the verdict column.", ""]
    for n in notes:
        lines.append(f"## {n['id']} · {n.get('section')} · {n.get('state')}")
        lines.append(f"- claim: {n.get('claim')}")
        for a in n.get("evidence", []):
            lines.append(f"- quote [{a.get('block')} p{a.get('page')}]: {a.get('verbatim') or a.get('quote')}")
        local = [f for f in findings if f.get("note") == n["id"]]
        if local:
            lines.append("- machine findings: " + "; ".join(f"{f['code']}({f['severity']})" for f in local))
        lines.append("- Q1 does the quote support the claim as worded? (yes/no)")
        lines.append("- Q2 does the claim add anything the source does not say? (yes/no)")
        lines.append("- Q3 is the strength and any condition preserved? (yes/no)")
        lines.append("- verdict:")
        lines.append("")
    lines.append("## Card fields")
    for field in CARD_FIELDS:
        lines.append(f"- {field}: {'filled' if (notes_file.get('card') or {}).get(field) else 'EMPTY'}")
    write_text(os.path.join(args.work, "review_checklist.md"), "\n".join(lines) + "\n")

    print(f"audit: findings={len(findings)} {summary} blocking={len(blocking)}")
    for f in findings[:15]:
        print(f"   [{f['severity']:<6}] {f['code']:<14} {f.get('note') or '-'} {f['message'][:90]}")
    return 0 if not blocking else 3


if __name__ == "__main__":
    raise SystemExit(main())

