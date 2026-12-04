#!/usr/bin/env python3
"""Deterministic first-pass editor.

  python3 autofix.py --work /app/work [--write]

Turns high-confidence diagnosis rules into concrete edits so that the pipeline
produces a usable manuscript even when no model writes edits.json. Every fix is
recorded with the rule that produced it; verify.py still has the final say and
rolls back anything that changes a protected token.

Rules applied:
  SVA-PLURAL / SVA-SINGULAR   subject-verb agreement on the reported span
  DUP-WORD                    duplicated word ("the the")
  ART-A-AN                    a/an before a vowel or consonant
  PUNCT-SPACE                 space before , . ; : ! ?
  PUNCT-COMMA                 missing space after a comma
  CAP-SENTENCE                lower-case first letter of a sentence
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

PLURAL_VERB = {
    "was": "were", "is": "are", "has": "have", "does": "do", "plays": "play", "shows": "show",
    "suggests": "suggest", "indicates": "indicate", "demonstrates": "demonstrate",
    "confirms": "confirm", "remains": "remain", "provides": "provide",
    "causes": "cause", "leads": "lead", "means": "mean", "seems": "seem",
    "appears": "appear", "increases": "increase", "decreases": "decrease",
    "reduces": "reduce", "improves": "improve", "exhibits": "exhibit",
    "reveals": "reveal", "displays": "display", "contributes": "contribute",
    "represents": "represent", "requires": "require", "allows": "allow",
    "yields": "yield", "achieves": "achieve", "depends": "depend",
}
SINGULAR_VERB = {v: k for k, v in PLURAL_VERB.items()}
IRREGULAR_PLURAL = {"were": "was", "are": "is", "have": "has", "do": "does"}

WORD_RE = re.compile(r"[A-Za-z]+")


def swap_agreement(span: str, plural_subject: bool) -> tuple[str, str] | None:
    """Return (before, after) for the verb at the end of the reported span."""
    words = list(WORD_RE.finditer(span))
    if not words:
        return None
    last = words[-1]
    verb = last.group(0).lower()
    if plural_subject:
        new = PLURAL_VERB.get(verb)
    else:
        new = SINGULAR_VERB.get(verb) or IRREGULAR_PLURAL.get(verb)
    if not new or new == verb:
        return None
    after = span[: last.start()] + (new.capitalize() if last.group(0)[:1].isupper() else new) \
        + span[last.end():]
    return span, after


def fix_duplicates(text: str) -> tuple[str, list[dict]]:
    ops = []
    pattern = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.I)

    def repl(m):
        ops.append({"type": "typo", "before": m.group(0), "after": m.group(1),
                    "reason": "重复词", "rule_id": "DUP-WORD"})
        return m.group(1)

    return pattern.sub(repl, text), ops


def fix_articles(text: str) -> tuple[str, list[dict]]:
    ops = []
    pattern = re.compile(r"\b(a|an|A|An)\s+([A-Za-z][A-Za-z\-]*)")

    def repl(m):
        art, word = m.group(1), m.group(2)
        vowel = word[0].lower() in "aeiou"
        # "a university", "an hour": use the sound, not the letter.
        if word.lower().startswith(("uni", "use", "usu", "eu", "one", "once", "ubiq")):
            vowel = False
        if word.lower().startswith(("hour", "honest", "honor", "heir")):
            vowel = True
        want = ("an" if vowel else "a")
        if art.lower() == want:
            return m.group(0)
        new_art = want.capitalize() if art[0].isupper() else want
        ops.append({"type": "grammar_article", "before": m.group(0),
                    "after": f"{new_art} {word}", "reason": "冠词与后续词首音不一致",
                    "rule_id": "ART-A-AN"})
        return f"{new_art} {word}"

    return pattern.sub(repl, text), ops


def fix_modals(text: str) -> tuple[str, list[dict]]:
    """Modal + third-person verb -> modal + base verb ("may plays" -> "may play")."""
    ops = []
    pattern = re.compile(r"\b(may|might|can|could|should|would|must|will)\s+([A-Za-z]+)\b")

    def repl(m):
        modal, word = m.group(1), m.group(2)
        base = PLURAL_VERB.get(word.lower())
        if not base:
            return m.group(0)
        ops.append({"type": "grammar_modal", "before": m.group(0),
                    "after": f"{modal} {base}", "reason": "情态动词后接动词原形",
                    "rule_id": "MODAL-BASE"})
        return f"{modal} {base}"

    return pattern.sub(repl, text), ops


def fix_spacing(text: str) -> tuple[str, list[dict]]:
    ops = []
    text2 = re.sub(r"[ \t]+([,.;:!?])",
                   lambda m: (ops.append({"type": "punctuation", "before": m.group(0),
                                          "after": m.group(1),
                                          "reason": "标点前不应有空格",
                                          "rule_id": "PUNCT-SPACE"}) or m.group(1)),
                   text)
    text3 = re.sub(r",([A-Za-z])",
                   lambda m: (ops.append({"type": "punctuation", "before": m.group(0),
                                          "after": f", {m.group(1)}",
                                          "reason": "逗号后应有一个空格",
                                          "rule_id": "PUNCT-COMMA"}) or f", {m.group(1)}"),
                   text2)
    return text3, ops


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--write", action="store_true", help="write edits.json")
    ap.add_argument("--max-units", type=int, default=400)
    args = ap.parse_args()
    work = Path(args.work)

    units = common.load_json(work / "units.json")
    masked = {u["unit_id"]: u for u in common.load_json(work / "masked.json")["units"]}
    plan_raw = common.load_json(work / "plan.json")
    plan = {p["unit_id"]: p for p in (plan_raw.get("plan") or [])} if isinstance(plan_raw, dict) else {}
    diagnosis = common.load_json(work / "diagnosis.json")
    spec = common.load_json(work / "spec.json")

    by_unit: dict[str, list[dict]] = {}
    for d in diagnosis.get("defects", []):
        by_unit.setdefault(d["unit_id"], []).append(d)

    edits = []
    for unit in units.get("units", [])[: args.max_units]:
        uid = unit["unit_id"]
        level = plan.get(uid, {}).get("level", "L0")
        if level == "L0" or uid not in masked:
            continue
        text = masked[uid]["masked"]
        before_all = text
        ops: list[dict] = []

        for defect in by_unit.get(uid, []):
            rule = defect.get("rule_id", "")
            span = defect.get("span", "")
            if rule in {"SVA-PLURAL", "SVA-SINGULAR"} and span and span in text:
                pair = swap_agreement(span, plural_subject=rule == "SVA-PLURAL")
                if pair and pair[0] in text:
                    text = text.replace(pair[0], pair[1], 1)
                    ops.append({"type": "grammar_agreement", "before": pair[0],
                                "after": pair[1], "reason": defect.get("message", ""),
                                "rule_id": rule})

        for fn in (fix_duplicates, fix_articles, fix_modals, fix_spacing):
            text, new_ops = fn(text)
            ops.extend(new_ops)

        if text != before_all and ops:
            edits.append({"unit_id": uid, "level": level, "after": text, "ops": ops})

    payload = {"case_id": spec.get("case_id"), "edits": edits, "source": "autofix"}
    if args.write:
        common.dump_json(work / "edits.json", payload)
    common.dump_json(work / "autofix.json", {"edits": len(edits),
                                             "ops": sum(len(e["ops"]) for e in edits),
                                             "units_seen": len(units.get("units", []))})
    print(json.dumps({"edits": len(edits), "ops": sum(len(e["ops"]) for e in edits),
                      "written": bool(args.write)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
