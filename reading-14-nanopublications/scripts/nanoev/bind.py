"""Stage 3 - evidence binding and support verification (innovation B).

Given a claim and a candidate quote, this module

1. re-locates the quote in the source text (exact first, whitespace/hyphen
   tolerant second) and rewrites it to the verbatim original span;
2. shrinks the span to the minimal sufficient one for the claim's evidence
   elements (subject, object, relation cue, magnitude, polarity, condition);
3. computes a six-component support vector whose minimum - not its mean -
   decides whether the evidence can carry the claim;
4. optionally adds a second evidence item (methods/table/caption) when the first
   one cannot cover the condition or the magnitude.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import util

PREFIX_LEN = 32
SUPPORT_THRESHOLD = 0.8
SECOND_EVIDENCE_THRESHOLD = 0.8


# --------------------------------------------------------------------------- #
# tolerant matching
# --------------------------------------------------------------------------- #
def normalise_with_map(text: str) -> Tuple[str, List[int]]:
    out: List[str] = []
    idx: List[int] = []
    i, n = 0, len(text)
    prev_space = False
    while i < n:
        ch = text[i]
        if ch == "-" and i + 1 < n and text[i + 1] in "\n\r":
            i += 1
            while i < n and text[i] in " \t\r\n":
                i += 1
            prev_space = False
            continue
        if ch.isspace() or ch == "\f":
            if not prev_space:
                out.append(" ")
                idx.append(i)
                prev_space = True
            i += 1
            continue
        if ch in util.LIGATURES:
            folded = util.LIGATURES[ch]
            for c in folded:
                out.append(c)
                idx.append(i)
            prev_space = False
            i += 1
            continue
        out.append(ch.lower())
        idx.append(i)
        prev_space = False
        i += 1
    return "".join(out), idx


def locate(text: str, quote: str, page: Optional[int] = None,
           page_spans: Optional[List[dict]] = None) -> Optional[dict]:
    """Find the quote; return {'start','end','exact'} or None."""
    q = (quote or "").strip()
    if not q:
        return None
    hits = []
    start = text.find(q)
    while start >= 0:
        hits.append((start, start + len(q)))
        start = text.find(q, start + 1)
        if len(hits) > 200:
            break
    if hits:
        chosen = _disambiguate(hits, page, page_spans)
        return {"start": chosen[0], "end": chosen[1], "exact": True, "candidates": len(hits)}

    norm_text, idx = normalise_with_map(text)
    qn = util.ws_norm(q).lower()
    nhits = []
    pos = norm_text.find(qn)
    while pos >= 0:
        s = idx[pos]
        e = idx[pos + len(qn) - 1] + 1
        nhits.append((s, e))
        pos = norm_text.find(qn, pos + 1)
        if len(nhits) > 200:
            break
    if nhits:
        chosen = _disambiguate(nhits, page, page_spans)
        return {"start": chosen[0], "end": chosen[1], "exact": False, "candidates": len(nhits)}
    return None


def _disambiguate(hits, page, page_spans) -> Tuple[int, int]:
    if len(hits) == 1 or not page_spans:
        return hits[0]
    for s, e in hits:
        for span in page_spans:
            if span["page"] == page and span["start"] <= s < span["end"]:
                return s, e
    return hits[0]


def prefix_suffix(text: str, start: int, end: int, n: int = PREFIX_LEN) -> Tuple[str, str]:
    pre = text[max(0, start - n):start].replace("\n", " ")
    suf = text[end:end + n].replace("\n", " ")
    return pre, suf


# --------------------------------------------------------------------------- #
# minimal sufficient span
# --------------------------------------------------------------------------- #
def evidence_elements(claim: dict, quote_text: str) -> Dict[str, List[str]]:
    subject = claim.get("subject") or {}
    obj = claim.get("object") or {}
    subj_label = subject.get("label") if isinstance(subject, dict) else str(subject or "")
    obj_label = obj.get("label") if isinstance(obj, dict) else str(obj or "")
    elems = {
        "subject": util.content_tokens(subj_label or ""),
        "object": util.content_tokens(obj_label or ""),
        "relation": [util.direction_class(str(claim.get("predicate") or ""))] if util.direction_class(str(claim.get("predicate") or "")) else [],
        "condition": [],
        "polarity": [],
        "magnitude": [],
    }
    for key, value in (claim.get("qualifiers") or {}).items():
        if isinstance(value, str) and re.search(r"\d", value):
            elems["condition"].extend([t for t in util.content_tokens(value) if re.search(r"\d", t)] or [])
    for val, unit, _, _ in util.numeric_values(quote_text):
        elems["magnitude"].append(f"{val:g}")
    if str(claim.get("polarity")) == "negative":
        elems["polarity"].append("negation")
    return elems


def _covered(missing: List[str], span_tokens: List[str]) -> bool:
    bag = list(span_tokens)
    for need in missing:
        hit = None
        for tok in bag:
            if need == tok or need in tok or tok in need:
                hit = tok
                break
        if hit is None:
            return False
        bag.remove(hit)
    return True


NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twice": 2,
                "thrice": 3, "half": 0.5, "double": 2, "triple": 3}


def _quantity_present(claim: dict, span_text: str) -> bool:
    obj = claim.get("object") or {}
    if not isinstance(obj, dict) or obj.get("value") is None:
        return False
    try:
        target = float(obj["value"])
    except (TypeError, ValueError):
        return False
    tol = max(0.01 * abs(target), 0.05)
    if any(abs(v - target) <= tol for v, _u, _s, _e in util.numeric_values(span_text)):
        return True
    # "approximately four times the metastable state's lifetime"
    words = set(re.findall(r"[a-z]+", (span_text or "").lower()))
    return any(abs(val - target) <= tol for word, val in NUMBER_WORDS.items() if word in words)


def _required_terms(claim: dict, span_text: str) -> List[str]:
    """Terms the span must contain.

    Subject terms are always required. Object terms are required unless the object
    is a measured quantity whose value is already in the span: in that case the
    number identifies the quantity, and a nominalised label such as "capacity
    retention" need not appear verbatim next to "retained 83.2%".
    """
    subject = claim.get("subject") or {}
    obj = claim.get("object") or {}
    subj_label = subject.get("label") if isinstance(subject, dict) else str(subject or "")
    obj_label = obj.get("label") if isinstance(obj, dict) else str(obj or "")
    need = list(util.content_tokens(subj_label or ""))
    if not _quantity_present(claim, span_text):
        need.extend(util.content_tokens(obj_label or ""))
    return need


def minimal_span(text: str, start: int, end: int, claim: dict) -> Tuple[int, int, dict]:
    """Shrink [start,end) to the shortest span that still covers every evidence element."""
    need = _required_terms(claim, text[start:end])
    span_tokens = util.content_tokens(text[start:end])
    uncovered = [n for n in need if n not in span_tokens]
    if uncovered:
        return start, end, {"shrunk": False, "reason": "elements_missing_in_quote", "missing": sorted(set(uncovered))}

    words = util.word_spans(text, start, end)
    if len(words) <= 3:
        return start, end, {"shrunk": False, "reason": "too_short"}

    left, right = 0, len(words) - 1
    cur_start, cur_end = words[left][0], words[right][1]
    changed = True
    while changed and right - left >= 3:
        changed = False
        for side in ("left", "right"):
            trial = (left + 1, right) if side == "left" else (left, right - 1)
            if trial[1] - trial[0] < 3:
                continue
            s, e = words[trial[0]][0], words[trial[1]][1]
            if _covered(need, util.content_tokens(text[s:e])) and _keeps_magnitude(text[s:e], claim):
                left, right = trial
                cur_start, cur_end = s, e
                changed = True
                break
    return cur_start, cur_end, {"shrunk": (cur_start, cur_end) != (start, end), "words": right - left + 1}


def _keeps_magnitude(span_text: str, claim: dict) -> bool:
    obj = claim.get("object") or {}
    if not isinstance(obj, dict):
        return True
    value = obj.get("value")
    if value is None:
        return True
    try:
        target = float(value)
    except (TypeError, ValueError):
        return True
    found = [v for v, _u, _s, _e in util.numeric_values(span_text)]
    if not found:
        return False
    return any(abs(v - target) <= max(0.01 * abs(target), 0.05) for v in found)


# --------------------------------------------------------------------------- #
# support vector
# --------------------------------------------------------------------------- #
def _focus_clause(span_text: str, claim: dict) -> str:
    """The clause that carries the claim's object, for scope-sensitive cues.

    "a coherence time of 136(42) s is observed, approximately four times the
    lifetime" asserts one measured value and hedges a separate comparison; a
    span-wide hedge test would wrongly soften the first part.
    """
    parts = re.split(r"(?<=[,;])\s+", (span_text or "").strip())
    if len(parts) <= 1:
        return span_text or ""
    obj = claim.get("object") or {}
    value = obj.get("value") if isinstance(obj, dict) else None
    obj_need = util.content_tokens((obj.get("label") if isinstance(obj, dict) else "") or "")
    target = None
    try:
        target = float(value) if value is not None else None
    except (TypeError, ValueError):
        target = None
    best, best_score = span_text, -1.0
    for part in parts:
        score = 0.0
        if target is not None and any(abs(v - target) <= max(0.01 * abs(target), 0.05)
                                      for v, _u, _s, _e in util.numeric_values(part)):
            score += 2.0
        score += util.coverage(obj_need, util.content_tokens(part))
        if score > best_score:
            best, best_score = part, score
    return best


def support_vector(claim: dict, span_text: str, cond_text: str = None,
                   source_text: str = None) -> Dict[str, float]:
    """Six support components plus a subject-identity gate.

    The object is what the claim asserts, so it must be covered by the cited
    span. The subject is the referent: papers name the same entity in a heading,
    a previous sentence or an abbreviation ("137Ba+" vs "the ion"), so subject
    coverage is also accepted when the entity is established elsewhere in the
    same source. A subject that the source never mentions still fails.
    """
    subject = claim.get("subject") or {}
    obj = claim.get("object") or {}
    subj_label = subject.get("label", "") if isinstance(subject, dict) else str(subject or "")
    obj_label = obj.get("label", "") if isinstance(obj, dict) else str(obj or "")
    span_tokens = util.content_tokens(span_text)
    span_low = span_text.lower()

    subj_need = util.content_tokens(subj_label)
    obj_need = util.content_tokens(obj_label)
    value = obj.get("value") if isinstance(obj, dict) else None
    unit = obj.get("unit") if isinstance(obj, dict) else None
    subj_cover = util.coverage(subj_need, span_tokens)
    if subj_need and source_text:
        src_cover = util.coverage(subj_need, util.content_tokens(source_text))
        subj_cover = max(subj_cover, min(1.0, 0.75 * src_cover + (0.25 if src_cover >= 0.8 else 0.0)))
    obj_cover = util.coverage(obj_need, span_tokens)
    if _quantity_present(claim, span_text):
        # the number identifies the quantity; a nominalised label need not repeat
        obj_cover = max(obj_cover, 1.0)
    term_cover = obj_cover
    subject_gate = 1.0 if (not subj_need or subj_cover >= 0.34) else 0.0

    if value is None:
        quantity = 1.0
    else:
        try:
            target = float(value)
        except (TypeError, ValueError):
            quantity = 0.5
        else:
            vals = util.numeric_values(span_text)
            ok = any(abs(v - target) <= max(0.01 * abs(target), 0.05) for v, _u, _s, _e in vals)
            if not ok:
                # spelled-out numbers: "approximately four times the lifetime"
                ok = _quantity_present(claim, span_text)
            unit_ok = True
            if unit and vals:
                want = util.norm_unit(unit)
                unit_ok = any(want and want == util.norm_unit(u) for _v, u, _s, _e in vals)
            quantity = 1.0 if (ok and unit_ok) else (0.5 if ok else 0.0)

    polarity = str(claim.get("polarity") or "positive")
    neg_text = span_text
    for _k, v in (claim.get("qualifiers") or {}).items():
        if isinstance(v, str) and v.strip():
            # a negation inside a declared condition is part of the condition,
            # not of the asserted relation ("conditioned on no decay event")
            neg_text = neg_text.replace(v, " ")
    neg = util.has_negation(neg_text)
    polarity_score = 1.0 if (polarity == "negative") == neg else (0.3 if polarity == "negative" else 0.6)

    modality = str(claim.get("modality") or "asserted")
    # for an asserted claim only the clause that carries the object may soften it;
    # a claim already declared provisional is satisfied by a hedge anywhere in
    # the cited passage
    hedge = util.has_hedge(_focus_clause(span_text, claim)) if modality == "asserted" \
        else util.has_hedge(span_text)
    hedged = ("hypothesis", "prediction", "possibility", "uncertain", "estimate")
    if modality == "asserted":
        modality_score = 1.0 if not hedge else 0.6
    elif modality in hedged:
        # prediction and hypothesis are the same evidential strength: the span
        # must hedge, and any hedged label is accepted for any other
        modality_score = 1.0 if hedge else 0.4
    else:
        modality_score = 1.0 if hedge else 0.4

    quals = claim.get("qualifiers") or {}
    cond_total = 0
    cond_hit = 0
    for key, value in quals.items():
        if not isinstance(value, str) or not value.strip():
            continue
        cond_total += 1
        toks = util.content_tokens(value) or [util.norm_label(value)]
        haystack = cond_text if cond_text else span_text
        hay_tokens = util.content_tokens(haystack) if cond_text else span_tokens
        if any(t in hay_tokens for t in toks) or util.norm_label(value) in util.norm_label(haystack):
            cond_hit += 1
    condition_score = 1.0 if cond_total == 0 else cond_hit / cond_total

    pred_dir = util.direction_class(str(claim.get("predicate") or ""))
    span_dir = util.direction_class(span_low)
    if not pred_dir:
        direction_score = 1.0
    elif span_dir is None:
        direction_score = 0.5
    else:
        direction_score = 1.0 if span_dir == pred_dir else 0.0

    return {
        "term_cover": round(util.clamp(term_cover), 3),
        "subject_match": round(util.clamp(subject_gate), 3),
        "quantity_match": round(util.clamp(quantity), 3),
        "polarity_match": round(util.clamp(polarity_score), 3),
        "modality_match": round(util.clamp(modality_score), 3),
        "condition_present": round(util.clamp(condition_score), 3),
        "direction_match": round(util.clamp(direction_score), 3),
    }


def support_of(vector: Dict[str, float]) -> float:
    return round(min(vector.values()), 3) if vector else 0.0


# --------------------------------------------------------------------------- #
# binding
# --------------------------------------------------------------------------- #
def _section_of(source: dict, start: int) -> Tuple[str, str, int]:
    for block in source["blocks"]:
        if block["start"] <= start < block["end"]:
            return block["section"], block["bid"], block["page"]
    return "unknown", "?", 0


def _infer_role(source: dict, start: int, given: Optional[str]) -> str:
    if given:
        return given
    section, bid, page = _section_of(source, start)
    block = next((b for b in source["blocks"] if b["bid"] == bid), None)
    if block and block["kind"] == "figure-caption":
        return "caption"
    if block and block["kind"] == "table":
        return "measurement"
    if section in ("methods",):
        return "condition"
    return "measurement"


def _expand_to_sentence(text: str, start: int, end: int) -> Tuple[int, int]:
    sents = util.split_sentences(text)
    for s, e in sents:
        if s <= start and end <= e:
            return s, e
        if s <= start < e:
            return s, max(e, end)
    return start, end


def polish_span(text: str, start: int, end: int, max_extend: int = 25) -> Tuple[int, int]:
    """Make a minimal span readable: extend to the sentence edge when cheap, strip
    dangling separators. Readability matters for the human re-checking the quote.
    Paragraph breaks are never crossed, so a section heading cannot leak in."""
    for a, b in util.split_sentences(text):
        if a <= start and end <= b:
            head = text[a:a + 1]
            if (start - a <= max_extend and "\n\n" not in text[a:start]
                    and head.isupper()):
                start = a
            if b - end <= max_extend and "\n\n" not in text[end:b]:
                end = b
            break
    while start < end and text[start].isspace():
        start += 1
    while end > start and (text[end - 1].isspace() or text[end - 1] in ",;:"):
        end -= 1
    # a dangling pointer such as "(Fig." is not part of the evidence
    tail = re.search(r"\s*\((?:Fig|Figure|Table|Supplementary|Eq)[^)]*$", text[start:end])
    if tail and tail.start() > 20:
        end = start + tail.start()
    return start, end


_CLAUSE_SEP = re.compile(r"(?<!\d)[,;:](?!\d)")


def _clause_bounds(text: str, start: int, end: int) -> List[Tuple[int, int]]:
    """Split [start,end) at clause separators, skipping separators inside numbers."""
    cuts = [m.start() for m in _CLAUSE_SEP.finditer(text, start, end)]
    pieces: List[Tuple[int, int]] = []
    s = start
    for cut in cuts:
        pieces.append((s, cut))
        s = cut + 1
    pieces.append((s, end))
    out: List[Tuple[int, int]] = []
    for a, b in pieces:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b - a >= 2:
            out.append((a, b))
    return out


def shrink_by_support(text: str, start: int, end: int, claim: dict,
                      threshold: float = SUPPORT_THRESHOLD, min_words: int = 5) -> Tuple[int, int]:
    """Second minimisation pass, at clause granularity.

    Word-level trimming was rejected during development: it happily returns
    fragments such as "hydro-process, 89.5% of" that satisfy the vector only
    because the number and the subject terms happen to be adjacent. A quote must
    remain a readable clause, so whole clauses are dropped and the support vector
    decides how far the trimmed span may go.
    """
    clauses = _clause_bounds(text, start, end)
    if len(clauses) <= 1:
        return start, end
    lo, hi = 0, len(clauses) - 1
    improved = True
    while improved and hi > lo:
        improved = False
        for side in ("right", "left"):
            nl, nh = (lo, hi - 1) if side == "right" else (lo + 1, hi)
            if nh <= nl:
                continue
            s, e = clauses[nl][0], clauses[nh][1]
            segment = text[s:e]
            if len(segment.split()) < min_words or not _keeps_magnitude(segment, claim):
                continue
            if support_of(support_vector(claim, segment)) >= threshold:
                lo, hi = nl, nh
                improved = True
                break
    return clauses[lo][0], clauses[hi][1]


def _find_second_evidence(claim: dict, source: dict, first_span: str, missing: List[str]) -> Optional[dict]:
    """Look in methods/table/caption blocks for the missing condition or magnitude."""
    targets = []
    for key, value in (claim.get("qualifiers") or {}).items():
        if isinstance(value, str) and re.search(r"\d", value):
            targets.extend(util.content_tokens(value)[:3])
    if not targets:
        return None
    for block in source["blocks"]:
        if block["section"] not in ("methods", "results") and block["kind"] not in ("table", "table-caption", "figure-caption"):
            continue
        tokens = set(util.content_tokens(block["text"]))
        if sum(1 for t in targets if t in tokens) >= max(1, len(targets) // 2):
            sents = util.split_sentences(source["text"], block["start"], block["end"])
            if not sents:
                continue
            for s, e in sents[:3]:
                span = source["text"][s:e]
                hits = sum(1 for t in targets if t in set(util.content_tokens(span)))
                words = len(span.split())
                # a condition sentence must be prose, carry a digit and at least
                # half of the searched terms; a bare "200" is not evidence
                if words < 6 or not re.search(r"\d", span) or hits < max(1, len(targets) // 2):
                    continue
                vec = support_vector(claim, span, None, source["text"])
                role = "condition" if block["section"] == "methods" else "caption"
                return {"start": s, "end": e, "vector": vec, "role": role}
    return None


def _missing_conditions(claim: dict, quote: str) -> List[str]:
    """Qualifier values that the primary evidence does not mention."""
    out = []
    hay = util.norm_label(quote)
    for _k, v in (claim.get("qualifiers") or {}).items():
        if isinstance(v, str) and v.strip() and util.norm_label(v) not in hay:
            out.append(v)
    return out


def _find_condition_spans(claim: dict, source: dict, missing: List[str]) -> List[dict]:
    """Locate one short span per condition the result sentence omits.

    Conditions are often given in Methods or a table note, not in the results
    sentence; a claim supported by several passages is the normal case, not an
    exception.
    """
    text = source["text"]
    found: List[dict] = []
    for value in missing:
        needle = util.norm_label(value)
        if len(needle) < 2:
            continue
        for block in source["blocks"]:
            seg = text[block["start"]:block["end"]]
            if needle not in util.norm_label(seg):
                continue
            hit = None
            for s, e in util.split_sentences(text, block["start"], block["end"])[:6]:
                if needle in util.norm_label(text[s:e]) and (e - s) >= 12:
                    if (e - s) > 400:
                        e = s + 400
                    role = "condition" if block["section"] in ("methods", "materials") else "caption"
                    if re.search(r"purchased|obtained from|supplied by|Sigma|Aladdin|purity", text[s:e], re.I):
                        break
                    hit = {"start": s, "end": e, "role": role,
                           "quote": text[s:e], "page": block["page"],
                           "section": block["section"], "block": block["bid"]}
                    break
            if hit and not any(h["start"] <= hit["end"] and hit["start"] <= h["end"] for h in found):
                found.append(hit)
            if hit:
                break
        if len(found) >= 3:
            break
    return found


def _derive_value(claim: dict, quote: str) -> Optional[Tuple[float, str]]:
    """Read the object's quantity out of the cited span when the ledger omits it.

    Only a magnitude that the span actually states can be recovered, and only
    when it is unambiguous: either it is the single magnitude in the span, or it
    sits in the clause that names the object. A wrong guess here would be a
    fabricated number, so ambiguity means no value at all.
    """
    obj = claim.get("object") or {}
    if not isinstance(obj, dict) or obj.get("value") is not None:
        return None
    mags = util.numeric_values(quote)
    mags = [m for m in mags if m[1]]          # unit required
    if not mags:
        return None
    if len(mags) == 1:
        return mags[0][0], mags[0][1]
    focus = _focus_clause(quote, claim)
    if focus and focus != quote:
        pos = quote.find(focus)
        if pos >= 0:
            in_focus = [m for m in mags if pos <= m[2] < pos + len(focus)]
            if len(in_focus) == 1:
                return in_focus[0][0], in_focus[0][1]
    label = util.norm_label(obj.get("label") or "")
    anchored = [m for m in mags if label and util.norm_label(m[1]) and util.norm_label(m[1]) in label]
    if len(anchored) == 1:
        return anchored[0][0], anchored[0][1]
    return None


def bind_claim(claim: dict, sources: Dict[str, dict]) -> dict:
    out = {
        "cid": claim.get("cid"), "statement": claim.get("statement"),
        "evidence": [], "status": "unbound", "support": 0.0, "components": {},
        "risk": 1.0, "notes": [],
    }
    refs = claim.get("evidence") or []
    if not refs:
        out["notes"].append({"code": "no_evidence", "detail": "claim carries no evidence reference"})
        return out

    best = None
    for ref in refs:
        sid = ref.get("source") or ref.get("sid")
        source = sources.get(sid)
        if source is None:
            out["notes"].append({"code": "source_unknown", "detail": f"source '{sid}' is not in the index"})
            continue
        text = source["text"]
        locator = ref.get("locator") or {}
        page = locator.get("page") if isinstance(locator, dict) else None
        hit = locate(text, ref.get("quote", ""), page, source["pages"])
        if hit is None:
            out["notes"].append({"code": "quote_not_found", "sid": sid,
                                 "detail": "quote does not occur in the source text (exact or whitespace-tolerant)",
                                 "quote_head": (ref.get("quote") or "")[:80]})
            continue
        start, end = hit["start"], hit["end"]
        verbatim = text[start:end]
        _, _, shrink_info = minimal_span(text, start, end, claim)
        cs, ce = shrink_by_support(text, start, end, claim)
        ps, pe = polish_span(text, cs, ce)
        vector = support_vector(claim, text[ps:pe], None, source["text"])
        if support_of(vector) < SUPPORT_THRESHOLD and (ps, pe) != (start, end):
            # the trimmed span lost a component: fall back to the located quote
            ps, pe = polish_span(text, start, end)
            vector = support_vector(claim, text[ps:pe], None, source["text"])
        score = support_of(vector)
        evidence = {
            "sid": sid,
            "quote": text[ps:pe],
            "start": ps,
            "end": pe,
            "prefix": prefix_suffix(text, ps, pe)[0],
            "suffix": prefix_suffix(text, ps, pe)[1],
            "page": _section_of(source, ps)[2],
            "section": _section_of(source, ps)[0],
            "block": _section_of(source, ps)[1],
            "role": _infer_role(source, ps, ref.get("role")),
            "match": "exact" if hit["exact"] else "normalised",
            "candidates": hit["candidates"],
            "support": score,
            "components": vector,
            "minimal_span": shrink_info,
            "input_quote_matches_verbatim": (ref.get("quote") or "").strip() == verbatim,
        }
        out["evidence"].append(evidence)
        if best is None or score > best["support"]:
            best = evidence

    if best is None:
        out["status"] = "unresolved"
    else:
        out["support"] = best["support"]
        out["components"] = best["components"]
        if best["support"] < SUPPORT_THRESHOLD:
            # one expansion attempt: the sentence that contains the span
            sid = best["sid"]
            source = sources[sid]
            s, e = _expand_to_sentence(source["text"], best["start"], best["end"])
            vec2 = support_vector(claim, source["text"][s:e], None, source["text"])
            score2 = support_of(vec2)
            if score2 > best["support"]:
                best.update({
                    "quote": source["text"][s:e], "start": s, "end": e,
                    "prefix": prefix_suffix(source["text"], s, e)[0],
                    "suffix": prefix_suffix(source["text"], s, e)[1],
                    "support": score2, "components": vec2, "expanded_to_sentence": True,
                })
                out["support"], out["components"] = score2, vec2
        if out["support"] < SUPPORT_THRESHOLD:
            missing = [k for k, v in out["components"].items() if v < SUPPORT_THRESHOLD]
            second = _find_second_evidence(claim, sources[best["sid"]], best["quote"], missing)
            if second:
                s, e = second["start"], second["end"]
                out["evidence"].append({
                    "sid": best["sid"], "quote": sources[best["sid"]]["text"][s:e], "start": s, "end": e,
                    "prefix": prefix_suffix(sources[best["sid"]]["text"], s, e)[0],
                    "suffix": prefix_suffix(sources[best["sid"]]["text"], s, e)[1],
                    "page": _section_of(sources[best["sid"]], s)[2],
                    "section": _section_of(sources[best["sid"]], s)[0],
                    "block": _section_of(sources[best["sid"]], s)[1],
                    "role": second["role"], "match": "exact", "candidates": 1,
                    "support": support_of(second["vector"]), "components": second["vector"],
                    "auto_added": True,
                })
                out["notes"].append({"code": "second_evidence_added",
                                     "detail": "a methods/table/caption span was added for the missing condition or magnitude"})
        out["status"] = "bound" if out["support"] >= SUPPORT_THRESHOLD else "insufficient"

    if best is not None:
        derived = _derive_value(claim, best["quote"])
        if derived:
            claim.setdefault("object", {})
            if isinstance(claim["object"], dict):
                claim["object"]["value"], claim["object"]["unit"] = derived
                vec = support_vector(claim, best["quote"], None, sources[best["sid"]]["text"])
                out["support"], out["components"] = support_of(vec), vec
                best["support"], best["components"] = out["support"], vec
                out["status"] = "bound" if out["support"] >= SUPPORT_THRESHOLD else "insufficient"
                out["notes"].append({"code": "value_derived_from_evidence",
                                     "detail": "the cited span states the quantity: %s %s" % (derived[0], derived[1])})

    if best is not None:
        missing = _missing_conditions(claim, best["quote"])
        if missing:
            extras = _find_condition_spans(claim, sources[best["sid"]], missing)
            if extras:
                for extra in extras:
                    pre_, suf_ = prefix_suffix(sources[best["sid"]]["text"], extra["start"], extra["end"])
                    out["evidence"].append({
                        "sid": best["sid"], "quote": extra["quote"], "start": extra["start"],
                        "end": extra["end"], "prefix": pre_, "suffix": suf_,
                        "page": extra["page"], "section": extra["section"], "block": extra["block"],
                        "role": extra["role"], "match": "exact", "candidates": 1,
                        "support": None, "components": {}, "auto_added": True, "for_condition": True,
                    })
                cond_text = " ".join([best["quote"]] + [e["quote"] for e in extras])
                vec = support_vector(claim, best["quote"], cond_text, sources[best["sid"]]["text"])
                if support_of(vec) >= out["support"]:
                    out["support"], out["components"] = support_of(vec), vec
                    best["support"], best["components"] = support_of(vec), vec
                    out["status"] = "bound" if out["support"] >= SUPPORT_THRESHOLD else "insufficient"
                # supplementary spans carry the claim-level support: their own
                # adequacy is already expressed by condition_present
                for extra_ev in out["evidence"]:
                    if extra_ev.get("for_condition"):
                        extra_ev["support"] = out["support"]
                        extra_ev["components"] = dict(out["components"])
                out["notes"].append({"code": "condition_evidence_added",
                                     "detail": "%d span(s) state the condition(s): %s"
                                               % (len(extras), "; ".join(missing)[:120])})

    if best is not None and out["status"] == "bound":
        # one span may be reached by two routes (second evidence and condition
        # evidence); keep the first occurrence of each offset range
        seen, unique = set(), []
        for ev in out["evidence"]:
            key = (ev.get("sid"), ev.get("start"), ev.get("end"))
            if key in seen:
                continue
            seen.add(key)
            unique.append(ev)
        if len(unique) != len(out["evidence"]):
            out["notes"].append({"code": "duplicate_evidence_removed",
                                 "detail": "%d duplicate span(s) dropped"
                                           % (len(out["evidence"]) - len(unique))})
        out["evidence"] = unique
        # the span was already minimised by _clause at selection time; only the
        # expansion path (support < threshold) can leave it unminimised
        text = sources[best["sid"]]["text"]
        if best.get("expanded_to_sentence"):
            cs, ce = shrink_by_support(text, best["start"], best["end"], claim)
            ps, pe = polish_span(text, cs, ce)
            vec3 = support_vector(claim, text[ps:pe], None, source["text"])
            if (pe - ps) < (best["end"] - best["start"]) and support_of(vec3) >= SUPPORT_THRESHOLD:
                best.update({
                    "quote": text[ps:pe], "start": ps, "end": pe,
                    "prefix": prefix_suffix(text, ps, pe)[0],
                    "suffix": prefix_suffix(text, ps, pe)[1],
                    "support": support_of(vec3), "components": vec3,
                    "minimised_by_support": True,
                })
                out["support"], out["components"] = support_of(vec3), vec3

    ambiguous = any(e["candidates"] > 1 and e["match"] == "normalised" for e in out["evidence"])
    if ambiguous:
        out["notes"].append({"code": "ambiguous_span",
                             "detail": "quote matched more than one place; page locator was used to disambiguate"})

    single_source = len(out["evidence"]) <= 1 and bool(claim.get("qualifiers"))
    out["risk"] = round(util.clamp(
        (1.0 - out["support"])
        + 0.15 * (1.0 - out["components"].get("condition_present", 1.0))
        + 0.10 * (1.0 if single_source else 0.0)
        + 0.20 * (1.0 if ambiguous else 0.0)
    ), 3)
    if out["status"] == "unresolved":
        out["risk"] = 1.0
    return out


def run(ledger: dict, index: dict) -> dict:
    sources = {s["sid"]: s for s in index["sources"]}
    results = [bind_claim(c, sources) for c in (ledger.get("claims") or [])]
    bound = sum(1 for r in results if r["status"] == "bound")
    insufficient = sum(1 for r in results if r["status"] == "insufficient")
    unresolved = sum(1 for r in results if r["status"] == "unresolved")
    return {
        "claims": len(results),
        "bound": bound,
        "insufficient": insufficient,
        "unresolved": unresolved,
        "support_pass_rate": round(bound / len(results), 4) if results else None,
        "mean_quote_chars": round(sum(len(e["quote"]) for r in results for e in r["evidence"]) /
                                  max(1, sum(len(r["evidence"]) for r in results)), 1),
        "results": results,
    }


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="bind evidence")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    work = Path(args.work)
    ledger = util.jload(args.ledger)
    index = util.jload(work / "index.json")
    report = run(ledger, index)
    util.jdump(report, args.out or (work / "bound.json"))
    print("binding: %d/%d bound, %d insufficient, %d unresolved; mean quote %s chars"
          % (report["bound"], report["claims"], report["insufficient"], report["unresolved"], report["mean_quote_chars"]))
    return 0 if report["insufficient"] == 0 and report["unresolved"] == 0 else 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))



