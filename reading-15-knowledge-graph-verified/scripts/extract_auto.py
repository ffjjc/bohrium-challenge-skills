#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 3/5 (deterministic half): precision-first candidate extraction.

Why this exists: an LLM-only workflow returns a thin or empty graph when the
harness budget is tight. This module produces a *complete, verbatim-evidenced*
candidate graph with no model call, so the pipeline always has an auditable
baseline. The LLM then refines it via prompts/extract_entities.md and
prompts/extract_relations.md (recall + adjudication pass).

Design rules that keep precision acceptable without a model:
  * units/numbers are never entities (they belong to qualifiers);
  * multi-word terms may not span function words or verbs
    ("TiO2 nanoparticles modified with a platinum" is rejected);
  * an abbreviation is a *surface form* of its definition, not a new entity;
  * a relation needs an entity before the cue verb and an entity after it, so
    subject/object direction follows the syntax instead of mere co-occurrence.

Every quote written here is an exact substring of its paragraph, so
verify_evidence.py passes with miss=0 by construction.

Usage:
  python extract_auto.py --work /app/work [--max-entities N] [--max-relations N] [--overwrite]
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

# ---------------------------------------------------------------- stop words
STOP = set("""
a an the this that these those we our us it its they their he she his her
and or but if then than as at by for from in into of on onto to with without
is are was were be been being has have had do does did can could may might
will would should must not no nor so such also both each other more most
much many some any all one two three four five first second third new
figure fig table ref section eq equation supplementary data results result
methods method introduction abstract conclusion discussion background here
there study work paper article report show shows shown found find using used
use however therefore thus moreover furthermore finally overall respectively
""".split())

FUNC = set("""
with without using used via by of and to in on for from that which than as at
or into onto over under between among through during after before while when
where who whom whose whether because although though since then thus
""".split())

VERBISH = set("""
modified prepared synthesized achieved reported confirmed tested loaded showed
shows shown obtained performed measured characterized probed treated coated
deposited grown annealed calcined dispersed supported exhibited exhibits
indicate indicated suggest suggested reveal revealed remain remained
use uses using used reduced reduces increased increases improved improves
removed removing introduced presented proposed trained evaluated reached
reaching limited resolved propagated initialized linked indicating showing
""".split())

UNIT_TOKENS = set("""
% wt% at% umol mmol mol umol mg g kg ml l h min s ms nm um mm cm m ev mev k
°c c mpa gpa pa bar atm v mv ma a w kw mw hz khz mhz ppm ppb m mm um rpm
g-1 h-1 m2 m-2 l-1 cm-2 times fold a.u
""".split())

# ---------------------------------------------------------------- lexicons
MATERIAL_HINT = re.compile(
    r"(tio2|moo3|mos2|zno|sno2|wo3|fe2o3|c3n4|graphene|perovskite|"
    r"quantum dot|nanoparticle|nanosheet|nanowire|nanorod|film|powder|"
    r"catalyst|photocatalyst|electrode|membrane|alloy|oxide|sulfide|nitride|"
    r"composite|heterojunction|dopant|cocatalyst|co-catalyst|substrate|"
    r"srtio3|batio3|cds|zns|cu2o|zeolite|polymer|hydrogel|platinum|"
    r"titanium|molybdenum|gold|silver|copper|nickel|cobalt)", re.I)

METHOD_HINT = re.compile(
    r"(synthesis|preparation|deposition|annealing|calcination|hydrothermal|"
    r"sol-?gel|precipitation|impregnation|photodeposition|electrodeposition|"
    r"spin-?coating|sputtering|etching|pyrolysis|reflux|centrifugation|"
    r"filtration|drying|grinding|characteri[sz]ation|spectroscopy|"
    r"diffraction|microscopy|chromatography|titration|assay|simulation|"
    r"regression|classifier|clustering|"
    # generic computational-method vocabulary (domain independent)
    r"encoder|decoder|network|neural network|attention|self-attention|"
    r"transformer|embedding|pretraining|pre-training|fine-tuning|"
    r"training|inference|tokeni[sz]ation|normalization|initialization|"
    r"optimization|augmentation|ensemble|baseline|ablation|"
    r"resolution|linkage|propagation|pooling|objective|loss function|"
    r"feature extraction|preprocessing|postprocessing)", re.I)

DATASET_HINT = re.compile(
    r"(dataset|data set|corpus|benchmark|test set|development set|dev set|"
    r"training set|validation set|split|annotation)", re.I)

EQUIP_HINT = re.compile(
    r"(xrd|xps|tem|sem|afm|ftir|uv-vis|nmr|raman|bet|photoluminescence|"
    r"lamp|reactor|diffractometer|spectrometer|microscope|centrifuge|"
    r"potentiostat|autoclave|furnace|chromatograph|gpu|tpu|cpu|cluster)", re.I)

METRIC_HINT = re.compile(
    r"(rate|yield|efficiency|selectivity|conversion|accuracy|precision|recall|"
    r"f1|f-1|auc|roc|rmse|mae|mape|r2|r-squared|bleu|rouge|meteor|perplexity|"
    r"sensitivity|specificity|activity|current density|"
    r"onset potential|overpotential|quantum yield|surface area|band gap|"
    r"stability|conductivity|capacitance|throughput|latency|score)", re.I)

COND_HINT = re.compile(
    r"(temperature|pressure|ph value|humidity|atmosphere|flow rate|"
    r"irradiance|light intensity|wavelength|dose|duration|voltage|"
    r"current|power|speed|molarity|cutoff filter)", re.I)

CONCEPT_HINT = re.compile(
    r"(mechanism|pathway|kinetics|thermodynamics|recombination|charge transfer|"
    r"band structure|band alignment|adsorption|desorption|photocatalysis|"
    r"electrocatalysis|correlation|causality|synergy|degradation|oxidation|"
    r"reduction|hydrolysis|crystal phase|phase)", re.I)

TASK_HINT = re.compile(
    r"(hydrogen evolution|oxygen evolution|co2 reduction|water splitting|"
    r"photocatalytic|electrocatalytic|catalytic (reduction|oxidation)|"
    r"evolution reaction|degradation of|sensing|detection of)", re.I)

NUM_UNIT = re.compile(
    r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*"
    r"(%|wt%|at%|umol|mmol|mol|\u03bcmol|\u00b5mol|mg|g|kg|mL|ml|L|h|min|s|ms|"
    r"nm|um|\u03bcm|mm|cm|m|eV|meV|K|\u00b0C|C|MPa|GPa|Pa|bar|atm|V|mV|mA|A|"
    r"W|kW|mW|Hz|kHz|MHz|ppm|ppb|M|mM|\u03bcM|\u00b5M|rpm|m2 g-1|m2/g|g-1|h-1|"
    r"mol L-1|mg L-1|mA cm-2|mW cm-2|L m-2 h-1|times|fold)"
    r"(?![\w])", re.I)

ABBREV_DEF = re.compile(
    r"([A-Za-z][A-Za-z0-9\-\u03bc\u00b5]+(?:\s+[A-Za-z0-9\-\u03bc\u00b5]+){0,6})\s*"
    r"\(([A-Z][A-Za-z0-9\-]{1,11})\)")

SENT_SPLIT = re.compile(r"[^.!?]*[.!?]|[^.!?]+$")
TOKEN_RE = re.compile(r"[A-Za-z\u03bc\u00b5][A-Za-z0-9\-\u03bc\u00b5\./]*")

# "X is a <predicate nominal>" — the nominal is often a taxonym worth a node
NOMINAL_REJECT = {"promising", "various", "several", "many", "important",
                  "useful", "effective", "efficient", "good", "high", "low",
                  "widely", "commonly", "typically", "general", "comparison",
                  "contrast", "addition", "similar", "different", "identical",
                  "respective", "overall", "recent", "previous"}
# modifiers that must not be glued onto a head noun during left expansion
BLOCK_MOD = NOMINAL_REJECT | {"the", "this", "these", "those", "its", "their"}

IS_A_NOMINAL = re.compile(
    r"\b(?:is|are)\s+(?:a|an|the)?\s*"
    r"((?:[a-z][a-z\-]{2,}\s+){1,3}[a-z][a-z\-]{3,})\b")

PASSIVE = re.compile(r"\b(is|are|was|were|been|being)\s+(\w+ed|\w+en)\b", re.I)

# ------------------------------------------------------- relation cues
REL_CUES = [
    (re.compile(r"\boutperform(s|ed|ing)?\b|\bhigher than\b|\bbetter than\b|"
                r"\bsuperior to\b|\bexceed(s|ed|ing)?\b|\bgreater than\b"), "outperforms"),
    (re.compile(r"\bcompar(e|es|ed|ing|ison)\b|\bversus\b|\bvs\.?\b|"
                r"\brelative to\b"), "compares"),
    (re.compile(r"\breduc(e|es|ed|ing)\b|\bdecreas(e|es|ed|ing)\b|"
                r"\bsuppress(es|ed|ing)?\b|\binhibit(s|ed|ing)?\b"), "reduces"),
    (re.compile(r"\bincreas(e|es|ed|ing)\b|\benhanc(e|es|ed|ing)\b|"
                r"\bimprov(e|es|ed|ing)\b|\bpromot(e|es|ed|ing)\b"), "affects"),
    (re.compile(r"\bcorrelat(e|es|ed|ing)\b|\bassociat(e|ed|es|ion)\b|"
                r"\bconsistent with\b"), "correlates"),
    (re.compile(r"\bdepend(s|ed|ing)?\s+on\b|\brelies? on\b"), "depends_on"),
    (re.compile(r"\bsupport(s|ed|ing)?\b|\bconfirm(s|ed|ing)?\b|"
                r"\bdemonstrat(e|es|ed|ing)\b|\bverif(y|ies|ied)\b"), "supports"),
    (re.compile(r"\bcontradict(s|ed|ing)?\b|\bconflict(s|ed)?\b|"
                r"\binconsistent with\b"), "contradicts"),
    (re.compile(r"\bconsist(s|ed|ing)?\s+of\b|\bcompos(e|ed|es)\s+of\b|"
                r"\bcompris(e|es|ed)\b|\bcomposed of\b"), "part_of"),
    (re.compile(r"\bis an?\b|\bare\b\s*(layered|typical|common)"), "is_a"),
    (re.compile(r"\bused (for|to|as)\b|\bemploy(s|ed|ing)?\b|"
                r"\butiliz(e|es|ed|ing)\b|\bwas used\b|\bwere used\b"), "uses"),
    (re.compile(r"\bmeasure(s|d)?\b|\bevaluat(e|es|ed|ing)\b|"
                r"\bassess(es|ed|ing)?\b|\bcharacteriz(e|es|ed)\b"), "evaluates"),
    (re.compile(r"\breport(s|ed|ing)?\b|\bachiev(e|es|ed)\b|\breach(es|ed)?\b|"
                r"\bexhibit(s|ed)?\b"), "reports"),
    (re.compile(r"\bpropos(e|es|ed|ing)\b|\bintroduc(e|es|ed|ing)\b"), "proposes"),
]

NEG_CUES = re.compile(r"\b(not|no|never|without|fail(s|ed)? to|lack(s|ed)?|"
                      r"neither|nor|cannot|does not|do not|did not)\b", re.I)
HEDGE_CUES = re.compile(r"\b(may|might|could|suggest(s|ed)?|appears?|seems?|"
                        r"likely|possibly|presumably)\b", re.I)
SIG_CUES = re.compile(r"\b(p\s*[<>=]\s*0?\.\d+|n\.s\.|not significant|"
                      r"95%\s*confidence)")

UNIT_NORMALIZE = {"\u03bcmol": "umol", "\u00b5mol": "umol",
                  "\u03bcm": "um", "\u00b5m": "um", "\u03bcM": "uM", "\u00b5M": "uM"}


def sentences(text):
    """Exact substrings of `text`, sentence-sized."""
    out = []
    for m in SENT_SPLIT.finditer(text or ""):
        s = m.group(0)
        if s.strip():
            out.append(s)
    return out


def _norm_unit(u):
    return UNIT_NORMALIZE.get(u, u)


def _is_unit_like(tok):
    t = tok.lower().strip(".,;:()")
    if t in UNIT_TOKENS:
        return True
    if re.fullmatch(r"[\d.\-+%/]+", t):
        return True
    # scientific notation fragments ("3e-5" -> "e-5") and unit exponents
    if re.fullmatch(r"[a-z]?-\d+", t) or re.fullmatch(r"\d+e", t):
        return True
    if re.fullmatch(r"[a-z]\d", t) and t not in ("f1", "r2", "p5"):
        return True
    return False


def _clean(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    s = re.sub(r"^[\-\u2013\u2014\s,;:]+", "", s)
    s = re.sub(r"[\s,;:]+$", "", s)
    return s.strip()


def _phrase_ok(phrase):
    if not phrase or len(phrase) < 2 or len(phrase) > 60:
        return False
    toks = [_clean(t) for t in phrase.split()]
    toks = [t for t in toks if t]
    if not toks or len(toks) > 5:
        return False
    low = [t.lower().strip(".,;:()") for t in toks]
    if all(t in STOP or t in FUNC for t in low):
        return False
    if any(t in VERBISH for t in low):
        return False                      # "... nanoparticles modified with ..."
    if any(t in FUNC for t in low):       # function word inside a term
        return False
    if all(_is_unit_like(t) for t in low):
        return False                      # "g-1 h-1"
    if not re.search(r"[A-Za-z]", phrase):
        return False
    # formulas such as "C3N4" or "g-C3N4" alternate letters and digits, so the
    # letter run may be a single character; require only real content length
    if len(re.sub(r"[^A-Za-z0-9]", "", phrase)) < 2:
        return False
    # a lone lowercase adjective is not a scientific object
    if len(toks) == 1 and low[0] in ("few", "layer", "layered", "high", "low",
                                     "various", "different", "similar", "such"):
        return False
    return True


def _infer_type(phrase):
    p = phrase.lower()
    if TASK_HINT.search(p):
        return "research_question"
    if EQUIP_HINT.search(p) and not MATERIAL_HINT.search(p):
        return "equipment"
    if METRIC_HINT.search(p) and not MATERIAL_HINT.search(p):
        return "metric"
    if COND_HINT.search(p) and not MATERIAL_HINT.search(p):
        return "condition"
    if MATERIAL_HINT.search(p) or re.search(r"[a-z]\d", p):
        return "material"
    if METHOD_HINT.search(p) and not MATERIAL_HINT.search(p):
        return "method"
    if CONCEPT_HINT.search(p):
        return "concept"
    if re.search(r"(ate|ide|ite|ium)$", p) and len(p) > 4:
        return "material"
    return "other"


HINT_PASSES = [
    ("research_question", TASK_HINT),
    ("dataset", DATASET_HINT),
    ("equipment", EQUIP_HINT),
    ("metric", METRIC_HINT),
    ("condition", COND_HINT),
    ("method", METHOD_HINT),
    ("concept", CONCEPT_HINT),
    ("material", MATERIAL_HINT),
]

DESCRIPTOR = re.compile(r"^[a-z][a-z\-]{2,}$")
# only adjectives / physical-state modifiers may extend a head noun leftwards
DESC_SUFFIX = re.compile(r"(al|ic|ous|ary|ive|ular|onic|etic|itic|eric)$")
DESC_WHITELIST = {
    "few", "layer", "layered", "few-layer", "anatase", "rutile", "brookite",
    "commercial", "transition", "metal", "metal-oxide", "bulk", "single",
    "single-layer", "multi", "multilayer", "nanostructured", "doped", "pure",
    "apparent", "quantum", "hydrogen", "oxygen", "specific", "total",
}
GENERIC_HEADS = {
    "rate", "efficiency", "yield", "activity", "performance", "method",
    "sample", "material", "catalyst", "photocatalyst", "nanoparticle",
    "nanoparticles", "nanosheet", "nanosheets", "film", "powder", "phase",
    "surface", "structure", "property", "result", "process", "reaction",
    "training", "ablation", "evaluation", "inference", "benchmark",
    "baseline", "encoder", "attention", "dataset", "optimization",
}
# nouns that legitimately modify a head noun inside a term
NOUN_EXPAND = {
    "evolution", "reduction", "oxidation", "degradation", "conversion",
    "transfer", "storage", "splitting", "generation", "production",
    "current", "onset", "band", "charge", "surface", "crystal", "phase",
    "light", "cutoff", "flow", "cell", "device", "carrier", "electron",
    "hole", "proton", "ion", "mass", "energy", "power", "quantum",
}
ELEMENT_MATERIALS = {
    "titanium", "platinum", "gold", "silver", "copper", "nickel", "cobalt",
    "molybdenum", "sulfur", "oxygen", "hydrogen", "nitrogen", "carbon", "iron",
    "zinc", "tin", "bismuth", "tungsten", "silicon", "palladium", "ruthenium",
}


def _hint_phrases(sent, masked=None):
    """Phrases anchored on a category word, expanded left over adjectives only.

    Catches lowercase technical terms the capitalisation passes cannot see,
    e.g. "hydrothermal synthesis", "hydrogen evolution rate", "cutoff filter".
    """
    toks = list(TOKEN_RE.finditer(sent))
    out = []
    for i, t in enumerate(toks):
        if masked and masked[t.start()]:
            continue
        w = t.group(0).lower()
        if w in STOP or w in FUNC or w in VERBISH:
            continue
        etype = None
        for name, rx in HINT_PASSES:
            if rx.fullmatch(w):
                etype = name
                break
        if not etype:
            continue
        start = i
        while start - 1 >= 0 and (i - start) < 2:
            prev = toks[start - 1].group(0)
            pl = prev.lower()
            if masked and masked[toks[start - 1].start()]:
                break
            if (pl in STOP or pl in FUNC or pl in VERBISH or _is_unit_like(prev)
                    or not DESCRIPTOR.match(prev)):
                break
            if (pl not in DESC_WHITELIST and pl not in NOUN_EXPAND
                    and not DESC_SUFFIX.search(pl)
                    and not (len(pl) >= 4 and pl not in BLOCK_MOD)):
                break
            start -= 1
        end = i
        # task anchors are adjectives ("photocatalytic") -> extend rightwards
        if etype == "research_question":
            while end + 1 < len(toks) and (end - i) < 2:
                nxt = toks[end + 1].group(0)
                nl = nxt.lower()
                if masked and masked[toks[end + 1].start()]:
                    break
                if (nl in STOP or nl in FUNC or nl in VERBISH or _is_unit_like(nxt)
                        or not DESCRIPTOR.match(nxt)):
                    break
                if (nl not in DESC_WHITELIST and nl not in NOUN_EXPAND
                        and not DESC_SUFFIX.search(nl)):
                    break
                end += 1
        phrase = " ".join(t.group(0) for t in toks[start:end + 1])
        if _phrase_ok(phrase):
            out.append((_clean(phrase), [], etype, phrase))
    return out


def _single_token_ok(tok):
    """A one-word entity must be a formula, an acronym, a named system, or an element."""
    t = tok.strip(".,;:()")
    if re.search(r"\d", t):
        return True
    if len(t) >= 2 and t.isupper():
        return True
    # CamelCase inside a sentence: SciERC, DocRED, BiLSTM, GloVe, SciBERT, AdamW
    if len(t) >= 3 and sum(1 for c in t[1:] if c.isupper()) >= 1 and t[0].isupper():
        return True
    return t.lower() in ELEMENT_MATERIALS


def candidate_phrases(sent):
    """(canonical, extras, forced_type_or_None, raw_span) candidates in a sentence."""
    cands = []
    masked = [False] * len(sent)

    # 1) abbreviation definitions: "Full Name (ABBR)" -> abbr is a surface form
    for m in ABBREV_DEF.finditer(sent):
        full, abbr = _clean(m.group(1)), _clean(m.group(2))
        toks = full.split()
        while toks and toks[0].lower() in STOP:
            toks = toks[1:]
        full = " ".join(toks)
        if _phrase_ok(full):
            cands.append((full, [abbr] if abbr else [], None, m.group(0)))
        for i in range(m.start(), m.end()):
            masked[i] = True

    # 2) category-anchored lowercase phrases (mask-aware)
    for canonical, extras, etype, raw in _hint_phrases(sent, masked):
        cands.append((canonical, extras, etype, raw))

    # 4) predicate nominals of "is/are": "MoS2 is a layered transition metal
    #    dichalcogenide" -> taxonym node, so is_a has a real object
    for m in IS_A_NOMINAL.finditer(sent):
        nominal = _clean(m.group(1))
        toks = nominal.split()
        if not (2 <= len(toks) <= 4):
            continue
        if any(t.lower() in GENERIC_HEADS or t.lower() in FUNC or t.lower() in VERBISH
               or t.lower() in NOMINAL_REJECT for t in toks):
            continue
        if not any(len(t) >= 6 for t in toks):
            continue
        if _phrase_ok(nominal):
            cands.append((nominal, [], "concept", nominal))

    # 3) formula / capitalised token runs (TiO2, MoS2, Degussa P25, Few-layer MoS2)
    toks = list(TOKEN_RE.finditer(sent))
    run = []

    def flush():
        if not run:
            return
        if len(run) <= 3:
            phrase = " ".join(t.group(0) for t in run)
            if _phrase_ok(phrase):
                cands.append((_clean(phrase), [], None, phrase))
        run.clear()

    for t in toks:
        if masked[t.start()]:
            flush()
            continue
        w = t.group(0)
        prev = sent[t.start() - 1] if t.start() >= 1 else "."
        at_start = prev in ".!?\n" or prev == ""
        has_digit = bool(re.search(r"\d", w))
        is_acronym = len(w) >= 2 and w.isupper() and w.isalpha()
        is_cap = w[0].isupper() and not at_start
        low = w.lower().strip(".,;:()")
        if low in STOP or low in FUNC or _is_unit_like(w):
            flush()
            continue
        if has_digit or is_acronym or is_cap:
            run.append(t)
        else:
            flush()
    flush()
    return cands


def _prune_substrings(names):
    """Drop a phrase that mostly repeats a shorter kept phrase.

    "TiO2 Degussa P25" is dropped once "Degussa P25" is kept; "P25 TiO2" is
    dropped once "TiO2" is kept. Keeps the more atomic term.
    """
    kept = []
    for name in sorted(set(names), key=lambda s: (-len(s), s)):
        low = name.lower()
        redundant = False
        for k in kept:
            kl = k.lower()
            if kl and kl != low and kl in low and (len(low) - len(kl)) <= 12:
                redundant = True
                break
        if not redundant:
            kept.append(name)
    return set(kept)


def extract_entities(paragraphs, max_entities=400):
    by_key, order = {}, []

    # first pass: collect every candidate with its forced type
    raw = []          # (canonical, extras, forced_type, para, sentence)
    for p in paragraphs:
        try:
            for sent in sentences(p.get("text", "")):
                for canonical, extras, forced, _raw_span in candidate_phrases(sent):
                    raw.append((canonical, extras, forced, p, sent))
        except Exception as exc:  # one pathological paragraph must not stop the pass
            print(f"warning: entity pass skipped a paragraph: {exc}", file=sys.stderr)
            continue

    # drop one-word non-technical nouns ("nanoparticles", "rate", "lamp")
    def _keep(c):
        name, forced = c[0], c[2]
        toks = name.split()
        if len(toks) == 1:
            low = name.lower()
            if _single_token_ok(name):
                return True
            # a hint-anchored single token is technical by construction
            return forced is not None and low not in GENERIC_HEADS
        return True

    keep = _prune_substrings([c[0] for c in raw if _keep(c)])

    def add(name, extras, forced, p, sent):
        key = common.norm_name(name)
        if not key:
            return
        if key in by_key:
            ent = by_key[key]
            for f in [name] + list(extras):
                if f and f not in ent["surface_forms"]:
                    ent["surface_forms"].append(f)
            if len(ent["sources"]) < 4:
                ent["sources"].append({"source_id": p["source_id"],
                                       "paragraph_id": p["paragraph_id"],
                                       "quote": sent.strip()[:300],
                                       "attribution": "author_asserted"})
            return
        if len(order) >= max_entities:
            return
        etype = forced or _infer_type(name)
        ent = {
            "id": f"n{len(order) + 1}", "entity_type": etype,
            "canonical_name": name,
            "surface_forms": [f for f in dict.fromkeys([name] + list(extras)) if f],
            "sources": [{"source_id": p["source_id"],
                         "paragraph_id": p["paragraph_id"],
                         "quote": sent.strip()[:300],
                         "attribution": "author_asserted"}],
            "attributes": {}, "confidence": 0.62, "status": "confirmed",
            "extraction": "deterministic_candidate",
        }
        by_key[key] = ent
        order.append(ent)

    for name, extras, forced, p, sent in raw:
        if name not in keep:
            continue
        add(name, extras, forced, p, sent)
    return order


def _occurrences(sent, entities):
    """[(start, end, entity_id)] for entity surface forms occurring in `sent`."""
    pairs = []
    for e in entities:
        for f in (e.get("surface_forms") or [e["canonical_name"]]):
            if f and len(f) >= 2:
                pairs.append((f, e["id"]))
    pairs.sort(key=lambda x: -len(x[0]))
    low = sent.lower()
    taken, out = [], []
    for surface, eid in pairs:
        start = 0
        while True:
            idx = low.find(surface.lower(), start)
            if idx < 0:
                break
            end = idx + len(surface)
            if not any(not (end <= a or idx >= b) for a, b in taken):
                taken.append((idx, end))
                out.append((idx, end, eid))
            start = end
    out.sort()
    return out


# predicates whose object must sit close to the cue, else the pair is spurious
NEAR_OBJECT = {"is_a": 45, "part_of": 45, "uses": 60, "evaluates": 60}
FAR_OBJECT = 170


def extract_relations(paragraphs, entities, max_relations=600):
    rels, seen = [], set()

    for p in paragraphs:
        try:
            _relations_from_paragraph(p, entities, rels, seen, max_relations)
        except Exception as exc:  # keep going: partial graph beats a dead stage
            print(f"warning: relation pass skipped a paragraph: {exc}", file=sys.stderr)
            continue
    return rels


def _relations_from_paragraph(p, entities, rels, seen, max_relations):
    for sent in sentences(p.get("text", "")):
            if len(sent.strip()) < 20:
                continue
            occ = _occurrences(sent, entities)
            if len(occ) < 2:
                continue
            low = sent.lower()
            hits = []
            for rx, pred in REL_CUES:
                for m in rx.finditer(low):
                    hits.append((m.start(), m.end(), pred))
            hits.sort()
            for vs, ve, pred in hits:
                left = [o for o in occ if o[1] <= vs]
                right = [o for o in occ if o[0] >= ve]
                if not left or not right:
                    continue
                # an object dragged in from a later clause is not this relation's object
                limit = NEAR_OBJECT.get(pred, FAR_OBJECT)
                if right[0][0] - ve > limit:
                    continue
                # the grammatical subject is the clause-initial entity, not the
                # nearest one (which is frequently an adverbial like "under a lamp")
                subj, obj = left[0][2], right[0][2]
                if subj == obj:
                    continue
                key = (subj, pred, obj)
                if key in seen:
                    continue
                seen.add(key)
                if len(rels) >= max_relations:
                    return rels
                rels.append({
                    "id": f"e{len(rels) + 1}",
                    "subject": subj, "predicate": pred, "object": obj,
                    "evidence": [{"source_id": p["source_id"],
                                  "paragraph_id": p["paragraph_id"],
                                  "quote": sent.strip()[:300]}],
                    "qualifiers": {
                        "metric": "", "value": None, "unit": "", "condition": [],
                        "comparison_target": "",
                        "negation": bool(NEG_CUES.search(sent)),
                        "modality": ("hedged" if HEDGE_CUES.search(sent) else "reported"),
                        "statistical_type": None,
                        "significance": (SIG_CUES.search(sent).group(0)
                                         if SIG_CUES.search(sent) else None),
                        "evidence_strength": "direct",
                    },
                    "confidence": 0.55,
                    "direction_note": f"{subj} -> {obj}",
                    "extraction": "deterministic_candidate",
                })
    return rels


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--max-entities", type=int, default=400)
    ap.add_argument("--max-relations", type=int, default=600)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    work = Path(args.work)

    paragraphs = common.read_json(work / "paragraphs.json").get("paragraphs", [])
    if not paragraphs:
        # no text: emit empty, valid artifacts so later stages can report
        # status=unable instead of every stage failing in turn
        common.write_json({"entities": []}, work / "entities.json")
        common.write_json({"relations": []}, work / "relations.json")
        print("no paragraphs found; wrote empty entities.json/relations.json")
        return

    ent_path, rel_path = work / "entities.json", work / "relations.json"
    if not args.overwrite and ent_path.exists() and rel_path.exists():
        print("entities.json/relations.json already present; pass --overwrite to replace")
        return

    entities = extract_entities(paragraphs, args.max_entities)
    relations = extract_relations(paragraphs, entities, args.max_relations)

    common.write_json({"entities": entities}, ent_path)
    common.write_json({"relations": relations}, rel_path)

    tcount = Counter(e["entity_type"] for e in entities)
    pcount = Counter(r["predicate"] for r in relations)
    print(f"deterministic candidates: {len(entities)} entities {dict(tcount)}, "
          f"{len(relations)} relations {dict(pcount)}")


if __name__ == "__main__":
    main()
