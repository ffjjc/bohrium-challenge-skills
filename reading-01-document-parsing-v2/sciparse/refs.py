"""Reference list parsing: split entries, recover year / DOI / authors."""
from __future__ import annotations

import re

ENTRY_START = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s+")
YEAR_RE = re.compile(r"\((19|20)\d{2}[a-z]?\)|(?:^|[,;\s])((?:19|20)\d{2})[a-z]?(?=[,;.\s]|$)")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
URL_RE = re.compile(r"https?://\S+")


def split_entry_text(text: str) -> list[str]:
    """A single block may hold several numbered entries (dense two-column lists)."""
    text = text.strip()
    if not text:
        return []
    starts = [m.start() for m in re.finditer(r"(?:(?<=^)|(?<=\s))\[\d{1,3}\]\s", text)]
    if len(starts) >= 2:
        parts = []
        for i, s in enumerate(starts):
            e = starts[i + 1] if i + 1 < len(starts) else len(text)
            parts.append(text[s:e].strip())
        return [p for p in parts if p]
    return [text]


def parse_entry(text: str, block_id: str, page: int) -> dict:
    m = ENTRY_START.match(text)
    index = None
    if m:
        index = int(m.group(1) or m.group(2))
    years = [g for pair in YEAR_RE.findall(text) for g in pair if g]
    doi = DOI_RE.search(text)
    url = URL_RE.search(text)
    return {
        "index": index,
        "page": page,
        "block_id": block_id,
        "text": text,
        "year": years[-1] if years else None,
        "doi": doi.group(0).rstrip(".,;)") if doi else None,
        "url": url.group(0).rstrip(".,;)") if url else None,
    }


def collect(blocks: list) -> list[dict]:
    entries: list[dict] = []
    for b in blocks:
        if b.kind != "reference_entry":
            continue
        for part in split_entry_text(b.text):
            entries.append(parse_entry(part, b.id, b.page))
    # a reference section without an explicit heading: numbered entries at the end
    if not entries:
        tail = [b for b in blocks if b.kind == "paragraph"][-12:]
        for b in tail:
            if ENTRY_START.match(b.text) and YEAR_RE.search(b.text):
                entries.append(parse_entry(b.text, b.id, b.page))
    return entries
