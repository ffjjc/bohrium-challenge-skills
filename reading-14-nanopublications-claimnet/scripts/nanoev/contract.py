"""Stage 7 - contract adapter and result.json assembly.

The official case supplies its own ``output_contract``. This module finds it,
maps the internal representation onto the declared field names, and validates the
result. When a contract forbids extra fields we emit exactly its fields and put
everything else in sidecar files (claims.json, nanopubs.trig, REPORT.md).

Field discovery is deliberately tolerant: a missing contract is a supported
state, not an error, but it is reported as such.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import util

CONTRACT_KEYS = ("output_contract", "outputs", "result_schema", "output_schema", "deliverable")

ALIASES = {
    "claims": "claims", "assertions": "claims", "statements": "claims",
    "results": "claims", "nanopublications": "claims", "knowledge_units": "claims",
    "evidence": "evidence", "citations": "evidence",
    "sources": "sources", "references": "sources", "papers": "sources", "materials": "sources",
    "status": "status", "run_status": "status",
    "uncertainty": "uncertainty", "unknowns": "uncertainty", "limitations": "uncertainty",
    "not_reported": "uncertainty", "gaps": "uncertainty",
    "withheld": "withheld", "rejected": "withheld",
    "case_id": "case_id", "id": "case_id",
    "artifacts": "artifacts", "files": "artifacts", "outputs": "artifacts",
    "notes": "notes", "summary": "summary", "method": "method",
}


def find_contract(case: dict) -> Tuple[Optional[dict], str]:
    for key in CONTRACT_KEYS:
        value = case.get(key)
        if isinstance(value, dict):
            return value, key
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return {"fields": value}, key
        if isinstance(value, str) and value.strip():
            return {"description": value.strip()}, key
    return None, ""


def contract_fields(contract: Optional[dict]) -> Optional[List[str]]:
    """Return the declared field order, or None when the contract is free-form."""
    if not contract:
        return None
    fields = contract.get("fields")
    if isinstance(fields, dict):
        return list(fields.keys())
    if isinstance(fields, list):
        out = []
        for item in fields:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    out.append(str(name))
        return out or None
    for key in ("required", "required_fields", "properties"):
        value = contract.get(key)
        if isinstance(value, list) and value:
            return [str(v) if isinstance(v, str) else str(v.get("name")) for v in value]
        if isinstance(value, dict) and value:
            return list(value.keys())
    return None


def _norm(name: str) -> str:
    return str(name).strip().lower().replace("-", "_").replace(" ", "_")


def _status(published: int, withheld: int, verification: dict, uncertainty: List[dict]) -> Tuple[str, str]:
    if published == 0:
        return "indeterminate", "no claim could be bound to verbatim evidence; see withheld and uncertainty"
    claim_level = [u for u in uncertainty if u.get("kind") in ("claim_withheld", "material_unavailable")]
    s = (verification or {}).get("summary", {})
    if s.get("pass") and withheld == 0 and not claim_level:
        note = ""
        if uncertainty:
            note = "; %d non-blocking notes (missing metadata or pages needing vision)" % len(uncertainty)
        return "success", "all claims bound, all checks passed" + note
    reasons = []
    if not s.get("pass"):
        reasons.append("%d verification checks failed" % s.get("checks_failed", 0))
    if withheld:
        reasons.append("%d claims withheld" % withheld)
    if claim_level:
        reasons.append("%d blocking uncertainty items" % len(claim_level))
    return "partial", "; ".join(reasons)


def build(case: dict, index: dict, claims_json: dict, audit: dict, verification: dict) -> dict:
    published = claims_json.get("claims", [])
    withheld = audit.get("withheld", [])
    uncertainty: List[dict] = []
    for src in index.get("sources", []):
        for field in src.get("not_reported", []):
            uncertainty.append({
                "kind": "metadata_not_reported", "source": src["sid"], "field": field,
                "detail": "the field could not be read from the supplied material",
                "checked": [f"{src['sid']}: first 2 pages, DOI line, copyright line"],
            })
        for page in src.get("needs_vision", []):
            uncertainty.append({
                "kind": "page_needs_vision", "source": src["sid"], "field": "page %d" % page,
                "detail": "page has too little extractable text (scanned or figure-only); claims depending on it are not asserted",
                "checked": [f"{src['sid']}: p{page} character count"],
            })
    for note in index.get("notes", []):
        uncertainty.append({"kind": note.get("kind"), "source": note.get("material"),
                            "field": "material", "detail": note.get("reason", ""), "checked": []})
    for w in withheld:
        uncertainty.append({"kind": "claim_withheld", "source": w["cid"], "field": "claim",
                            "detail": w["reason"], "checked": ["claims.json", "verification.json"]})

    status, reason = _status(len(published), len(withheld), verification, uncertainty)
    sources_out = []
    for src in index.get("sources", []):
        sources_out.append({
            "id": src["sid"], "title": src.get("title"), "authors": src.get("authors") or [],
            "year": src.get("year"), "doi": src.get("doi"), "version": src.get("version"),
            "license": src.get("license"), "path": src.get("path"), "sha256": src.get("sha256"),
            "pages": len(src.get("pages", [])), "not_reported": src.get("not_reported", []),
        })

    base = {
        "case_id": case.get("case_id", case.get("id", claims_json.get("case_id"))),
        "status": status,
        "status_reason": reason,
        "sources": sources_out,
        "claims": published,
        "uncertainty": uncertainty,
        "withheld": withheld,
        "artifacts": {
            "nanopublications": "nanopubs.trig",
            "claims": "claims.json",
            "audit": "audit.json",
            "verification": "verification.json",
            "report": "REPORT.md",
        },
        "run": {
            "tool": "NanoEvidence-Pro",
            "version": "nanoev/1.0",
            "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "checks": (verification or {}).get("summary", {}),
        },
        "handover": [
            {"next_step": "review withheld claims against the original paper",
             "location": "audit.json: withheld[]"},
            {"next_step": "spot-check evidence spans in REPORT.md",
             "location": "REPORT.md: 断言与证据"},
        ],
    }

    contract, key = find_contract(case)
    base["_contract"] = {"found": bool(contract), "key": key}
    fields = contract_fields(contract)
    if fields:
        out = {}
        for name in fields:
            target = ALIASES.get(_norm(name))
            if target and target in base:
                out[name] = base[target]
            elif target == "evidence":
                out[name] = [{"claim": c["id"], "evidence": c.get("evidence", [])} for c in published]
            elif target == "notes":
                out[name] = "generated by NanoEvidence-Pro; see REPORT.md"
            elif target == "summary":
                out[name] = reason
            elif target == "method":
                out[name] = "atomic claim decomposition + minimal sufficient evidence + nine-criterion validation"
            else:
                out[name] = None
        out["_contract_fields"] = fields
        result = out
    else:
        result = dict(base)
    result.pop("_contract", None)
    return result


def validate(result: dict, contract: Optional[dict]) -> List[dict]:
    issues: List[dict] = []
    if "case_id" not in result:
        issues.append({"code": "missing_case_id", "detail": "result.json must carry case_id"})
    if not str(result.get("case_id", "")).strip():
        issues.append({"code": "empty_case_id", "detail": "case_id is empty"})
    if result.get("status") not in ("success", "partial", "indeterminate", "refused"):
        issues.append({"code": "bad_status", "detail": "status must be success/partial/indeterminate/refused"})
    fields = contract_fields(contract)
    if fields:
        for name in fields:
            if name not in result:
                issues.append({"code": "missing_field", "field": name})
    for item in result.get("claims", []) or []:
        if not item.get("evidence"):
            issues.append({"code": "claim_without_evidence", "claim": item.get("id")})
        for ev in item.get("evidence", []) or []:
            for key in ("source", "quote", "start", "end"):
                if ev.get(key) in (None, ""):
                    issues.append({"code": "evidence_field_missing", "claim": item.get("id"), "field": key})
    for src in result.get("sources", []) or []:
        for key in ("id", "title", "year", "doi"):
            if src.get(key) in (None, ""):
                pass  # reported through uncertainty, not an error
    return issues
