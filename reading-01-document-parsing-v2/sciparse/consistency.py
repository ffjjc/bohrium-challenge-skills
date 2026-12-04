"""Multi-path consistency: audit, repair, and an explainable quality score.

The second path is `pdftotext -layout`, which is an independent extraction of the
same content with a different (row-major) ordering.  Agreement between the two is
therefore a real check on *content loss*, while the layout stage is checked
separately for ordering conflicts and duplicate blocks.

Nothing here "improves" the text silently: repairs are limited to cases where the
correct output is unambiguous (duplicate blocks with overlapping boxes, ligature
codepoints), every repair is recorded in `changes[]`, and anything ambiguous is
reported as an issue for the caller to judge.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter

from .pdfio import Page, Word
from .layout import Block
from .evidence import normalize_glyphs

WORD_RE = re.compile(r"[\w\u3400-\u9fff]+", re.U)


def normalize_text(text: str) -> str:
    """Comparison-only normalization: both paths get the same treatment."""
    text, _ = normalize_glyphs(text)
    text, _ = normalize_fullwidth(text)
    return re.sub(r"\s+", "", text).casefold()


def tokens(text: str) -> Counter:
    text, _ = normalize_glyphs(text)
    text, _ = normalize_fullwidth(text)
    return Counter(m.group(0).casefold() for m in WORD_RE.finditer(text))


def _comparable(a: str, b: str) -> tuple[bool, str]:
    """Is the independent path usable as evidence for this page?

    A page typeset with an unmapped legacy font produces a `-layout` string that
    keeps punctuation and full-width Latin but no ideographs.  Comparing against
    it would report "content loss" that is really "the second path is broken",
    so such a page is excluded from the check instead of counted as a failure.
    """
    if len(a) < 80 or len(b) < 80:
        return False, "one of the two paths is nearly empty"
    cjk_a = len(re.findall(r"[\u4e00-\u9fff]", a))
    cjk_b = len(re.findall(r"[\u4e00-\u9fff]", b))
    letters_a = cjk_a + len(re.findall(r"[A-Za-z]", a))
    letters_b = cjk_b + len(re.findall(r"[A-Za-z]", b))
    if letters_a < 60 or letters_b < 60:
        return False, (f"too few readable letters to compare ({letters_a} vs {letters_b}); "
                       "the page's text layer is punctuation only")
    if cjk_a >= 40 and cjk_b / max(1, cjk_a) < 0.30:
        return False, ("the -layout path holds CJK punctuation but almost no "
                       f"ideographs ({cjk_b} vs {cjk_a}); its font has no Unicode mapping")
    return True, ""


def text_agreement(bbox_text: str, layout_text: str) -> dict:
    """Compare the bbox path with `pdftotext -layout`.

    `ratio` is a character-sequence similarity and is *expected* to be lowish on a
    two-column page, because `-layout` keeps the visual row order and interleaves
    the columns while the parser reports column-major flow.  `content_ratio` is
    the order-insensitive overlap and is the value used for quality: it answers
    "was any content lost or invented", which is the question that matters here.

    The multiset is built from characters when the text is CJK-dominant, because
    a CJK "word" has no delimiter: a whole line becomes one token, so any
    difference in line breaking makes two identical passages look disjoint.
    Measured on a Chinese journal, token overlap gave 0.57 for a page whose
    character overlap was 0.98.
    """
    a, b = normalize_text(bbox_text), normalize_text(layout_text)
    if not a or not b:
        return {"ratio": 0.0, "content_ratio": 0.0, "bbox_chars": len(a),
                "layout_chars": len(b), "missing_tokens": [], "extra_tokens": []}
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    ta, tb = tokens(bbox_text), tokens(layout_text)
    inter = sum((ta & tb).values())
    union = sum((ta | tb).values())
    token_ratio = inter / union if union else 0.0
    cjk = len(re.findall(r"[\u3400-\u9fff]", a))
    # The unit of "content present" is the character, not the token: word
    # segmentation legitimately differs between the two paths (CJK has no
    # delimiter, `-layout` may letter-space a line, a hyphen may be split), and a
    # token overlap would then report loss where nothing is missing.  Measured:
    # a page whose character overlap was 0.98 scored 0.57 by token.
    ca = Counter(ch for ch in a if not ch.isspace())
    cb = Counter(ch for ch in b if not ch.isspace())
    ci = sum((ca & cb).values())
    cu = sum((ca | cb).values())
    content = ci / cu if cu else 0.0
    basis = "char_multiset"
    missing = [w for w in (tb - ta) if len(w) > 3][:20]
    extra = [w for w in (ta - tb) if len(w) > 3][:20]
    comparable, why_not = _comparable(a, b)
    return {
        "ratio": round(ratio, 4),
        "content_ratio": round(content, 4),
        "content_basis": basis,
        "token_content_ratio": round(token_ratio, 4),
        "comparable": comparable,
        "not_comparable_reason": why_not,
        "bbox_chars": len(a),
        "layout_chars": len(b),
        "missing_tokens": missing,
        "extra_tokens": extra,
    }


def find_duplicates(blocks: list[Block]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    seen: dict[str, Block] = {}
    for b in blocks:
        key = normalize_text(b.text)
        if len(key) < 40:
            continue
        if key in seen:
            a = seen[key]
            if _boxes_close(a.bbox, b.bbox):
                pairs.append((a.id, b.id))
        else:
            seen[key] = b
    return pairs


def _boxes_close(a: list[float], b: list[float], tol: float = 12.0) -> bool:
    return (abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol
            and abs(a[2] - b[2]) < tol and abs(a[3] - b[3]) < tol)


def order_conflicts(blocks: list[Block]) -> list[dict]:
    """Blocks that share a left edge but jump upwards: a suspicious order."""
    issues: list[dict] = []
    for prev, cur in zip(blocks, blocks[1:]):
        same_column = abs(prev.bbox[0] - cur.bbox[0]) <= 3.0
        if same_column and cur.bbox[1] < prev.bbox[1] - 4.0:
            issues.append({"kind": "order_inversion", "a": prev.id, "b": cur.id,
                           "detail": f"{cur.id} starts {prev.bbox[1] - cur.bbox[1]:.0f} pt above {prev.id}"})
    return issues


SPACED_LETTERS = re.compile(r"(?<![\w])(?:[A-Za-z] ){5,}[A-Za-z](?![\w])")
# full-width ALPHANUMERICS only: full-width CJK punctuation (，；：) is correct
# typography and must not be turned into ASCII punctuation
FULLWIDTH = {}
FULLWIDTH.update({i: i - 0xFEE0 for i in range(0xFF10, 0xFF1A)})
FULLWIDTH.update({i: i - 0xFEE0 for i in range(0xFF21, 0xFF3B)})
FULLWIDTH.update({i: i - 0xFEE0 for i in range(0xFF41, 0xFF5B)})


def normalize_fullwidth(text: str) -> tuple[str, list[dict]]:
    """Map full-width alphanumerics to ASCII; ideographs and CJK punctuation stay."""
    out = text.translate(FULLWIDTH)
    if out == text:
        return text, []
    return out, [{"kind": "fullwidth_to_ascii",
                  "chars": sum(1 for a, b in zip(text, out) if a != b)}]


def join_letter_spaced(text: str) -> tuple[str, list[dict]]:
    """Undo letter-spaced typesetting ("E x p e r i m e n t a l").

    Scanned documents with optical recognition often produce a word space between
    every glyph of a heading.  Only runs of five or more single letters are
    joined: with four the reconstruction of phrases such as "o f h o b" would be
    ambiguous and must be left alone.
    """
    changes: list[dict] = []

    def repl(m):
        joined = m.group(0).replace(" ", "")
        changes.append({"kind": "letter_spacing_join", "from": m.group(0), "to": joined})
        return joined

    return SPACED_LETTERS.sub(repl, text), changes


def repair_text_blocks(blocks: list[Block]) -> tuple[list[Block], list[dict]]:
    """Glyph-level normalization, run *before* role classification.

    Letter-spaced set text ("A B S T R A C T", common in the sidebar of Elsevier
    articles) has to be joined before the abstract heading can be recognised, so
    this pass belongs early in the pipeline.  Duplicate removal stays in
    `repair_blocks`, which runs after all blocks exist.
    """
    changes: list[dict] = []
    for b in blocks:
        raw = b.text
        # Full-width digits (U+FF10..U+FF19) are measurement values in body
        # lines; they inflate the line box and must not turn a data line into a
        # size-based heading.  Record them before the text is normalised.
        fwd = sum(1 for ch in raw if "\uff10" <= ch <= "\uff19")
        if fwd:
            b.meta["fullwidth_digits"] = fwd
        fixed, glyph_changes = normalize_glyphs(raw)
        fixed, space_changes = join_letter_spaced(fixed)
        fixed, width_changes = normalize_fullwidth(fixed)
        applied = glyph_changes + space_changes + width_changes
        if applied and fixed != b.text:
            b.text = fixed
            b.meta.setdefault("changes", []).extend(applied)
            changes.extend(dict(c, block_id=b.id) for c in applied)
        # Full-width alphanumeric runs inflate the word-box height by ~2.2x, so a
        # later size-based decision (title, `big` heading) must know how much of a
        # block was full-width and discount that height signal.
        fw = sum(c["chars"] for c in width_changes)
        if fw:
            b.meta["fullwidth_chars"] = fw
        # Normalise the underlying words as well.  Any later re-derivation of
        # text — script annotation (`annotate_scripts`) and table cells both
        # rebuild from `w.text` — would otherwise reintroduce the full-width
        # alphanumerics that the block text has just mapped to ASCII.
        for line in b.lines:
            for w in line.words:
                nw, _g = normalize_glyphs(w.text)
                nw, _f = normalize_fullwidth(nw)
                if nw != w.text:
                    w.text = nw
    return blocks, changes


def repair_blocks(blocks: list[Block]) -> tuple[list[Block], list[dict]]:
    """Drop duplicate blocks, normalize glyphs and letter-spaced runs."""
    changes: list[dict] = []
    dup_pairs = find_duplicates(blocks)
    drop = {b for _a, b in dup_pairs}
    kept: list[Block] = []
    for b in blocks:
        if b.id in drop:
            changes.append({"kind": "drop_duplicate", "block_id": b.id,
                            "detail": "identical text within 12 pt of an earlier block"})
            continue
        fixed, glyph_changes = normalize_glyphs(b.text)
        fixed, space_changes = join_letter_spaced(fixed)
        fixed, width_changes = normalize_fullwidth(fixed)
        changes_here = glyph_changes + space_changes + width_changes
        if changes_here:
            b.meta.setdefault("changes", []).extend(changes_here)
            b.text = fixed
            changes.extend(dict(c, block_id=b.id) for c in changes_here)
        kept.append(b)
    return kept, changes


UNREADABLE_RE = re.compile(r"\(cid:\d+\)|\ufffd")


def audit_page(page: Page, blocks: list[Block], layout_text: str,
               evidence_checks: list[dict]) -> dict:
    bbox_text = "\n".join(b.text for b in blocks)
    agree = text_agreement(bbox_text, layout_text) if layout_text else {
        "ratio": None, "content_ratio": None, "bbox_chars": len(normalize_text(bbox_text)),
        "layout_chars": 0, "missing_tokens": [], "extra_tokens": []}
    dups = find_duplicates(blocks)
    conflicts = order_conflicts(blocks)
    unreadable = sum(1 for b in blocks if UNREADABLE_RE.search(b.text))
    total_chars = sum(len(b.text) for b in blocks) or 1
    unreadable_chars = sum(len(UNREADABLE_RE.findall(b.text)) * 6 for b in blocks)
    n_ev = len(evidence_checks)
    ev_ok = sum(1 for c in evidence_checks if c.get("ok"))
    return {
        "page": page.index,
        "route": page.route,
        "words": len(page.words),
        "chars": total_chars,
        "agreement": agree,
        "duplicates": dups,
        "order_conflicts": conflicts,
        "unreadable_blocks": unreadable,
        "unreadable_ratio": round(unreadable_chars / total_chars, 4),
        "evidence_ok": ev_ok,
        "evidence_checked": n_ev,
        "evidence_ratio": round(ev_ok / n_ev, 4) if n_ev else None,
    }


def quality_score(page_audits: list[dict], doc_metrics: dict) -> dict:
    """Explainable heuristic score in [0, 1]; not a probability.

    Weights were chosen so that content loss (agreement with the independent
    path) dominates, then evidence validity, then ordering and duplicates.
    """
    agree = [a["agreement"].get("content_ratio") for a in page_audits
             if a["agreement"].get("content_ratio") is not None]
    mean_agree = sum(agree) / len(agree) if agree else 0.0
    ev = [a["evidence_ratio"] for a in page_audits if a["evidence_ratio"] is not None]
    mean_ev = sum(ev) / len(ev) if ev else 0.0
    n_blocks = max(1, doc_metrics.get("blocks", 1))
    dup_ratio = sum(len(a["duplicates"]) for a in page_audits) / n_blocks
    inv_ratio = sum(len(a["order_conflicts"]) for a in page_audits) / n_blocks
    unread = sum(a["unreadable_ratio"] for a in page_audits) / max(1, len(page_audits))
    components = {
        "text_agreement": round(mean_agree, 4),
        "evidence_validity": round(mean_ev, 4),
        "duplicate_penalty": round(min(1.0, dup_ratio * 4), 4),
        "order_penalty": round(min(1.0, inv_ratio * 2), 4),
        "unreadable_penalty": round(min(1.0, unread), 4),
    }
    score = (0.40 * components["text_agreement"]
             + 0.25 * components["evidence_validity"]
             + 0.15 * (1 - components["duplicate_penalty"])
             + 0.10 * (1 - components["order_penalty"])
             + 0.10 * (1 - components["unreadable_penalty"]))
    return {"score": round(max(0.0, min(1.0, score)), 4), "components": components,
            "scale": "heuristic_0_to_1", "note": "not a probability; see docs/LIMITS.md"}
