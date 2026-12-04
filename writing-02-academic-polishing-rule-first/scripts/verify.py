#!/usr/bin/env python3
"""Stage 3 - deterministic verification and local rollback.

  python3 verify.py --work /app/work

Reads  work/units.json, work/edits.json, work/locks.json, work/plan.json, work/spec.json
Writes work/verdicts.json

Every edited unit is compared with its source under typed invariants. Hard
invariants restore the original sentence (rollback); soft invariants inside a
claim-bearing sentence also roll back, because a wording change there is not
worth a fidelity risk.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
from lock import PLACEHOLDER_RE, unmask  # noqa: E402

HARD = {"NUM", "UNIT", "CIT", "XREF", "FORM", "STAT", "HEDGE", "CAUS", "BINDING"}
SOFT = {"QUANT", "COMP", "SCOPE", "NEG", "TERM", "OVER_EDIT", "UNEXPLAINED", "STYLE_GUARD"}


def vals(spans):
    return Counter(common.norm_number(s.text) for s in spans)


def hard_numbers_added(before: str, after: str):
    b = vals(common.iter_numbers(before))
    a = vals(common.iter_numbers(after))
    extra = a - b
    missing = b - a
    out = []
    if extra:
        out.append({"check": "NUM", "detail": "new numbers: " + ", ".join(sorted(extra))})
    if missing:
        out.append({"check": "NUM", "detail": "lost numbers: " + ", ".join(sorted(missing))})
    return out


def units_added(before: str, after: str):
    b = Counter(s.text.strip() for s in common.iter_units(before))
    a = Counter(s.text.strip() for s in common.iter_units(after))
    out = []
    extra = a - b
    if extra:
        out.append({"check": "UNIT", "detail": "new units: " + ", ".join(sorted(extra))})
    missing = b - a
    if missing:
        out.append({"check": "UNIT", "detail": "lost units: " + ", ".join(sorted(missing))})
    return out


def items_added(before: str, after: str, fn, label: str):
    b = Counter(s.text for s in fn(before))
    a = Counter(s.text for s in fn(after))
    out = []
    extra = a - b
    if extra:
        out.append({"check": label, "detail": "added: " + ", ".join(sorted(extra))[:200]})
    return out


def compare_sequence(before: str, after: str, fn, label: str, hard=True):
    b = fn(before)
    a = fn(after)
    if b == a:
        return []
    return [{"check": label, "hard": hard,
             "detail": f"before={b} after={a}"}]


def compare_multiset(before: str, after: str, fn, label: str):
    b = Counter(fn(before))
    a = Counter(fn(after))
    if b == a:
        return []
    return [{"check": label, "hard": False, "detail": f"before={dict(b)} after={dict(a)}"}]


def compare_directions(before: str, after: str):
    b = Counter(common.comparative_directions(before))
    a = Counter(common.comparative_directions(after))
    if b == a:
        return []
    return [{"check": "COMP", "hard": True,
             "detail": f"comparison direction changed: before={dict(b)} after={dict(a)}"}]


ENTITY_STOP = {"The", "This", "These", "That", "Those", "However", "Here", "We", "Our",
               "Its", "Their", "Using", "Across", "First", "Second", "Third", "Finally",
               "Moreover", "Therefore", "In", "On", "At", "For", "With", "From", "By", "To",
               "As", "Such", "What", "When", "Where", "Which", "While", "Although", "Because",
               "Since", "Table", "Figure", "Fig", "Section", "Supplementary", "Methods",
               "Results", "Discussion", "Abstract", "Introduction", "Conclusion", "Both",
               "Each", "All", "Some", "Most", "Many", "Few", "Several", "Not", "But", "And"}


def check_entities(before: str, after: str):
    def ents(text):
        mid = set()
        initial = []
        for m in re.finditer(r"[A-Z][A-Za-z]{2,}", text):
            w = m.group(0)
            if w in ENTITY_STOP:
                continue
            pre = text[max(0, m.start() - 2):m.start()]
            if m.start() == 0 or pre.strip().endswith((".", "!", "?")):
                initial.append(w)
            else:
                mid.add(w)
        # A sentence-initial capital is an entity only if it is an acronym or
        # also occurs mid-sentence somewhere in the same text.
        return mid | {w for w in initial if w.isupper() or w in mid}

    lost = ents(before) - ents(after)
    if lost:
        return [{"check": "ENTITY", "hard": True,
                 "detail": "entity not preserved: " + ", ".join(sorted(lost))}]
    return []


def check_negation(before: str, after: str):
    b_norm = before.replace("cannot", "can not").replace("can't", "can not")
    nb = common.negation_marks(b_norm)
    na = common.negation_marks(after.replace("cannot", "can not").replace("can't", "can not"))
    if len(nb) != len(na):
        return [{"check": "NEG", "hard": False,
                 "detail": f"negation count {len(nb)} -> {len(na)}"}]
    problems = []
    aw = set(common.content_words(after))
    for _pos, cue in nb:
        idx = b_norm.lower().find(cue.lower())
        tail = set(common.content_words(b_norm[idx:idx + 80]))
        if not tail:
            continue
        shared = 0
        for w in tail:
            if w in aw or any(common.difflib.SequenceMatcher(None, w, x).ratio() >= 0.8
                              for x in aw):
                shared += 1
        if shared < max(1, min(2, len(tail) // 3)):
            problems.append({"check": "NEG", "hard": False,
                             "detail": f"negated content near '{cue}' may not survive the edit"})
            break
    return problems


def check_scope(before: str, after: str):
    b = common.scope_marks(before)
    a = set(common.scope_marks(after))
    lost = [s for s in b if s not in a]
    if lost:
        return [{"check": "SCOPE", "hard": False, "detail": "lost scope: " + "; ".join(lost)}]
    universal = ["any", "all", "every", "always", "universally", "任何", "所有", "全部", "一律"]
    bw = set(re.findall(r"[a-z]+|[\u4e00-\u9fff]+", before.lower()))
    aw = set(re.findall(r"[a-z]+|[\u4e00-\u9fff]+", after.lower()))
    gained = [w for w in universal if w in aw and w not in bw]
    if gained:
        return [{"check": "SCOPE", "hard": True,
                 "detail": "added universal scope: " + "; ".join(gained)}]
    return []


def check_binding(before: str, after: str):
    def pairs(text):
        labels = [(m.start(), (m.group(1) or m.group(2) or m.group(3) or "").lower())
                  for m in common.GROUP_RE.finditer(text)]
        if len(labels) < 2:
            return []
        nums = [s for s in common.iter_numbers(text)]
        if len(nums) < 2:
            return []
        out = []
        for n in nums:
            prior = [lab for pos, lab in labels if pos < n.start]
            out.append((prior[-1] if prior else "", common.norm_number(n.text)))
        return out

    b, a = pairs(before), pairs(after)
    if b and a and b != a:
        return [{"check": "BINDING", "hard": True,
                 "detail": f"group-number pairing changed: {b} -> {a}"}]
    return []


def check_terms(before: str, after: str, spec):
    out = []
    glossary = spec.get("glossary") or []
    if glossary:
        canonical = {g["target"].lower() for g in glossary}
        for g in glossary:
            for alias in g.get("aliases") or []:
                if isinstance(alias, str) and alias and alias.lower() in after.lower():
                    if g["target"].lower() not in after.lower():
                        out.append({"check": "TERM", "hard": False,
                                    "detail": f"alias '{alias}' used without canonical '{g['target']}'"})
    return out


def covered_chars(before: str, after: str, ops):
    """Fraction of changed characters that some op accounts for."""
    sm = common.difflib.SequenceMatcher(None, before, after, autojunk=False)
    changed = 0
    covered = 0
    op_before = [str(o.get("before", "")) for o in ops or []]
    op_after = [str(o.get("after", "")) for o in ops or []]
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        changed += max(i2 - i1, j2 - j1)
        segment_b = before[i1:i2]
        segment_a = after[j1:j2]
        if any(segment_b and segment_b in ob for ob in op_before) or \
           any(segment_a and segment_a in oa for oa in op_after):
            covered += max(i2 - i1, j2 - j1)
    return (covered / changed) if changed else 1.0


def verify_unit(unit, plan_entry, locks_entry, spec):
    before = unit["text"]
    edit = unit.get("_edit")
    level = (plan_entry or {}).get("level", "L2")
    budget = float((plan_entry or {}).get("budget", 0.30))
    result = {"unit_id": unit["unit_id"], "section": unit["section"], "level": level,
              "status": "kept", "violations": [], "notes": [], "before": before}

    if not edit:
        result["after"] = before
        result["final"] = before
        return result

    masked_after = str(edit.get("after", "")).strip()
    if not masked_after:
        result["status"] = "rollback"
        result["violations"].append({"check": "EMPTY", "hard": True, "detail": "empty edit"})
        result["after"] = before
        result["final"] = before
        return result

    locks = (locks_entry or {}).get("locks", [])
    after, problems = unmask(masked_after, locks)
    result["after"] = after
    for p in problems:
        result["violations"].append({"check": "PLACEHOLDER", "hard": True, "detail": p})

    if after.strip().rstrip(".") == before.strip().rstrip("."):
        result["status"] = "kept"
        result["final"] = before
        result["notes"].append("edit identical to source after unmasking")
        return result

    override = bool(edit.get("override")) or any(
        str(op.get("rule_id", "")).upper().startswith("MANUAL") for op in (edit.get("ops") or []))
    if level == "L0" and not override:
        result["violations"].append({"check": "LEVEL", "hard": True,
                                     "detail": "unit is L0 (keep) but was edited"})
    if override:
        result["override"] = True
        result["notes"].append("editor override on an L0 unit (rule-uncovered error)")

    if override and level == "L0":
        budget = 0.25
    ratio = common.levenshtein_ratio(before, after)
    result["edit_ratio"] = round(ratio, 4)
    if ratio > budget + 1e-9:
        result["violations"].append({"check": "OVER_EDIT", "hard": True,
                                     "detail": f"edit ratio {ratio:.2f} > budget {budget:.2f}"})
    if ratio > 0.75:
        result["violations"].append({"check": "STYLE_GUARD", "hard": False,
                                     "detail": "more than 75% of the sentence was rewritten"})

    for check in (
        hard_numbers_added(before, after)
        + units_added(before, after)
        + items_added(before, after, common.iter_citations, "CIT")
        + items_added(before, after, common.iter_xrefs, "XREF")
        + items_added(before, after, common.iter_formulas, "FORM")
        + compare_sequence(before, after, lambda t: [lvl for lvl, _ in common.hedge_marks(t)], "HEDGE")
        + compare_sequence(before, after, lambda t: [c for c, _ in common.causal_marks(t)], "CAUS")
        + compare_multiset(before, after, common.stat_marks, "STAT")
        + compare_multiset(before, after, common.quantifier_marks, "QUANT")
        + compare_directions(before, after)
        + check_entities(before, after)
        + check_negation(before, after)
        + check_scope(before, after)
        + check_binding(before, after)
        + check_terms(before, after, spec)
    ):
        if "hard" not in check:
            check["hard"] = check["check"] in HARD
        result["violations"].append(check)

    if not edit.get("ops"):
        result["violations"].append({"check": "UNEXPLAINED", "hard": False,
                                     "detail": "no ops provided"})
    else:
        for op in edit["ops"]:
            if not str(op.get("reason", "")).strip() or not str(op.get("type", "")).strip():
                result["violations"].append({"check": "UNEXPLAINED", "hard": False,
                                             "detail": f"op without type/reason: {op}"})
                break
        cov = covered_chars(before, after, edit["ops"])
        if cov < 0.5:
            result["violations"].append({"check": "UNEXPLAINED", "hard": False,
                                         "detail": f"only {cov:.0%} of changes explained by ops"})

    hard_hits = [v for v in result["violations"] if v.get("hard")]
    soft_hits = [v for v in result["violations"] if not v.get("hard")]
    claim_bearing = bool(common.iter_numbers(before) or common.iter_citations(before)
                         or common.stat_marks(before) or common.causal_marks(before)
                         or common.hedge_marks(before) or common.scope_marks(before))
    if hard_hits:
        result["status"] = "rollback"
        result["notes"].append("hard invariant violated; original restored")
    elif soft_hits and claim_bearing:
        result["status"] = "rollback"
        result["notes"].append("soft violation in a claim-bearing sentence; original restored")
    elif soft_hits:
        result["status"] = "warn"
        result["notes"].append("soft violation kept under review")
    else:
        result["status"] = "pass"
    result["final"] = before if result["status"] == "rollback" else after
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-rounds", type=int, default=2)
    args = ap.parse_args()
    work = Path(args.work)

    units = common.load_json(work / "units.json")["units"]
    spec = common.load_json(work / "spec.json")
    locks = common.load_json(work / "locks.json")["units"]
    plan = common.load_json(work / "plan.json")["plan"] if (work / "plan.json").exists() else []
    plan_by = {p["unit_id"]: p for p in plan}

    edits_path = work / "edits.json"
    edits = common.load_json(edits_path) if edits_path.exists() else {"edits": []}
    edit_by = {e["unit_id"]: e for e in edits.get("edits", [])}

    results = []
    for u in units:
        u["_edit"] = edit_by.get(u["unit_id"])
        results.append(verify_unit(u, plan_by.get(u["unit_id"]), locks.get(u["unit_id"]), spec))

    counts = Counter(r["status"] for r in results)
    hard = sum(1 for r in results for v in r["violations"] if v.get("hard"))
    soft = sum(1 for r in results for v in r["violations"] if not v.get("hard"))
    unknown = sorted(set(edit_by) - {u["unit_id"] for u in units})
    edited = [r for r in results if r["status"] != "kept"]
    summary = {
        "units": len(results),
        "status": dict(counts),
        "edited": len(edited),
        "hard_violations": hard,
        "soft_violations": soft,
        "unknown_unit_ids": unknown,
        "mean_edit_ratio": round(sum(r.get("edit_ratio", 0.0) for r in edited) / len(edited), 4) if edited else 0.0,
        "rollback_units": [r["unit_id"] for r in results if r["status"] == "rollback"],
        "overrides": sum(1 for r in results if r.get("override")),
    }
    common.dump_json(work / "verdicts.json", {"summary": summary, "verdicts": results})
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if not unknown else 2


if __name__ == "__main__":
    sys.exit(main())
