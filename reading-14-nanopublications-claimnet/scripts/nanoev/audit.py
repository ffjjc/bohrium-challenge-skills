"""Claim-network audit: turn the graph into findings a reviewer can act on.

Each finding names the claims it rests on and quotes the evidence of every side, so a
reader can re-check it in one step. Rules are deliberately conservative: a finding is
only raised when both sides are in the material.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import graph, util

ABSOLUTE = re.compile(r"\b(all|always|never|any|every|none|completely|entirely|universally|"
                      r"must|only|cannot|impossible)\b", re.I)
CAUSAL = re.compile(r"\b(causes?|caused|leads? to|results? in|due to|because|drives?|induces?|"
                    r"proves?|demonstrates? that|confirms? that)\b", re.I)
MECHANISM = re.compile(r"\b(mechanism|attribut\w+|as a result of|owing to|explained by|"
                       r"originates? from|arises? from|consistent with)\b", re.I)


def _quote(claim: dict) -> str:
    return ((claim.get("evidence") or [{}])[0].get("quote") or "")


def _page(claim: dict) -> Optional[int]:
    return ((claim.get("evidence") or [{}])[0].get("locator") or {}).get("page")


def _cid(claim: dict, i: int) -> str:
    return claim.get("cid") or claim.get("id") or "C%02d" % i


def audit(ledger: dict, net: Optional[dict] = None) -> dict:
    claims = ledger.get("claims") or []
    net = net or graph.build(ledger)
    by_id = {_cid(c, i): c for i, c in enumerate(claims, 1)}
    findings: List[dict] = []

    def add(kind: str, severity: str, cids: List[str], detail: str, action: str):
        evidence = [{"cid": cid, "quote": _quote(by_id[cid]), "page": _page(by_id[cid])}
                    for cid in cids if cid in by_id]
        findings.append({"id": "F%02d" % (len(findings) + 1), "kind": kind, "severity": severity,
                         "claims": cids, "detail": detail, "action": action, "evidence": evidence})

    # 1. numeric disagreement between two claims about the same entity and unit
    for edge in net["edges"]:
        if edge.get("type") == "value_conflict":
            a, b = by_id.get(edge["from"], {}), by_id.get(edge["to"], {})
            add("value_conflict", "high", [edge["from"], edge["to"]],
                "same entity '%s' carries %s %s (%s) and %s %s (%s)" % (
                    edge.get("entity"), a.get("object", {}).get("value"), a.get("object", {}).get("unit"),
                    _cid(a, 0), b.get("object", {}).get("value"), b.get("object", {}).get("unit"),
                    _cid(b, 0)),
                "check which measurement each value belongs to, then add the condition that separates them")

    # 2. numeric claim without any condition
    for i, claim in enumerate(claims, 1):
        cid = _cid(claim, i)
        if (claim.get("object") or {}).get("value") is not None and not (claim.get("qualifiers") or {}):
            add("missing_condition", "medium", [cid],
                "value reported without temperature/rate/time/cycles context",
                "copy the condition from the quote into qualifiers, or mark the value as context-free")

    # 3. claim wider than its sentence
    for i, claim in enumerate(claims, 1):
        cid = _cid(claim, i)
        statement, quote = claim.get("statement") or "", _quote(claim)
        if ABSOLUTE.search(statement) and not ABSOLUTE.search(quote):
            add("overbroad", "high", [cid],
                "statement adds a universal quantifier ('%s') that the quote does not contain"
                % ABSOLUTE.search(statement).group(0),
                "restore the scope of the quote, or add qualifiers.population/site")

    # 4. causal wording without a mechanism sentence
    for i, claim in enumerate(claims, 1):
        cid = _cid(claim, i)
        statement, quote = claim.get("statement") or "", _quote(claim)
        if CAUSAL.search(statement) and not CAUSAL.search(quote) and not MECHANISM.search(quote):
            add("causal_overreach", "high", [cid],
                "causal predicate without causal or mechanistic wording in the evidence",
                "use associated_with, or quote the sentence that states the mechanism")

    # 5. the same assertion reported in two sections (merge candidate)
    for edge in net["edges"]:
        if edge.get("type") == "same_value" and not edge.get("same_section"):
            add("cross_section_duplicate", "low", [edge["from"], edge["to"]],
                "the same value is asserted in two different sections",
                "merge into one claim with two evidence entries, or keep the section that reports the measurement")

    # 6. claims that rest on a sentence citing other work
    for i, claim in enumerate(claims, 1):
        if re.search(r"\[\d+(?:[,\s\u2013-]+\d+)*\]", _quote(claim)):
            add("citation_dependency", "low", [_cid(claim, i)],
                "the supporting sentence cites external work; the value is second-hand",
                "state the citing sentence as the source, or find the primary sentence that reports the value")

    # 7. entity concentration: the paper's own result entities should be reused
    entities = sorted(net["entities"], key=lambda e: -len(e["claims"]))
    if entities:
        top = entities[0]
        add("entity_concentration", "info", top["claims"][:3],
            "the most reused entity '%s' appears in %d claims" % (top["label"], len(top["claims"])),
            "use this entity as the anchor when a reader asks what the paper measured")

    counts: Dict[str, int] = {}
    for f in findings:
        counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    return {"findings": findings, "counts": counts,
            "summary": {"total": len(findings),
                        "high": sum(1 for f in findings if f["severity"] == "high"),
                        "medium": sum(1 for f in findings if f["severity"] == "medium"),
                        "low": sum(1 for f in findings if f["severity"] == "low"),
                        "info": sum(1 for f in findings if f["severity"] == "info")}}


QUESTION = {
    "experimental_result": "What value does the paper report for %s?",
    "quantitative_comparison": "How does %s compare with its comparator?",
    "method_performance": "What performance does the method reach for %s?",
    "mechanism": "What mechanism does the paper give for %s?",
    "negative_result": "What did the paper not observe for %s?",
    "observation": "What does the paper state about %s?",
}


def queries(ledger: dict, limit: int = 10) -> dict:
    """Answerable questions derived from the claims, each with its claim IDs."""
    out = []
    for i, claim in enumerate(ledger.get("claims") or [], 1):
        cid = _cid(claim, i)
        subject = (claim.get("subject") or {}).get("label") or "the material"
        obj = claim.get("object") or {}
        template = QUESTION.get(claim.get("claim_type") or "observation", QUESTION["observation"])
        question = template % subject
        answer = claim.get("statement")
        if obj.get("value") is not None:
            answer = "%s (%s %s)" % (answer, obj.get("value"), obj.get("unit") or "")
        out.append({"q": question, "a": answer, "claims": [cid],
                    "page": _page(claim)})
        if len(out) >= limit:
            break
    return {"queries": out, "count": len(out)}
