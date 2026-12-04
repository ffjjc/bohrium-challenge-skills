"""Formulas, equation numbers, superscript/subscript recovery and symbol table.

The extraction path (`pdftotext -bbox`) flattens `m²`, `CO₂` and `10⁻³` into
`m2`, `CO2` and `10-3`.  The geometry survives, however: a script run is set in a
smaller size and offset from the baseline, which is measurable per word box.
On a published article 4.4 % of words on page 1 are below 0.78x the median word
height, so the signal is common enough to matter.

We never invent LaTeX for a formula: the output keeps the original glyph
sequence plus `<sup>/<sub>` markup and the exact bbox, and marks formulas whose
glyphs could not be decoded (`(cid:)`, U+FFFD) as unreadable.
"""
from __future__ import annotations

import re
import statistics
from collections import OrderedDict

from .layout import Block, TERMINAL

MATH_CHARS = set("=+−-×÷±∓≈≤≥≠∑∏∫∮√∂∇∞∈∉⊂⊃∪∩→←↔⇒⇔·⋅°%")
GREEK = set("αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΥΦΨΩϵϑϕϖ")
EQ_NUMBER_RE = re.compile(r"\(\s*(\d{1,3}(?:\.\d+)?|[A-Z]\.?\d+|[ivxlc]{1,5})\s*\)\s*$")
DEFINITION_RE = re.compile(
    r"\b(?:where|with)\s+([A-Za-zα-ωΑ-Ω][\wα-ωΑ-Ω]*)\s+"
    r"(?:is|are|denotes|denote|represents|represent|stands for)\b",
    re.I)
UNREADABLE = re.compile(r"\(cid:\d+\)|\ufffd")


def _math_score(text: str) -> int:
    return sum(1 for ch in text if ch in MATH_CHARS or ch in GREEK)


EQ_NUMBER_ONLY_RE = re.compile(r"^\(\s*(\d{1,3}(?:\.\d+)?|[A-Z]\.?\d+|[ivxlc]{1,5})\s*\)$")


def merge_equation_numbers(blocks: list[Block], page_width: float) -> list[Block]:
    """Re-attach a right-aligned equation number to the formula on its line.

    Layout treats the number strip as its own region (the gap between a centred
    formula and its number is wider than any word space), so the two arrive as
    separate blocks, sometimes far apart in reading order.  Pairing is therefore
    done by vertical overlap, not by block adjacency.
    """
    nums = [b for b in blocks
            if EQ_NUMBER_ONLY_RE.match(b.text.strip()) and b.bbox[0] > 0.55 * page_width]
    if not nums:
        return blocks
    used: set[str] = set()
    out: list[Block] = []
    for b in blocks:
        if b.id in used or b in nums:
            continue
        cy = (b.bbox[1] + b.bbox[3]) / 2
        for n in nums:
            if n.id in used:
                continue
            ncy = (n.bbox[1] + n.bbox[3]) / 2
            if abs(ncy - cy) <= 0.6 * max(b.h, n.h) and n.bbox[0] >= b.bbox[2] - 2:
                b.lines.extend(n.lines)
                b.text = f"{b.text} {n.text}".strip()
                b.meta["equation_number"] = n.text.strip()
                b.meta["merged_number_block"] = n.id
                used.add(n.id)
                break
        out.append(b)
    out.extend(n for n in nums if n.id not in used)
    return out


def detect_equations(blocks: list[Block], body_center_x: float, page_width: float) -> list[dict]:
    """Mark display equations in place and return their records."""
    equations: list[dict] = []
    for b in blocks:
        if b.kind in ("running_head", "running_foot", "table", "caption", "empty"):
            continue
        text = b.text.strip()
        if not text or len(text) > 300:
            continue
        number = b.meta.get("equation_number", "")
        if not number:
            m = EQ_NUMBER_RE.search(text)
            if m:
                number = f"({m.group(1)})"
                text = text[: m.start()].strip()
        score = _math_score(text)
        centered = abs((b.bbox[0] + b.bbox[2]) / 2 - body_center_x) < 0.09 * page_width
        looks_math = score >= 2 or "=" in text
        single = len(b.lines) <= 2
        if looks_math and single and (centered or number):
            b.kind = "equation"
            b.meta["equation_number"] = number
            b.meta["equation_text"] = text
            b.meta["unreadable"] = bool(UNREADABLE.search(text))
            equations.append({
                "number": number,
                "page": b.page,
                "block_id": b.id,
                "bbox": b.bbox,
                "text": text,
                "unreadable": b.meta["unreadable"],
            })
    return equations


def _script_flags(block: Block) -> list[list[str]]:
    """Per line, per word: '', 'sup' or 'sub', from box height and baseline."""
    flags: list[list[str]] = []
    for line in block.lines:
        words = line.words
        hs = [w.h for w in words]
        if not hs:
            flags.append([])
            continue
        line_h = statistics.median(hs)
        main = [w for w in words if w.h >= 0.85 * line_h] or words
        top = min(w.y0 for w in main)
        baseline = max(w.y1 for w in main)
        out: list[str] = []
        for w in words:
            kind = ""
            if w.h < 0.85 * line_h:
                if w.y1 <= baseline - 0.28 * line_h and w.y0 <= top + 0.35 * line_h:
                    kind = "sup"
                elif w.y0 >= top + 0.30 * line_h and w.y1 >= baseline - 0.18 * line_h:
                    kind = "sub"
            out.append(kind)
        flags.append(out)
    return flags


def annotate_scripts(block: Block) -> str:
    """Rebuild block text with <sup>/<sub> markup derived from geometry."""
    flags = _script_flags(block)
    pieces: list[str] = []
    for line, line_flags in zip(block.lines, flags):
        first_in_line = True
        for w, flag in zip(line.words, line_flags):
            if flag:
                # a script run is set flush against its base glyph
                pieces.append(f"<{flag}>{w.text}</{flag}>")
            else:
                pieces.append(("" if first_in_line else " ") + w.text)
            first_in_line = False
        pieces.append(" ")
    text = "".join(pieces)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def build_symbol_table(blocks: list[Block], equations: list[dict]) -> list[dict]:
    """Symbols used in formulas, with first occurrence and an optional definition.

    `meaning` is filled only from an explicit definition sentence in the body
    ("where x is ..."); otherwise it stays null with a status marker.
    """
    definitions: dict[str, str] = {}
    for b in blocks:
        if b.kind not in ("paragraph", "abstract"):
            continue
        for m in DEFINITION_RE.finditer(b.text):
            sym = m.group(1)
            tail = b.text[m.end(): m.end() + 120].strip(" ,;:")
            definitions.setdefault(sym, tail.split(". ")[0][:120])

    table: "OrderedDict[str, dict]" = OrderedDict()
    eq_ids = {e["block_id"] for e in equations}
    for b in blocks:
        if b.id not in eq_ids:
            continue
        html = b.meta.get("text_html") or annotate_scripts(b)
        for m in re.finditer(r"([A-Za-zα-ωΑ-Ω])(?:<(sup|sub)>(.*?)</\2>)?", html):
            sym, script = m.group(1), m.group(2)
            if sym not in GREEK and not script:
                continue  # plain latin letters are too noisy to list without a script
            key = f"{sym}_{script}" if script else sym
            if key in table:
                continue
            table[key] = {
                "symbol": sym,
                "script": script or "",
                "first_occurrence": {
                    "page": b.page,
                    "block_id": b.id,
                    "char_offset": m.start(),
                },
                "context": html[max(0, m.start() - 40): m.end() + 40],
                "meaning": definitions.get(sym),
                "status": "defined" if definitions.get(sym) else "not_defined_in_text",
            }
    return list(table.values())


def annotate_all(blocks: list[Block]) -> None:
    for b in blocks:
        if b.kind in ("equation", "paragraph", "abstract", "caption"):
            b.meta.setdefault("text_html", annotate_scripts(b))
