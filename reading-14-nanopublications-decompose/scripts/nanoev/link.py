"""Stage 4 - entity / relation normalisation and duplicate detection.

Identity rules
--------------
* Terms are minted per source: ``https://w3id.org/nanoevidence/term/{sid}/{slug}``.
  The same label inside one paper resolves to the same URI (so the assertion
  graph is connected); the same label in two different papers does NOT merge,
  because we cannot verify co-reference.
* A term that carries a checkable external identifier (DOI, ORCID, ChEBI, HGNC,
  UniProt, InChIKey) gets an ``owl:sameAs`` / ``skos:exactMatch`` link instead of
  an invented mapping.
* Predicates are mapped through ``docs/vocabulary.json``; unmapped predicates
  fall back to ``nev:associatedWith`` and are flagged ``weak_predicate``.

Duplicate rules
---------------
Same (subject, predicate family, object) plus equal magnitudes plus equal
qualifier sets => duplicate. Same key but different qualifiers => variant, kept
separately and annotated, never reported as a contradiction.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from . import util

NS = "https://w3id.org/nanoevidence/ns#"
TERM_BASE = "https://w3id.org/nanoevidence/term/"

EXTERNAL_PATTERNS = (
    ("doi", re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")),
    ("orcid", re.compile(r"\b(\d{4}-\d{4}-\d{4}-\d{3}[\dX])\b")),
    ("chebi", re.compile(r"\bCHEBI[:_](\d+)\b", re.IGNORECASE)),
    ("hgnc", re.compile(r"\bHGNC[:_](\d+)\b", re.IGNORECASE)),
    ("uniprot", re.compile(r"\b([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})\b")),
    ("inchikey", re.compile(r"\b([A-Z]{14}-[A-Z]{10}-[A-Z])\b")),
)

EXTERNAL_TEMPLATES = {
    "doi": "https://doi.org/{}",
    "orcid": "https://orcid.org/{}",
    "chebi": "https://identifiers.org/CHEBI:{}",
    "hgnc": "https://identifiers.org/hgnc:{}",
    "uniprot": "https://identifiers.org/uniprot:{}",
    "inchikey": "https://identifiers.org/inchikey:{}",
}

DEFAULT_VOCAB = {
    "increases": {"uri": "increases", "family": "increase", "label": "increases"},
    "decreases": {"uri": "decreases", "family": "decrease", "label": "decreases"},
    "associated_with": {"uri": "associatedWith", "family": "associate", "label": "associated with"},
    "causes": {"uri": "causes", "family": "cause", "label": "causes"},
    "maintains": {"uri": "maintains", "family": "stable", "label": "maintains / retains"},
    "has_value": {"uri": "hasValue", "family": "stable", "label": "has value"},
    "measures": {"uri": "measures", "family": "associate", "label": "measures"},
    "compares_with": {"uri": "comparedWith", "family": "associate", "label": "compared with"},
    "enables": {"uri": "enables", "family": "cause", "label": "enables"},
    "reports": {"uri": "reports", "family": "associate", "label": "reports"},
}

FAMILY_ALIASES = {
    "increase": "increase", "increases": "increase", "enhance": "increase", "improve": "increase",
    "decrease": "decrease", "decreases": "decrease", "reduce": "decrease", "inhibit": "decrease",
    "associate": "associate", "associated_with": "associate", "correlate": "associate",
    "cause": "cause", "causes": "cause", "leads_to": "cause", "results_in": "cause",
    "stable": "stable", "maintains": "stable", "retains": "stable", "has_value": "stable",
    "measures": "associate", "compares_with": "associate", "enables": "cause", "reports": "associate",
}


def load_vocabulary(path: Optional[Path]) -> Dict[str, dict]:
    if path and Path(path).exists():
        data = util.jload(path)
        terms = data.get("predicates", data)
        out = {}
        for key, value in terms.items():
            if isinstance(value, str):
                out[key] = {"uri": value, "family": FAMILY_ALIASES.get(key, "associate"), "label": key}
            elif isinstance(value, dict):
                out[key] = {
                    "uri": value.get("uri", key),
                    "family": value.get("family", FAMILY_ALIASES.get(key, "associate")),
                    "label": value.get("label", key),
                }
        return out or dict(DEFAULT_VOCAB)
    return dict(DEFAULT_VOCAB)


def external_ids(text: str, reported: Optional[List[dict]] = None) -> List[dict]:
    out: List[dict] = []
    if reported:
        for item in reported:
            if isinstance(item, dict) and item.get("scheme") and item.get("id"):
                tpl = EXTERNAL_TEMPLATES.get(item["scheme"].lower(), "https://identifiers.org/{}")
                out.append({"scheme": item["scheme"].lower(), "id": str(item["id"]),
                            "iri": tpl.format(item["id"])})
    for scheme, pattern in EXTERNAL_PATTERNS:
        for m in pattern.finditer(text or ""):
            value = m.group(1)
            tpl = EXTERNAL_TEMPLATES[scheme]
            iri = tpl.format(value)
            if not any(e["iri"] == iri for e in out):
                out.append({"scheme": scheme, "id": value, "iri": iri})
    return out


def _label(node) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        return str(node.get("label") or "")
    return ""


def term_node(label: str, sid: str, extra: Optional[List[dict]] = None) -> dict:
    s = util.slug(label) or "unnamed"
    node = {
        "uri": f"{TERM_BASE}{sid}/{s}",
        "label": label,
        "slug": s,
        "sameAs": [e["iri"] for e in (extra or [])],
        "external": extra or [],
    }
    return node


def _values_equal(a, b) -> bool:
    if a is None and b is None:
        return True
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    return abs(fa - fb) <= max(0.01 * abs(fa), 0.05)


def _qual_key(node) -> str:
    if not isinstance(node, dict):
        return ""
    return util.canonical({k: util.ws_norm(str(v)) for k, v in sorted(node.items()) if v not in (None, "")})


def _jaccard(a: str, b: str) -> float:
    ta, tb = set(util.content_tokens(a)), set(util.content_tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def run(ledger: dict, bound: dict, vocab_path: Optional[Path] = None) -> dict:
    vocab = load_vocabulary(vocab_path)
    bound_by_cid = {r["cid"]: r for r in bound.get("results", [])}
    claims_out: List[dict] = []
    terms: Dict[str, dict] = {}
    warnings: List[dict] = []

    for claim in ledger.get("claims", []):
        cid = claim.get("cid") or claim.get("id")
        ref = bound_by_cid.get(cid, {})
        sid = (ref.get("evidence") or [{}])[0].get("sid") or (claim.get("evidence") or [{}])[0].get("source") or "S1"
        subj_label, obj_label = _label(claim.get("subject")), _label(claim.get("object"))
        subj_extra = external_ids(subj_label, (claim.get("subject") or {}).get("external") if isinstance(claim.get("subject"), dict) else None)
        obj_extra = external_ids(obj_label, (claim.get("object") or {}).get("external") if isinstance(claim.get("object"), dict) else None)
        subj = term_node(subj_label, sid, subj_extra)
        obj = term_node(obj_label, sid, obj_extra)
        for node in (subj, obj):
            terms.setdefault(node["uri"], node)

        pred_key = str(claim.get("predicate") or "associated_with").strip().lower().replace(" ", "_")
        entry = vocab.get(pred_key)
        weak = entry is None
        if weak:
            entry = {"uri": "associatedWith", "family": "associate", "label": claim.get("predicate") or "associated with"}
            warnings.append({"cid": cid, "code": "weak_predicate",
                             "detail": "predicate '%s' is not in the controlled vocabulary; mapped to nev:associatedWith" % pred_key})
        predicate = {
            "uri": NS + entry["uri"],
            "family": entry.get("family", "associate"),
            "label": entry.get("label", pred_key),
            "input": claim.get("predicate"),
            "weak": weak,
        }

        claims_out.append({
            "cid": cid,
            "statement": claim.get("statement"),
            "claim_type": claim.get("claim_type"),
            "subject": subj,
            "object": dict(obj, value=(claim.get("object") or {}).get("value") if isinstance(claim.get("object"), dict) else None,
                           unit=(claim.get("object") or {}).get("unit") if isinstance(claim.get("object"), dict) else None,
                           datatype=(claim.get("object") or {}).get("datatype") if isinstance(claim.get("object"), dict) else None),
            "predicate": predicate,
            "qualifiers": claim.get("qualifiers") or {},
            "polarity": claim.get("polarity", "positive"),
            "modality": claim.get("modality", "asserted"),
            "assessment": claim.get("assessment", "direct"),
            "evidence": ref.get("evidence", []),
            "support": ref.get("support", 0.0),
            "components": ref.get("components", {}),
            "risk": ref.get("risk", 1.0),
            "status": ref.get("status", "unbound"),
            "notes": ref.get("notes", []),
        })

    # duplicate / variant grouping ------------------------------------------- #
    groups: List[dict] = []
    for i, c in enumerate(claims_out):
        key = (c["subject"]["uri"], c["predicate"]["family"], c["object"]["uri"])
        placed = False
        for g in groups:
            if g["key"] != key:
                continue
            head = next(x for x in claims_out if x["cid"] == g["members"][0])
            same_value = _values_equal(head["object"].get("value"), c["object"].get("value"))
            same_qual = _qual_key(head["qualifiers"]) == _qual_key(c["qualifiers"])
            sim = _jaccard(head["statement"], c["statement"])
            if same_value and same_qual and sim >= 0.5:
                g["members"].append(c["cid"])
                c["dup_group"] = g["gid"]
                c["dup_role"] = "duplicate"
                g["kind"] = "duplicate"
            elif same_qual and not same_value and sim >= 0.4:
                g["members"].append(c["cid"])
                c["dup_group"] = g["gid"]
                c["dup_role"] = "value_conflict"
                g["kind"] = "value_conflict"
            elif not same_qual and sim >= 0.5:
                g["members"].append(c["cid"])
                c["dup_group"] = g["gid"]
                c["dup_role"] = "variant_condition"
                g["kind"] = "variant_condition"
            else:
                continue
            placed = True
            break
        if not placed:
            gid = "G%02d" % (len(groups) + 1)
            groups.append({"gid": gid, "key": key, "members": [c["cid"]], "kind": "singleton"})
            c["dup_group"] = gid
            c["dup_role"] = "singleton"

    # keep the best-supported member of a duplicate group; others point at it.
    # The first member of a group is the head (role singleton); later duplicates
    # point at it. One group may also hold a value conflict or a condition variant
    # of the same statement, so resolution is restricted to the duplicate role.
    for g in groups:
        members = [c for c in claims_out if c["cid"] in g["members"]]
        dups = [m for m in members if m.get("dup_role") == "duplicate"]
        if not dups:
            continue
        heads = [m for m in members if m.get("dup_role") not in
                 ("duplicate", "value_conflict", "variant_condition")]
        best = max(heads or dups, key=lambda m: (m["support"], len(m["evidence"])))
        for m in dups:
            if m["cid"] != best["cid"]:
                m["duplicate_of"] = best["cid"]
                m["withhold_reason"] = "duplicate of %s (same value and same conditions)" % best["cid"]

    return {
        "claims": claims_out,
        "terms": sorted(terms.values(), key=lambda t: t["uri"]),
        "groups": groups,
        "warnings": warnings,
        "duplicates": sum(1 for c in claims_out if c.get("dup_role") == "duplicate"),
        "variants": sum(1 for c in claims_out if c.get("dup_role") in ("variant_condition", "value_conflict")),
    }
