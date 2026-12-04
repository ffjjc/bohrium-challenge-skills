#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module: sentence frames — the primary representation of this Skill.

Unlike an entity table, a frame keeps the sentence's own structure:

    {sentence_id, source_id, paragraph_id, quote,
     subject, predicate, object,            # core slots (entity ids)
     measure: {metric, value, unit},        # the number the sentence reports
     conditions: [{variable, value, unit}], # what that number was measured under
     contrast: {target, direction},         # what it was compared against
     polarity, modality, strength}          # how strongly it is asserted

Everything downstream is a projection of frames:

- the graph view (nodes/edges) is produced by projecting frames,
- the claim lattice ranks frames by evidential strength and groups them by
  (subject-head, predicate, object-head) so contradictions line up,
- the answering layer answers a question only from frames that carry evidence.

A frame is emitted only when a cue verb sits between two entity mentions in the
same clause, so "co-occurrence" is never promoted to a relation.
"""
import re

CUE_GROUPS = [
    ("outperforms", r"\b(outperform\w*|surpass\w*|exceed\w*|higher than|better than|superior to)"),
    ("reduces", r"\b(reduc\w+|decreas\w+|lower\w*|suppress\w*|inhibit\w+)"),
    ("increases", r"\b(increas\w+|enhanc\w+|improv\w+|boost\w*|promot\w+)"),
    ("uses", r"\b(us(e|es|ed|ing)|employ\w*|appl(y|ies|ied)|based on|utili[sz]\w+)"),
    ("prepares", r"\b(synthesi[sz]\w+|prepar\w+|deposit\w+|anneal\w+|calcine\w+|grown|fabricat\w+)"),
    ("validates", r"\b(confirm\w*|verif\w+|validat\w+|demonstrat\w+|indicat\w+|reveal\w+)"),
    ("supports", r"\b(support\w*|consistent with|corroborat\w+|agree\w* with)"),
    ("contradicts", r"\b(contradict\w*|conflict\w* with|inconsistent with|disagree\w* with)"),
    ("depends_on", r"\b(depend\w* on|reli\w+ on|sensitive to|determined by)"),
    ("affects", r"\b(affect\w*|influenc\w+|govern\w*|dominat\w+)"),
    ("is_a", r"\b(is an?|are an?|classified as|belongs? to|type of|kind of|class of)"),
    ("part_of", r"\b(part of|component of|consists? of|composed of|contain\w*)"),
    ("compares", r"\b(compar\w+|versus|vs\.?|relative to|than)"),
    ("proposes", r"\b(we (propose|introduce|present|develop)|this (paper|work|study) (proposes?|introduces?))"),
]

MEASURE_RX = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>%|umol\s*g-1\s*h-1|mmol\s*g-1\s*h-1|mol\s*g-1\s*h-1|"
    r"mA\s*cm-2|mV|nm|°C|K|h|min|s|mL|mg|g|L|M|pH|F1|points?)?", re.I)

COND_RX = re.compile(
    r"(?:(?P<var1>\d+(?:\.\d+)?)\s*(?P<unit1>W|nm|°C|K|h|min|M|mV)\s*(?:[a-zA-Z-]+\s*){0,3}"
    r"(?P<var2>light|irradiation|lamp|filter|temperature|pH|potential|time|atmosphere)\b)"
    r"|(?:under\s+(?:a|an)?\s*(?P<cond_txt>[^,;.]{3,60}))", re.I)

METRIC_HEADS = ("rate", "yield", "efficiency", "selectivity", "conversion", "activity",
                "f1", "accuracy", "precision", "recall", "auc", "score", "current density",
                "overpotential", "band gap", "surface area", "stability")

NEG_RX = re.compile(r"\b(not|did not|does not|no longer|failed to|rather than|without)\b", re.I)
HEDGE_RX = re.compile(r"\b(may|might|could|suggest\w*|appear\w*|likely|probably|indicate\w*)\b", re.I)


def split_sentences(text):
    parts = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) >= 15]


def split_clauses(sent):
    """Comma/semicolon splitting, but keep 'than'-clauses attached to comparisons."""
    rough = re.split(r"(?:,|;|，|；)\s*(?=(?:which|whereas|while|but|however|and|although)\b)|\s*;\s*", sent)
    return [c.strip() for c in rough if c.strip()]


def spans(sent, names):
    """All (start, end, name) occurrences of the given surface names, longest first."""
    out = []
    low = sent.lower()
    for name in sorted(set(n for n in names if n and len(n) >= 2), key=len, reverse=True):
        start = 0
        nlow = name.lower()
        while True:
            i = low.find(nlow, start)
            if i < 0:
                break
            if not any(s <= i < e for s, e, _ in out):  # keep non-overlapping
                out.append((i, i + len(nlow), name))
            start = i + len(nlow)
    return sorted(out)


def _cue(sent):
    for pred, rx in CUE_GROUPS:
        m = re.search(rx, sent, re.I)
        if m:
            return pred, m
    return None, None


def _conditions(sent):
    conds = []
    for m in COND_RX.finditer(sent):
        if m.group("var1"):
            conds.append({"variable": (m.group("var2") or "").lower(),
                          "value": m.group("var1"), "unit": m.group("unit1"),
                          "text": m.group(0).strip()})
        elif m.group("cond_txt"):
            conds.append({"variable": "stated condition", "value": None, "unit": None,
                          "text": m.group("cond_txt").strip()})
    return conds


RESULT_UNITS = ("umol g-1 h-1", "mmol g-1 h-1", "mol g-1 h-1", "%", "ma cm-2", "mv",
                "f1", "points", "h-1")

# a digit glued to a letter is a formula subscript (TiO2, MoS2, C3N4), not a value
FORMULA_TAIL = re.compile(r"[A-Za-z]$")


def _measure(sent, conditions):
    """The reported number, excluding formula digits, conditions and durations."""
    cond_values = {str(c.get("value")) for c in conditions if c.get("value")}
    best = None
    for m in MEASURE_RX.finditer(sent):
        value, unit = m.group("value"), (m.group("unit") or "").strip()
        before = sent[max(0, m.start() - 12):m.start()]
        after = sent[m.end():m.end() + 2]
        if FORMULA_TAIL.search(before):        # "TiO2", "MoS2", "g-C3N4"
            continue
        if after[:1].isalpha() and not unit:   # "2 h", "3 samples"
            continue
        if value in cond_values:
            continue
        ul = unit.lower()
        if ul in ("w", "k", "nm", "°c", "mv", "m", "ph"):
            continue                            # instrument setting, not a result
        window = sent[max(0, m.start() - 70):m.start()].lower()
        metric = next((h for h in METRIC_HEADS if h in window), "")
        looks_like_result = (not unit) or any(u in ul for u in RESULT_UNITS)
        if not metric and not looks_like_result:
            continue
        if ul in ("h", "min", "s") and metric not in ("time", "stability"):
            continue                            # duration belongs to conditions
        best = {"metric": metric, "value": value,
                "unit": re.sub(r"\s+", " ", unit) if unit else ""}
        if unit:
            break
    return best


def build_frames(paragraphs, entities):
    """Return frames; each frame needs two entity spans and a cue verb between them."""
    by_id = {e["id"]: e for e in entities}
    names = {}
    for e in entities:
        for f in [e.get("canonical_name", "")] + list(e.get("surface_forms") or []):
            if f:
                names[f] = e["id"]
    frames = []
    for p in paragraphs:
        for sent in split_sentences(p.get("text", "")):
            for clause in split_clauses(sent):
                occ = spans(clause, names.keys())
                if len(occ) < 2:
                    continue
                pred, m = _cue(clause)
                if not m:
                    continue
                left = [o for o in occ if o[1] <= m.start()]
                right = [o for o in occ if o[0] >= m.end()]
                if not left or not right:
                    continue
                # an object dragged in from a later clause is not this frame's object
                if right[0][0] - m.end() > 80:
                    continue
                subj, obj = names[left[0][2]], names[right[0][2]]
                if subj == obj:
                    continue
                conds = _conditions(clause)
                measure = _measure(clause, conds)
                contrast = ""
                tm = re.search(r"(?:than|versus|vs\.?|relative to)\s+([^,;.]{2,40})", clause, re.I)
                if tm:
                    contrast = tm.group(1).strip()
                neg = bool(NEG_RX.search(clause))
                if measure and measure.get("value") and (measure.get("metric")
                                                         or measure.get("unit")):
                    strength = "quantified"
                elif pred in ("outperforms", "reduces", "increases", "compares"):
                    strength = "comparative"
                else:
                    strength = "qualitative"
                frames.append({
                    "id": f"f{len(frames) + 1}",
                    "source_id": p["source_id"], "paragraph_id": p["paragraph_id"],
                    "quote": clause.strip()[:300],
                    "subject": subj, "predicate": pred, "object": obj,
                    "measure": measure or {}, "conditions": conds,
                    "contrast": contrast,
                    "polarity": "negative" if neg else "positive",
                    "modality": "hedged" if HEDGE_RX.search(clause) else "asserted",
                    "strength": strength,
                    "subject_name": by_id.get(subj, {}).get("canonical_name", subj),
                    "object_name": by_id.get(obj, {}).get("canonical_name", obj),
                })
    return frames
