"""Stage 2 - mechanical atomicity check (innovation A).

Six violation classes, each with a computable criterion and a concrete split
point. The checker never rewrites the claim itself; it reports what to split and
where, so the model makes one targeted revision instead of guessing.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from . import util

VERB_CUES = (
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "can", "may",
    "increase", "increases", "increased", "decrease", "decreases", "decreased",
    "reduce", "reduces", "reduced", "improve", "improves", "improved", "enhance",
    "enhances", "enhanced", "retain", "retains", "retained", "remain", "remains",
    "remained", "show", "shows", "showed", "shown", "reach", "reaches", "reached",
    "exhibit", "exhibits", "exhibited", "indicate", "indicates", "suggest",
    "suggests", "lead", "leads", "led", "cause", "causes", "caused", "result",
    "results", "resulted", "attribute", "attributed", "enable", "enables",
    "enabled", "allow", "allows", "achieve", "achieves", "achieved", "maintain",
    "maintains", "maintained", "deliver", "delivers", "delivered", "found",
    "report", "reports", "reported", "observe", "observed", "detect", "detected",
    "outperform", "outperforms", "outperformed", "exceed", "exceeds", "exceeded",
    "是", "为", "达", "达到", "提高", "降低", "减少", "增加", "保持", "显示", "表明",
    "导致", "引起", "实现", "具有", "存在", "未见", "未发现",
)
_VERB_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(map(re.escape, VERB_CUES), key=len, reverse=True)) + r")(?![A-Za-z])",
                      re.IGNORECASE)

COORD_RE = re.compile(r"\s+(?:and|as well as|along with|together with|versus|vs\.?)\s+|[、]|与|和|以及|及其", re.IGNORECASE)
CLAUSE_RE = re.compile(r"(?:;\s*)|(?:,\s*)(?:while|whereas|but|however|yet)\b|\b(?:while|whereas)\b|而|但|然而|同时", re.IGNORECASE)
COMPARATIVE_RE = re.compile(
    r"\b(higher|lower|greater|less|faster|slower|better|worse|more|fewer|larger|smaller|"
    r"superior|inferior|longer|shorter)\b|更高|更低|更大|更小|优于|劣于", re.IGNORECASE)
COMPARATOR_RE = re.compile(r"\b(than|compared (?:to|with)|relative to|versus|vs\.?)\b|比|相对|相比", re.IGNORECASE)
RANGE_JOIN_RE = re.compile(r"\s*(?:–|-|~|to|and|±|,)\s*", re.IGNORECASE)


def _label(node) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        return str(node.get("label") or node.get("name") or "")
    return ""


def _offset_of(pattern: re.Pattern, text: str) -> Optional[int]:
    m = pattern.search(text)
    return m.start() if m else None


def _has_verb(segment: str) -> bool:
    if _VERB_RE.search(segment) or re.search(r"[\u4e00-\u9fff]{2,}", segment):
        return True
    # regular past tense not in the cue list ("raised", "blocked", ...)
    return bool(re.search(r"(?<![A-Za-z])[A-Za-z]{3,}ed(?![A-Za-z])", segment))


def check_multi_subject(subject: str) -> Optional[dict]:
    m = COORD_RE.search(subject)
    if not m:
        return None
    left, right = subject[:m.start()].strip(), subject[m.end():].strip()
    if len(left) >= 2 and len(right) >= 2:
        return {
            "code": "multi_subject",
            "detail": f"subject coordinates two entities via '{m.group(0).strip()}'",
            "offset": None,
            "suggestion": "split into one claim per entity, copy predicate/object/qualifiers",
        }
    return None


def check_multi_object(obj: str) -> Optional[dict]:
    m = COORD_RE.search(obj)
    if not m:
        return None
    left, right = obj[:m.start()].strip(), obj[m.end():].strip()
    if len(left) >= 2 and len(right) >= 2 and not re.search(r"\d", obj):
        return {
            "code": "multi_object",
            "detail": f"object coordinates two entities via '{m.group(0).strip()}'",
            "offset": None,
            "suggestion": "split into one claim per object entity",
        }
    return None


def check_coordinated_clause(statement: str) -> Optional[dict]:
    for m in CLAUSE_RE.finditer(statement):
        left = statement[:m.start()]
        right = statement[m.end():]
        if len(left.split()) >= 4 and len(right.split()) >= 4 and _has_verb(left[-90:]) and _has_verb(right[:90]):
            return {
                "code": "coordinated_clause",
                "detail": f"clause connective '{m.group(0).strip()}' joins two propositions",
                "offset": m.start(),
                "suggestion": "split at the connective; keep shared conditions in both claims",
            }
    return None


def check_incomplete_comparison(statement: str, obj: str) -> Optional[dict]:
    m = COMPARATIVE_RE.search(statement)
    if not m:
        return None
    if not COMPARATOR_RE.search(statement) and not COMPARATOR_RE.search(obj):
        return {
            "code": "incomplete_comparison",
            "detail": f"comparative '{m.group(0)}' without a stated comparator",
            "offset": m.start(),
            "suggestion": "name the comparator explicitly, or drop the comparative and keep the measured value",
        }
    return None


def check_multiple_magnitudes(statement: str) -> Optional[dict]:
    values = util.numeric_values(statement)
    if len(values) < 2:
        return None
    by_unit: Dict[str, list] = {}
    for v in values:
        by_unit.setdefault(v[1].lower(), []).append(v)
    for unit, group in by_unit.items():
        if len(group) < 2:
            continue
        for a, b in zip(group, group[1:]):
            between = statement[a[3]:b[2]]
            if RANGE_JOIN_RE.fullmatch(between or " ") and (unit in ("%",) or abs(a[0] - b[0]) < 100):
                continue  # a range or a confidence interval, not two claims
            return {
                "code": "multiple_magnitudes",
                "detail": f"two independent '{unit}' values ({a[0]} and {b[0]}) in one statement",
                "offset": b[2],
                "suggestion": "one magnitude per claim; move the other into qualifiers or a separate claim",
            }
    return None


def check_condition_in_object(obj: str, qualifiers: Dict[str, str], statement: str) -> Optional[dict]:
    for pat in util.CONDITION_IN_OBJECT_PATTERNS:
        m = re.search(pat, obj, re.IGNORECASE)
        if m:
            return {
                "code": "condition_in_object",
                "detail": f"condition '{m.group(0)}' sits inside the object label",
                "offset": None,
                "suggestion": "move the condition into qualifiers (temperature/time/dose/method) and keep the object nominal",
            }
    if re.search(r"\d+\s*(?:°c|℃|k)\b", statement, re.IGNORECASE) and not any(
            k in qualifiers for k in ("temperature", "temp", "温度")):
        return {
            "code": "condition_in_object",
            "detail": "statement reports a temperature but qualifiers carry no temperature slot",
            "offset": None,
            "suggestion": "add qualifiers.temperature with value and unit",
        }
    return None


def analyse_claim(claim: dict) -> dict:
    statement = str(claim.get("statement") or "")
    subject = _label(claim.get("subject"))
    obj = _label(claim.get("object"))
    qualifiers = claim.get("qualifiers") or {}
    if not isinstance(qualifiers, dict):
        qualifiers = {}
    violations: List[dict] = []
    warnings: List[dict] = []
    for fn, args in (
        (check_multi_subject, (subject,)),
        (check_multi_object, (obj,)),
        (check_coordinated_clause, (statement,)),
        (check_incomplete_comparison, (statement, obj)),
        (check_multiple_magnitudes, (statement,)),
        (check_condition_in_object, (obj, qualifiers, statement)),
    ):
        hit = fn(*args)
        if hit:
            violations.append(hit)

    polarity = claim.get("polarity", "positive")
    modality = claim.get("modality", "asserted")
    assessment = claim.get("assessment", "direct")
    neg = util.has_negation(statement)
    hedge = util.has_hedge(statement)
    if neg and polarity == "positive":
        warnings.append({"code": "polarity_mismatch",
                         "detail": "statement contains a negation but polarity is 'positive'",
                         "suggestion": "set polarity='negative' or restate the assertion positively"})
    if hedge and modality == "asserted":
        warnings.append({"code": "modality_mismatch",
                         "detail": "statement hedges (may/suggest/likely) but modality is 'asserted'",
                         "suggestion": "use modality='hypothesis' or remove the hedge"})
    if assessment == "inferred" and modality == "asserted":
        warnings.append({"code": "inference_presented_as_fact",
                         "detail": "assessment is 'inferred' but the claim is stated as asserted fact",
                         "suggestion": "record modality='hypothesis' or add the premise to evidence"})

    verdict = "atomic"
    if violations:
        verdict = "needs_qualifier" if all(v["code"] == "condition_in_object" for v in violations) else "needs_split"
    return {
        "cid": claim.get("cid") or claim.get("id"),
        "verdict": verdict,
        "violations": violations,
        "warnings": warnings,
        "split_points": [v["offset"] for v in violations if v.get("offset") is not None],
        "metrics": {
            "words": len(statement.split()),
            "magnitudes": len(util.numeric_values(statement)),
            "negation": neg,
            "hedge": hedge,
        },
    }


def run(ledger: dict) -> dict:
    claims = ledger.get("claims") or []
    results = [analyse_claim(c) for c in claims]
    counts: Dict[str, int] = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
        for v in r["violations"]:
            counts["violation:" + v["code"]] = counts.get("violation:" + v["code"], 0) + 1
    atomic = counts.get("atomic", 0)
    return {
        "claims": len(claims),
        "verdicts": counts,
        "atomicity_rate": round(atomic / len(claims), 4) if claims else None,
        "results": results,
    }


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="atomicity check")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    ledger = util.jload(args.ledger)
    report = run(ledger)
    util.jdump(report, Path(args.out))
    print("atomicity: %d/%d atomic (%.2f); verdicts=%s"
          % (report["verdicts"].get("atomic", 0), report["claims"],
             report["atomicity_rate"] or 0.0, report["verdicts"]))
    return 0 if report["verdicts"].get("needs_split", 0) == 0 else 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
