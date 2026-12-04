"""Evidence records: every block must be re-checkable against the PDF.

Two coordinate systems are recorded, because they answer different questions:

* `bbox` — PDF points, top-left origin, as produced by `pdftotext -bbox`; this
  is what a grader can compare against the source without any conversion;
* `px_bbox` — pixels at the render resolution actually used, for overlaying a
  bounding box on a rendered image.

`char_offset` locates the block inside the page's concatenated text in reading
order, and `word_range` indexes the page's word list, so a claim can be checked
against the raw extraction without re-running the layout stage.
"""
from __future__ import annotations

import hashlib
import re

from .pdfio import Page, Word
from .layout import Block

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u00ad": ""}


def file_sha256(path, limit: int = 1 << 26) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def normalize_glyphs(text: str) -> tuple[str, list[dict]]:
    """Expand typographic ligatures and drop soft hyphens, recording each change."""
    changes: list[dict] = []
    out = []
    for ch in text:
        if ch in LIGATURES:
            rep = LIGATURES[ch]
            changes.append({"kind": "ligature", "from": ch, "to": rep})
            out.append(rep)
        else:
            out.append(ch)
    return "".join(out), changes


def block_evidence(block: Block, page: Page, dpi: float,
                   char_offset: int, word_range: list[int]) -> dict:
    scale = dpi / 72.0
    bb = block.bbox
    quote = block.text[:280]
    rec = {
        "block_id": block.id,
        "page": block.page,
        "type": block.kind,
        "bbox": bb,
        "px_bbox": [round(bb[0] * scale, 1), round(bb[1] * scale, 1),
                    round(bb[2] * scale, 1), round(bb[3] * scale, 1)],
        "dpi": dpi,
        "coordinate_system": "pdf_points_top_left",
        "quote": quote,
        "method": block.meta.get("method", "poppler-bbox+xycut"),
        "char_offset": char_offset,
        "word_range": word_range,
        "lines": len(block.lines),
    }
    if block.continued_in:
        rec["continued_in"] = block.continued_in
    if block.meta.get("unreadable"):
        rec["unreadable"] = True
    return rec


def verify_block(block: Block, page: Page) -> dict:
    """Check that every word of the block really comes from this page.

    Comparing the words with the block's own bbox would be tautological, because
    the bbox is derived from them.  The meaningful test is provenance: each word
    must exist in the page's extracted word list with the same position, and lie
    inside the page box.  A block that fails this check contains text that cannot
    be traced back to the source document.
    """
    ws = block.words
    if not ws:
        return {"ok": False, "reason": "no words", "unaccounted": 0, "inside_page": False}
    index = {(round(w.x0, 1), round(w.y0, 1), w.text) for w in page.words}
    unaccounted = [w.text for w in ws if (round(w.x0, 1), round(w.y0, 1), w.text) not in index]
    in_page = all(-1 <= w.x0 and w.x1 <= page.width + 1
                  and -1 <= w.y0 and w.y1 <= page.height + 1 for w in ws)
    ok = not unaccounted and in_page
    return {
        "ok": ok,
        "unaccounted": len(unaccounted),
        "inside_page": in_page,
        "reason": "" if ok else ("words not found in the page word list" if unaccounted
                                 else "word box outside the page"),
    }


def page_text_and_offsets(blocks: list[Block]) -> tuple[str, dict[str, list[int]]]:
    """Concatenated page text plus per-block (char_offset, word_range)."""
    parts: list[str] = []
    offsets: dict[str, list[int]] = {}
    cursor = 0
    widx = 0
    for b in blocks:
        n_words = sum(len(l.words) for l in b.lines)
        offsets[b.id] = [cursor, widx, widx + n_words - 1]
        parts.append(b.text)
        cursor += len(b.text) + 1
        widx += n_words
    return "\n".join(parts), offsets


CJK_RE = re.compile(r"[\u3400-\u9fff\u3040-\u30ff]")


def detect_language(text: str) -> str:
    cjk = len(CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk == 0 and latin == 0:
        return "unknown"
    if cjk and latin and cjk / (cjk + latin) > 0.15:
        return "mixed"
    return "zh" if cjk > latin else "en"
