"""Rule-based claim synthesis: turn a parsed paper into a first-draft ledger.

The pipeline normally asks a model to read candidates.md and write ledger.json by
hand. That costs one model pass per claim and is where most runs lose their
budget. This module produces the same ledger mechanically so that `run.py auto`
reaches a complete, verified result in seconds; a model can still edit the ledger
afterwards, and every claim emitted here has already passed the atomicity and
support gates that `compile` applies later.

Design rules:
  * nothing is paraphrased - the statement is the source sentence, with only
    typographic repair (line-break hyphens, collapsed newlines);
  * a magnitude is recorded only when the sentence states one, with the unit
    string as written;
  * qualifiers are copied from the sentence, never inferred;
  * a sentence that cannot pass the atomicity or support gate is dropped instead
    of being repaired into something the paper does not say;
  * value-bearing sentences are taken first, so the result leads with numbers
    rather than with method narration.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

from . import atomize, bind, salience, util

SECTION_OK = ("abstract", "results", "discussion", "conclusion", "body")
SECTION_METHOD = ("methods", "materials")

VERB_GROUPS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(increas|enhanc|improv|boost|rais|augment|promot)", re.I), "increases"),
    (re.compile(r"\b(decreas|reduc|lower|suppress|inhibit|declin|attenuat|diminish)", re.I), "decreases"),
    (re.compile(r"\b(correlat|associat|relat)", re.I), "associated_with"),
    (re.compile(r"\b(caus|leads? to|results? in|resulted in|induc|triggers?|drives?)", re.I), "causes"),
    (re.compile(r"\b(enabl|allow|permit|facilitat|support)", re.I), "enables"),
    (re.compile(r"\b(maintain|retain|preserv|stabiliz|sustain|keeps?)", re.I), "maintains"),
    (re.compile(r"\b(measur|report|obtain|record|show|found|find|observ|demonstrat|reveal|exhibit|display|achiev|reach|deliver)", re.I), "reports"),
    (re.compile(r"\b(compar|versus|\bvs\.?\b|higher than|lower than|greater than|larger than|smaller than|exceed|outperform)", re.I), "compares_with"),
    (re.compile(r"\b(attain|achiev|reach|yield|deliver|amount to|account for)", re.I), "reports"),
    (re.compile(r"\b(remain|stay|var(y|ies)|range|span)", re.I), "reports"),
    (re.compile(r"\b(requir|need|depend|consist|contain|compris|include|provide|offer|use|employ|apply|train|scale|perform)", re.I), "reports"),
]

DEFAULT_PREDICATE = "reports"

SUPPLIER = re.compile(r"purchased|obtained from|supplied by|Sigma|Aladdin|purity|CAS no|were bought", re.I)
CITATION = re.compile(r"\[\d+([,\s–-]+\d+)*\]|\bet al\.|doi\.org|\bFig(ure)?\.?\s*\d", re.I)
CAPTION = re.compile(r"^(table|figure|fig\.|scheme|chart)\s*\d", re.I)
FRAGMENT_TAIL = re.compile(r"([:,;]|\b(and|or|of|with|for|the|a|an|to|in|by|as|that))\s*$", re.I)
FINITE = re.compile(r"\b(is|are|was|were|has|have|had|can|could|may|might|will|would|shows?|showed|"
                    r"found|find|observed|reported|measured|reached|achieved|remained|increased|decreased|"
                    r"reduced|improved|exhibited|displayed|appears?|indicates?|suggests?|allows?|enables?|"
                    r"leads?|resulted|results|correlates?|depends?|consists?|contains?|provides?|yields?|"
                    r"retained|retains?|delivered|delivers?|fell|falls?|rose|rises?|dropped|drops?|declined|"
                    r"declines?|attained|attains?|maintained|maintains?|preserved|preserves?|stabilized|"
                    r"enhanced|enhances?|contributed|contributes?|accounted|accounts?|corresponds?|"
                    r"requires?|exceeded|exceeds?|outperformed|outperforms?|decreased|lowered|lowers?|"
                    r"raised|raises?|increased|increases?|reduced|reduces?|improved|improves?)", re.I)
PHYSICAL_UNIT = re.compile(r"^(%|‰|°\s*C|℃|K|s|ms|µs|us|ns|min|h|hours?|days?|years?|mm|cm|µm|um|nm|m|"
                           r"kg|g|mg|µg|ug|mol|mmol|M|mM|µM|uM|A|mA|µA|uA|nA|V|mV|W|mW|kW|Hz|kHz|MHz|GHz|"
                           r"J|kJ|MJ|eV|Pa|kPa|MPa|GPa|mbar|Torr|bar|atm|N|kN|T|mT|rpm|mAh|Ah|F|µF|uF|"
                           r"Ω|ohm|S|mS|µS|dB|ppm|wt\.?%|at\.?%|cm2|cm3|mm2|mm3|L|mL|µL|uL|"
                           r"K/min|K/s|°C/min|mol\s*L-1|g\s*L-1|mg\s*L-1)")
STAT_ONLY = re.compile(r"\bp\s*[<=>]|\bp['’]s\b|\bF\(\d|\bCI\b|chi-square|Cohen|confidence interval|"
                       r"correlation coefficient|\bspecification\b|\bcritical\b|\bthreshold\b|\blimit\b|"
                       r"\bcriterion\b|\bshown in (figure|table)|\bfigures? \d|\btables? \d", re.I)
NON_CLAIM = re.compile(r"funding|financial support|acknowledg|grant (no|number)|conflict of interest|"
                       r"data availability|ethical approval|informed consent|correspondence|e-?mail|"
                       r"author contributions|supplementary material|all authors|the manuscript|"
                       r"read and agreed|corresponding author|orcid|creative commons|copyright|"
                       r"peer review|reviewer|editor|open access|how to cite", re.I)
PROTOCOL = re.compile(r"\b(profiles?|specimens?|samples?|coupons?|measurements?|scans?|images?|surfaces?|"
                      r"specimens|tests?|projections?|groups?)\s+(were|was)\s+"
                      r"(taken|prepared|tested|recorded|measured|machined|polished|etched|cut|"
                      r"obtained|collected|scanned|imaged|fabricated|conducted|distributed|processed|"
                      r"mounted|assembled)\b", re.I)
PROCEDURE = re.compile(r"\b(performed|conducted|prepared|placed|ground|polished|mounted|mixed|stirred|"
                       r"dried|cut|collected|fabricated|printed|manufactured|sintered|annealed|dissolved|"
                       r"washed|weighed|pipett|incubated|stored|seeded|purchased|obtained from|machined|"
                       r"were taken|was taken|were tested|were recorded|"
                       r"enrolled|randomly assigned|were contacted|completed testing|were recruited)\b", re.I)
BAD_START = re.compile(r"^(here|in this (study|work|paper)|we|our|these|those|this|it|they|such|therefore|however|moreover|thus|hence|in contrast|for example)\b", re.I)
CONDITION_CUE = re.compile(r"\b(at|under|after|before|during|with|without|when|while)\b", re.I)

QUALIFIER_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("temperature", re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*C|℃|K)\b")),
    ("current_rate", re.compile(r"\b(\d+(?:\.\d+)?)\s*C\b")),
    ("time", re.compile(r"\b(\d+(?:\.\d+)?)\s*(h|hours?|min|minutes?|s|seconds?|days?)\b")),
    ("cycles", re.compile(r"\b(\d+)\s*cycles?\b")),
    ("ph", re.compile(r"\bpH\s*(?:=|\s)\s*(\d+(?:\.\d+)?)")),
    ("concentration", re.compile(r"\b(\d+(?:\.\d+)?)\s*(mM|μM|µM|M|mol\s*L-1|mg\s*mL-1|wt\.?%)\b")),
    ("pressure", re.compile(r"\b(\d+(?:\.\d+)?)\s*(MPa|GPa|kPa|bar|atm)\b(?!\s*(?:hardness|modulus|strength))")),
    ("atmosphere", re.compile(r"\bunder\s+(N2|Ar|argon|air|O2|H2|nitrogen)[^,.;)]*", re.I)),
    ("statistics", re.compile(r"\b(p\s*[<=]\s*0?\.\d+|mean\s*±\s*s\.?d\.?|95%\s*CI)")),
]


def repair_text(text: str) -> str:
    """Typographic repair only: join line-break hyphens, collapse whitespace."""
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1-\2", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    text = text.replace("\u00ad", "")
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def _sentence_candidates(index: dict, relax: bool = False) -> Iterable[dict]:
    for source in index.get("sources", []):
        text = source["text"]
        n_pages = max(1, len(source.get("pages") or [1]))
        for block in source.get("blocks", []):
            section = block.get("section") or "body"
            if section in ("references",):
                continue
            if not relax and section not in SECTION_OK + SECTION_METHOD:
                continue
            if not relax and section == "introduction":
                continue      # background prose repeats other papers; keep the section for context only
            if block.get("kind") in ("reference", "front"):
                continue
            seg = text[block["start"]:block["end"]]
            if relax and (CITATION.match(seg.strip()) or (len(seg) < 200 and seg.count("\n") > 4)):
                continue
            for start, end in util.split_sentences(text, block["start"], block["end"]):
                raw = text[start:end]
                sentence = repair_text(raw)
                if len(sentence) < 60 or len(sentence) > 400:
                    continue
                words = len(sentence.split())
                if words < 8 or words > 70:
                    continue
                if sentence[-1] not in ".!?":
                    continue
                if re.search(r"\b(we|our|ours|us)\b", sentence, re.I):
                    continue
                if re.search(r"\bfoll\b|\bFig\.|\bTable\b", sentence):
                    continue
                if not sentence[:1].isupper() and not sentence[:1].isdigit():
                    continue
                if sentence.endswith((",", ":", ";")) or FRAGMENT_TAIL.search(sentence):
                    continue
                if CAPTION.match(sentence) or not FINITE.search(sentence):
                    continue
                if not salience.is_prose(sentence) or SUPPLIER.search(sentence):
                    continue
                magnitudes = [m for m in util.numeric_values(sentence) if m[1]]
                score = salience.score_sentence(sentence, section, block.get("page") or 1, n_pages)
                if magnitudes:
                    score += 4.0
                if section in ("abstract", "results"):
                    score += 1.5
                if CONDITION_CUE.search(sentence):
                    score += 0.5
                yield {"sid": source["sid"], "start": start, "end": end, "text": sentence,
                       "raw": raw, "page": block.get("page"), "section": section, "bid": block.get("bid"),
                       "score": score, "magnitudes": len(magnitudes), "source": source}


def _verb_of(sentence: str) -> Optional[Tuple[str, int, int]]:
    best = None
    for pattern, predicate in VERB_GROUPS:
        m = pattern.search(sentence)
        if m and (best is None or m.start() < best[1]):
            end = m.end()
            while end < len(sentence) and sentence[end].isalpha():
                end += 1          # keep the whole word: "show" must not cut "showed"
            best = (predicate, m.start(), end)
    if best:
        return best
    # A sentence can be assertable without matching a curated group (e.g. "ViT attains 88.55%
    # on ImageNet"); fall back to the first finite verb rather than dropping the sentence.
    m = FINITE.search(sentence)
    if m:
        end = m.end()
        while end < len(sentence) and sentence[end].isalpha():
            end += 1
        return DEFAULT_PREDICATE, m.start(), end
    return None


HEADING_CUT = re.compile(r"^(The|This|These|Those|A|An|In|At|After|During|When|While|Our|We|It|There|"
                         r"Both|Each|Such|Its|Their|However|Moreover|Therefore|Thus|Overall)\b")


def _strip_heading(text: str) -> str:
    """Drop a merged section heading ("Compliance with diet recommendations The DC group...").

    A heading is only assumed when at least three words precede a sentence that starts
    with a determiner: "The regenerated LiFePO4 ..." must keep "The regenerated", which a
    two-word prefix rule would delete.
    """
    for _ in range(2):
        words = text.split()
        cut = None
        for i in range(3, min(8, len(words))):
            cand = " ".join(words[:i])
            rest = " ".join(words[i:])
            if not rest or not HEADING_CUT.match(rest):
                continue
            if FINITE.search(cand) or cand.endswith((",", ":", ";")) or not cand[-1].islower():
                continue
            if re.search(r"\d", cand):
                continue
            cut = rest
            break
        if not cut:
            return text
        text = cut
    return text


def _subject_of(sentence: str, verb_start: int) -> str:
    head = sentence[:verb_start].strip(" ,")
    # an adverbial clause before a comma is not the subject: keep what follows it
    if "," in head:
        head = head.rsplit(",", 1)[1].strip()
    head = re.sub(r"^(in|at|after|before|during|for|with|under|by|when|as|although|while|because)\s+", "", head, flags=re.I)
    head = re.sub(r"^(however|moreover|thus|therefore|in addition|in contrast|overall|recently)\s*,?\s*", "", head, flags=re.I)
    words = head.split()
    if not words:
        return ""
    if len(words) > 10:
        words = words[-10:]
    head = " ".join(words).strip(" ,;:")
    return head


SUBJECT_OK = re.compile(r"^[A-Z0-9(\"]")
SUBJECT_BAD = re.compile(r"\b(were|was|is|are|has|have|had|can|could|may|might|will|would|been|being)\b", re.I)
DEGENERATE = {"there", "it", "this", "that", "these", "those", "its", "their", "they", "we", "such",
              "the", "a", "an", "in", "at", "for", "our", "his", "her"}
PRONOUN_SUBJECT = re.compile(r"^(their|these|those|this|that|it|its|they|such|both|here|there)\b", re.I)


def _subject_ok(subject: str) -> bool:
    if not subject or not SUBJECT_OK.match(subject):
        return False
    if subject.strip().lower() in DEGENERATE:
        return False
    if PRONOUN_SUBJECT.match(subject):
        return False      # "Their corresponding build heights" has no antecedent in the claim
    if len(subject.split()) > 10 or SUBJECT_BAD.search(subject):
        return False
    if re.match(r"^(to|having|using|by|for|with|and|or|but)\b", subject, re.I):
        return False      # "To reduce scan time ...", "Having established that ..." — no subject
    if re.search(r"\)\s*\w+$", subject) and "(" not in subject:
        return False      # "Germany) which" came from a parenthetical that was split
    if not re.search(r"[A-Za-z]", subject):
        return False
    return True


def _object_of(sentence: str, verb_end: int, numbers: List[Tuple[float, str, int, int]]) -> Tuple[str, Optional[float], Optional[str]]:
    tail = sentence[verb_end:].strip(" ,;:")
    tail = re.sub(r"^(that|which|to)\s+", "", tail, flags=re.I)
    if numbers:
        value, unit, pos, end_pos = numbers[0]
        # the measured quantity is usually named just before the number ("a capacity of 165.3
        # mAh g-1") or just after it ("reached 99.8% of its theoretical density")
        before = sentence[verb_end:pos]
        label = re.split(r"\b(at|in|under|during|after|before|because|while|compared|than|from)\b",
                         before, maxsplit=1)[0]
        label = re.sub(r"\b(to|of|by|with|is|was|were|are|be|reached|reaching|achieved|achieving|"
                       r"exceeding|exceeded|of about|around)\s*$", "", label.strip(" ,;:")).strip(" ,;:")
        label = re.sub(r"^(the|its|their|a|an|this|these)\s+", "", label, flags=re.I)
        if not label or len(label.split()) > 12 or not re.search(r"[A-Za-z]{3}", label):
            after = sentence[end_pos:]
            label = re.split(r"\b(at|in|under|during|after|before|when|because|while|compared|than)\b", after, maxsplit=1)[0]
            label = re.sub(r"^[-–—\s:]+", "", label)
            label = re.sub(r"^(of|the|its|their|a|an)\s+", "", label, flags=re.I, count=1)
        label = re.sub(r"\[\d+([,\s–-]+\d+)*\]", "", label)
        label = re.sub(r"^[^A-Za-z]+", "", label).strip(" ,;:%.()[]")
        if not label or len(label.split()) > 12:
            label = re.split(r"\b(at|in|under|during|after|before|when|because|while|compared|than)\b", tail, maxsplit=1)[0]
            label = re.sub(r"^[^A-Za-z]+", "", label).strip(" ,;:%.()[]")
        if not label:
            label = "measured value"
        return label[:160], value, unit
    words = re.split(r"\b(and|but|which|that|because|while|whereas|although|indicating|suggesting|revealing|due to)\b", tail, maxsplit=1)[0]
    words = words.strip(" ,;:")
    if not words:
        words = tail
    return (words[:200] or "reported outcome"), None, None


CONDITION_CUT = re.compile(
    r"\s+(?:after|at|under|during|when|while|upon|over|for|in|with|using|from|by|on|as|per|versus|vs\.?)\s+"
    r"(?=(?:\d|the same|these|this|that|its|their|room|ambient|argon|nitrogen|air|vacuum|high|low|"
    r"an?\s+(?:\w+\s+)?(?:rate|temperature|pressure|load|concentration|dose)))", re.I)
STOP_TAIL = {"of", "the", "a", "an", "in", "on", "at", "for", "with", "to", "by", "and", "or",
             "that", "which", "as", "from", "than", "into", "over", "under"}


SPECIAL_MAG = re.compile(r"(-?\d+(?:\.\d+)?)\s*([munµ]A|[munµ]V|A|V)\s*(cm-?2|cm\u22122|cm\^?-2)?")


def _special_magnitudes(text: str, after: int) -> List[Tuple[float, str, int, int]]:
    """Compound electrical units ("0.42 uA cm-2") that the generic parser skips."""
    out = []
    for m in SPECIAL_MAG.finditer(text):
        if m.start() < after:
            continue
        unit = m.group(2) + ((" " + m.group(3)) if m.group(3) else "")
        out.append((float(m.group(1)), unit, m.start(1), m.end()))
    return out


def _has_magnitude(text: str) -> bool:
    return bool([m for m in util.numeric_values(text) if m[1]]) or bool(SPECIAL_MAG.search(text))


def _trim_to_main_clause(sentence: str, verb_end: int, numbers) -> Tuple[str, str]:
    """Keep the main clause as the statement, return the trailing condition clause.

    The statement is a verbatim substring of the source sentence (only trailing
    punctuation is added), so it stays checkable while carrying one assertion:
    'A retained 83.2% of its initial capacity' + qualifiers
    {'cycles': 'after 500 cycles', 'current_rate': 'at 1C'}.
    """
    cut = None
    for m in CONDITION_CUT.finditer(sentence, verb_end):
        cut = m.start()
        break
    if cut is None or cut <= verb_end + 2:
        return sentence, ""
    statement = sentence[:cut].strip(" ,;:")
    dropped = sentence[cut:].strip(" ,;:")
    if len(statement.split()) < 6 or statement.split()[-1].lower() in STOP_TAIL:
        return sentence, ""
    if not re.search(r"[A-Za-z0-9]", statement):
        return sentence, ""
    if numbers and not _has_magnitude(statement):
        return sentence, ""      # the quantity lives in the dropped part: keep the full sentence
    if not statement.endswith((".", "!", "?")):
        statement = statement + "."
    return statement, dropped


def _qualifiers(sentence: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for key, pattern in QUALIFIER_PATTERNS:
        if key == "pressure" and not re.search(r"\bpressure\b", sentence, re.I):
            continue      # "12.4 GPa" is a hardness value, not a test pressure
        m = pattern.search(sentence)
        if m:
            out[key] = m.group(0).strip()
    return out


def _claim_type(section: str, predicate: str, has_value: bool) -> str:
    if predicate == "compares_with":
        return "quantitative_comparison"
    if section in SECTION_METHOD:
        return "method_performance"
    if has_value:
        return "experimental_result"
    if predicate == "causes":
        return "mechanism"
    return "observation"


def _is_physical(unit: str) -> bool:
    u = (unit or "").strip()
    if not u:
        return False
    return bool(PHYSICAL_UNIT.match(u))


def _broken(text: str) -> bool:
    """Reject text that a two-column extraction or a bad line break has corrupted."""
    if text[:1].islower():
        return True
    if re.search(r"[a-z]\.\s+[a-z]", text):        # "process. pool during"
        return True
    if re.search(r"\b(et al|ibid|op\. cit)\b\.?$", text, re.I):
        return True
    if re.search(r"\b(tainted|within tained)\b", text, re.I):
        return True
    words = text.split()
    if any(len(w) > 40 for w in words):
        return True
    for opener, closer in (("(", ")"), ("[", "]")):
        if text.count(closer) > text.count(opener):
            return True       # "remained within prevent powder charging)." — a column break
    if text.count("\u2014") % 2:
        return True
    low = [w.lower().strip(".,;:") for w in words]
    if any(a == b for a, b in zip(low, low[1:])):
        return True       # "voids, voids"
    for w in low:
        if len(w) >= 8 and w[:len(w) // 2] == w[len(w) // 2:]:
            return True   # "regionregion"
    return False


def _repeated_ngram(text: str, n: int = 5) -> bool:
    """Detect pdftotext/reflow duplication such as 'X with results suggest that X'."""
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    if len(words) < 2 * n:
        return False
    grams = [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
    return len(grams) != len(set(grams))


def build_claim(sentence: str, ctx: dict, cid: str) -> Optional[dict]:
    text = _strip_heading(sentence.strip())
    if BAD_START.match(text):
        return None
    words = text.split()
    if len(set(w.lower() for w in words)) / max(1, len(words)) < 0.5:
        return None
    verb = _verb_of(text)
    if not verb:
        return None
    predicate, vs, ve = verb
    subject = _subject_of(text, vs)
    if not _subject_ok(subject):
        return None
    if len(text.split()) < 8 or not text.endswith((".", "!", "?")):
        return None
    if re.search(r"\b(figure|table|scheme|appendix)\s*\d", text, re.I):
        return None
    if NON_CLAIM.search(text):
        return None
    if PROTOCOL.search(text):
        return None
    if _broken(text):
        return None
    if _repeated_ngram(text):
        return None
    numbers = [m for m in util.numeric_values(text) if m[1]]
    numbers = sorted(numbers + _special_magnitudes(text, ve), key=lambda m: m[2])
    after_verb = [m for m in numbers if m[2] >= ve and _is_physical(m[1])]
    if after_verb:
        numbers = after_verb          # the reported quantity, not a stray condition value
    if PROCEDURE.search(text) and (ctx["section"] in SECTION_METHOD or not numbers):
        return None
    if numbers and (STAT_ONLY.search(text) or not _is_physical(numbers[0][1])):
        return None
    statement, dropped = _trim_to_main_clause(text, ve, numbers)
    obj_label, value, unit = _object_of(statement, ve, numbers)
    if value is not None and obj_label in ("measured value", ""):
        obj_label = subject      # "cell efficiency increased to 21.3%": the quantity is the subject
    if numbers and predicate in ("reports", "maintains"):
        predicate = "has_value"
    polarity = "negative" if re.search(r"\b(no|not|none|neither|nor|without|fail(ed)? to|did not|does not|was not|were not)\b", text) else "positive"
    modality = "asserted"
    if re.search(r"\b(may|could|might|suggest|indicat|propose|hypothesi[sz]|likely|appears? to)\b", text, re.I):
        modality = "hypothesis"
    elif re.search(r"\b(will|would|predict)\b", text, re.I):
        modality = "prediction"
    quote = ctx.get("raw_quote") or text
    qualifiers = _qualifiers(text)
    if dropped and not any(dropped.startswith(v) or v.startswith(dropped) for v in qualifiers.values()):
        qualifiers["context"] = dropped[:200]
    return {
        "cid": cid,
        "statement": statement,
        "subject": {"label": subject},
        "predicate": predicate,
        "object": {"label": obj_label, "value": value, "unit": unit},
        "qualifiers": qualifiers,
        "polarity": polarity,
        "modality": modality,
        "assessment": "direct",
        "claim_type": _claim_type(ctx["section"], predicate, value is not None),
        "evidence": [{"source": ctx["sid"], "quote": quote,
                      "locator": {"page": ctx["page"], "section": ctx["section"], "block": ctx["bid"]},
                      "role": "measurement"}],
    }


CLAUSE_SPLIT = re.compile(r";\s+|,\s+(?=(?:while|whereas|but|and|although|however)\s)|"
                          r"\s+(?:while|whereas)\s+(?=\w)")


def _clauses(text: str) -> List[str]:
    """Conservative clause split: only at separators that start an independent clause."""
    parts = [p.strip(" ,;:") for p in CLAUSE_SPLIT.split(text) if p and p.strip()]
    keep = []
    for part in parts:
        if len(part.split()) < 6:
            continue
        if re.match(r"^(and|but|or|so|which|that|who|whose|where|when|while|as)\b", part, re.I):
            continue
        keep.append(part)
    return keep


def _units(cand: dict) -> List[dict]:
    """Candidate sentence -> one or more assertable units (whole sentence or clause)."""
    text = cand["text"]
    multi = cand["magnitudes"] >= 2 or bool(CLAUSE_SPLIT.search(text))
    units = []
    if multi:
        for clause in _clauses(text):
            if not clause[:1].isupper():
                clause = clause[0].upper() + clause[1:]
            if not clause.endswith((".", "!", "?")):
                clause += "."
            units.append(dict(cand, text=clause, raw_quote=cand["raw"],
                              magnitudes=len([m for m in util.numeric_values(clause) if m[1]])))
    if not units:
        units.append(dict(cand, raw_quote=cand["raw"]))
    return units


def _near_duplicate(statement: str, seen: List[set]) -> bool:
    tokens = set(util.content_tokens(statement))
    if not tokens:
        return True
    for other in seen:
        inter = len(tokens & other)
        union = len(tokens | other)
        if union and inter / union >= 0.8:
            return True
    return False


def generate(index: dict, max_claims: int = 24, min_support: float = 0.8,
             per_source_cap: int = 18, value_quota: int = 8) -> dict:
    sources = {s["sid"]: s for s in index.get("sources", [])}
    candidates = list(_sentence_candidates(index))
    relaxed = False
    if len(candidates) < 40:
        # Two-column arXiv PDFs often yield no usable section headings; fall back to all
        # prose blocks except references, still gated on prose/citation checks.
        candidates += list(_sentence_candidates(index, relax=True))
        relaxed = True
    cands = sorted(candidates, key=lambda c: -c["score"])
    units: List[dict] = []
    for cand in cands:
        units.extend(_units(cand))
    units.sort(key=lambda u: (-u["score"], -u["magnitudes"]))

    used_source: Dict[str, int] = {}
    seen_tokens: List[set] = []
    claims: List[dict] = []
    rejected = {"no_verb": 0, "not_atomic": 0, "unsupported": 0, "duplicate": 0}
    values = 0
    qualitative = 0
    qualitative_cap = max(2, max_claims // 3)

    def try_add(cand) -> bool:
        nonlocal values, qualitative
        if used_source.get(cand["sid"], 0) >= per_source_cap:
            return False
        piece = repair_text(cand["text"])
        claim = build_claim(piece, cand, "C%02d" % (len(claims) + 1))
        if claim is None:
            rejected["no_verb"] += 1
            return False
        if _near_duplicate(claim["statement"], seen_tokens):
            rejected["duplicate"] += 1
            return False
        if atomize.analyse_claim(claim)["verdict"] != "atomic":
            rejected["not_atomic"] += 1
            return False
        bound = bind.bind_claim(claim, sources)
        if bound.get("status") != "bound" or (bound.get("support") or 0) < min_support:
            rejected["unsupported"] += 1
            return False
        seen_tokens.append(set(util.content_tokens(claim["statement"])))
        used_source[cand["sid"]] = used_source.get(cand["sid"], 0) + 1
        if claim["object"].get("value") is not None:
            values += 1
        else:
            qualitative += 1
        claims.append(claim)
        return True

    # pass 1: units stating exactly one magnitude, so the result leads with numbers
    for unit in units:
        if values >= value_quota or len(claims) >= max_claims:
            break
        if unit.get("magnitudes") == 1:
            try_add(unit)
    # pass 2: the rest, best-scoring first, capped so qualitative asides never dominate
    for unit in units:
        if len(claims) >= max_claims or qualitative >= qualitative_cap:
            break
        if unit.get("magnitudes") != 1:
            try_add(unit)
    for i, claim in enumerate(claims, 1):
        claim["cid"] = "C%02d" % i
    return {"schema": "nanoev-ledger/1", "case_id": index.get("case_id"), "sources": [],
            "claims": claims, "generator": {"mode": "auto", "rejected": rejected,
                                            "considered": len(cands), "relaxed_sections": relaxed,
                                            "value_claims": values, "qualitative_claims": qualitative}}
