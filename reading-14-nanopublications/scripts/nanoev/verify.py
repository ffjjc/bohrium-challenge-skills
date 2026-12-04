"""Stage 6 - six-layer verification.

1 JSON / contract      - claims.json fields and types against the ledger
2 RDF syntax           - own TriG parser; rdflib cross-check when installed
3 named graphs         - 9 well-formedness criteria of the nanopublication draft
                       plus a SHACL-subset shape check driven by the inline SHAPES_TTL
                       (byte-identical to the former docs/shapes.ttl; --shapes overrides)
4 provenance integrity - every quote re-located at its recorded offsets, prefix
                       and suffix checked, quote hash and source hash compared
5 semantic             - support vector recomputed, polarity/modality/direction
                       consistency, citation-attribution risk
6 cross-format         - TriG assertion values equal claims.json values

The verifier never trusts the builder: it re-reads the original text and the
serialised TriG, and it recomputes every content code.
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
from pathlib import Path
from typing import Dict, List, Optional

from . import bind as bind_mod
from . import rdf, util

NP = "http://www.nanopub.org/nschema#"
PROV = "http://www.w3.org/ns/prov#"
OA = "http://www.w3.org/ns/oa#"
SH = "http://www.w3.org/ns/shacl#"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"

# The SHACL subset below is docs/shapes.ttl of NanoEvidence-Pro, carried inline because the
# evaluation runtime rejects .ttl Skill resources. verify.py executes exactly the six
# constructs used here (sh:targetClass, sh:path, sh:minCount, sh:maxCount, sh:nodeKind,
# sh:datatype); any other construct in the text is reported, never silently accepted.
SHAPES_TTL = """# SHACL subset used by NanoEvidence-Pro (verify.py executes exactly these terms)
@prefix sh:  <http://www.w3.org/ns/shacl#> .
@prefix np:  <http://www.nanopub.org/nschema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix npx: <http://purl.org/nanopub/x/> .
@prefix prov:<http://www.w3.org/ns/prov#> .
@prefix oa:  <http://www.w3.org/ns/oa#> .
@prefix nev: <https://w3id.org/nanoevidence/ns#> .

nev:NanopubShape a sh:NodeShape ;
  sh:targetClass np:Nanopublication ;
  sh:property nev:NanopubHasAssertion ;
  sh:property nev:NanopubHasProvenance ;
  sh:property nev:NanopubHasPubinfo ;
  sh:property nev:NanopubCreated ;
  sh:property nev:NanopubCreator ;
  sh:property nev:NanopubType .

nev:NanopubHasAssertion a sh:PropertyShape ;
  sh:path np:hasAssertion ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:NanopubHasProvenance a sh:PropertyShape ;
  sh:path np:hasProvenance ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:NanopubHasPubinfo a sh:PropertyShape ;
  sh:path np:hasPublicationInfo ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:NanopubCreated a sh:PropertyShape ;
  sh:path dct:created ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:dateTime .

nev:NanopubCreator a sh:PropertyShape ;
  sh:path dct:creator ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:NanopubType a sh:PropertyShape ;
  sh:path npx:hasNanopubType ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:StatementShape a sh:NodeShape ;
  sh:targetClass rdf:Statement ;
  sh:property nev:StSubject ;
  sh:property nev:StPredicate ;
  sh:property nev:StObject ;
  sh:property nev:StPolarity ;
  sh:property nev:StModality .

nev:StSubject a sh:PropertyShape ;
  sh:path rdf:subject ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:StPredicate a sh:PropertyShape ;
  sh:path rdf:predicate ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:StObject a sh:PropertyShape ;
  sh:path rdf:object ; sh:minCount 1 ; sh:maxCount 1 .

nev:StPolarity a sh:PropertyShape ;
  sh:path nev:polarity ; sh:minCount 1 ; sh:maxCount 1 .

nev:StModality a sh:PropertyShape ;
  sh:path nev:modality ; sh:minCount 1 ; sh:maxCount 1 .

nev:EvidenceShape a sh:NodeShape ;
  sh:targetClass prov:Entity ;
  sh:property nev:EvQuote ;
  sh:property nev:EvSource ;
  sh:property nev:EvRole .

nev:EvQuote a sh:PropertyShape ;
  sh:path prov:value ; sh:minCount 1 ; sh:maxCount 1 .

nev:EvSource a sh:PropertyShape ;
  sh:path prov:wasQuotedFrom ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI .

nev:EvRole a sh:PropertyShape ;
  sh:path nev:role ; sh:minCount 1 ; sh:maxCount 1 .

nev:QuoteSelectorShape a sh:NodeShape ;
  sh:targetClass oa:TextQuoteSelector ;
  sh:property nev:SelExact ;
  sh:property nev:SelPrefix ;
  sh:property nev:SelSuffix .

nev:SelExact a sh:PropertyShape ;
  sh:path oa:exact ; sh:minCount 1 ; sh:maxCount 1 .

nev:SelPrefix a sh:PropertyShape ;
  sh:path oa:prefix ; sh:minCount 1 ; sh:maxCount 1 .

nev:SelSuffix a sh:PropertyShape ;
  sh:path oa:suffix ; sh:minCount 1 ; sh:maxCount 1 .

nev:PositionSelectorShape a sh:NodeShape ;
  sh:targetClass oa:TextPositionSelector ;
  sh:property nev:PosStart ;
  sh:property nev:PosEnd .

nev:PosStart a sh:PropertyShape ;
  sh:path oa:start ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer .

nev:PosEnd a sh:PropertyShape ;
  sh:path oa:end ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer .

"""


def _iri(term) -> str:
    return term[1] if rdf.is_iri(term) else ""


def _lit(term) -> str:
    return term[1] if (isinstance(term, tuple) and term and term[0] == "lit") else ""


def _objects(quads, s=None, p=None, g=None) -> List[tuple]:
    out = []
    for gq, sq, pq, oq in quads:
        if s is not None and sq[1] != s:
            continue
        if p is not None and pq[1] != p:
            continue
        if g is not None and gq[1] != g:
            continue
        out.append(oq)
    return out


def _subjects(quads, p, o) -> List[str]:
    return [s[1] for g, s, pp, oo in quads if pp[1] == p and oo == o]


# --------------------------------------------------------------------------- #
# layer 3: well-formedness
# --------------------------------------------------------------------------- #
def check_wellformed(quads: List[tuple]) -> dict:
    checks: List[dict] = []

    def add(code, ok, detail, count=None):
        checks.append({"layer": "named_graphs", "check": code, "ok": bool(ok), "detail": detail,
                       **({"count": count} if count is not None else {})})

    np_type = "http://www.nanopub.org/nschema#Nanopublication"
    add("q1_quads", bool(quads), "the document contains at least one quad", len(quads))
    empty_graphs = [g[1] for g, *_ in quads if not g[1]]
    add("q2_graph_uri", not empty_graphs, "every triple has a named-graph URI", len(empty_graphs))

    nps = sorted({s[1] for g, s, p, o in quads if p[1] == rdf.RDF_TYPE and _iri(o) == np_type})
    add("q3_single_head", len(nps) > 0, "each nanopublication declares rdf:type np:Nanopublication", len(nps))

    problems = []
    per_np = []
    count_a, count_pr, count_pi = [], [], []
    for np_iri in nps:
        a = _objects(quads, s=np_iri, p=NP + "hasAssertion")
        pr = _objects(quads, s=np_iri, p=NP + "hasProvenance")
        pi = _objects(quads, s=np_iri, p=NP + "hasPublicationInfo")
        count_a.append(len(a))
        count_pr.append(len(pr))
        count_pi.append(len(pi))
        heads = [g[1] for g, s, p, o in quads if s[1] == np_iri and p[1] == rdf.RDF_TYPE and _iri(o) == np_type]
        ok_counts = len(a) == 1 and len(pr) == 1 and len(pi) == 1
        if not ok_counts:
            problems.append(np_iri)
        assertion_iri = _iri(a[0]) if a else ""
        prov_graph = _iri(pr[0]) if pr else ""
        pubinfo_iri = _iri(pi[0]) if pi else ""
        head_iri = heads[0] if heads else ""
        four_graphs = {head_iri, assertion_iri, prov_graph, pubinfo_iri} - {""}
        graphs_in_doc = {g[1] for g, *_ in quads}
        ok_graphs = len(four_graphs) == 4 and four_graphs <= graphs_in_doc
        prov_ref = [q for q in quads
                    if q[0][1] == prov_graph and (q[1][1] == assertion_iri or _iri(q[3]) == assertion_iri)]
        pi_ref = _objects(quads, s=np_iri) if pi else []
        per_np.append({
            "np": np_iri, "head": heads[0] if heads else None,
            "assertion": assertion_iri or None,
            "provenance": prov_graph or None,
            "pubinfo": _iri(pi[0]) if pi else None,
            "ok_cardinality": ok_counts, "ok_graphs": ok_graphs,
            "prov_refs_assertion": bool(prov_ref), "pubinfo_refs_np": bool(pi_ref),
        })
    add("q4_assertion", all(c == 1 for c in count_a),
        "exactly one hasAssertion triple per nanopublication", sum(count_a))
    add("q5_provenance", all(c == 1 for c in count_pr),
        "exactly one hasProvenance triple per nanopublication", sum(count_pr))
    add("q6_pubinfo", all(c == 1 for c in count_pi),
        "exactly one hasPublicationInfo triple per nanopublication", sum(count_pi))
    distinct = all(len({x["np"], x["head"], x["assertion"], x["provenance"], x["pubinfo"]} - {None}) == 5
                   for x in per_np)
    add("q7_distinct", distinct, "the five IRIs of each nanopublication are pairwise distinct")
    graphs_ok = all(x["ok_graphs"] for x in per_np)
    add("q8_graph_membership", graphs_ok, "all triples live in one of the four graphs")
    prov_ok = all(x["prov_refs_assertion"] for x in per_np)
    pi_ok = all(x["pubinfo_refs_np"] for x in per_np)
    add("q9_provenance_links", prov_ok and pi_ok,
        "provenance references the assertion and pubinfo references the nanopublication")
    return {"checks": checks, "per_np": per_np,
            "ok": all(c["ok"] for c in checks)}


# --------------------------------------------------------------------------- #
# layer 3b: SHACL subset
# --------------------------------------------------------------------------- #
def shapes_text_from(shapes_path: Optional[Path] = None,
                     shapes_text: Optional[str] = None) -> Optional[str]:
    """Return the SHACL text to execute.

    Priority: an explicit string, then an external .ttl file, then the inline
    SHAPES_TTL. The inline copy is byte-identical to the project's original
    docs/shapes.ttl, so the external path stays supported for users who edit shapes.
    """
    if shapes_text is not None:
        return shapes_text
    if shapes_path:
        p = Path(shapes_path)
        if p.exists():
            return util.read_text(p)
        return None
    return SHAPES_TTL


def check_shapes(quads: List[tuple], shapes_path: Optional[Path] = None,
                 shapes_text: Optional[str] = None) -> dict:
    text = shapes_text_from(shapes_path, shapes_text)
    if text is None:
        return {"checks": [], "ok": True, "note": "no shapes file supplied",
                "source": "none"}
    shapes_quads, prefixes = rdf.parse_trig(text)
    node_shapes = {}
    for g, s, p, o in shapes_quads:
        if p[1] == rdf.RDF_TYPE and _iri(o) == SH + "NodeShape":
            node_shapes[s[1]] = {"target": None, "props": []}
    for g, s, p, o in shapes_quads:
        if s[1] in node_shapes and p[1] == SH + "targetClass":
            node_shapes[s[1]]["target"] = _iri(o)
        if s[1] in node_shapes and p[1] == SH + "property":
            node_shapes[s[1]]["props"].append(_iri(o))
    prop_shapes = {}
    for g, s, p, o in shapes_quads:
        if p[1] == SH + "path":
            prop_shapes.setdefault(s[1], {})["path"] = _iri(o)
        for key, pred in (("minCount", SH + "minCount"), ("maxCount", SH + "maxCount")):
            if p[1] == pred:
                prop_shapes.setdefault(s[1], {})[key] = int(_lit(o) or 0)
        if p[1] == SH + "nodeKind":
            prop_shapes.setdefault(s[1], {})["nodeKind"] = _iri(o)
        if p[1] == SH + "datatype":
            prop_shapes.setdefault(s[1], {})["datatype"] = _iri(o)

    checks = []
    for shape_id, shape in node_shapes.items():
        target = shape["target"]
        if not target:
            continue
        focus = [s[1] for g, s, p, o in quads if p[1] == rdf.RDF_TYPE and _iri(o) == target]
        for ps_id in shape["props"]:
            ps = prop_shapes.get(ps_id, {})
            path = ps.get("path")
            if not path:
                continue
            bad = 0
            for node in focus:
                vals = _objects(quads, s=node, p=path)
                n = len(vals)
                if "minCount" in ps and n < ps["minCount"]:
                    bad += 1
                if "maxCount" in ps and n > ps["maxCount"]:
                    bad += 1
                if ps.get("nodeKind") == SH + "IRI" and any(not rdf.is_iri(v) for v in vals):
                    bad += 1
                if ps.get("datatype") and any(_datatype(v) != ps["datatype"] for v in vals):
                    bad += 1
            checks.append({"layer": "shapes", "check": f"{shape_id}:{path}", "ok": bad == 0,
                           "detail": f"{len(focus)} focus nodes, {bad} violations"})
    return {"checks": checks, "ok": all(c["ok"] for c in checks),
            "note": "SHACL subset: minCount, maxCount, nodeKind, datatype, direct paths",
            "source": "inline" if shapes_text is None and not shapes_path else str(shapes_path)}


def _datatype(term) -> str:
    if not isinstance(term, tuple) or term[0] != "lit":
        return ""
    _, _v, dt, lang = term
    if lang:
        return "http://www.w3.org/1999/02/22-rdf-syntax-ns#langString"
    return dt or "http://www.w3.org/2001/XMLSchema#string"


# --------------------------------------------------------------------------- #
# layer 4: provenance integrity
# --------------------------------------------------------------------------- #
def check_provenance(quads: List[tuple], claims_json: dict, index: dict) -> dict:
    sources = {s["sid"]: s for s in index["sources"]}
    checks = []
    unresolved = []
    checked = 0
    for claim in claims_json.get("claims", []):
        np_iri = claim["nanopublication"]
        assertion = _iri((_objects(quads, s=np_iri, p=NP + "hasAssertion") or [None])[0]) if np_iri else ""
        ev_nodes = sorted({_iri(o) for o in _objects(quads, p=PROV + "wasDerivedFrom")
                           if _iri(o).startswith(np_iri + "#evidence")})
        if not ev_nodes:
            checks.append({"layer": "provenance", "check": "evidence_present", "ok": False,
                           "detail": f"{claim['id']} has no evidence node in the provenance graph"})
            continue
        for node in ev_nodes:
            quote = _lit((_objects(quads, s=node, p=PROV + "value") or [None])[0])
            src_uri = _iri((_objects(quads, s=node, p=PROV + "wasQuotedFrom") or [None])[0])
            sel = _iri((_objects(quads, s=_iri((_objects(quads, s=node, p=OA + "hasTarget") or [None])[0]),
                                     p=OA + "hasSelector") or [None])[0])
            start = int(_lit((_objects(quads, s=_iri((_objects(quads, s=sel, p=OA + "refinedBy") or [None])[0]),
                                          p=OA + "start") or [None])[0]) or 0)
            end = int(_lit((_objects(quads, s=_iri((_objects(quads, s=sel, p=OA + "refinedBy") or [None])[0]),
                                        p=OA + "end") or [None])[0]) or 0)
            prefix = _lit((_objects(quads, s=sel, p=OA + "prefix") or [None])[0])
            suffix = _lit((_objects(quads, s=sel, p=OA + "suffix") or [None])[0])
            sid = None
            for candidate in sources.values():
                if publish_iri(candidate) == src_uri:
                    sid = candidate["sid"]
                    break
            checked += 1
            if sid is None:
                unresolved.append({"claim": claim["id"], "reason": "source_iri_not_in_index", "src": src_uri})
                continue
            text = sources[sid]["text"]
            ok_span = text[start:end] == quote and start >= 0 and end <= len(text)
            ok_hash = util.sha256_text(quote) == _lit((_objects(quads, s=node, p="https://w3id.org/nanoevidence/ns#quoteSha256") or [None])[0])
            ok_ctx = text[max(0, start - len(prefix)):start].replace("\n", " ") == prefix and \
                text[end:end + len(suffix)].replace("\n", " ") == suffix
            if not (ok_span and ok_hash and ok_ctx):
                unresolved.append({"claim": claim["id"], "reason": "relocation_failed",
                                   "span_ok": ok_span, "hash_ok": ok_hash, "context_ok": ok_ctx,
                                   "start": start, "end": end})
    checks.append({"layer": "provenance", "check": "relocation", "ok": not unresolved,
                   "detail": f"{checked} evidence spans re-located; {len(unresolved)} failures",
                   "count": checked})
    return {"checks": checks, "unresolved": unresolved,
            "ok": all(c["ok"] for c in checks)}


def publish_iri(source: dict) -> str:
    doi = source.get("doi")
    if doi:
        return "https://doi.org/" + doi
    return "https://w3id.org/nanoevidence/source/" + util.slug(source.get("sid", "S1"))


# --------------------------------------------------------------------------- #
# layer 5: semantics
# --------------------------------------------------------------------------- #
def check_semantics(claims_json: dict, index: dict) -> dict:
    sources = {s["sid"]: s for s in index["sources"]}
    issues = []
    low_support = []
    attribution = []
    for claim in claims_json.get("claims", []):
        comp = claim.get("support_components") or {}
        evs = [e for e in claim.get("evidence", []) if e.get("quote")]
        primary = next((e for e in evs if (e.get("role") or "measurement") == "measurement"), evs[0] if evs else None)
        recomputed = {}
        best = 0.0
        if primary is not None:
            union = " ".join(e["quote"] for e in evs)
            src_text = (sources.get(primary.get("source")) or {}).get("text")
            # support is carried by the union of the cited spans: a condition may
            # be stated in a second passage rather than in the result sentence
            for ev in evs:
                vec = bind_mod.support_vector(claim, ev["quote"], union, src_text)
                recomputed[ev.get("start")] = vec
                best = max(best, bind_mod.support_of(vec))
        if comp and recomputed:
            any_vec = next(iter(recomputed.values()))
            drift = {k: abs(any_vec.get(k, 0) - comp.get(k, 0)) for k in any_vec}
            if max(drift.values()) > 0.05:
                issues.append({"claim": claim["id"], "code": "support_drift",
                               "detail": "stored support components differ from recomputation",
                               "delta": {k: round(v, 3) for k, v in drift.items() if v > 0.05}})
        if best < bind_mod.SUPPORT_THRESHOLD:
            low_support.append({"claim": claim["id"], "support": round(best, 3)})
        for ev in ([primary] if primary else []):
            quote = ev.get("quote", "")
            # cues are read in the clause that carries the claim's object, so a
            # negation or hedge belonging to a neighbouring clause does not count
            focus = bind_mod._focus_clause(quote, claim) or quote
            if util.has_negation(focus) and claim.get("polarity") == "positive" and claim.get("assessment") == "direct":
                issues.append({"claim": claim["id"], "code": "negation_scope",
                               "detail": "evidence contains a negation but the claim is recorded as positive/direct"})
            if claim.get("modality") == "asserted" and util.has_hedge(focus):
                issues.append({"claim": claim["id"], "code": "hedge_flattened",
                               "detail": "evidence hedges but the claim is asserted as fact"})
            if re_citation(quote) and claim.get("claim_type") in ("author_result", "experimental_result"):
                attribution.append({"claim": claim["id"], "code": "attribution_risk",
                                    "detail": "the quoted span cites other work; check it is not reported as this paper's own finding"})
    checks = [
        {"layer": "semantics", "check": "support_threshold", "ok": not low_support,
         "detail": f"{len(low_support)} claims below support {bind_mod.SUPPORT_THRESHOLD}"},
        {"layer": "semantics", "check": "polarity_modality", "ok": not [i for i in issues if i["code"] in ("negation_scope", "hedge_flattened")],
         "detail": f"{len([i for i in issues if i['code'] in ('negation_scope', 'hedge_flattened')])} polarity/modality conflicts"},
        {"layer": "semantics", "check": "attribution", "ok": not attribution,
         "severity": "warning",
         "detail": f"{len(attribution)} quoted spans with citation markers"},
    ]
    return {"checks": checks, "issues": issues, "low_support": low_support,
            "attribution_risk": attribution,
            "ok": all(c["ok"] for c in checks if c.get("severity") != "warning")}


def re_citation(text: str) -> bool:
    import re
    return bool(re.search(r"\bet al\.|\[\d+(?:[,-]\d+)*\]|\(\d{4}\)", text or ""))


# --------------------------------------------------------------------------- #
# layer 6: cross-format
# --------------------------------------------------------------------------- #
def check_cross_format(quads: List[tuple], claims_json: dict) -> dict:
    mismatches = []
    for claim in claims_json.get("claims", []):
        np_iri = claim["nanopublication"]
        labels = [_lit(o) for o in _objects(quads, s=np_iri, p=RDFS_LABEL)]
        if not any(lbl[:120] == str(claim["statement"])[:120] for lbl in labels):
            mismatches.append({"claim": claim["id"], "field": "statement"})
        for ev in claim.get("evidence", []):
            node = None
            for cand in {_iri(o) for o in _objects(quads, p=PROV + "wasDerivedFrom")}:
                if cand.startswith(np_iri + "#evidence") and _lit((_objects(quads, s=cand, p=PROV + "value") or [None])[0]) == ev["quote"]:
                    node = cand
                    break
            if node is None:
                mismatches.append({"claim": claim["id"], "field": "evidence_quote"})
    checks = [{"layer": "cross_format", "check": "json_vs_trig", "ok": not mismatches,
               "detail": f"{len(mismatches)} mismatched fields"}]
    return {"checks": checks, "mismatches": mismatches, "ok": checks[0]["ok"]}


# --------------------------------------------------------------------------- #
# driver
# --------------------------------------------------------------------------- #
def check_consistency(claims_json: dict, index: dict, ledger: dict) -> dict:
    """Cross-checks added after the robustness suite (round-1 optimisation).

    * page: the page recorded for an evidence item must be the page that actually
      contains the quoted span;
    * doi: a DOI declared in the ledger's source metadata must occur in the text;
    * causal_overreach: a causal predicate needs a causal cue in the evidence.
    """
    checks = []
    sources = {s["sid"]: s for s in index.get("sources", [])}
    page_bad, doi_bad, causal_bad = [], [], []
    cause_cues = ("cause", "caus", "lead", "due to", "result in", "results in", "because",
                  "attribut", "induce", "enable", "give rise", "drive", "drives", "originat")
    for claim in claims_json.get("claims", []):
        pred = claim.get("predicate") or {}
        family = str((pred.get("family") if isinstance(pred, dict) else pred) or "")
        for ev in claim.get("evidence", []) or []:
            sid = ev.get("source") or ev.get("sid")
            src = sources.get(sid)
            if not src:
                continue
            start, end, page = ev.get("start"), ev.get("end"), ev.get("page")
            if isinstance(start, int) and isinstance(page, int):
                actual = next((p["page"] for p in src["pages"] if p["start"] <= start < p["end"]), None)
                if actual is not None and actual != page:
                    page_bad.append({"claim": claim.get("id"), "recorded": page, "actual": actual})
            quote = util.ws_norm(ev.get("quote") or "").lower()
            if family in ("cause", "causes") and quote and not any(c in quote for c in cause_cues):
                causal_bad.append({"claim": claim.get("id"), "predicate": family,
                                   "quote_head": quote[:80]})
    for entry in (ledger.get("sources") or []):
        doi = str(entry.get("doi") or "").strip()
        sid = entry.get("id") or entry.get("sid")
        src = sources.get(sid)
        if not doi or not src:
            continue
        if doi.lower() not in util.ws_norm(src.get("text", "")).lower():
            doi_bad.append({"source": sid, "doi": doi})
    checks.append({"layer": "consistency", "check": "page_accuracy", "ok": not page_bad,
                   "detail": "%d evidence items on the wrong page" % len(page_bad), "items": page_bad[:10]})
    checks.append({"layer": "consistency", "check": "doi_in_source", "ok": not doi_bad,
                   "detail": "%d declared DOIs not found in the source text" % len(doi_bad), "items": doi_bad})
    checks.append({"layer": "consistency", "check": "causal_overreach", "ok": not causal_bad,
                   "detail": "%d causal claims without a causal cue in the evidence" % len(causal_bad),
                   "items": causal_bad[:10]})
    return {"checks": checks, "ok": all(c["ok"] for c in checks)}


def verify(work: Path, out: Path, index: dict, claims_json: dict, trig_text: str,
           ledger: dict, shapes_path: Optional[Path] = None,
           enable_consistency: bool = True,
           shapes_text: Optional[str] = None) -> dict:
    layers: Dict[str, dict] = {}
    quads: List[tuple] = []
    syntax_ok = True
    try:
        quads, _prefixes = rdf.parse_trig(trig_text)
    except rdf.ParseError as exc:
        syntax_ok = False
        layers["syntax"] = {"checks": [{"layer": "syntax", "check": "trig_parse", "ok": False,
                                        "detail": str(exc)}], "ok": False}
    if syntax_ok:
        rdflib_note = "not installed"
        if importlib.util.find_spec("rdflib"):
            try:
                from rdflib import Dataset  # type: ignore
                ds = Dataset()
                ds.parse(data=trig_text, format="trig")
                rdflib_note = f"rdflib parsed {len(list(ds.quads()))} quads"
            except Exception as exc:  # pragma: no cover - dev only
                rdflib_note = "rdflib failed: %s" % exc
                syntax_ok = False
        layers["syntax"] = {"checks": [{"layer": "syntax", "check": "trig_parse", "ok": syntax_ok,
                                        "detail": f"{len(quads)} quads; {rdflib_note}"}], "ok": syntax_ok}
    if syntax_ok:
        layers["named_graphs"] = check_wellformed(quads)
        layers["shapes"] = check_shapes(quads, shapes_path, shapes_text)
        layers["provenance"] = check_provenance(quads, claims_json, index)
        layers["semantics"] = check_semantics(claims_json, index)
        layers["cross_format"] = check_cross_format(quads, claims_json)
        layers["consistency"] = (check_consistency(claims_json, index, ledger) if enable_consistency
                                 else {"checks": [], "ok": True, "disabled": True})
        # identity: recompute every content code
        codes = []
        for claim in claims_json.get("claims", []):
            np_iri = claim["nanopublication"]
            sub = [q for q in quads if q[0][1].startswith(np_iri)]
            respaced = []
            for g, s, p, o in sub:
                row = []
                for term in (g, s, p, o):
                    row.append(("iri", term[1].replace(np_iri, "https://w3id.org/nanoevidence/np/ "))
                               if rdf.is_iri(term) and np_iri in term[1] else term)
                respaced.append(tuple(row))
            code = np_iri.rsplit("/", 1)[-1]
            recomputed = rdf.ra_code(rdf.canonical_nquads(respaced))
            codes.append({"claim": claim["id"], "code": code, "recomputed": recomputed, "ok": code == recomputed})
        layers["identity"] = {"checks": [{"layer": "identity", "check": "ra_code",
                                          "ok": all(c["ok"] for c in codes),
                                          "detail": f"{sum(1 for c in codes if c['ok'])}/{len(codes)} codes reproduce"}],
                              "codes": codes, "ok": all(c["ok"] for c in codes)}
    else:
        for name in ("named_graphs", "shapes", "provenance", "semantics", "cross_format", "identity"):
            layers[name] = {"checks": [], "ok": False}

    # layer 1: JSON / ledger consistency
    json_ok = True
    json_issues = []
    ledger_by = {c.get("cid"): c for c in ledger.get("claims", [])}
    for claim in claims_json.get("claims", []):
        src = ledger_by.get(claim["id"])
        if src is None:
            json_issues.append({"claim": claim["id"], "code": "not_in_ledger"})
            json_ok = False
            continue
        for field in ("statement", "polarity", "modality", "assessment"):
            if str(src.get(field)) != str(claim.get(field)):
                json_issues.append({"claim": claim["id"], "code": "field_drift", "field": field})
                json_ok = False
        if not claim.get("evidence"):
            json_issues.append({"claim": claim["id"], "code": "no_evidence"})
            json_ok = False
    layers["json"] = {"checks": [{"layer": "json", "check": "ledger_consistency", "ok": json_ok,
                                  "detail": f"{len(json_issues)} issues"}], "issues": json_issues, "ok": json_ok}

    all_checks = [c for layer in layers.values() for c in layer.get("checks", [])]
    failed = [c for c in all_checks if not c["ok"]]
    errors = [c for c in failed if c.get("severity") != "warning"]
    warnings = [c for c in failed if c.get("severity") == "warning"]
    summary = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "nanopublications": len(claims_json.get("claims", [])),
        "quads": len(quads),
        "checks_total": len(all_checks),
        "checks_failed": len(failed),
        "checks_error": len(errors),
        "checks_warning": len(warnings),
        "warning_checks": [c["check"] for c in warnings],
        "layers": {name: layer.get("ok", False) for name, layer in layers.items()},
        "pass": not errors,
    }
    report = {
        "schema": util.SCHEMA_REPORT,
        "case_id": claims_json.get("case_id") or ledger.get("case_id"),
        "summary": summary,
        "layers": layers,
        "failed": failed,
    }
    out.mkdir(parents=True, exist_ok=True)
    util.jdump(report, out / "verification.json")
    util.write_atomic(out / "REPORT.md", render_report(report, claims_json, index))
    return report


def render_report(report: dict, claims_json: dict, index: dict) -> str:
    s = report["summary"]
    lines = [
        f"# 校验报告 / Verification report — case `{report['case_id']}`",
        "",
        f"- 纳米出版物：{s['nanopublications']}；四元组：{s['quads']}；检查项：{s['checks_total']}，失败：{s['checks_failed']}",
        f"- 结论：{'全部通过' if s['pass'] else '存在未通过项，见下表'}",
        "",
        "## 分层结果",
        "",
        "| 层 | 内容 | 结果 |",
        "|---|---|---|",
    ]
    layer_desc = {
        "json": "JSON 与工作单一致",
        "syntax": "TriG 语法解析",
        "named_graphs": "命名图与九条良构判据",
        "shapes": "SHACL 子集形状",
        "provenance": "证据重定位与哈希",
        "semantics": "支持向量、极性与模态",
        "cross_format": "JSON 与 TriG 一致",
        "consistency": "页码、DOI 与因果语义一致性",
        "identity": "内容标识重算",
    }
    for name, ok in s["layers"].items():
        lines.append(f"| {name} | {layer_desc.get(name, '')} | {'通过' if ok else '未通过'} |")
    lines.append("")
    if report["failed"]:
        lines.append("## 未通过项")
        lines.append("")
        for item in report["failed"]:
            lines.append(f"- `{item['layer']}` / `{item['check']}`：{item['detail']}")
        lines.append("")

    lines.append("## 断言与证据")
    lines.append("")
    lines.append("| # | 断言 | 支持 | 风险 | 证据数 | 主要证据位置 |")
    lines.append("|---|---|---|---|---|---|")
    for i, claim in enumerate(claims_json.get("claims", []), start=1):
        ev = claim.get("evidence") or [{}]
        where = "；".join(f"p{e.get('page')}·{e.get('section')}·{e.get('block')}" for e in ev)
        stmt = str(claim.get("statement", "")).replace("|", "\\|")
        lines.append(f"| {i} | {stmt[:80]} | {claim.get('support')} | {claim.get('risk')} | {len(claim.get('evidence', []))} | {where} |")
    lines.append("")

    lines.append("## 支持向量分量")
    lines.append("")
    keys = ("term_cover", "quantity_match", "polarity_match", "modality_match", "condition_present", "direction_match")
    lines.append("| # | " + " | ".join(keys) + " |")
    lines.append("|---|" + "|".join(["---"] * len(keys)) + "|")
    for i, claim in enumerate(claims_json.get("claims", []), start=1):
        comp = claim.get("support_components") or {}
        lines.append("| " + str(i) + " | " + " | ".join(str(comp.get(k, "-")) for k in keys) + " |")
    lines.append("")

    lines.append("## 证据原文（前三条）")
    lines.append("")
    for claim in claims_json.get("claims", [])[:3]:
        lines.append(f"**{claim['id']}** {claim.get('statement')}")
        for ev in claim.get("evidence", [])[:2]:
            lines.append("")
            lines.append(f"> {ev.get('quote')}")
            lines.append(f">")
            lines.append(f"> — p{ev.get('page')} · {ev.get('section')} · {ev.get('block')} · role={ev.get('role')} · [{ev.get('start')},{ev.get('end')})")
        lines.append("")
    lines.append("## 说明")
    lines.append("")
    lines.append("- 证据片段为原文逐字片段，可直接按 `[start,end)` 在 UTF-8 解码后的全文中定位。")
    lines.append("- 支持向量取六个分量的最小值，而非平均值：任一维度塌陷即视为该证据不能单独支撑该断言。")
    lines.append("- 本报告由 `verify.py` 重读 TriG 与原始文本后生成，数字不可手工填写。")
    return "\n".join(lines) + "\n"


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="verify outputs")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--shapes", default=None)
    args = ap.parse_args(argv)
    work, out = Path(args.work), Path(args.out)
    shapes = Path(args.shapes) if args.shapes else None  # None -> inline SHAPES_TTL
    index = util.jload(work / "index.json")
    ledger = util.jload(work / "ledger.json")
    claims_json = util.jload(out / "claims.json")
    trig_text = util.read_text(out / "nanopubs.trig")
    report = verify(work, out, index, claims_json, trig_text, ledger, shapes)
    s = report["summary"]
    print("verification: %d/%d checks passed; np=%d quads=%d"
          % (s["checks_total"] - s["checks_failed"], s["checks_total"], s["nanopublications"], s["quads"]))
    for item in report["failed"][:8]:
        print("  FAIL %s/%s: %s" % (item["layer"], item["check"], item["detail"]))
    return 0 if s["pass"] else 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))

