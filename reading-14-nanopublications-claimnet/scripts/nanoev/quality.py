"""Claim-level quality checks, a quality scorecard, and the candidate draft table.

The three parts share one purpose: make a weak claim visible before it is published.

* ``draft_table`` renders ``work/claims-draft.md``: every candidate sentence with the
  slots already filled in, so an author (or a model) can copy, split and correct instead
  of re-reading the paper.
* ``lint`` returns per-claim defects with a concrete fix, addressed to the author.
* ``score`` aggregates atomicity, evidence tightness, schema completeness, metadata and
  duplicate rate into one index, so two runs on the same case can be compared.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import atomize, util

CAUSAL = re.compile(r"\b(proves?|proved|demonstrates? that|confirms? that|because|causes?|due to|"
                    r"leads? to|results? in|drives?|induces?)\b", re.I)
OVERBROAD = re.compile(r"\b(all|always|never|any|every|none|completely|entirely|universally)\b", re.I)
COND_HINT = [("temperature", r"\d+\s*(?:°\s*C|℃|K)\b"),
             ("current_rate", r"\b\d+(?:\.\d+)?\s*C\b"),
             ("cycles", r"\b\d+\s*cycles?\b"),
             ("time", r"\b\d+(?:\.\d+)?\s*(?:h|hours?|min|s|days?)\b"),
             ("concentration", r"\b\d+(?:\.\d+)?\s*(?:mM|M|wt\.?%|mg\s*L-1)\b"),
             ("pressure", r"\d+(?:\.\d+)?\s*(?:Pa|kPa|MPa|GPa|bar|atm|mbar)\b")]


def _words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z0-9%°µ]+", text or "")


def lint(ledger: dict, index: Optional[dict] = None) -> List[dict]:
    """Return one entry per defect: {cid, code, detail, fix}."""
    issues: List[dict] = []
    seen: Dict[str, str] = {}
    claims = ledger.get("claims") or []
    for claim in claims:
        cid = claim.get("cid") or claim.get("id") or "?"
        statement = claim.get("statement") or ""
        obj = claim.get("object") or {}
        evidence = (claim.get("evidence") or [{}])[0]
        quote = evidence.get("quote") or ""
        qualifiers = claim.get("qualifiers") or {}
        locator = evidence.get("locator") or {}

        def add(code, detail, fix):
            issues.append({"cid": cid, "code": code, "detail": detail, "fix": fix})

        if len(_words(statement)) > 26:
            add("too_long", "%d words in one statement" % len(_words(statement)),
                "split at the clause carrying the second finding; keep one magnitude per claim")
        if re.search(r"[;]\s|\b(whereas|while|although)\b|,\s+and\s+", statement, re.I):
            add("multi_clause", "statement joins clauses",
                "keep the first clause, move the rest into qualifiers or a second claim")
        if re.match(r"^(their|these|those|this|that|it|its|they|such|both|the)\b", statement, re.I):
            top = re.match(r"^(their|these|those|this|that|it|its|they|such|both|the)\b", statement, re.I).group(1)
            if len(_words(statement)) <= 3 or top.lower() in ("their", "these", "those", "it", "its", "they", "such"):
                add("pronoun_subject", "statement opens with '%s' and no antecedent" % top,
                    "name the entity the pronoun refers to, copied from the previous sentence")
        if quote and statement and util.ws_norm(statement).rstrip(".") not in util.ws_norm(quote):
            add("not_substring", "statement is not a substring of its quote",
                "either quote the supporting span verbatim or narrow the statement to the quoted words")
        for key, pattern in COND_HINT:
            if re.search(pattern, statement) and key not in qualifiers:
                add("missing_qualifier", "statement states %s but qualifiers have no %s slot" % (key, key),
                    "add qualifiers.%s with the value copied from the quote" % key)
                break
        if obj.get("value") is not None and quote:
            value = obj.get("value")
            literal = ("%g" % value).rstrip("0").rstrip(".")
            if literal not in quote and str(value) not in quote:
                add("value_not_in_quote", "object.value %s does not appear in the quote" % literal,
                    "copy the number exactly as printed, or set value to null")
        if obj.get("value") is None and re.search(r"\d", statement) and re.search(r"\d", quote):
            add("value_missing", "statement reports a number but object.value is null",
                "fill object.value/unit from the quoted number, or drop the number from the statement")
        if CAUSAL.search(statement) and not CAUSAL.search(quote):
            add("causal_overreach", "statement asserts a cause the quote does not",
                "use a non-causal predicate (associated_with) or quote the mechanism sentence")
        if OVERBROAD.search(statement) and not OVERBROAD.search(quote):
            add("overbroad", "universal quantifier added by the statement",
                "restore the scope of the quote, or add qualifiers.population/site")
        if not (locator.get("page") or evidence.get("page")):
            add("missing_page", "evidence has no page", "add locator.page from work/candidates.md")
        key = util.ws_norm(statement).lower()
        if key in seen:
            add("duplicate", "same statement as %s" % seen[key], "drop one of the two claims")
        else:
            seen[key] = cid
        verdict = atomize.analyse_claim(claim)
        if verdict["verdict"] != "atomic":
            codes = ", ".join(v["code"] for v in verdict["violations"])
            add("not_atomic", "atomicity gate: %s" % codes,
                "; ".join(v["suggestion"] for v in verdict["violations"])[:240])
    return issues


def _ratio(num: int, den: int) -> float:
    return round(num / den, 3) if den else 0.0


def score(ledger: dict, index: Optional[dict] = None, issues: Optional[List[dict]] = None) -> dict:
    """Aggregate quality scorecard; ``index`` supplies metadata completeness."""
    claims = ledger.get("claims") or []
    issues = issues if issues is not None else lint(ledger, index)
    total = len(claims)
    by_code: Dict[str, int] = {}
    for issue in issues:
        by_code[issue["code"]] = by_code.get(issue["code"], 0) + 1

    with_value = sum(1 for c in claims if (c.get("object") or {}).get("value") is not None)
    with_qual = sum(1 for c in claims if c.get("qualifiers"))
    with_quote = sum(1 for c in claims if (c.get("evidence") or [{}])[0].get("quote"))
    with_page = sum(1 for c in claims
                    if (((c.get("evidence") or [{}])[0].get("locator") or {}).get("page")
                        or (c.get("evidence") or [{}])[0].get("page")))
    atomic = total - by_code.get("not_atomic", 0)
    clean = sum(1 for c in claims
                if not any(i["cid"] == (c.get("cid") or c.get("id")) for i in issues))

    meta = {}
    if index and index.get("sources"):
        src = index["sources"][0]
        meta = {"title": bool(src.get("title")), "authors": bool(src.get("authors")),
                "year": bool(src.get("year")), "doi": bool(src.get("doi"))}
    meta_rate = _ratio(sum(1 for v in meta.values() if v), len(meta)) if meta else None

    components = {
        "atomicity": _ratio(atomic, total),
        "evidence_coverage": _ratio(with_quote, total),
        "locator_coverage": _ratio(with_page, total),
        "value_rate": _ratio(with_value, total),
        "condition_rate": _ratio(with_qual, total),
        "clean_rate": _ratio(clean, total),
    }
    weights = {"atomicity": 0.25, "evidence_coverage": 0.2, "locator_coverage": 0.15,
               "value_rate": 0.15, "condition_rate": 0.1, "clean_rate": 0.15}
    index_value = sum(components[k] * w for k, w in weights.items())
    if meta_rate is not None:
        index_value = 0.9 * index_value + 0.1 * meta_rate
    return {"claims": total, "issues": len(issues), "issues_by_code": by_code,
            "components": components, "metadata": meta,
            "quality_index": round(100 * index_value, 1),
            "verdict": "pass" if index_value >= 0.85 and by_code.get("not_atomic", 0) == 0 else "revise",
            "threshold": 0.85}


PRIORITY = ("too_long", "multi_clause", "not_atomic", "not_substring", "value_not_in_quote",
            "causal_overreach", "overbroad", "pronoun_subject", "missing_qualifier")


def draft_table(index: dict, ledger: dict, limit: int = 24) -> str:
    """Markdown table of the generated claims plus their slots, for author revision."""
    lines = ["# 候选断言草案（自动生成，需人工/模型确认）", "",
             "每行给出一条可发布的断言及其槽位。可直接采用、拆分或丢弃；",
             "改完写入 `work/ledger.json`，再跑 `run.py lint --ledger work/ledger.json`。", "",
             "| # | 页 | 章节 | 断言（主句） | 主语 | 谓词 | 客体 | 值 | 单位 | 条件 | 原文摘录 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, claim in enumerate(ledger.get("claims") or [], 1):
        loc = ((claim.get("evidence") or [{}])[0].get("locator") or {})
        quote = ((claim.get("evidence") or [{}])[0].get("quote") or "").replace("|", "/")
        obj = claim.get("object") or {}
        quals = "; ".join("%s=%s" % (k, v) for k, v in (claim.get("qualifiers") or {}).items())
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            i, loc.get("page") or "-", loc.get("section") or "-",
            (claim.get("statement") or "").replace("|", "/"),
            (claim.get("subject") or {}).get("label", ""), (claim.get("predicate") or {}).get("label", "")
            if isinstance(claim.get("predicate"), dict) else claim.get("predicate"),
            obj.get("label") or "-", obj.get("value") if obj.get("value") is not None else "-",
            obj.get("unit") or "-", quals or "-", quote[:160]))
        if i >= limit:
            break
    lines += ["", "草案只是起点：`quality_index` 达到 85 且 `lint` 无 `not_atomic`/`not_substring` 才能交付。", ""]
    return "\n".join(lines)

