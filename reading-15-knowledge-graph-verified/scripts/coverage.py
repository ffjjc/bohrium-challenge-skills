#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: vocabulary coverage matrix and minimal-evidence check.

Two questions a reviewer always asks about a knowledge graph, answered here in a
machine-checkable way instead of in prose:

1. **Did you miss a type, or was it simply absent from the material?**
   For every entity type and relation type declared in ``schema.json`` we report
   ``instantiated`` / ``mentioned_not_extracted`` / ``not_mentioned``. The middle
   state is found by probing the paragraph text with the same cue patterns the
   extractor uses, so "we found nothing" and "the paper says nothing" are
   distinguishable.

2. **Is each edge's evidence actually about that edge?**
   A quote that exists in the paragraph is necessary but not sufficient: for a
   relation ``A -p-> B`` the quote must also contain both endpoints. We report
   how many edges satisfy that minimal-span condition, and list the ones that do
   not, with the endpoint surface form that is missing.

Outputs ``coverage.json`` in the work directory. Read-only with respect to the
graph itself: this module never edits entities or relations.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

# cue probes: used only to tell "mentioned but not extracted" from "absent"
PROBES = {
    "paper": r"\b(this (paper|study|work)|we (report|present|propose)|herein)\b",
    "researcher": r"\b(et al\.|research(ers)?|authors?|group)\b",
    "research_question": r"\b(aim|goal|objective|to (investigate|explore|address)|question)\b",
    "method": r"\b(synthes(is|ized|ised)|prepar(ed|ation)|deposit(ed|ion)|anneal(ed|ing)|"
              r"hydrothermal|sol-?gel|calcination|train(ed|ing)|fine-?tun(ed|ing)|"
              r"encoder|classifier|regression|simulation)\b",
    "model": r"\b(model|framework|architecture|network|encoder|decoder|transformer)\b",
    "material": r"\b(TiO2|MoS2|g-C3N4|catalyst|photocatalyst|nanosheet|nanoparticle|"
                r"composite|dichalcogenide|oxide|sulfide)\b",
    "equipment": r"\b(lamp|reactor|XRD|XPS|TEM|SEM|spectrometer|diffractometer|"
                 r"potentiostat|furnace|autoclave|GPU|cluster)\b",
    "dataset": r"\b(dataset|data set|corpus|benchmark|test set|dev(elopment)? set|split)\b",
    "condition": r"\b(under|at|within)\s+\d|(\d+\s*(W|nm|°C|K|h|min|M|pH))\b",
    "metric": r"\b(rate|yield|efficiency|selectivity|accuracy|precision|recall|F1|"
              r"AUC|RMSE|activity|current density|band gap|surface area)\b",
    "result": r"\b(achiev(ed|es)|reach(ed|es)|show(ed|s)|improv(ed|es)|increas(ed|es)|"
              r"decreas(ed|es)|reduc(ed|es))\b",
    "concept": r"\b(mechanism|pathway|kinetics|synerg|hypothes(is|is)|principle|effect)\b",
    "uses": r"\b(us(es|ed|ing)|employ(s|ed)|appl(y|ied)|based on)\b",
    "part_of": r"\b(part of|component|consists? of|composed of|contain(s|ing))\b",
    "is_a": r"\b(is a|are a|classified as|belongs? to|type of|kind of)\b",
    "proposes": r"\b(we (propose|introduce|present)|this (paper|work) (proposes?|introduces?))\b",
    "compares": r"\b(compar(ed|ison)|versus|vs\.?|relative to)\b",
    "outperforms": r"\b(outperform(s|ed)?|surpass(es|ed)?|higher than|better than|superior to)\b",
    "reduces": r"\b(reduc(es|ed)|decreas(es|ed)|lower(s|ed)?|suppress(es|ed))\b",
    "affects": r"\b(affect(s|ed)?|influence(s|d)?|govern(s|ed)?|dominat(es|ed))\b",
    "validates": r"\b(confirm(s|ed)?|verif(y|ied)|validat(es|ed)|demonstrat(es|ed))\b",
    "depends_on": r"\b(depend(s|ed)? on|reli(es|ed) on|sensitive to|conditional on)\b",
    "supports": r"\b(support(s|ed)?|consistent with|agree(s|ment) with|corroborat(es|ed))\b",
    "contradicts": r"\b(contradict(s|ed)?|conflict(s|ed)? with|inconsistent with|"
                   r"disagree(s|ment) with)\b",
}


def _probe(text, key):
    import re
    rx = PROBES.get(key)
    return bool(rx and re.search(rx, text, re.I))


def _surface(ent):
    forms = [ent.get("canonical_name", "")] + list(ent.get("surface_forms") or [])
    return [f for f in forms if f]


def minimal_span(entities, relations):
    """For each edge, does its quote contain both endpoints?"""
    by_id = {e["id"]: e for e in entities}
    ok, bad = 0, []
    for r in relations:
        quote = " ".join((x.get("quote") or "") for x in r.get("evidence", []))
        low = quote.lower()
        missing = []
        for side in ("subject", "object"):
            ent = by_id.get(r.get(side))
            forms = _surface(ent) if ent else []
            if not any(f.lower() in low for f in forms):
                missing.append(f"{side}:{(forms[0] if forms else r.get(side))}")
        if missing:
            bad.append({"relation": r["id"], "missing": missing})
        else:
            ok += 1
    return {"edges": len(relations), "both_endpoints_in_quote": ok,
            "not_minimal": bad,
            "rate": round(ok / len(relations), 4) if relations else 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--schema", default=None)
    args = ap.parse_args()
    work = Path(args.work)
    schema_path = Path(args.schema) if args.schema else Path(__file__).resolve().parents[1] / "schema.json"

    schema = common.read_json(schema_path)
    ent_types = list((schema.get("entity_types") or {}).keys())
    rel_types = list((schema.get("relation_types") or {}).keys())

    entities = common.read_json(work / "entities.json").get("entities", [])
    relations = common.read_json(work / "relations.json").get("relations", [])
    paragraphs = common.read_json(work / "paragraphs.json").get("paragraphs", [])
    text = "\n".join(p.get("text", "") for p in paragraphs)

    ent_counts, rel_counts = {}, {}
    for e in entities:
        ent_counts[e.get("entity_type", "?")] = ent_counts.get(e.get("entity_type", "?"), 0) + 1
    for r in relations:
        rel_counts[r.get("predicate", "?")] = rel_counts.get(r.get("predicate", "?"), 0) + 1

    def classify(kinds, counts):
        rows = []
        for k in kinds:
            n = counts.get(k, 0)
            if n:
                state, note = "instantiated", f"{n} 实例"
            elif _probe(text, k):
                state, note = "mentioned_not_extracted", "正文命中该类型的线索词但未抽出实例"
            else:
                state, note = "not_mentioned", "正文未出现该类型的线索词"
            rows.append({"kind": k, "count": n, "state": state, "note": note})
        return rows

    ent_rows = classify(ent_types, ent_counts)
    rel_rows = classify(rel_types, rel_counts)
    span = minimal_span(entities, relations)

    coverage = {
        "entity_types": {"total": len(ent_rows),
                         "instantiated": sum(1 for r in ent_rows if r["count"]),
                         "rows": ent_rows},
        "relation_types": {"total": len(rel_rows),
                           "instantiated": sum(1 for r in rel_rows if r["count"]),
                           "rows": rel_rows},
        "minimal_evidence": span,
        "papers": sorted({p.get("source_id") for p in paragraphs if p.get("source_id")}),
    }
    common.write_json(coverage, work / "coverage.json")

    print(f"coverage: entity types {coverage['entity_types']['instantiated']}/{len(ent_rows)}, "
          f"relation types {coverage['relation_types']['instantiated']}/{len(rel_rows)}, "
          f"minimal evidence {span['both_endpoints_in_quote']}/{span['edges']}")
    gaps = [r["kind"] for r in ent_rows + rel_rows if r["state"] == "mentioned_not_extracted"]
    if gaps:
        print(f"mentioned but not extracted: {gaps}")


if __name__ == "__main__":
    main()
