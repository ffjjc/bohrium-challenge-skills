"""Stage 1 - read the case, extract the paper, build a回查 index.

Produces ``index.json``: per source, page table, block table (page / section /
kind / character offsets), tables, figure captions, pages that need vision
review, and bibliographic metadata that was actually found in the text.

No metadata is invented: a field that cannot be read stays null and is listed in
``not_reported``.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from . import util

MATERIAL_KEYS = (
    "materials", "sources", "documents", "files", "input_files", "papers",
    "attachments", "resources", "inputs",
)

SECTION_WORDS = {
    "abstract": "abstract",
    "introduction": "introduction",
    "background": "introduction",
    "results": "results",
    "results and discussion": "results",
    "discussion": "discussion",
    "conclusion": "conclusion",
    "conclusions": "conclusion",
    "methods": "methods",
    "method": "methods",
    "materials and methods": "methods",
    "experimental": "methods",
    "experimental section": "methods",
    "experimental procedures": "methods",
    "experiments": "results",
    "experimental results": "results",
    "evaluation": "results",
    "experimental evaluation": "results",
    "references": "references",
    "bibliography": "references",
    "acknowledgements": "back",
    "acknowledgments": "back",
    "author contributions": "back",
    "competing interests": "back",
    "data availability": "back",
    "supplementary information": "back",
}

HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s*)?([A-Za-z][A-Za-z \-]{2,40})\s*$")
TOP_LEVEL_RE = re.compile(r"^\d{1,2}\.?\s+[A-Z][A-Za-z][A-Za-z \-]{3,50}$")
CAPTION_FIG_RE = re.compile(r"^\s*(?:Fig\.?|Figure|FIGURE)\s*(\d+[A-Za-z]?)\s*[.:|]?\s*", re.IGNORECASE)
CAPTION_TAB_RE = re.compile(r"^\s*(?:Table|TABLE)\s*(\d+[A-Za-z]?)\s*[.:|]?\s*", re.IGNORECASE)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")


class MaterialError(RuntimeError):
    """Raised when a declared material cannot be read."""


# --------------------------------------------------------------------------- #
# case discovery
# --------------------------------------------------------------------------- #
def _as_material(item, base: Path, ordinal: int) -> Optional[dict]:
    if isinstance(item, str):
        return {"path": item, "base": base}
    if isinstance(item, dict):
        for key in ("path", "file", "filepath", "file_path", "filename", "uri", "url"):
            if isinstance(item.get(key), str):
                return {"path": item[key], "base": base, "meta": item}
        if isinstance(item.get("text"), str) and item["text"].strip():
            return {"inline": item["text"], "meta": item}
    return None


def discover_case(case_path: Path) -> tuple[str, List[dict], dict]:
    """Return (case_id, materials, raw case object)."""
    data = util.jload(case_path)
    if not isinstance(data, dict):
        raise MaterialError("case.json must be a JSON object")
    case_id = data.get("case_id", data.get("id", case_path.stem))
    base = case_path.parent
    mats: List[dict] = []
    seen = set()

    def push(entry):
        if entry is None:
            return
        key = entry.get("path") or ("<inline:%d>" % len(mats))
        if key in seen:
            return
        seen.add(key)
        mats.append(entry)

    for key in MATERIAL_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            for item in value:
                push(_as_material(item, base, len(mats)))
        elif isinstance(value, dict):
            if any(k in value for k in ("path", "file", "text")):
                push(_as_material(value, base, len(mats)))
            else:
                for name, item in value.items():
                    entry = _as_material(item, base, len(mats))
                    if entry is not None and entry.get("meta") is None:
                        entry["name"] = name
                    push(entry)

    if not mats:
        for key, value in data.items():
            if isinstance(value, str) and re.search(r"\.(pdf|txt|md|markdown|json)$", value, re.I):
                push({"path": value, "base": base})
    if not mats:
        raise MaterialError("no readable material declared in case.json "
                            "(looked for keys: %s)" % ", ".join(MATERIAL_KEYS))
    return str(case_id), mats, data


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #
def _docx_text(path: Path) -> str:
    """Extract paragraph text from a .docx without third-party packages.

    Word files are zip archives; word/document.xml holds the paragraphs. Tables are
    flattened to tab-separated cell text so the parser still sees the values.
    """
    import zipfile

    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise MaterialError("cannot read docx %s: %s" % (path, exc))
    xml = re.sub(r"</w:p>", "\n\n", xml)
    xml = re.sub(r"</w:tc>", "\t", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    text = (xml.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
               .replace("&quot;", '"').replace("&apos;", "'"))
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def _html_text(raw: str) -> str:
    """Strip tags and scripts from HTML/XHTML, keeping block boundaries."""
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|table|section)>", "\n\n", raw)
    raw = re.sub(r"(?i)</t[dh]>", "\t", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = (raw.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
              .replace("&nbsp;", " ").replace("&quot;", '"'))
    return re.sub(r"\n{3,}", "\n\n", raw).strip() + "\n"


def _delimited_text(raw: str) -> str:
    """Keep tabular text readable for the parser: one record per line."""
    lines = [ln.rstrip() for ln in raw.replace("\r\n", "\n").split("\n") if ln.strip()]
    return "\n".join(lines) + "\n"


def _run_pdftotext(pdf: Path, out_txt: Path) -> str:
    """Extract text in reading order.

    ``-layout`` is deliberately not used: it preserves the physical layout, so on
    two-column papers the left and right columns are interleaved line by line and
    every sentence is destroyed. The default mode lets poppler's layout analysis
    emit one column at a time, which is what claim extraction needs. Table rows
    survive because pdftotext keeps intra-row spacing.
    """
    exe = shutil.which("pdftotext")
    if not exe:
        raise MaterialError("pdftotext not found on PATH; cannot read %s" % pdf.name)
    cmd = [exe, "-enc", "UTF-8", "-eol", "unix", str(pdf), str(out_txt)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not out_txt.exists():
        raise MaterialError("pdftotext failed for %s: %s" % (pdf.name, (proc.stderr or "").strip()[:300]))
    return util.read_text(out_txt)


def _is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False


def _heading_of(line: str) -> Optional[str]:
    raw = line.strip().strip(".")
    if not raw or len(raw) > 60:
        return None
    m = HEADING_RE.match(raw)
    if not m:
        return None
    key = re.sub(r"\s+", " ", m.group(1).strip().lower())
    if key in SECTION_WORDS:
        return SECTION_WORDS[key]
    return None


def _table_shape(lines: List[str]) -> Optional[dict]:
    rows = []
    for line in lines:
        cells = [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]
        if len(cells) >= 2:
            rows.append(cells)
    if len(rows) >= 3 and max(len(r) for r in rows) >= 2:
        return {"header": rows[0], "rows": rows[1:], "n_rows": len(rows), "n_cols": max(len(r) for r in rows)}
    return None


def _page_alnum(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def parse_metadata(text: str, first_pages: str) -> dict:
    doi = None
    m = DOI_RE.search(first_pages)
    if m:
        doi = m.group(1).rstrip(".,;)")
    years = [int(y) for y in YEAR_RE.findall(first_pages)]
    year = max(years) if years else None
    license_hint = None
    low = re.sub(r"\s+", " ", first_pages.lower())
    for pat, label in (
        (r"creative commons attribution 4\.0", "CC BY 4.0"),
        (r"creative commons attribution-noncommercial", "CC BY-NC"),
        (r"creative commons", "Creative Commons (variant not parsed)"),
        (r"all rights reserved", "All rights reserved"),
    ):
        if re.search(pat, low):
            license_hint = label
            break
    return {"doi": doi, "year": year, "license": license_hint}


def _byline_like(line: str) -> bool:
    """True when a line looks like a list of authors rather than a headline."""
    if len(line) > 90:
        return True
    caps = re.findall(r"\b[A-Z][a-z]+\b", line)
    return line.count(",") >= 2 and len(caps) >= 3


def _guess_title(pages: List[str]) -> Optional[str]:
    """Title line, joined with following lines when the headline wraps (Nature style)."""
    if not pages:
        return None
    lines = [util.ws_norm(x) for x in pages[0].split("\n")[:40]]
    for i, s in enumerate(lines):
        if len(s) < 25 or len(s) > 220:
            continue
        if re.search(r"https?://|doi|received|accepted|www\.|article", s, re.I):
            continue
        if sum(ch.isalpha() for ch in s) < 20:
            continue
        title = s
        for nxt in lines[i + 1:i + 3]:
            if not nxt:
                break
            if len(title) + len(nxt) > 220:
                break
            # a wrapped headline continues in lower case, or in capitals when the
            # first line already ends mid-phrase ("... Critical Additively" +
            # "Manufactured Ti-6Al-4V"); a byline, an affiliation or a heading
            # does not continue it
            continues = nxt[0].islower() or (
                nxt[0].isupper() and not _name_like(nxt) and len(title) >= 35
                and not _byline_like(nxt)
                and not AFFILIATION_RE.search(nxt) and not re.search(r"abstract|introduction", nxt, re.I))
            if not continues:
                break
            title = title + " " + nxt
        return title
    return None


AFFILIATION_RE = re.compile(
    r"universit|institut|laborator|\binc\b|research|department|dept\.?|college|school|"
    r"center|centre|academy|google|microsoft|facebook|deepmind|nvidia|amazon|tencent|"
    r"alibaba|hospital|clinic|foundation|group\b", re.I)


def _name_like(line: str) -> bool:
    """True for "Kaiming He" style lines, as printed one name per line on arXiv."""
    if re.search(r"[A-Za-z]\d|\d[A-Za-z]", line or ""):
        return False      # a material grade or model name ("Ti-6Al-4V"), not a person
    s = re.sub(r"[\d\*†‡§¶,]+", " ", line).strip()
    if not s or len(s) > 60 or AFFILIATION_RE.search(s):
        return False
    words = s.split()
    if not 2 <= len(words) <= 5:
        return False
    return all(re.match(r"^[A-Z][A-Za-z'\-\.]*$", w) for w in words)


def _guess_authors(pages: List[str], title: Optional[str]) -> List[str]:
    if not pages:
        return []
    lines = pages[0].split("\n")
    start = 0
    if title:
        for i, line in enumerate(lines[:40]):
            if title[:30] in util.ws_norm(line):
                start = i
                break
    parts: List[str] = []
    title_words = set(re.findall(r"[A-Za-z]{3,}", (title or "").lower()))
    for line in lines[start:start + 40]:
        s = util.ws_norm(line)
        if len(s) > 200:  # the abstract begins; the byline is above it
            break
        if not s:
            continue
        if re.search(r"https?://|\bdoi\b|@", s, re.I):
            continue
        if _name_like(s):
            if len(set(re.findall(r"[A-Za-z]{3,}", s.lower())) & title_words) >= 2:
                continue   # a fragment of the wrapped headline, not a person
            # names printed one per line, affiliations possibly interleaved
            parts.extend([p.strip() for p in re.split(r",|&", s) if p.strip()])
            continue
        if AFFILIATION_RE.search(s):
            continue
        if s.count(",") >= 1 and re.search(r"[A-Z][a-z]+", s):
            chunk = [p.strip(" .&") for p in re.split(r",|&", re.sub(r"\d+(,\d+)*", "", s))]
            chunk = [p for p in chunk if 3 <= len(p) <= 60]
            if chunk:
                parts.extend(chunk)
                continue
        if parts:
            break  # byline block ended
    parts = [re.sub(r"^(?:and|&)\s+", "", p).strip() for p in parts if p]
    parts = [p for p in parts if p and p.lower() != (title or "").lower()]
    return parts[:24] if len(parts) >= 2 else []


def index_source(entry: dict, sid: str, work_dir: Path) -> dict:
    base = Path(entry.get("base", "."))
    source = {
        "sid": sid, "path": None, "kind": None, "title": None, "authors": [],
        "year": None, "doi": None, "version": None, "license": None,
        "sha256": None, "text_sha256": None, "chars": 0, "pages": [], "blocks": [],
        "tables": [], "figures": [], "needs_vision": [], "not_reported": [],
    }
    if entry.get("inline") is not None:
        text = entry["inline"]
        source.update(path="<inline>", kind="inline")
    else:
        path = Path(entry["path"])
        if not path.is_absolute():
            path = (base / path).resolve()
        if not path.exists():
            raise MaterialError("material not found: %s" % path)
        source["path"] = str(path)
        raw = path.read_bytes()
        source["sha256"] = util.sha256_bytes(raw)
        if path.suffix.lower() == ".pdf" or _is_pdf(path):
            out_txt = work_dir / f"{sid}.txt"
            text = _run_pdftotext(path, out_txt)
            source["kind"] = "pdf"
        elif path.suffix.lower() == ".json":
            payload = util.jload(path)
            if isinstance(payload, dict) and isinstance(payload.get("text"), str):
                text = payload["text"]
            else:
                text = json.dumps(payload, ensure_ascii=False, indent=2)
            source["kind"] = "json"
        elif path.suffix.lower() in (".docx", ".doc"):
            text = _docx_text(path)
            source["kind"] = "docx"
        elif path.suffix.lower() in (".html", ".htm", ".xml"):
            text = _html_text(util.read_text(path))
            source["kind"] = "html"
        elif path.suffix.lower() in (".tsv", ".csv"):
            text = _delimited_text(util.read_text(path))
            source["kind"] = "table"
        else:
            text = util.read_text(path)
            source["kind"] = "text"
        if source["sha256"] is None:
            source["sha256"] = util.sha256_bytes(path.read_bytes())

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    source["text_sha256"] = util.sha256_text(text)
    source["chars"] = len(text)

    # pages ---------------------------------------------------------------- #
    pages: List[str] = text.split("\f")
    while pages and not pages[-1].strip():
        # pdftotext ends the document with a form feed; do not count the empty tail
        pages.pop()
    if not pages:
        pages = [text]
    offset = 0
    page_spans = []
    for i, page_text in enumerate(pages, start=1):
        page_spans.append({"page": i, "start": offset, "end": offset + len(page_text), "chars": len(page_text)})
        offset += len(page_text) + 1  # the form feed character itself
    source["pages"] = page_spans

    # blocks --------------------------------------------------------------- #
    blocks = []
    section = "front"
    for pidx, page_text in enumerate(pages, start=1):
        p_start = page_spans[pidx - 1]["start"]
        cursor = 0
        bidx = 0
        for chunk in re.split(r"\n\s*\n", page_text):
            chunk_start = page_text.find(chunk, cursor)
            if chunk_start < 0:
                chunk_start = cursor
            cursor = chunk_start + len(chunk)
            raw = chunk
            if not raw.strip():
                continue
            head_line = raw.strip().split("\n")[0]
            new_section = _heading_of(head_line)
            if new_section is None and TOP_LEVEL_RE.match(head_line.strip()):
                # a numbered top-level heading ends the previous section even when
                # its title is not one of the known ones ("3. Deep Residual Learning")
                new_section = "body"
            kind = "text"
            label = None
            m_fig = CAPTION_FIG_RE.match(raw.strip())
            m_tab = CAPTION_TAB_RE.match(raw.strip())
            if m_tab:
                kind, label = "table-caption", m_tab.group(1)
            elif m_fig:
                kind, label = "figure-caption", m_fig.group(1)
            if new_section:
                section = new_section
            stripped_lines = [ln for ln in raw.split("\n") if ln.strip()]
            table = None
            if kind == "text" and len(stripped_lines) >= 3:
                table = _table_shape(stripped_lines)
                if table:
                    kind = "table"
            block = {
                "bid": f"p{pidx}-b{bidx}",
                "page": pidx,
                "section": section,
                "kind": kind,
                "start": p_start + chunk_start,
                "end": p_start + chunk_start + len(raw),
                "text": raw,
            }
            if label:
                block["label"] = label
            blocks.append(block)
            if table:
                source["tables"].append({
                    "tid": f"p{pidx}-t{bidx}", "bid": block["bid"], "page": pidx,
                    "header": table["header"], "rows": table["rows"],
                    "n_rows": table["n_rows"], "n_cols": table["n_cols"],
                })
            if kind == "figure-caption":
                source["figures"].append({
                    "fid": f"p{pidx}-f{bidx}", "page": pidx, "bid": block["bid"],
                    "label": f"Fig. {label}", "caption": util.ws_norm(raw)[:500],
                })
            bidx += 1
    source["blocks"] = blocks

    for span, page_text in zip(page_spans, pages):
        if source["kind"] == "pdf" and _page_alnum(page_text) < 400:
            source["needs_vision"].append(span["page"])

    first_pages = "\n".join(pages[:2])
    meta = parse_metadata(text, first_pages)
    if not meta["license"]:
        # publisher licences are often stated on the last page only
        meta["license"] = parse_metadata("", text)["license"]
    source["doi"] = meta["doi"]
    source["year"] = meta["year"]
    source["license"] = meta["license"]
    source["title"] = (entry.get("meta") or {}).get("title") or _guess_title(pages)
    source["authors"] = (entry.get("meta") or {}).get("authors") or _guess_authors(pages, source["title"])
    source["version"] = (entry.get("meta") or {}).get("version")

    for field in ("title", "authors", "year", "doi", "license"):
        value = source[field]
        if value in (None, "", []):
            source["not_reported"].append(field)
    source["text"] = text
    return source


def build_index(case_path: Path, work_dir: Path) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    case_id, mats, raw_case = discover_case(case_path)
    sources: List[dict] = []
    notes: List[str] = []
    for i, entry in enumerate(mats, start=1):
        sid = entry.get("meta", {}).get("id") or f"S{i}"
        try:
            sources.append(index_source(entry, sid, work_dir))
        except MaterialError as exc:
            notes.append({"kind": "material_unavailable", "material": entry.get("path") or "<inline>", "reason": str(exc)})
    index = {
        "schema": util.SCHEMA_INDEX,
        "case_id": case_id,
        "built_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "tool": "nanoev-ingest/1.0",
        "case_keys": sorted(raw_case.keys()),
        "sources": sources,
        "notes": notes,
    }
    util.jdump(index, work_dir / "index.json")
    return index


def summarise(index: dict) -> str:
    lines = [f"case_id: {index['case_id']}"]
    for src in index["sources"]:
        lines.append(
            "source %s: %s | %s pages | %d chars | %d blocks | %d tables | %d figures | doi=%s year=%s"
            % (src["sid"], src["path"], len(src["pages"]), src["chars"], len(src["blocks"]),
               len(src["tables"]), len(src["figures"]), src["doi"], src["year"])
        )
        if src["needs_vision"]:
            lines.append("  pages needing vision check: %s" % src["needs_vision"])
        if src["not_reported"]:
            lines.append("  not reported in text: %s" % ", ".join(src["not_reported"]))
    for note in index["notes"]:
        lines.append("note: %s (%s)" % (note["reason"], note["material"]))
    return "\n".join(lines)


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="build the source index")
    ap.add_argument("--case", required=True)
    ap.add_argument("--work", required=True)
    args = ap.parse_args(argv)
    index = build_index(Path(args.case), Path(args.work))
    print(summarise(index))
    return 0 if index["sources"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
