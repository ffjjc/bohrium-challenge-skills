"""Stage 5 - build the four-graph nanopublications.

Each published claim becomes one nanopublication with:

* Head        - the nanopublication IRI and its three graph links;
* Assertion   - a reified statement (rdf:Statement) plus qualifier triples, and a
                bare triple so the graph is directly queryable;
* Provenance  - assertion -> evidence -> paper, with an OA quote selector and an
                OA position selector per evidence item;
* Pubinfo     - creator, creation time, type (DraftNanopub), generating tool,
                case id, label.

The nanopublication IRI carries an RA-style content code (see rdf.py). The code
is recomputed after writing and must reproduce itself, otherwise publishing
fails: a self-referential identifier that does not verify is worse than none.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import rdf, util

NS = "https://w3id.org/nanoevidence/ns#"
NP_BASE = "https://w3id.org/nanoevidence/np/"
TOOL_IRI = "https://w3id.org/nanoevidence/tool/nanoevidence-pro"
AGENT_IRI = "https://w3id.org/nanoevidence/agent/nanoev-skill"
VERSION = "nanoev/1.0"


def _q(g: str, s: str, p: str, o):
    return (rdf.iri(g), rdf.iri(s), rdf.iri(p), rdf.iri(o) if isinstance(o, str) else o)


def paper_iri(source: dict) -> str:
    doi = source.get("doi")
    if doi:
        return "https://doi.org/" + doi
    return "https://w3id.org/nanoevidence/source/" + util.slug(source.get("sid", "S1"))


def _pred_key(key: str) -> str:
    local = util.slug(key, 40).replace("-", "_") or "q"
    if local[0].isdigit():
        local = "q_" + local
    return "q_" + local if local in ("type", "value") else local


def build_quads(claim: dict, sources: Dict[str, dict], case_id: str,
                base_fn: Callable[[str], str], created: str) -> List[tuple]:
    cid = claim["cid"]
    base = base_fn(cid)
    np_iri = base
    head = base + "#Head"
    assertion = base + "#assertion"
    provenance = base + "#provenance"
    pubinfo = base + "#pubinfo"
    claim_node = base + "#claim"
    qualifier = base + "#qualifier"

    quads: List[tuple] = []

    # head
    quads.append(_q(head, np_iri, rdf.RDF_TYPE, "http://www.nanopub.org/nschema#Nanopublication"))
    quads.append(_q(head, np_iri, "http://www.nanopub.org/nschema#hasAssertion", assertion))
    quads.append(_q(head, np_iri, "http://www.nanopub.org/nschema#hasProvenance", provenance))
    quads.append(_q(head, np_iri, "http://www.nanopub.org/nschema#hasPublicationInfo", pubinfo))

    # assertion
    subj = claim["subject"]["uri"]
    pred = claim["predicate"]["uri"]
    obj_node = claim["object"]
    value = obj_node.get("value")
    if value is None:
        obj_term = rdf.iri(obj_node["uri"])
        quads.append(_q(assertion, subj, pred, obj_node["uri"]))
    else:
        val_node = base + "#value"
        try:
            number = rdf.num(float(value))
        except (TypeError, ValueError):
            number = rdf.lit(str(value))
        obj_term = rdf.iri(val_node)
        quads.append(_q(assertion, subj, pred, val_node))
        quads.append(_q(assertion, val_node, rdf.RDF_TYPE, NS + "QuantityValue"))
        quads.append((rdf.iri(assertion), rdf.iri(val_node), rdf.iri(NS + "value"), number))
        if obj_node.get("unit"):
            quads.append(_q(assertion, val_node, NS + "unit", rdf.lit(obj_node["unit"])))

    quads.append(_q(assertion, claim_node, rdf.RDF_TYPE, "http://www.w3.org/1999/02/22-rdf-syntax-ns#Statement"))
    quads.append(_q(assertion, claim_node, "http://www.w3.org/1999/02/22-rdf-syntax-ns#subject", subj))
    quads.append(_q(assertion, claim_node, "http://www.w3.org/1999/02/22-rdf-syntax-ns#predicate", pred))
    quads.append((rdf.iri(assertion), rdf.iri(claim_node),
                  rdf.iri("http://www.w3.org/1999/02/22-rdf-syntax-ns#object"), obj_term))
    quads.append(_q(assertion, claim_node, NS + "polarity", rdf.lit(claim.get("polarity", "positive"))))
    quads.append(_q(assertion, claim_node, NS + "modality", rdf.lit(claim.get("modality", "asserted"))))
    if claim.get("claim_type"):
        quads.append(_q(assertion, claim_node, NS + "claimType", rdf.lit(claim["claim_type"])))
    quads.append(_q(assertion, claim_node, "http://www.w3.org/2000/01/rdf-schema#label",
                    rdf.lit(str(claim.get("statement", ""))[:600])))
    if obj_node.get("unit") and value is None:
        quads.append(_q(assertion, claim_node, NS + "unit", rdf.lit(obj_node["unit"])))

    quals = {k: v for k, v in (claim.get("qualifiers") or {}).items() if v not in (None, "")}
    if quals:
        quads.append(_q(assertion, claim_node, NS + "qualifier", qualifier))
        quads.append(_q(assertion, qualifier, rdf.RDF_TYPE, NS + "Qualifier"))
        for key, value_txt in quals.items():
            quads.append(_q(assertion, qualifier, NS + _pred_key(str(key)), rdf.lit(str(value_txt))))

    # provenance
    source = sources.get((claim.get("evidence") or [{}])[0].get("sid", "S1"), {})
    paper = paper_iri(source)
    quads.append(_q(provenance, assertion, "http://www.w3.org/ns/prov#wasAttributedTo", paper))
    quads.append(_q(provenance, assertion, "http://www.w3.org/ns/prov#wasDerivedFrom", paper))
    for i, ev in enumerate(claim.get("evidence") or [], start=1):
        node = base + f"#evidence{i}"
        sel = base + f"#sel{i}"
        pos = base + f"#pos{i}"
        src = base + f"#evsrc{i}"
        quads.append(_q(provenance, assertion, "http://www.w3.org/ns/prov#wasDerivedFrom", node))
        quads.append(_q(provenance, node, rdf.RDF_TYPE, "http://www.w3.org/ns/prov#Entity"))
        quads.append(_q(provenance, node, "http://www.w3.org/ns/prov#value", rdf.lit(ev.get("quote", ""))))
        quads.append(_q(provenance, node, "http://www.w3.org/ns/prov#wasQuotedFrom", paper))
        quads.append(_q(provenance, node, NS + "role", rdf.lit(ev.get("role", "measurement"))))
        quads.append(_q(provenance, node, NS + "evidenceSupport", rdf.num(float(ev.get("support") or 0.0))))
        quads.append(_q(provenance, node, NS + "quoteSha256", rdf.lit(util.sha256_text(ev.get("quote", "")))))
        quads.append(_q(provenance, node, "http://www.w3.org/ns/oa#hasTarget", src))
        quads.append(_q(provenance, src, rdf.RDF_TYPE, "http://www.w3.org/ns/oa#SpecificResource"))
        quads.append(_q(provenance, src, "http://www.w3.org/ns/oa#source", paper))
        quads.append(_q(provenance, src, "http://www.w3.org/ns/oa#hasSelector", sel))
        quads.append(_q(provenance, sel, rdf.RDF_TYPE, "http://www.w3.org/ns/oa#TextQuoteSelector"))
        quads.append(_q(provenance, sel, "http://www.w3.org/ns/oa#exact", rdf.lit(ev.get("quote", ""))))
        quads.append(_q(provenance, sel, "http://www.w3.org/ns/oa#prefix", rdf.lit(ev.get("prefix", ""))))
        quads.append(_q(provenance, sel, "http://www.w3.org/ns/oa#suffix", rdf.lit(ev.get("suffix", ""))))
        quads.append(_q(provenance, sel, "http://www.w3.org/ns/oa#refinedBy", pos))
        quads.append(_q(provenance, pos, rdf.RDF_TYPE, "http://www.w3.org/ns/oa#TextPositionSelector"))
        quads.append(_q(provenance, pos, "http://www.w3.org/ns/oa#start", rdf.num(int(ev.get("start", 0)))))
        quads.append(_q(provenance, pos, "http://www.w3.org/ns/oa#end", rdf.num(int(ev.get("end", 0)))))

    # publication info
    quads.append(_q(pubinfo, np_iri, "http://purl.org/dc/terms/creator", AGENT_IRI))
    quads.append(_q(pubinfo, np_iri, "http://purl.org/dc/terms/created", rdf.lit(created, rdf.XSD_DATETIME)))
    quads.append(_q(pubinfo, np_iri, "http://purl.org/dc/terms/source", paper))
    quads.append(_q(pubinfo, np_iri, "http://purl.org/nanopub/x/hasNanopubType",
                    "http://purl.org/nanopub/x/DraftNanopub"))
    quads.append(_q(pubinfo, np_iri, "http://purl.org/nanopub/x/wasCreatedWith", TOOL_IRI))
    quads.append(_q(pubinfo, np_iri, NS + "caseId", rdf.lit(str(case_id))))
    quads.append(_q(pubinfo, np_iri, NS + "generatorVersion", rdf.lit(VERSION)))
    quads.append(_q(pubinfo, np_iri, NS + "supportScore", rdf.num(float(claim.get("support", 0.0)))))
    quads.append(_q(pubinfo, np_iri, "http://www.w3.org/2000/01/rdf-schema#label",
                    rdf.lit(str(claim.get("statement", ""))[:300])))
    for same in claim["subject"].get("sameAs", []):
        quads.append(_q(assertion, subj, "http://www.w3.org/2002/07/owl#sameAs", same))
    for same in claim["object"].get("sameAs", []):
        if obj_node.get("value") is None and same != obj_node["uri"]:
            quads.append(_q(assertion, obj_node["uri"], "http://www.w3.org/2002/07/owl#sameAs", same))
    return quads


def publishable(claim: dict) -> tuple[bool, str]:
    if claim.get("status") != "bound":
        return False, "evidence_not_bound (%s)" % claim.get("status")
    if claim.get("duplicate_of"):
        return False, "duplicate_of:%s" % claim["duplicate_of"]
    if claim.get("assessment") in ("unsupported", "conflict"):
        return False, "assessment_%s" % claim.get("assessment")
    if not claim.get("evidence"):
        return False, "no_evidence"
    return True, ""


def build(ledger: dict, linked: dict, index: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = {s["sid"]: s for s in index["sources"]}
    case_id = ledger.get("case_id") or index.get("case_id") or "case"
    created = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")

    published: List[dict] = []
    withheld: List[dict] = []
    all_quads: List[tuple] = []
    claims_json: List[dict] = []

    for claim in linked.get("claims", []):
        ok, reason = publishable(claim)
        if not ok:
            withheld.append({"cid": claim["cid"], "reason": reason, "statement": claim.get("statement")})
            continue
        placeholder_quads = build_quads(claim, sources, case_id, lambda cid: NP_BASE + rdf.PLACEHOLDER, created)
        code = rdf.ra_code(rdf.canonical_nquads(placeholder_quads))
        np_iri = NP_BASE + code
        quads = build_quads(claim, sources, case_id, lambda cid: np_iri, created)
        check = rdf.ra_code(rdf.canonical_nquads(_respace(quads, np_iri, code)))
        if check != code:
            raise RuntimeError("RA code does not reproduce for %s: %s != %s" % (claim["cid"], check, code))
        all_quads.extend(quads)
        entry = dict(claim)
        entry["np_uri"] = np_iri
        entry["ra_code"] = code
        published.append(entry)
        claims_json.append(_claim_json(entry, sources))

    text = rdf.trig(all_quads, title="NanoEvidence-Pro output for case %s" % case_id)
    util.write_atomic(out_dir / "nanopubs.trig", text)
    util.jdump({"schema": "nanoev-claims/1", "case_id": case_id, "claims": claims_json}, out_dir / "claims.json")

    audit = {
        "schema": "nanoev-audit/1",
        "case_id": case_id,
        "generated_at": created,
        "tool": VERSION,
        "nanopublications": len(published),
        "withheld": withheld,
        "rdf_sha256": util.sha256_text(text),
        "groups": linked.get("groups", []),
        "warnings": linked.get("warnings", []),
        "published": [{"cid": p["cid"], "np_uri": p["np_uri"], "support": p["support"],
                       "risk": p["risk"], "evidence": len(p["evidence"])} for p in published],
    }
    util.jdump(audit, out_dir / "audit.json")
    return {"published": published, "withheld": withheld, "audit": audit,
            "quads": len(all_quads), "claims_json": claims_json,
            "trig_path": str(out_dir / "nanopubs.trig")}


def _respace(quads: List[tuple], np_iri: str, code: str) -> List[tuple]:
    """Reproduce the hashing form: the artifact code is replaced by a space."""
    placeholder = NP_BASE + rdf.PLACEHOLDER
    out = []
    for g, s, p, o in quads:
        row = []
        for term in (g, s, p, o):
            if rdf.is_iri(term) and np_iri in term[1]:
                row.append(("iri", term[1].replace(np_iri, placeholder)))
            else:
                row.append(term)
        out.append(tuple(row))
    return out


def _claim_json(claim: dict, sources: Dict[str, dict]) -> dict:
    ev = []
    for e in claim.get("evidence", []):
        src = sources.get(e.get("sid"), {})
        ev.append({
            "source": e.get("sid"),
            "quote": e.get("quote"),
            "start": e.get("start"),
            "end": e.get("end"),
            "page": e.get("page"),
            "section": e.get("section"),
            "block": e.get("block"),
            "role": e.get("role"),
            "prefix": e.get("prefix"),
            "suffix": e.get("suffix"),
            "support": e.get("support"),
            "source_doi": src.get("doi"),
        })
    return {
        "id": claim["cid"],
        "nanopublication": claim["np_uri"],
        "statement": claim.get("statement"),
        "claim_type": claim.get("claim_type"),
        "subject": {"uri": claim["subject"]["uri"], "label": claim["subject"]["label"],
                    "same_as": claim["subject"].get("sameAs", [])},
        "predicate": {"uri": claim["predicate"]["uri"], "label": claim["predicate"]["label"]},
        "object": {"uri": claim["object"]["uri"], "label": claim["object"]["label"],
                   "value": claim["object"].get("value"), "unit": claim["object"].get("unit")},
        "qualifiers": claim.get("qualifiers", {}),
        "polarity": claim.get("polarity"),
        "modality": claim.get("modality"),
        "assessment": claim.get("assessment"),
        "support": claim.get("support"),
        "support_components": claim.get("components"),
        "risk": claim.get("risk"),
        "evidence": ev,
    }


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="build nanopublications")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    work, out = Path(args.work), Path(args.out)
    ledger = util.jload(work / "ledger.json")
    linked = util.jload(work / "linked.json")
    index = util.jload(work / "index.json")
    result = build(ledger, linked, index, out)
    print("published %d nanopublications (%d quads), withheld %d"
          % (len(result["published"]), result["quads"], len(result["withheld"])))
    for w in result["withheld"][:10]:
        print("  withheld %s: %s" % (w["cid"], w["reason"]))
    return 0 if result["published"] else 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))

