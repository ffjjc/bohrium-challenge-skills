#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 6 (deterministic half): qualifier extraction (innovation B).

Reads each relation's verbatim evidence sentence and fills the qualifier slots
that the sentence actually states: metric, value+unit, comparison target,
experimental conditions, negation, modality, statistical significance and
correlation-vs-causation. Anything the sentence does not state is left empty and
recorded in uncertainty_items.json — never inferred, never borrowed across papers.

Usage:
  python qualify.py --work /app/work
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

NUM_UNIT = re.compile(
    r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*"
    r"(%|wt%|at%|umol|mmol|mol|\u03bcmol|\u00b5mol|mg|g|kg|mL|ml|L|h|min|s|ms|"
    r"nm|um|\u03bcm|mm|cm|m|eV|meV|K|\u00b0C|C|MPa|GPa|Pa|bar|atm|V|mV|mA|A|"
    r"W|kW|mW|Hz|kHz|MHz|ppm|ppb|M|mM|\u03bcM|\u00b5M|rpm|times|fold)"
    r"((?:\s*(?:g-1|h-1|cm-2|m-2|m2|g-2|l-1|cm-3|mol-1|s-1)\b)*)"
    r"(?![\w])", re.I)

METRIC_HEADS = (
    "rate", "efficiency", "yield", "activity", "selectivity", "conversion",
    "current density", "onset potential", "overpotential", "quantum yield",
    "surface area", "band gap", "stability", "conductivity", "capacitance",
    "accuracy", "precision", "recall", "f1", "auc", "rmse", "mae",
    "sensitivity", "specificity", "throughput", "latency", "performance",
)

UNIT_NORMALIZE = {"\u03bcmol": "umol", "\u00b5mol": "umol", "\u03bcm": "um",
                  "\u00b5m": "um", "\u03bcM": "uM", "\u00b5M": "uM"}

# metric name right before the first number, e.g. "rate of 1200 umol ..."
METRIC_BEFORE = re.compile(
    r"([A-Za-z][A-Za-z\-]*(?:\s+[A-Za-z][A-Za-z\-]*){0,2})\s*"
    r"(?:of|was|were|reached|achiev\w*|at|to|=|:)?\s*$", re.I)

COND_PATTERNS = [
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:W|kW|mW)\s+(?:[A-Za-z]+\s+)?lamp", re.I),
     "light source", "W"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:nm|um)\s+(?:cutoff\s+)?filter", re.I),
     "cutoff filter", "nm"),
    (re.compile(r"(?:lambda|wavelength)\s*[>=\u2265]\s*(\d+(?:\.\d+)?)\s*(nm)?", re.I),
     "wavelength", "nm"),
    (re.compile(r"(?:at|of|to)\s+(\d+(?:\.\d+)?)\s*(?:\u00b0C|C)\b"),
     "temperature", "\u00b0C"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:h|hours?)\b(?!\s*-)", re.I), "duration", "h"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:wt%|at%)", re.I), "loading", "wt%"),
    (re.compile(r"pH\s*(?:of|=|was)?\s*(\d+(?:\.\d+)?)", re.I), "pH", ""),
    (re.compile(r"(\d+(?:\.\d+)?)\s*M\b"), "concentration", "M"),
]

COMPARE_TARGET = re.compile(
    r"(?:higher|better|greater|superior)\s+than\s+(?:the\s+)?([A-Za-z0-9][\w\-/\. ]{2,40})", re.I)
COMPARE_TARGET2 = re.compile(
    r"(?:outperform\w*|compared\s+(?:with|to)|relative\s+to|versus)\s+(?:the\s+)?"
    r"([A-Za-z0-9][\w\-/\. ]{2,40})", re.I)
NEG = re.compile(r"\b(not|no|never|without|fail(s|ed)? to|lack(s|ed)?|"
                 r"neither|nor|cannot|does not|do not|did not)\b", re.I)
HEDGE = re.compile(r"\b(may|might|could|suggest(s|ed)?|appears?|seems?|likely|"
                   r"possibly|presumably)\b", re.I)
HYPOTH = re.compile(r"\b(we hypothesi[sz]e|it is (likely|possible) that|"
                    r"presumably|is expected to)\b", re.I)
SIG = re.compile(r"(p\s*[<>=]\s*0?\.\d+|\bn\.s\.|not significant|"
                 r"95%\s*confidence)", re.I)
CORREL = re.compile(r"\b(correlat\w*|associated with|consistent with)\b", re.I)
CAUSAL = re.compile(r"\b(attribute[ds]? to|due to|caused by|as a result of|"
                    r"leads? to|results? in|because of)\b", re.I)


def _norm_unit(u):
    return UNIT_NORMALIZE.get(u, u)


def _first_number(sent):
    m = NUM_UNIT.search(sent)
    if not m:
        return None, None, ""
    val = m.group(1)
    unit = _norm_unit(m.group(2))
    tail = re.sub(r"\s+", " ", (m.group(3) or "").strip())
    if tail:
        unit = f"{unit} {tail}"
    try:
        val = float(val) if "." in val else int(val)
    except ValueError:
        pass
    return val, unit, m.start()


def _metric_near(sent, num_start, fallback=""):
    """Metric name immediately before the first number, validated on a head word."""
    if num_start is None:
        return fallback
    prefix = sent[:num_start]
    m = METRIC_BEFORE.search(prefix)
    if not m:
        return fallback
    cand = m.group(1).strip()
    cand = re.sub(r"^(the|a|an|its|their|with|at|of|to|and|reached|achieved)\s+",
                  "", cand, flags=re.I).strip()
    low = cand.lower()
    if not any(low.endswith(h) for h in METRIC_HEADS):
        return fallback
    return cand if len(cand) >= 3 else fallback


def _conditions(sent):
    out = []
    for rx, var, unit in COND_PATTERNS:
        for m in rx.finditer(sent):
            out.append({"variable": var, "value": m.group(1), "unit": unit})
    # de-duplicate on (variable, value)
    seen, uniq = set(), []
    for c in out:
        k = (c["variable"], str(c["value"]))
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def _comparison_target(sent):
    for rx in (COMPARE_TARGET, COMPARE_TARGET2):
        m = rx.search(sent)
        if m:
            t = m.group(1).strip(" .,;:")
            t = re.split(r"\s+(?:under|at|in|with|by|for)\s+", t)[0]
            if 2 <= len(t) <= 40:
                return t
    return ""


def qualify_relation(rel, paragraphs_idx):
    """Fill one relation's qualifiers from its own evidence sentence."""
    q = rel.setdefault("qualifiers", {})
    for key, default in (("metric", ""), ("value", None), ("unit", ""),
                         ("condition", []), ("comparison_target", ""),
                         ("negation", False), ("modality", "reported"),
                         ("statistical_type", None), ("significance", None),
                         ("evidence_strength", "direct")):
        q.setdefault(key, default)

    missing = []
    for ev in rel.get("evidence", []) or []:
        key = (ev.get("source_id"), str(ev.get("paragraph_id")))
        sent = ev.get("quote", "") or paragraphs_idx.get(key, "")
        if not sent:
            continue

        val, unit, pos = _first_number(sent)
        conds = _conditions(sent)
        # a number that is itself a condition (300 W lamp) is not a result value
        cond_values = {str(c["value"]) for c in conds}
        if val is not None and str(val) in cond_values:
            val = None
        if val is not None and q.get("value") is None:
            q["value"], q["unit"] = val, unit
            if not q.get("metric"):
                q["metric"] = _metric_near(sent, pos)
        if q.get("value") is None:
            missing.append("value")

        if not q.get("condition"):
            if conds:
                q["condition"] = conds
            else:
                missing.append("condition")

        if not q.get("comparison_target"):
            ct = _comparison_target(sent)
            if ct:
                q["comparison_target"] = ct

        q["negation"] = bool(NEG.search(sent))
        if HYPOTH.search(sent):
            q["modality"] = "hypothesized"
        elif HEDGE.search(sent):
            q["modality"] = "hedged"
        elif ev.get("attribution") == "cited_transfer":
            q["modality"] = "transferred"
            q["evidence_strength"] = "transferred"

        sig = SIG.search(sent)
        if sig:
            q["significance"] = sig.group(0)

        if rel.get("predicate") in ("correlates",):
            q["statistical_type"] = "correlational"
        elif rel.get("predicate") in ("affects", "reduces"):
            q["statistical_type"] = "causal" if CAUSAL.search(sent) else "comparative"
        elif rel.get("predicate") in ("outperforms", "compares"):
            q["statistical_type"] = "comparative"
        elif CORREL.search(sent) and rel.get("predicate") == "reports":
            q["statistical_type"] = "statistical"
        break

    rel["qualifiers"] = q
    return missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    work = Path(args.work)

    paragraphs = common.read_json(work / "paragraphs.json").get("paragraphs", [])
    idx = {(p.get("source_id"), str(p.get("paragraph_id"))): p.get("text", "")
           for p in paragraphs}
    rels = common.read_json(work / "relations.json").get("relations", [])

    uncertainty = []
    filled = 0
    for rel in rels:
        missing = qualify_relation(rel, idx)
        q = rel["qualifiers"]
        if q.get("value") is not None or q.get("condition"):
            filled += 1
        for field in dict.fromkeys(missing):
            uncertainty.append({"kind": "qualifier_unreported",
                                "relation_id": rel.get("id"), "field": field})

    common.write_json({"relations": rels}, work / "relations.json")
    common.write_json({"items": uncertainty}, work / "uncertainty_items.json")
    print(f"qualified {len(rels)} relations ({filled} with a value or condition); "
          f"{len(uncertainty)} unreported slots recorded")


if __name__ == "__main__":
    main()
