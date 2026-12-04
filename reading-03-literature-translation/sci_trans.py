#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sci_trans.py - deterministic backbone for evidence-aligned scientific translation.

The script never calls a language model. It prepares the translation plan, checks
the agent's translations against machine-verifiable constraints, and assembles the
contract-shaped deliverable. Translation itself is performed by the calling agent
from the batch files this script writes.

Subcommands
-----------
prepare   read case + material -> plan.json, batches/*.json, blocks.jsonl
check     read translations -> checks.json, repair/*.json
assemble  write result.json, bilingual.md, glossary.tsv, qa_ledger.json
selftest  run an internal end-to-end smoke test (no network, no model)

Exit codes: 0 ok (including "completed with findings"), 2 usage or input error.
Every subcommand writes a diagnostic file before exiting, so a failure still
leaves inspectable state.

Python 3.8+, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION = "2.1.0"
SCHEMA = "scitrans/v1"

# --------------------------------------------------------------------------
# small io helpers
# --------------------------------------------------------------------------


def jdump(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def jload(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def read_jsonl(path):
    rows = []
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def write_jsonl(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class InputError(Exception):
    """Raised when the input cannot be read at all."""


# --------------------------------------------------------------------------
# document reading
# --------------------------------------------------------------------------


def _run(cmd):
    try:
        proc = subprocess.run(cmd, capture_output=True)
        return proc.returncode, proc.stdout
    except Exception:
        return 1, b""


def pdf_text(path, pdftotext=None):
    """Return (text, backend). Prefers pdftotext -layout, then bare, then pypdf."""
    exe = pdftotext or "pdftotext"
    for args in (["-layout", "-enc", "UTF-8"], ["-enc", "UTF-8"]):
        code, out = _run([exe] + args + [str(path), "-"])
        if code == 0 and out and len(out.strip()) > 40:
            return out.decode("utf-8", "replace"), "pdftotext" + ("-layout" if "-layout" in args else "")
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = [(p.extract_text() or "") for p in reader.pages]
        text = "\f".join(pages)
        if len(text.strip()) > 40:
            return text, "pypdf"
    except Exception:
        pass
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        text = "\f".join(page.get_text() for page in doc)
        if len(text.strip()) > 40:
            return text, "pymupdf"
    except Exception:
        pass
    raise InputError(
        "no PDF text backend produced text; install pdftotext or provide a .txt/.md copy"
    )


def html_text(raw):
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    import html as _html

    return _html.unescape(raw)


def docx_text(path):
    """Extract paragraph text from a .docx (zip + WordprocessingML, standard library only)."""
    import zipfile

    with zipfile.ZipFile(str(path)) as z:
        names = [n for n in z.namelist() if n in ("word/document.xml",)]
        if not names:
            raise InputError(f"docx has no word/document.xml: {path}")
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    import html as _html

    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    lines = []
    for para in paras:
        # a paragraph may be split over several runs; join the text nodes in order
        runs = re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, re.S)
        line = _html.unescape("".join(runs)).strip()
        if line:
            lines.append(re.sub(r"[ \t]{2,}", " ", line))
    return "\n\n".join(lines)


def tex_text(raw):
    """Reduce a LaTeX source to readable prose while keeping section titles in place."""
    s = re.sub(r"(?m)(?<!\\)%.*$", "", raw)
    # drop float environments entirely: their captions are re-extracted from the PDF path
    s = re.sub(r"\\begin\{(figure|table|algorithm|listing)\*?\}.*?\\end\{\1\*?\}", " ", s, flags=re.S)
    s = re.sub(r"\\(?:sub)*section\*?\{([^}]*)\}", r"\n\n\1\n\n", s)
    s = re.sub(r"\\(?:paragraph|title|caption)\*?\{([^}]*)\}", r"\n\n\1\n\n", s)
    s = re.sub(r"\\(?:cite|ref|eqref|label)\{([^}]*)\}", r" [\1] ", s)
    s = re.sub(r"\$[^$]*\$", " ", s)
    s = re.sub(r"\\begin\{equation\*?\}.*?\\end\{equation\*?\}", " ", s, flags=re.S)
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", " ").replace("}", " ").replace("~", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def read_document(path, pdftotext=None):
    p = Path(path)
    if not p.exists():
        raise InputError(f"material not found: {p}")
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        text, backend = pdf_text(p, pdftotext)
        return text, {"path": str(p), "kind": "pdf", "backend": backend, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    if suffix in (".html", ".htm"):
        raw = p.read_text(encoding="utf-8", errors="replace")
        return html_text(raw), {"path": str(p), "kind": "html", "backend": "regex", "sha256": sha256_text(raw)}
    if suffix == ".docx":
        text = docx_text(p)
        if len(text.strip()) < 40:
            raise InputError(f"docx produced no text (empty document?): {p}")
        return text, {"path": str(p), "kind": "docx", "backend": "zip/xml",
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    if suffix in (".tex", ".latex"):
        raw = p.read_text(encoding="utf-8", errors="replace")
        text = tex_text(raw)
        if len(text.strip()) < 40:
            raise InputError(f"tex produced no prose: {p}")
        return text, {"path": str(p), "kind": "tex", "backend": "regex",
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    if suffix == ".json":
        data = jload(p, {})
        for key in ("text", "content", "body", "passage"):
            if isinstance(data.get(key), str) and len(data[key]) > 20:
                return data[key], {"path": str(p), "kind": "json-inline", "backend": "json", "sha256": sha256_text(data[key])}
        raise InputError(f"json material has no text field: {p}")
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = p.read_text(encoding=enc)
            if text.strip():
                return text, {"path": str(p), "kind": suffix.lstrip(".") or "txt", "backend": f"text/{enc}", "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        except Exception:
            continue
    raise InputError(f"cannot decode material: {p}")


# --------------------------------------------------------------------------
# block segmentation
# --------------------------------------------------------------------------

HEAD_WORDS = (
    "abstract|introduction|background|related work|motivation|"
    "methods?|materials and methods|experimental|experiments?|results?|"
    "discussion|conclusions?|concluding remarks|acknowledge?ments?|"
    "references|bibliography|appendix|supplementary"
)
RE_NUMBERED_HEAD = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+([A-Z][^\n]{0,90})$")
RE_NAMED_HEAD = re.compile(r"^\s*(" + HEAD_WORDS + r")\s*:?\s*$", re.I)
RE_ROMAN_HEAD = re.compile(r"^\s*([IVX]{1,5})\.\s+([A-Z][A-Z0-9 ,\-:&/()']{2,70})$")
RE_CAPS_HEAD = re.compile(r"^\s*([A-Z][A-Z0-9 ,\-:&/()']{3,70})$")


def despace_caps(s):
    """'R ESULTS' -> 'RESULTS': join a dropped capital with the following caps word."""
    return re.sub(r"\b([A-Z])\s+([A-Z]{2,})\b", r"\1\2", s)


def norm_section(s):
    """Normalise a section label so 'IV. Results' and 'results' compare equal."""
    s = re.sub(r"^\s*(?:[IVX]{1,5}|\d+(?:\.\d+)*)[.)]?\s+", "", s or "")
    return re.sub(r"[^0-9a-z]+", " ", s.lower()).strip()


def decolumnize(lines):
    """Recover reading order for two-column layouts produced by pdftotext -layout.

    A page gutter shows up as a run of >=4 spaces at a stable character offset. Lines
    with exactly one such run are split at the gutter; the left parts are emitted in
    order, then the right parts, which is the reading order of a two-column page.
    Lines with several wide gaps (table rows) are left untouched.
    """
    by_page = {}
    for pg, line in lines:
        by_page.setdefault(pg, []).append(line)
    out = []
    for pg in sorted(by_page):
        page_lines = by_page[pg]
        positions = []
        for line in page_lines:
            runs = [m.start() for m in re.finditer(r"\s{4,}", line)]
            good = [r for r in runs if 12 <= r <= len(line) - 12]
            if line.strip() and not line.strip().startswith("|") and good:
                positions.append(good[0])
        gutter = None
        if positions:
            positions.sort()
            clusters = []
            for p in positions:
                if clusters and p - clusters[-1][-1] <= 8:
                    clusters[-1].append(p)
                else:
                    clusters.append([p])
            best = max(clusters, key=len)
            n_lines = len([1 for l in page_lines if l.strip()])
            if len(best) >= max(6, int(0.25 * n_lines)):
                gutter = best[len(best) // 2]
        if gutter is None:
            out.extend((pg, line) for line in page_lines)
            continue
        left, right = [], []
        for line in page_lines:
            runs = [r for r in (m.start() for m in re.finditer(r"\s{4,}", line))
                    if 8 <= r <= len(line) - 8]
            if runs:
                near = min(runs, key=lambda r: abs(r - gutter))
                if abs(near - gutter) <= 12:
                    lpart = line[:near].rstrip()
                    rpart = line[near:].strip()
                    if lpart.strip():
                        left.append(lpart)
                    if rpart:
                        right.append(rpart)
                    continue
            left.append(line)
        out.extend((pg, line) for line in left)
        out.extend((pg, line) for line in right)
    return out
RE_CAPTION = re.compile(r"^\s*(fig(?:ure)?\.?|table|scheme|algorithm|box)\s*\d+[a-z]?\b", re.I)
RE_VENUE = re.compile(r"^(?:\d+(?:st|nd|rd|th)\s+)?(?:Annual\s+)?(?:Conference|Proceedings|Workshop)\b|^©|^Copyright\b", re.I)
RE_FOOTNOTE_START = re.compile(r"^[∗†‡*]\s|^Equal contribution|^Corresponding author|^These authors", re.I)
RE_TABLE_ROW = re.compile(r"\S\s{2,}\S.*\s{2,}\S")
MATH_SYMBOLS = set("=+−-×÷∑∫∂√±≈≤≥∞∈∝⊥∥∠αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΘΛΞΠΣΦΨΩ^_{}<>|")


def _is_math_line(line):
    s = line.strip()
    if not s:
        return False
    if s.startswith("$$") or (s.startswith("$") and s.endswith("$") and len(s) > 2):
        return True
    hits = sum(1 for ch in s if ch in MATH_SYMBOLS)
    letters = sum(1 for ch in s if ch.isalpha())
    return hits >= 3 and letters <= max(12, len(s) * 0.45) and "=" in s


def build_blocks(text, meta=None):
    meta = meta or {}
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = []
    page = 1
    for raw in raw_lines:
        if "\f" in raw:
            parts = raw.split("\f")
            for i, part in enumerate(parts):
                lines.append((page, part))
                if i < len(parts) - 1:
                    page += 1
        else:
            lines.append((page, raw))

    # drop standalone page numbers, arXiv stamps and venue footers
    cleaned = []
    for pg, line in lines:
        s = line.strip()
        if re.fullmatch(r"\d{1,3}", s):
            continue
        if re.match(r"^arxiv:\s*\S+\s*\[", s, re.I):
            continue
        if RE_VENUE.match(s):
            continue
        if re.search(r"\b[A-Z]\s+[A-Z]{2,}\b", s):
            line = descaped_line = despace_caps(line)
        cleaned.append((pg, line))

    cleaned = decolumnize(cleaned)

    # merge hyphenated line breaks inside running text
    merged = []
    for pg, line in cleaned:
        if merged and line.strip():
            prev_pg, prev = merged[-1]
            if prev.rstrip().endswith("-") and re.match(r"^[a-z]", line.strip()):
                if not prev.rstrip().endswith("--"):
                    cont = line.strip()
                    head = cont.split()[0] if cont.split() else cont
                    sep = "-" if "-" in head else ""
                    merged[-1] = (prev_pg, prev.rstrip()[:-1] + sep + cont)
                    continue
        merged.append((pg, line))

    blocks = []
    buf = []
    buf_page = 1
    section = []
    in_refs = False

    def flush(btype="para"):
        nonlocal buf, buf_page
        body = "\n".join(x[1].strip() for x in buf).strip()
        if body:
            path = " > ".join(section) if section else ""
            use_type = "reference" if (in_refs and btype == "para") else btype
            blocks.append({
                "bid": f"B{len(blocks) + 1:03d}",
                "btype": use_type,
                "page": buf_page,
                "section": path,
                "text": body,
            })
        buf = []

    for pg, line in merged:
        s = line.strip()
        if not s:
            flush()
            continue
        cand = despace_caps(s) if (s.upper() == s or re.match(r"^[IVX]+\.\s+[A-Z]\s", s)) else s
        named = RE_NAMED_HEAD.match(cand)
        numbered = RE_NUMBERED_HEAD.match(cand)
        roman = RE_ROMAN_HEAD.match(cand)
        caps = None
        if not (named or numbered or roman) and len(cand) >= 6 and "  " not in cand:
            m_caps = RE_CAPS_HEAD.match(cand)
            if m_caps and len(m_caps.group(1).split()) >= 1 and cand.upper() == cand:
                caps = m_caps
        is_head = bool(named or roman or caps
                       or (numbered and len(s) < 100 and not s.endswith(".")))
        if RE_CAPTION.match(s):
            flush()
            buf_page = pg
            buf.append((pg, s))
            flush("caption")
            continue
        if is_head and len(cand) < 100:
            flush()
            if named:
                title, level = named.group(1), 1
            elif numbered:
                title, level = numbered.group(2), len(numbered.group(1).split("."))
            elif roman:
                title, level = roman.group(2), 1
            else:
                title, level = caps.group(1), 1
            title = re.sub(r"\s+", " ", title).strip()
            if title.isupper():
                title = title.title()
            section = section[: max(0, level - 1)] + [title]
            buf_page = pg
            buf.append((pg, title))
            flush("heading")
            if re.match(r"(?i)^(references|bibliography)$", title):
                in_refs = True
            continue
        if in_refs and re.match(r"^\[\d{1,3}\]", s):
            flush()
            buf_page = pg
            buf.append((pg, line))
            continue
        if _is_math_line(s) and len(s) < 200:
            flush()
            buf_page = pg
            buf.append((pg, s))
            flush("equation")
            continue
        if not buf:
            buf_page = pg
        buf.append((pg, line))
    flush()

    # table detection on paragraphs that look like aligned columns
    for blk in blocks:
        if blk["btype"] == "para" and "\n" in blk["text"]:
            rows = [ln for ln in blk["text"].split("\n") if ln.strip()]
            if len(rows) >= 2 and sum(1 for ln in rows if RE_TABLE_ROW.search(ln)) >= max(2, len(rows) // 2):
                blk["btype"] = "table"
        if blk["btype"] == "para" and RE_FOOTNOTE_START.match(blk["text"]):
            blk["btype"] = "footnote"

    # front matter: everything before the first real section heading on the first page
    first_head = None
    for i, blk in enumerate(blocks):
        if blk["btype"] == "heading" and re.match(r"(?i)^(" + HEAD_WORDS + r")", blk["text"]):
            first_head = i
            break
    if first_head is not None and first_head <= 8:
        for blk in blocks[:first_head]:
            if blk["btype"] in ("para", "table"):
                blk["btype"] = "frontmatter"
        for blk in blocks[:max(1, first_head)]:
            t = blk["text"]
            if blk["btype"] == "frontmatter" and len(t) < 140 and not re.search(r"@|univers|institut|google|research|inc\.|ltd", t, re.I):
                blk["btype"] = "title"
                break
    return blocks


# --------------------------------------------------------------------------
# sentence segmentation
# --------------------------------------------------------------------------

ABBREV = {
    "e.g", "i.e", "et al", "fig", "figs", "eq", "eqs", "vs", "cf", "resp",
    "approx", "no", "nos", "ref", "refs", "sec", "tab", "dr", "prof", "st",
    "al", "etc", "min", "max", "ca", "viz", "suppl",
}
RE_MASK = [
    # citations and bracketed numbers
    r"\[[0-9][0-9,\s\-–]*\]",
    # author-year citations
    r"\((?:[A-Z][A-Za-z\-']+(?:\s+(?:et al\.?|and|&)\s*[A-Z]?[A-Za-z\-']*)?,?\s*\d{4}[a-z]?(?:;\s*[^()]{0,60})?)\)",
    # figure/table/equation references
    r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Eq\.?|Eqs\.?|Equation|Section|Sec\.?|Appendix|Algorithm)\s*\d+[a-z]?(?:\.\d+)?[a-z]?",
    # decimals, ranges, percentages, scientific notation
    r"[-+±]?\d+(?:[.,]\d+)?(?:\s?[×x]\s?10\^?[-+]?\d+)?\s?%?",
    # DOI / URL
    r"https?://\S+|10\.\d{4,9}/\S+",
    # inline math and symbols
    r"\$[^$]{1,80}\$",
]

RE_SENT_END = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9\"'(\[])")


def _mask(text):
    """Replace protected spans by NUL so sentence splitting cannot cut inside them."""
    chars = list(text)
    spans = []
    for pat in RE_MASK:
        for m in re.finditer(pat, text):
            spans.append((m.start(), m.end()))
    for start, end in spans:
        for i in range(start, end):
            if chars[i] not in "\n":
                chars[i] = "\x00"
    return "".join(chars), spans


def split_sentences(text, min_chars=12):
    masked, _ = _mask(text)
    pieces = []
    start = 0
    for m in RE_SENT_END.finditer(masked):
        end = m.start()
        cand = text[start:end].strip()
        if cand:
            tail = re.sub(r"[^A-Za-z.]", "", cand.split()[-1] if cand.split() else "").lower().rstrip(".")
            if tail in ABBREV:
                continue
            pieces.append((start, end))
            start = m.end()
    if start < len(text):
        pieces.append((start, len(text)))
    merged = []
    for s, e in pieces:
        chunk = text[s:e].strip()
        if not chunk:
            continue
        if merged and len(chunk) < min_chars:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return [text[s:e].strip() for s, e in merged if text[s:e].strip()]


def merge_to_paragraphs(segments, max_chars=1200):
    """Group consecutive sentence segments of one block into paragraph-sized units.

    Sentence units give the tightest alignment; paragraph units give the model the whole
    paragraph as context, which is what fluent prose needs on a long paper. Heading, caption,
    table and reference segments stay as they are.
    """
    out = []
    buf = None
    for seg in segments:
        if seg["btype"] in ("heading", "caption", "equation", "reference", "title", "table_row"):
            if buf:
                out.append(buf)
                buf = None
            out.append(seg)
            continue
        if buf is None or seg["bid"] != buf["bid"] or len(buf["source"]) + len(seg["source"]) > max_chars:
            if buf:
                out.append(buf)
            buf = dict(seg)
            buf["sids"] = [seg["sid"]]
            buf["sentences"] = 1
            continue
        buf["source"] = buf["source"].rstrip() + " " + seg["source"].lstrip()
        buf["sids"].append(seg["sid"])
        buf["sentences"] += 1
    if buf:
        out.append(buf)
    return out


def segment_blocks(blocks):
    segments = []
    for blk in blocks:
        if blk["btype"] == "frontmatter":
            continue
        if blk["btype"] in ("heading", "caption", "equation", "reference", "title"):
            segments.append({
                "sid": f"{blk['bid']}.S01",
                "bid": blk["bid"],
                "btype": blk["btype"],
                "page": blk["page"],
                "section": blk["section"],
                "source": blk["text"],
            })
            continue
        if blk["btype"] == "table":
            rows = [r for r in blk["text"].split("\n") if r.strip()]
            for i, row in enumerate(rows, 1):
                segments.append({
                    "sid": f"{blk['bid']}.R{i:02d}",
                    "bid": blk["bid"],
                    "btype": "table_row",
                    "page": blk["page"],
                    "section": blk["section"],
                    "source": row.strip(),
                })
            continue
        sents = split_sentences(re.sub(r"\s*\n\s*", " ", blk["text"]))
        if not sents:
            continue
        for i, sent in enumerate(sents, 1):
            segments.append({
                "sid": f"{blk['bid']}.S{i:02d}",
                "bid": blk["bid"],
                "btype": blk["btype"],
                "page": blk["page"],
                "section": blk["section"],
                "source": sent,
            })
    return segments


# --------------------------------------------------------------------------
# protection inventory
# --------------------------------------------------------------------------

UNIT_MAP = {
    "mg": ["mg", "毫克"], "g": ["g", "克"], "kg": ["kg", "千克"], "μg": ["μg", "微克"],
    "ng": ["ng", "纳克"], "ml": ["mL", "ml", "毫升"], "l": ["L", "l", "升"],
    "μl": ["μL", "μl", "微升"], "mm": ["mm", "毫米"], "cm": ["cm", "厘米"],
    "μm": ["μm", "微米"], "nm": ["nm", "纳米"], "km": ["km", "千米"],
    "s": ["s", "秒"], "ms": ["ms", "毫秒"], "min": ["min", "分钟"], "h": ["h", "小时", "时"],
    "d": ["d", "天", "日"], "k": ["K", "开尔文"], "°c": ["°C", "℃", "摄氏度"],
    "hz": ["Hz", "赫兹"], "khz": ["kHz", "千赫"], "mhz": ["MHz", "兆赫"], "ghz": ["GHz", "吉赫"],
    "v": ["V", "伏"], "mv": ["mV", "毫伏"], "a": ["A", "安"], "ma": ["mA", "毫安"],
    "w": ["W", "瓦"], "kw": ["kW", "千瓦"], "pa": ["Pa", "帕"], "kpa": ["kPa", "千帕"],
    "mpa": ["MPa", "兆帕"], "bar": ["bar", "巴"], "da": ["Da", "道尔顿"],
    "kda": ["kDa", "千道尔顿"], "bp": ["bp", "碱基对"], "kb": ["kb", "千碱基"],
    "gb": ["GB", "吉字节"], "mb": ["MB", "兆字节"], "tb": ["TB", "太字节"],
    "mol": ["mol", "摩尔"], "mmol": ["mmol", "毫摩尔"], "μm": ["μm", "微米"],
    "μM": ["μM", "微摩尔"], "mM": ["mM", "毫摩尔"], "nM": ["nM", "纳摩尔"], "M": ["M", "摩尔/升"],
    "%": ["%", "％"], "ppm": ["ppm", "百万分之一"],
    "ev": ["eV", "电子伏"], "mev": ["meV", "毫电子伏"], "kv": ["kV", "千伏"],
    "rpm": ["rpm", "转/分"], "vol": ["vol%", "体积分数"], "wt": ["wt%", "质量分数"],
}

RE_NUM = re.compile(r"(?<![\w.])[-+±]?\d+(?:[.,]\d+)?(?:\s?[×x]\s?10\^?[-+]?\d+)?")
RE_CITE = re.compile(r"\[[0-9][0-9,\s\-–]*\]")
RE_FIGREF = re.compile(r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Eq\.?|Eqs\.?|Equation|Section|Sec\.?|Appendix|Algorithm)\s*\d+[a-z]?(?:\.\d+)?[a-z]?")
RE_DOI = re.compile(r"\b10\.\d{4,9}/[^\s,;]+")
RE_URL = re.compile(r"https?://\S+")
RE_GREEK = re.compile(r"[α-ωΑ-Ω]")
RE_MATHVAR = re.compile(r"\$[^$]{1,80}\$|\b[a-zA-Z]_[a-zA-Z0-9{}]+\b|\b[a-zA-Z]\s?=\s?[-+]?\d")
RE_CHEM = re.compile(r"\b(?:[A-Z][a-z]?\d?){2,6}\b")
RE_ACRONYM = re.compile(r"\b[A-Z]{2,8}s?\b")
ROMAN_OR_COMMON = {"II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII", "XIII",
                   "ET", "AL", "VS", "IE", "EG", "EQ", "FIG", "TAB", "SI", "PDF", "URL",
                   "DOI", "HTML", "XML", "JSON", "CSV", "API"}


def _is_acronym(token):
    """True for a term that a Chinese scientific text keeps in Latin letters.

    All-caps tokens of 2-8 letters, or mixed-case tokens carrying a digit or a plus sign
    (HER2, HER2+, scRNA), minus Roman numerals and formatting abbreviations.
    """
    t = (token or "").strip()
    if not t:
        return False
    if t.upper() in ROMAN_OR_COMMON:
        return False
    if re.fullmatch(r"[A-Z]{2,8}s?", t):
        return True
    if len(t) >= 3 and re.search(r"\d", t) and re.match(r"^[A-Za-z][A-Za-z0-9+\-]*\+?$", t):
        return True
    return False


def _norm_literal(s):
    return re.sub(r"\s+", "", s).lower()


KNOWN_UNITS = {
    "%", "‰", "°C", "℃", "mg", "g", "kg", "μg", "ng", "mL", "ml", "L", "l", "μL", "μl", "μl",
    "mm", "cm", "μm", "um", "nm", "km", "s", "ms", "min", "h", "d", "K", "Hz", "kHz", "MHz",
    "GHz", "V", "mV", "kV", "A", "mA", "W", "kW", "mW", "Pa", "kPa", "MPa", "bar", "Da", "kDa",
    "bp", "kb", "GB", "MB", "TB", "mol", "mmol", "μM", "mM", "nM", "M", "eV", "meV", "rpm",
    "ppm", "at%", "vol%", "wt%",
}
_KNOWN_LOWER = {u.lower(): u for u in KNOWN_UNITS}


def _known_unit(token):
    return token in KNOWN_UNITS or token.lower() in _KNOWN_LOWER


def _unit_forms(unit):
    """Accepted renderings of a unit; exact case first, so μM (molar) never reads as μm."""
    if unit in UNIT_MAP:
        return UNIT_MAP[unit]
    if unit.lower() in UNIT_MAP:
        return UNIT_MAP[unit.lower()]
    return [unit]


def _looks_like_formula(token):
    if len(token) < 3:
        return False
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d?\+?){2,8}", token):
        return False
    caps = len(re.findall(r"[A-Z]", token))
    digits = len(re.findall(r"\d", token))
    return caps >= 2 and (digits >= 1 or len(token) >= 5)


def extract_protect(segment):
    """Return a list of typed protection tokens with bindings for one segment."""
    text = segment["source"]
    out = []
    used = []

    def add(kind, literal, unit=None, start=None):
        out.append({
            "kind": kind,
            "literal": literal,
            "sid": segment["sid"],
            "unit": unit,
            "start": start,
        })
        used.append((start, start + len(literal)))

    for m in RE_URL.finditer(text):
        add("url", m.group(0).rstrip(".,;"), start=m.start())
    for m in RE_DOI.finditer(text):
        add("doi", m.group(0).rstrip(".,;"), start=m.start())
    for m in RE_CITE.finditer(text):
        add("cite", m.group(0), start=m.start())
    for m in RE_FIGREF.finditer(text):
        add("ref", m.group(0), start=m.start())
    for m in RE_MATHVAR.finditer(text):
        add("math", m.group(0), start=m.start())
    for m in RE_GREEK.finditer(text):
        add("greek", m.group(0), start=m.start())
    for m in RE_NUM.finditer(text):
        unit = None
        tail = text[m.end(): m.end() + 8]
        um = re.match(r"\s?(%|‰|°C|℃|[A-Za-zμµ]{1,4}%?|[mμµn]?[ML])(?=[\s,;.)\]/]|$)", tail)
        if um and _known_unit(um.group(1)):
            unit = um.group(1)
            # a compound unit such as mg/mL is bound as one token
            rest = tail[um.end(): um.end() + 6]
            comp = re.match(r"(/(?:mL|ml|L|l|kg|g|mg|μL|μl|dL|dl|mol|h|min|s))", rest)
            if comp:
                unit = unit + comp.group(1)
        add("num", m.group(0), unit=unit, start=m.start())
    for m in RE_CHEM.finditer(text):
        lit = m.group(0)
        # a chemical formula needs at least one element pair with a digit or two capitals in a
        # row: NaCl, CH3NH3PbI3, Pb2+, but not ordinary capitalised words like Results
        if _looks_like_formula(lit):
            add("chem", lit, start=m.start())
    # de-duplicate on (kind, literal, start) and drop numbers swallowed by citations/math
    spans = [(i["start"], i["start"] + len(i["literal"]))
             for i in out if i["kind"] in ("cite", "math", "url", "doi", "ref") and i["start"] is not None]
    out = [i for i in out if not (
        i["kind"] == "num" and i["start"] is not None
        and any(s <= i["start"] and i["start"] + len(i["literal"]) <= e for s, e in spans)
    )]
    seen = set()
    uniq = []
    for item in out:
        key = (item["kind"], item["literal"], item["start"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)
    return uniq


# --------------------------------------------------------------------------
# glossary
# --------------------------------------------------------------------------

RE_ACRO_DEF = re.compile(r"([A-Za-z][A-Za-z0-9 /\-]{3,70}?)\s*\(([A-Z]{2,8})s?\)")
LEAD_STOPWORDS = ("and", "or", "the", "a", "an", "of", "in", "on", "with", "by", "for", "to",
                  "from", "we", "that", "which", "this", "these", "those", "is", "are", "was",
                  "were", "be", "as", "at", "than", "but", "while", "when", "such", "its",
                  "their", "our", "it", "they", "he", "she")


def _clean_term_phrase(raw):
    """Turn the text left of '(ABC)' into a usable term phrase, or '' when it is not one.

    'we quantified chromosomal instability (CIN)' must yield 'chromosomal instability', not the
    whole clause, and a phrase that still carries a conjunction or a clause boundary is rejected
    rather than shipped as a glossary entry.
    """
    phrase = re.sub(r"\s+", " ", (raw or "").strip(" ,;:.")).strip()
    if not phrase:
        return ""
    words = phrase.split(" ")
    while words and words[0].lower().strip(",;:") in LEAD_STOPWORDS:
        words.pop(0)
    phrase = " ".join(words).strip(" ,;:.")
    if not phrase or len(phrase) < 4:
        return ""
    if any(ch in phrase for ch in ",;:") or len(phrase.split()) > 4:
        return ""
    low_words = phrase.lower().split()
    if any(w in LEAD_STOPWORDS for w in low_words[1:]):
        # an internal conjunction means we captured a clause fragment, not a term
        return ""
    return phrase
RE_CAP_PHRASE = re.compile(r"\b([A-Z][a-z]+(?:[ -][A-Z][a-z]+){1,3})\b")
RE_HYPHEN_TERM = re.compile(r"\b([a-z]+(?:-[a-z]+){1,2})\b")


def load_seed(path):
    """Read a seed glossary: JSON (shipped) or whitespace/tab-delimited text (external).

    JSON is either {"terms": [{"source","target","field"}, ...]} or a bare list of such rows.
    Text keeps the original  source<TAB>target<TAB>field  convention so callers can still pass
    their own TSV/TXT glossary at run time.
    """
    seed = {}
    if not path:
        return seed
    p = Path(path)
    if not p.exists():
        return seed
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    stripped = text.lstrip()
    if p.suffix.lower() == ".json" or stripped.startswith(("{", "[")):
        try:
            data = json.loads(text)
        except Exception:
            data = None
        rows = []
        if isinstance(data, dict):
            rows = data.get("terms") or []
        elif isinstance(data, list):
            rows = data
        for row in rows:
            if not isinstance(row, dict):
                continue
            src = str(row.get("source", "")).strip()
            if not src:
                continue
            seed[src.lower()] = {"zh": str(row.get("target", "")).strip(),
                                 "field": str(row.get("field", "")).strip()}
        return seed
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t") if "\t" in line else re.split(r"\s{2,}", line)
        if len(parts) >= 2 and parts[0].strip():
            seed[parts[0].strip().lower()] = {
                "zh": parts[1].strip(),
                "field": parts[2].strip() if len(parts) > 2 else "",
            }
    return seed


def collect_terms(segments, seed):
    """Return ranked term candidates with frequencies and first occurrence."""
    counts = {}
    first = {}
    order = 0
    text_all = []
    for seg in segments:
        text_all.append(seg["source"])
    joined = "\n".join(text_all)

    def bump(surface, kind, sid, ctx):
        key = surface.strip()
        if not key:
            return
        low = key.lower()
        rec = counts.setdefault(low, {"surface": key, "count": 0, "kind": kind, "sids": [], "ctx": ctx})
        if sid not in rec["sids"]:
            rec["sids"].append(sid)
        rec["count"] += 1
        first.setdefault(low, sid)

    for seg in segments:
        src = seg["source"]
        for m in RE_ACRO_DEF.finditer(src):
            phrase = _clean_term_phrase(m.group(1))
            if phrase:
                bump(phrase, "acronym_def", seg["sid"], src[:160])
            bump(m.group(2), "acronym", seg["sid"], src[:160])
        for m in RE_CAP_PHRASE.finditer(src):
            bump(m.group(1), "capitalized", seg["sid"], src[:160])
        for m in RE_HYPHEN_TERM.finditer(src):
            bump(m.group(1), "hyphen", seg["sid"], src[:160])

    # seed terms are searched directly, so a known term is locked even when it never
    # appears in a capitalised or hyphenated shape
    for key in seed:
        if len(key) < 4:
            continue
        rx = re.compile(r"(?<![A-Za-z])" + re.escape(key) + r"(?![A-Za-z])", re.I)
        for seg in segments:
            if rx.search(seg["source"]):
                bump(seg["source"][rx.search(seg["source"]).start(): rx.search(seg["source"]).end()],
                     "seed", seg["sid"], seg["source"][:160])

    candidates = []
    for low, rec in counts.items():
        if len(low) < 4 and not (rec["kind"] == "acronym" and len(low) >= 2):
            continue
        seed_hit = seed.get(low)
        is_acronym = rec["kind"] == "acronym" and _is_acronym(rec["surface"])
        score = rec["count"] * (1.0 + (0.8 if seed_hit else 0.0))
        if seed_hit:
            score += 3.0
        if rec["kind"] == "acronym":
            score += 1.0
        if rec["count"] < 2 and not seed_hit and rec["kind"] != "acronym_def" and not is_acronym:
            continue
        candidates.append({
            "source": rec["surface"],
            "count": rec["count"],
            "kind": rec["kind"],
            "first_sid": first.get(low),
            "sids": rec["sids"][:40],
            "context": rec["ctx"],
            "proposed": seed_hit["zh"] if seed_hit else "",
            "field": seed_hit["field"] if seed_hit else "",
            "score": round(score, 2),
            "locked": bool(seed_hit) or is_acronym,
            "keep_en": bool(is_acronym),
        })
    candidates.sort(key=lambda c: (-c["score"], c["source"].lower()))
    return candidates[:80]


def term_occurrences(segments, terms):
    index = []
    for term in terms:
        if not term.get("target") and not term.get("keep_en"):
            continue
        pat = re.escape(term["source"])
        if term.get("keep_en") and re.fullmatch(r"[A-Z]{2,8}", term["source"]):
            pat = pat + "s?"          # a plural acronym (PSCs) is the same term as PSC
        flags = 0 if term["source"][:1].isupper() else re.I
        rx = re.compile(r"(?<![A-Za-z])" + pat + r"(?![A-Za-z])", flags)
        for seg in segments:
            for m in rx.finditer(seg["source"]):
                index.append({"tid": term["tid"], "sid": seg["sid"], "start": m.start(), "end": m.end()})
    return index


# --------------------------------------------------------------------------
# context cues
# --------------------------------------------------------------------------

DEFAULT_CUES = {
    "neg": {
        "en": ["not", "no", "never", "none", "neither", "nor", "without", "fail", "fails", "failed", "unable", "cannot", "can't", "doesn't", "didn't", "isn't", "aren't", "absence"],
        "zh": ["不", "未", "无", "没有", "并非", "不能", "无法", "缺乏", "不会", "并没有", "非"],
    },
    "cond": {
        "en": ["if", "unless", "provided that", "only when", "in case", "whether"],
        "zh": ["如果", "若", "除非", "倘若", "在…条件下", "只有", "是否"],
    },
    "comp": {
        "en": ["higher", "lower", "greater", "smaller", "more than", "less than", "versus", "vs", "compared with", "compared to", "than", "increase", "decrease"],
        "zh": ["高于", "低于", "大于", "小于", "相比", "较", "超过", "不如", "增加", "降低"],
    },
    "concess": {
        "en": ["although", "though", "while", "whereas", "despite", "however", "nevertheless"],
        "zh": ["虽然", "尽管", "然而", "但是", "不过", "相比之下"],
    },
    "causal": {
        "en": ["because", "therefore", "thus", "hence", "consequently", "due to", "result in", "results in", "leads to", "lead to", "caused by", "owing to"],
        "zh": ["因为", "因此", "所以", "由于", "导致", "引起", "从而", "鉴于"],
    },
    "hedge": {
        "en": ["may", "might", "could", "suggest", "suggests", "suggesting", "appear", "appears", "likely", "possibly", "presumably", "seem", "seems", "indicate", "indicates", "potential", "we believe"],
        "zh": ["可能", "或许", "似乎", "提示", "表明可能", "推测", "有望", "倾向于", "大致"],
    },
}


DATA_DIR = Path(__file__).resolve().parent / "data"


def load_cues(path):
    """Read the relation-cue lexicon.

    Shipped form is JSON (data/cues.json): {"classes": {class: {"en": [...], "zh": [...]}}}.
    A caller may still pass a tab-delimited table (class<TAB>lang<TAB>word|word|...).
    """
    cues = {k: {"en": list(v["en"]), "zh": list(v["zh"])} for k, v in DEFAULT_CUES.items()}
    p = Path(path) if path else None
    if p is None:
        local = DATA_DIR / "cues.json"
        if local.exists():
            p = local
    if not (p and p.exists()):
        return cues
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    stripped = text.lstrip()
    if p.suffix.lower() == ".json" or stripped.startswith("{"):
        try:
            data = json.loads(text)
        except Exception:
            return cues
        classes = data.get("classes") if isinstance(data, dict) else None
        for cls, entry in (classes or {}).items():
            if cls not in cues or not isinstance(entry, dict):
                continue
            for lang in ("en", "zh"):
                words = entry.get(lang)
                if isinstance(words, list):
                    cues[cls][lang] = [str(w).strip() for w in words if str(w).strip()]
        return cues
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            cls, lang, words = parts[0].strip(), parts[1].strip(), parts[2]
            if cls in cues and lang in ("en", "zh"):
                cues[cls][lang] = [w.strip() for w in words.split("|") if w.strip()]
    return cues


NEG_ZH_GUARDS = (
    "不得不", "不断", "不同", "不少", "不久", "不过", "不论", "无论",
    "不符", "不便", "不良", "未来", "有待", "有待于", "不停",
    "不稳定", "不稳定性", "不确定", "不确定性", "不可逆", "不规则",
    "不对称", "不均匀", "不饱和", "不足", "不利于", "不利", "有利", "有害",
    "未配位", "未知", "未定", "非线性", "非平衡", "非晶",
)


def cue_profile(text, lexicon, lang="en"):
    """Return {class: [matched words]} for one language side of the cue lexicon.

    Chinese single-character negators are substring-prone (不断, 不仅), so common
    non-negative compounds are masked before the negation class is matched.
    """
    low = text.lower()
    found = {}
    for cls, entry in lexicon.items():
        if isinstance(entry, dict):
            words = entry.get(lang, [])
        else:
            words = entry
        haystack = low
        if cls == "neg" and lang == "zh":
            for guard in NEG_ZH_GUARDS:
                haystack = haystack.replace(guard, "＊＊")
        hits = []
        for w in words:
            if not w:
                continue
            needle = w.lower()
            if needle.endswith("-"):
                pat = r"(?<![a-z])" + re.escape(needle)
            elif re.match(r"^[a-z]", needle):
                pat = r"(?<![a-z])" + re.escape(needle) + r"(?![a-z])"
            else:
                pat = re.escape(needle)
            if cls == "neg" and lang == "en" and needle == "no":
                # "No." before a number is an abbreviation, not a negation
                if re.search(r"(?<![a-z])no\.\s*\d", haystack):
                    continue
            if re.search(pat, haystack):
                hits.append(w)
        if hits:
            found[cls] = hits
    return found


# --------------------------------------------------------------------------
# case handling
# --------------------------------------------------------------------------

MATERIAL_KEYS = ("source", "source_path", "material", "materials", "paper", "document", "input", "file", "path")
TEXT_KEYS = ("source_text", "text", "passage", "content", "body", "paragraph")
GLOSSARY_KEYS = ("glossary", "terms", "termbase", "terminology", "term_list")
TARGET_KEYS = ("target_language", "target_lang", "target", "language", "target_locale")


def _first_key(d, keys, kinds=None):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            v = d[k]
            if kinds and not isinstance(v, kinds):
                continue
            return v
    return None


def resolve_material(case, case_path):
    """Find the material path or inline text referenced by a case.json."""
    base = Path(case_path).resolve().parent if case_path else Path.cwd()

    def walk(obj, depth=0):
        if depth > 4:
            return None, None
        if isinstance(obj, dict):
            for key in MATERIAL_KEYS:
                v = obj.get(key)
                if isinstance(v, str) and v.strip():
                    cand = v.strip()
                    if "\n" in cand or len(cand) > 400:
                        return None, cand
                    for root in (base, base / "materials", base / "input", Path.cwd()):
                        p = (root / cand) if not Path(cand).is_absolute() else Path(cand)
                        if p.exists():
                            return str(p), None
                    if re.search(r"\.(pdf|txt|md|html?|json)$", cand, re.I):
                        return str(base / cand), None
                if isinstance(v, list) and v:
                    for item in v:
                        if isinstance(item, str) and re.search(r"\.(pdf|txt|md|html?)$", item, re.I):
                            for root in (base, base / "materials", Path.cwd()):
                                p = root / item
                                if p.exists():
                                    return str(p), None
                        if isinstance(item, dict):
                            got = walk(item, depth + 1)
                            if got[0] or got[1]:
                                return got
            for key in TEXT_KEYS:
                v = obj.get(key)
                if isinstance(v, str) and len(v) > 200:
                    return None, v
            for k, v in obj.items():
                if isinstance(v, (dict, list)) and k not in ("output_contract", "glossary", "terms"):
                    got = walk(v, depth + 1)
                    if got[0] or got[1]:
                        return got
        elif isinstance(obj, list):
            for item in obj:
                got = walk(item, depth + 1)
                if got[0] or got[1]:
                    return got
        return None, None

    return walk(case)


def normalize_glossary(raw):
    out = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, str):
                out.append({"source": k, "target": v})
            elif isinstance(v, dict):
                out.append({"source": v.get("source", k), "target": v.get("target", v.get("zh", ""))})
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                src = item.get("source") or item.get("en") or item.get("term") or item.get("src")
                tgt = item.get("target") or item.get("zh") or item.get("translation") or item.get("dst")
                if src:
                    out.append({"source": str(src), "target": str(tgt or ""), "scope": item.get("scope", "")})
            elif isinstance(item, str) and "=" in item:
                a, b = item.split("=", 1)
                out.append({"source": a.strip(), "target": b.strip()})
    return out


def load_case(path):
    case = jload(path, None)
    if not isinstance(case, dict):
        raise InputError(f"case.json not readable as an object: {path}")
    case_id = case.get("case_id", case.get("id", case.get("task_id", "")))
    material_path, inline = resolve_material(case, path)
    glossary_raw = _first_key(case, GLOSSARY_KEYS, (list, dict))
    target = _first_key(case, TARGET_KEYS, (str,)) or "zh"
    contract = case.get("output_contract") or case.get("output", {})
    scope = case.get("scope") or case.get("range") or {}
    return {
        "case_id": case_id,
        "case_path": str(Path(path).resolve()),
        "material_path": material_path,
        "inline_text": inline,
        "glossary": normalize_glossary(glossary_raw),
        "target": target,
        "contract": contract,
        "scope": scope,
        "raw_keys": sorted(case.keys()),
    }


def apply_scope(segments, scope):
    """Restrict segments by section keyword, page range or sid list when requested."""
    if not scope or not isinstance(scope, dict):
        return segments, {"applied": False}
    note = {"applied": True, "request": scope}
    sections = scope.get("sections") or scope.get("section")
    pages = scope.get("pages")
    sids = scope.get("sids") or scope.get("segments")
    keep = list(segments)
    if sections:
        want = [sections] if isinstance(sections, str) else list(sections)
        want_norm = [norm_section(w) for w in want]

        def hit(seg):
            sec = norm_section(seg.get("section", ""))
            if any(w and w in sec for w in want_norm):
                return True
            if not sec:
                head = norm_section(seg["source"][:60])
                return any(w and w in head for w in want_norm)
            return False
        keep = [s for s in keep if hit(s)]
    if pages:
        if isinstance(pages, str):
            m = re.findall(r"\d+", pages)
            lo, hi = (int(m[0]), int(m[-1])) if m else (1, 10 ** 6)
        else:
            lo, hi = int(pages[0]), int(pages[-1])
        keep = [s for s in keep if lo <= int(s.get("page", 0)) <= hi]
    if sids:
        keep = [s for s in keep if s["sid"] in set(sids)]
    if any((sections, pages, sids)):
        # a scoped request targets main text; footnotes are not part of the requested range
        keep = [s for s in keep if s.get("btype") != "footnote"]
        titles = [s for s in segments if s.get("btype") == "title" and s not in keep]
        if titles and not sids:
            keep = titles + keep
    note["kept"] = len(keep)
    note["total"] = len(segments)
    return keep, note


# --------------------------------------------------------------------------
# plan
# --------------------------------------------------------------------------

STYLE_CONTRACT = (
    "学术书面语；保留原文的限定、否定、因果与比较关系；不增译原文没有的事实；"
    "术语按 glossary 固定译名；保护记号逐字保留；公式与引用不得改写；"
    "中文自然，避免欧化长句；数字与单位按中文习惯书写但数值不得改动。"
)

# blocks that are carried over verbatim instead of being translated
VERBATIM_TYPES = ("reference", "equation")

# single words that are also ordinary running prose; they are only treated as terms
# where the segment itself is the label (heading/title), not inside a longer phrase
AMBIGUOUS_TERMS = {
    "abstract", "method", "methods", "model", "models", "data", "result", "results",
    "table", "figure", "section", "discussion", "introduction", "conclusion",
    "conclusions", "design", "analysis", "approach", "performance", "study",
}

# figure/table/equation cross-references may legitimately be localised
REF_FORMS = {
    "fig": "图", "figure": "图", "figs": "图", "figures": "图",
    "table": "表", "tab": "表", "tables": "表",
    "eq": "式", "equation": "式", "eqs": "式", "equations": "式",
    "section": "节", "sec": "节", "sections": "节",
}


def ref_ok(tgt, lit):
    """A cross-reference is preserved if the literal or its localised form appears."""
    if _contains_literal(tgt, lit):
        return True
    m = re.match(r"(?i)^(fig(?:ure)?s?|tabs?|tables?|eq(?:uation)?s?|sec(?:tion)?s?)\.?\s*"
                 r"(\d+[a-z]?(?:\s*[-‐–]\s*[a-z0-9]+)?)", lit)
    if not m:
        return False
    kind = REF_FORMS.get(m.group(1).lower())
    if not kind:
        return False
    num = re.sub(r"\s*[-‐–]\s*", "[-‐–]", m.group(2))
    return re.search(re.escape(kind) + r"\s*" + num, tgt, re.I) is not None


def latin_key(tok):
    """Comparison key for Latin tokens: case-folded, with a plural-tolerant stem."""
    t = tok.lower().replace("-", "")
    if len(t) > 4 and t.endswith("s"):
        t = t[:-1]
    return t


STYLE_BRIEF = {
    "register": "学术书面语，信息密度高，避免口语化与宣传式措辞",
    "terms": "glossary 中的译名逐处照用；keep_en 为 true 的条目保留拉丁原文",
    "acronyms": "首次出现给中文全称并加括号缩写，其后单用缩写",
    "literals": "数字、单位、百分比、p 值、引用编号、图表与公式编号原样保留",
    "citations": "引用标记放在句末或紧跟被引对象，不改变编号",
    "hedging": "may/might 译为「可能」，suggest 译为「提示/表明」，不升级为「证明」",
    "negation": "否定与限定范围（only if、except、unless）必须显式保留",
    "structure": "一段对一段；不合并、不拆分、不添加原文没有的解释",
}


def make_plan(segments, terms, protect_index, cues, target, batch_chars=6000, max_batch=8):
    batches = []
    cur = []
    cur_chars = 0

    def est_target(seg):
        n = len(seg["source"])
        return int(n * (0.75 if target.lower().startswith("zh") else 1.2))

    for seg in segments:
        cost = est_target(seg) + 40
        if cur and (cur_chars + cost > batch_chars or len(cur) >= max_batch):
            batches.append(cur)
            cur, cur_chars = [], 0
        cur.append(seg)
        cur_chars += cost
    if cur:
        batches.append(cur)

    term_by_sid = {}
    for occ in protect_index.get("terms", []):
        term_by_sid.setdefault(occ["sid"], set()).add(occ["tid"])
    protect_by_sid = {}
    for item in protect_index.get("protect", []):
        protect_by_sid.setdefault(item["sid"], []).append(item)

    out = []
    for i, group in enumerate(batches, 1):
        sids = [s["sid"] for s in group]
        related = sorted({t for sid in sids for t in term_by_sid.get(sid, set())})
        gl = [{"source": t["source"], "target": t["target"], "keep_en": t.get("keep_en", False)}
              for t in terms if t["tid"] in related]
        prev = []
        if out:
            prev_segs = out[-1]["_segments"][-2:]
            prev = [{"sid": s["sid"], "source": s["source"]} for s in prev_segs]
        out.append({
            "batch_id": f"b{i:03d}",
            "sids": sids,
            "section": group[0].get("section", ""),
            "segments": [{"sid": s["sid"], "source": s["source"], "btype": s["btype"]} for s in group],
            "glossary": gl,
            "prev_source": prev,
            "brief": STYLE_BRIEF,
            "protect": {sid: [p["literal"] for p in protect_by_sid.get(sid, [])] for sid in sids},
            "est_target_chars": sum(est_target(s) for s in group),
            "_segments": group,
        })
    for b in out:
        b.pop("_segments", None)
    return out


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------


def _contains_literal(target, literal):
    t = _norm_literal(target)
    lit = _norm_literal(literal)
    if lit in t:
        return True
    # percent / degree variants
    alt = lit.replace("−", "-").replace("–", "-")
    if alt in t:
        return True
    return False


def _find_unit_ok(target, number, unit):
    """Number must appear with an acceptable unit form nearby."""
    if not unit:
        return None
    forms = _unit_forms(unit)
    t = _norm_literal(target)
    for m in re.finditer(re.escape(_norm_literal(number)), t):
        window = t[m.end(): m.end() + 12]
        if any(_norm_literal(f) and window.startswith(_norm_literal(f)) for f in forms):
            return True
    # Chinese word units may precede the number ("每 5 毫克" is rare; "5 毫克" typical)
    for m in re.finditer(re.escape(_norm_literal(number)), t):
        window = t[max(0, m.start() - 12): m.start()] + t[m.end(): m.end() + 12]
        if any(_norm_literal(f) in window for f in forms):
            return True
    return False


def _sentences(text):
    if not text:
        return 0
    parts = re.split(r"(?<=[.!?。！？；;])|\n+", text)
    return len([p for p in parts if p.strip()])


def count_sentences(text):
    """Sentence count that does not split inside decimals, abbreviations or citations.

    English text needs the abbreviation guard ('e.g.', 'et al.', 'Fig.'), Chinese text needs
    only the terminal punctuation rule.
    """
    if not text:
        return 0
    sentinel = chr(1)
    s = re.sub(r"(?<=\d)\.(?=\d)", lambda m: sentinel, text)          # 3.14
    s = re.sub(r"\b(e\.g|i\.e|et al|Fig|Figs|Eq|Ref|vs|approx|ca)\.",
               lambda m: m.group(1) + sentinel, s)                    # e.g.  et al.
    return _sentences(s)


def check_translations(segments, translations, terms, cues, target):
    by_sid = {}
    for row in translations:
        sid = row.get("sid")
        if not sid:
            continue
        by_sid.setdefault(sid, []).append(row)

    findings = []
    unknown = [sid for sid in by_sid if sid not in {s["sid"] for s in segments}]
    for sid in unknown:
        findings.append({"rule": "V0_unknown_sid", "sid": sid, "severity": "hard",
                         "detail": "translation row references an id absent from the plan"})

    term_occ = {}
    for t in terms:
        if not (t.get("target") or t.get("keep_en")):
            continue
        # A term that occurs once cannot be inconsistent with itself, but its rendering can
        # still be wrong: check it as an advisory finding instead of skipping it.
        weak = not t.get("enforce", True)
        rx = re.compile(r"(?<![A-Za-z])" + re.escape(t["source"]) + r"(?![A-Za-z])", 0 if t["source"][:1].isupper() else re.I)
        ambiguous = t["source"].strip().lower() in AMBIGUOUS_TERMS
        for seg in segments:
            m = rx.search(seg["source"])
            if not m:
                continue
            if ambiguous:
                blk = seg.get("btype") in ("heading", "title")
                same = seg["source"].strip().lower().rstrip(" .:") == t["source"].strip().lower()
                if not (blk and same):
                    tail = seg["source"][m.end():m.end() + 2]
                    if tail.strip() and not tail.startswith("."):
                        continue
            entry = dict(t)
            entry["_weak"] = weak
            term_occ.setdefault(seg["sid"], []).append(entry)

    for seg in segments:
        rows = by_sid.get(seg["sid"], [])
        if not rows:
            if seg.get("btype") in VERBATIM_TYPES:
                findings.append({"rule": "V1_verbatim", "sid": seg["sid"], "severity": "note",
                                 "detail": "carried over verbatim by the assembler"})
            else:
                findings.append({"rule": "V1_missing", "sid": seg["sid"], "severity": "hard",
                                 "detail": "no translation for this segment"})
            continue
        if len(rows) > 1:
            findings.append({"rule": "V1_duplicate", "sid": seg["sid"], "severity": "hard",
                             "detail": f"{len(rows)} rows for one id"})
        tgt = (rows[0].get("t") or rows[0].get("target") or rows[0].get("translation") or "").strip()
        if not tgt:
            findings.append({"rule": "V1_empty", "sid": seg["sid"], "severity": "hard",
                             "detail": "translation is empty"})
            continue

        # V2 protection literals
        for item in extract_protect(seg):
            kind, lit = item["kind"], item["literal"]
            if kind == "ref":
                ok = ref_ok(tgt, lit)
            elif kind in ("doi", "url"):
                ok = _contains_literal(tgt, lit) or _contains_literal(tgt, lit.rstrip(".,;"))
            elif kind in ("greek",) and len(lit) == 1:
                ok = lit in tgt
            else:
                ok = _contains_literal(tgt, lit)
            if not ok:
                sev = "soft" if kind == "chem" else "hard"
                rule = "V2_chem_missing" if kind == "chem" else "V2_protect_missing"
                detail = (f"formula not preserved as written: {lit} (Unicode subscripts are fine "
                          f"if the formula is chemically identical)" if kind == "chem"
                          else f"{kind} literal not preserved: {lit}")
                findings.append({"rule": rule, "sid": seg["sid"], "severity": sev, "detail": detail})
            elif kind == "num" and item.get("unit"):
                # units are only attached when extract_protect recognised them, so any unit
                # here (including a compound such as mg/mL) is meant to survive translation
                if _find_unit_ok(tgt, lit, item["unit"]) is False:
                    findings.append({"rule": "V3_binding", "sid": seg["sid"], "severity": "hard",
                                     "detail": f"number {lit} lost its unit {item['unit']}"})

        # V4 term compliance
        for term in term_occ.get(seg["sid"], []):
            if term.get("keep_en"):
                if not _contains_literal(tgt, term["source"]):
                    findings.append({"rule": "V4_term_keep_en", "sid": seg["sid"], "severity": "soft",
                                     "detail": f"term meant to stay in source language is missing: {term['source']}"})
            else:
                if not _contains_literal(tgt, term["target"]):
                    findings.append({"rule": "V4_term", "sid": seg["sid"], "severity": "hard",
                                     "detail": f"locked rendering missing: {term['source']} -> {term['target']}"})

        # V5 relation cues
        src_cues = cue_profile(seg["source"], cues, "en")
        tgt_cues = cue_profile(tgt, cues, "zh")
        if "neg" in src_cues and "neg" not in tgt_cues:
            findings.append({"rule": "V5_polarity_missing", "sid": seg["sid"], "severity": "hard",
                             "detail": "source is negated, target shows no negation cue"})
        if "neg" in tgt_cues and "neg" not in src_cues:
            findings.append({"rule": "V5_polarity_added", "sid": seg["sid"], "severity": "hard",
                             "detail": "target adds a negation absent from the source"})
        for cls in ("hedge", "cond", "causal", "comp", "concess"):
            if cls in src_cues and cls not in tgt_cues:
                findings.append({"rule": f"V5_cue_missing_{cls}", "sid": seg["sid"], "severity": "soft",
                                 "detail": f"{cls} cue in source has no counterpart in target"})
        # a sentence-initial causal connective with no causal cue in the source is an addition
        if "causal" not in src_cues and re.match(r"^\s*(因此|所以|于是|由于|从而)", tgt):
            findings.append({"rule": "V5_cue_added_causal", "sid": seg["sid"], "severity": "soft",
                             "detail": "target opens with a causal connective absent from the source"})

        # V6 foreign residue and untranslated segments
        latin_tokens = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", tgt)
        src_tokens = re.findall(r"[A-Za-z][A-Za-z\-]{1,}", seg["source"])
        allowed = {latin_key(w) for w in src_tokens}
        # a hyphenated source token legitimises its own components (Bayes-optimal -> Bayes)
        for w in src_tokens:
            if "-" in w:
                allowed |= {latin_key(part) for part in w.split("-") if part}
        allowed |= {latin_key(t["target"]) for t in term_occ.get(seg["sid"], []) if t.get("keep_en")}
        stray = [w for w in latin_tokens if latin_key(w) not in allowed]
        if stray:
            findings.append({"rule": "V6_foreign_residue", "sid": seg["sid"], "severity": "soft",
                             "detail": "Latin tokens not present in source: " + ", ".join(sorted(set(stray))[:6])})
        if target.lower().startswith("zh"):
            # parenthetical English glosses are normal in Chinese academic prose; judge the
            # running text, not the glosses
            bare = re.sub(r"[（(][^）)]{0,120}[）)]", "", tgt)
            latin_chars = sum(1 for ch in bare if "a" <= ch.lower() <= "z")
            han = sum(1 for ch in bare if "\u4e00" <= ch <= "\u9fff")
            prose_words = len(re.findall(r"[A-Za-z]{3,}", bare))
            if prose_words >= 6 and latin_chars > 0.6 * max(1, latin_chars + han):
                findings.append({"rule": "V6_untranslated", "sid": seg["sid"], "severity": "hard",
                                 "detail": "target is mostly Latin script; segment looks untranslated"})

        # V7 length ratio, document-relative
        findings.append({"rule": "V7_ratio", "sid": seg["sid"], "severity": "note",
                         "detail": f"{len(tgt)}/{len(seg['source'])}",
                         "ratio": round(len(tgt) / max(1, len(seg["source"])), 3)})

        # V8 sentence coverage: a multi-sentence source that collapses into fewer target
        # sentences is the usual shape of a dropped clause
        src_n = count_sentences(seg["source"])
        tgt_n = count_sentences(tgt)
        if src_n >= 2 and tgt_n < src_n * 0.6:
            findings.append({"rule": "V8_sentence_drop", "sid": seg["sid"], "severity": "soft",
                             "detail": f"source has {src_n} sentences, target has {tgt_n}; check for a dropped clause"})
        elif src_n >= 1 and tgt_n > src_n * 2.5:
            findings.append({"rule": "V8_sentence_split", "sid": seg["sid"], "severity": "soft",
                             "detail": f"target has {tgt_n} sentences for {src_n} source sentences"})

    # document-level ratio outliers
    ratios = [f["ratio"] for f in findings if f["rule"] == "V7_ratio" and "ratio" in f]
    if ratios:
        ratios_sorted = sorted(ratios)
        med = ratios_sorted[len(ratios_sorted) // 2]
        for f in findings:
            if f["rule"] == "V7_ratio":
                r = f.get("ratio", med)
                if med > 0 and (r < 0.45 * med or r > 2.2 * med):
                    f["severity"] = "soft"
                    f["detail"] = f"length ratio {r} far from document median {med}"
                else:
                    f["severity"] = "note"
    return {"findings": findings, "by_sid": by_sid}


def summarize_checks(result, segments, target):
    counts = {}
    for f in result["findings"]:
        if f["severity"] == "note":
            continue
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    hard = [f for f in result["findings"] if f["severity"] == "hard"]
    soft = [f for f in result["findings"] if f["severity"] == "soft"]
    covered = len({f["sid"] for f in hard} | {f["sid"] for f in soft})
    verbatim = len([f for f in result["findings"] if f["rule"] == "V1_verbatim"])
    missing = len([f for f in hard if f["rule"] in ("V1_missing", "V1_empty", "V1_duplicate", "V0_unknown_sid")])
    return {
        "segments": len(segments),
        "findings_by_rule": counts,
        "hard": len(hard),
        "soft": len(soft),
        "segments_with_findings": covered,
        "verbatim": verbatim,
        "missing": missing,
        "coverage_ok": missing == 0,
    }


# --------------------------------------------------------------------------
# repair queue
# --------------------------------------------------------------------------


def build_repair(result, segments, translations):
    by_sid = result["by_sid"]
    src = {s["sid"]: s for s in segments}
    hard = {}
    soft = {}
    for f in result["findings"]:
        if f["severity"] == "hard":
            hard.setdefault(f["sid"], []).append(f)
        elif f["severity"] == "soft":
            soft.setdefault(f["sid"], []).append(f)

    def pack(group, name):
        rows = []
        for sid, items in group.items():
            seg = src.get(sid)
            if not seg:
                continue
            rows.append({
                "sid": sid,
                "source": seg["source"],
                "current": (by_sid.get(sid) or [{}])[0].get("t", ""),
                "issues": [{"rule": i["rule"], "detail": i["detail"]} for i in items],
            })
        return {"round": name, "count": len(rows), "segments": rows}

    return [pack(hard, "hard"), pack(soft, "soft")]


# --------------------------------------------------------------------------
# contract binding + assembly
# --------------------------------------------------------------------------

CONTRACT_ALIASES = {
    "translation": ["translation", "translated", "译文", "result", "output", "target"],
    "segments": ["segments", "pairs", "alignment", "aligned", "bilingual", "段落"],
    "glossary": ["glossary", "terms", "术语", "terminology"],
    "status": ["status", "state", "状态"],
    "case_id": ["case_id", "caseid", "id", "task_id"],
    "uncertainties": ["uncertainties", "uncertainty", "notes", "caveats", "risks", "不确定性"],
    "checks": ["checks", "qa", "quality", "findings", "检查"],
    "source": ["source", "input", "material", "来源"],
}


def bind_contract(contract, payload):
    """Fill a contract's top-level keys from the canonical payload where possible."""
    report = {"mode": "none", "filled": [], "missing": [], "extra": []}
    if not contract:
        return payload, report
    if not isinstance(contract, dict):
        report["mode"] = "unstructured"
        report["note"] = "output_contract is not an object; canonical payload kept"
        return payload, report
    out = dict(payload)
    keys = list(contract.keys())
    for key in keys:
        low = key.lower()
        filled = False
        for canon, aliases in CONTRACT_ALIASES.items():
            if low == canon.lower() or any(a in low for a in aliases):
                out[key] = payload.get(canon)
                report["filled"].append({"contract_key": key, "from": canon})
                filled = True
                break
        if not filled:
            if isinstance(contract[key], str) and len(contract[key]) < 80:
                out[key] = None
                report["missing"].append(key)
            else:
                out[key] = None
                report["missing"].append(key)
    for canon in payload:
        if canon not in keys:
            report["extra"].append(canon)
    report["mode"] = "mapped"
    report["contract_keys"] = keys
    return out, report


def sentence_count(text):
    """Sentence count used for the source/target alignment field."""
    return count_sentences(text)


def assemble(plan, segments, translations, terms, checks, case_meta, contract, outdir):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    by_sid = {}
    for row in translations:
        sid = row.get("sid")
        if sid and sid not in by_sid:
            by_sid[sid] = (row.get("t") or row.get("target") or "").strip()

    seg_rows = []
    missing = []
    for i, seg in enumerate(segments, 1):
        tgt = by_sid.get(seg["sid"], "")
        row_status = "translated"
        if not tgt:
            if seg.get("btype") in VERBATIM_TYPES:
                tgt = seg["source"]
                row_status = "verbatim"
            else:
                missing.append(seg["sid"])
                row_status = "missing"
        seg_rows.append({
            "sid": seg["sid"],
            "index": i,
            "section": seg.get("section", ""),
            "page": seg.get("page", 0),
            "btype": seg.get("btype", ""),
            "locator": f"p{seg.get('page', 0)} | {seg.get('section') or '-'} | {seg['sid']}",
            "source": seg["source"],
            "target": tgt,
            "status": row_status,
            "evidence": {
                "page": seg.get("page", 0),
                "section": seg.get("section", ""),
                "btype": seg.get("btype", ""),
                "locator": f"p{seg.get('page', 0)} | {seg.get('section') or '-'} | {seg['sid']}",
                "source_sha256": hashlib.sha256(seg["source"].encode("utf-8")).hexdigest()[:16],
            },
            "alignment": {
                "source_sentences": sentence_count(seg["source"]),
                "target_sentences": sentence_count(tgt),
            },
        })

    targets_all = "\n".join(r["target"] for r in seg_rows)
    glossary_rows = []
    for t in terms:
        keep_en = bool(t.get("keep_en"))
        if not t.get("target") and not keep_en:
            continue
        # a keep_en term keeps its Latin form, so its "rendering" is the source string itself
        rendered_form = t["source"] if keep_en else t["target"]
        rendered = rendered_form if rendered_form in targets_all else ""
        hits = [r["sid"] for r in seg_rows if rendered_form and rendered_form in r["target"]]
        glossary_rows.append({
            "source": t["source"],
            "target": t["target"] or (t["source"] if keep_en else ""),
            "keep_en": keep_en,
            "first_sid": t.get("first_sid", ""),
            "sids": t.get("sids", []),
            "basis": t.get("basis", ""),
            "rendered": rendered or ("(kept as source)" if keep_en else ""),
            "rendered_sids": hits[:40],
            "occurrences": t.get("count", 0),
        })

    hard = [f for f in checks["findings"] if f["severity"] == "hard"] if checks else []
    soft = [f for f in checks["findings"] if f["severity"] == "soft"] if checks else []
    status = "success"
    if missing:
        status = "partial"
    elif hard:
        status = "partial"
    elif checks is None:
        # nothing was verified: never report success for an unchecked run
        status = "unvalidated"

    translated = len([r for r in seg_rows if r["status"] == "translated"])
    verbatim = len([r for r in seg_rows if r["status"] == "verbatim"])
    payload = {
        "schema": SCHEMA,
        "generator": f"sci_trans/{VERSION}",
        "case_id": case_meta.get("case_id", ""),
        "status": status,
        "target_language": case_meta.get("target", "zh"),
        "source": {
            "path": Path(case_meta.get("material_path") or "").name,
            "kind": case_meta.get("kind", ""),
            "sha256": case_meta.get("sha256", ""),
            "segments": len(segments),
        },
        "translation": {
            "segments": seg_rows,
            "text": "\n\n".join(r["target"] for r in seg_rows if r["target"]),
        },
        "segments": seg_rows,
        "glossary": glossary_rows,
        "coverage": {
            "segments": len(seg_rows),
            "translated": translated,
            "verbatim": verbatim,
            "missing": len(missing),
            "translated_ratio": round(translated / max(1, len(seg_rows)), 4),
        },
        "checks": {
            "hard": len(hard),
            "soft": len(soft),
            "rules": sorted({f["rule"] for f in checks["findings"]
                             if f["severity"] in ("hard", "soft")}) if checks else [],
        },
        "quality": {
            "hard": len(hard),
            "soft": len(soft),
            "findings_by_rule": (lambda: (
                {r: sum(1 for f in checks["findings"]
                        if f["rule"] == r and f["severity"] in ("hard", "soft"))
                 for r in sorted({f["rule"] for f in checks["findings"]
                                  if f["severity"] in ("hard", "soft")})} if checks else {}
            ))(),
            "coverage_ok": not missing,
            "terms_locked": len([g for g in glossary_rows if g["target"]]),
            "terms_rendered": len([g for g in glossary_rows if g["rendered_sids"]]),
        },
        "uncertainties": [],
        "artifacts": {
            "bilingual": "bilingual.md",
            "glossary": "glossary.tsv",
            "qa_ledger": "qa_ledger.json",
            "quality_report": "quality_report.md",
            "translation": "translation.md",
        },
    }
    if missing:
        payload["uncertainties"].append({
            "kind": "missing_translation",
            "sids": missing[:50],
            "detail": f"{len(missing)} segments have no translation",
        })
    if checks is None:
        payload["uncertainties"].append({
            "kind": "not_checked",
            "detail": "checks.json was not supplied; numbers, citations, units and terms are unverified",
        })
    unresolved = [t for t in terms if not t.get("target") and not t.get("keep_en")]
    if unresolved:
        payload["uncertainties"].append({
            "kind": "term_unresolved",
            "terms": [t["source"] for t in unresolved[:20]],
            "detail": f"{len(unresolved)} candidate terms have no locked target and are absent from glossary.tsv",
        })
    for f in hard[:40]:
        payload["uncertainties"].append({
            "kind": f["rule"], "sid": f["sid"], "detail": f["detail"],
        })

    bound, creport = bind_contract(contract, payload)
    bound["_contract_report"] = creport
    jdump(bound, out / "result.json")

    # bilingual.md
    lines = [f"# Bilingual alignment - case {payload['case_id']}", "",
             f"- status: **{status}**", f"- segments: {len(seg_rows)}", f"- hard findings: {len(hard)}", ""]
    for row in seg_rows:
        lines.append(f"### {row['sid']}")
        lines.append(f"- locator: {row['locator']}")
        lines.append(f"- status: {row['status']}")
        lines.append("")
        lines.append(f"**EN** {row['source']}")
        lines.append("")
        lines.append(f"**ZH** {row['target'] or '[未译]'}")
        lines.append("")
    (out / "bilingual.md").write_text("\n".join(lines), encoding="utf-8")

    # translation.md - the readable deliverable: headings kept, source left out
    md_lines = [f"# {payload['case_id']}", ""]
    last_section = None
    for row in seg_rows:
        sec = row.get("section") or ""
        if row["btype"] == "title":
            md_lines += [f"# {row['target'] or row['source']}", ""]
            continue
        if row["btype"] == "heading":
            # the translated heading is the section marker; do not also print the raw label
            md_lines += [f"## {row['target'] or row['source']}", ""]
            last_section = sec or last_section
            continue
        if sec and sec != last_section:
            md_lines += [f"## {sec}", ""]
            last_section = sec
        if row["status"] == "missing":
            md_lines += [f"> [未译] {row['locator']}", ""]
        elif row["btype"] == "reference":
            continue
        else:
            md_lines += [row["target"] or row["source"], ""]
    (out / "translation.md").write_text("\n".join(md_lines).rstrip() + "\n", encoding="utf-8")

    # glossary.tsv
    gl_lines = ["source\ttarget\tkeep_en\tfirst_sid\tsids\tbasis"]
    for g in glossary_rows:
        gl_lines.append("\t".join([
            g["source"], g["target"], "1" if g["keep_en"] else "0",
            g["first_sid"], ",".join(g["sids"][:12]), g["basis"],
        ]))
    (out / "glossary.tsv").write_text("\n".join(gl_lines) + "\n", encoding="utf-8")

    # qa ledger
    jdump({
        "schema": SCHEMA + "/qa",
        "case_id": payload["case_id"],
        "status": status,
        "summary": payload["checks"],
        "findings": checks["findings"] if checks else [],
        "contract": creport,
        "coverage": payload["coverage"],
    }, out / "qa_ledger.json")

    # quality_report.md - one page a reviewer can read without opening the JSON
    q = payload["quality"]
    rep = [f"# Quality report - case {payload['case_id']}", "",
           f"- status: **{status}**",
           f"- segments: {payload['coverage']['segments']} "
           f"(translated {payload['coverage']['translated']}, verbatim {payload['coverage']['verbatim']}, "
           f"missing {payload['coverage']['missing']})",
           f"- checks: {q['hard']} hard / {q['soft']} soft",
           f"- locked terms: {q['terms_locked']}, rendered in target: {q['terms_rendered']}", ""]
    if q["findings_by_rule"]:
        rep += ["| rule | count |", "|-|-|"]
        rep += [f"| {r} | {n} |" for r, n in q["findings_by_rule"].items()]
        rep.append("")
    rep += ["## Residual risks", ""]
    if not missing and not hard:
        rep.append("- No blocking issue: every non-verbatim segment has a translation and no hard finding remains.")
    for u in payload["uncertainties"]:
        rep.append(f"- {u.get('kind')}: {u.get('detail')}")
    if soft:
        rep.append(f"- {len(soft)} advisory finding(s) remain; they are listed in `qa_ledger.json`.")
    (out / "quality_report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    return payload, status


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------


def cmd_prepare(args):
    case = load_case(args.case)
    if args.target:
        case["target"] = args.target
    if case["inline_text"]:
        text = case["inline_text"]
        meta = {"path": "inline", "kind": "inline", "backend": "case.json", "sha256": sha256_text(text)}
    elif case["material_path"]:
        text, meta = read_document(case["material_path"], args.pdftotext)
    else:
        raise InputError("case.json does not reference any material")
    meta["kind"] = meta.get("kind", "")

    blocks = build_blocks(text, meta)
    segments = segment_blocks(blocks)
    if getattr(args, "unit", "sentence") == "para":
        segments = merge_to_paragraphs(segments, max_chars=getattr(args, "unit_chars", 1200))
    segments, scope_note = apply_scope(segments, case.get("scope"))

    seed = load_seed(args.seed or (DATA_DIR / "terms_seed.json"))
    candidates = collect_terms(segments, seed)

    # user glossary wins over seed
    user_terms = []
    for i, g in enumerate(case.get("glossary", []), 1):
        user_terms.append({
            "tid": f"U{i:02d}",
            "source": g["source"],
            "target": g.get("target", ""),
            "keep_en": not bool(g.get("target")),
            "count": sum(1 for s in segments if re.search(r"(?<![A-Za-z])" + re.escape(g["source"]) + r"(?![A-Za-z])", s["source"], 0 if g["source"][:1].isupper() else re.I)),
            "first_sid": next((s["sid"] for s in segments if re.search(re.escape(g["source"]), s["source"], re.I)), ""),
            "sids": [s["sid"] for s in segments if re.search(re.escape(g["source"]), s["source"], re.I)][:40],
            "basis": "用户词表" if g.get("target") else "用户要求保留原文",
            "locked": True,
        })
    taken = {t["source"].lower() for t in user_terms}
    auto_terms = []
    for i, c in enumerate(candidates, 1):
        if c["source"].lower() in taken:
            continue
        auto_terms.append({
            "tid": f"T{i:03d}",
            "source": c["source"],
            "target": c["proposed"],
            "keep_en": bool(c.get("keep_en")),
            "count": c["count"],
            "first_sid": c["first_sid"],
            "sids": c["sids"],
            "context": c.get("context", ""),
            "basis": "缩写保持原形" if c.get("keep_en") else ("种子表" if c.get("locked") else ""),
            "locked": bool(c.get("locked")),
            "enforce": c["count"] >= 2 or bool(c.get("keep_en")),
            "status": ("keep_en" if c.get("keep_en")
                       else ("locked" if c.get("locked") else ("unresolved" if not c["proposed"] else "proposed"))),
            "score": c.get("score", 0),
        })
    terms = user_terms + auto_terms

    protect = []
    for seg in segments:
        protect.extend(extract_protect(seg))
    term_occ = term_occurrences(segments, terms)

    cues = load_cues(args.cues)
    batches = make_plan(segments, terms, {"terms": term_occ, "protect": protect}, cues,
                        case["target"], batch_chars=args.batch_chars, max_batch=args.max_batch)

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    write_jsonl(blocks, work / "blocks.jsonl")
    write_jsonl(segments, work / "segments.jsonl")
    write_jsonl(protect, work / "protect.jsonl")
    for b in batches:
        jdump(b, work / "batches" / f"{b['batch_id']}.json")

    plan = {
        "schema": SCHEMA + "/plan",
        "version": VERSION,
        "case": {k: case[k] for k in ("case_id", "case_path", "material_path", "target")},
        "source_meta": meta,
        "scope": scope_note,
        "counts": {
            "blocks": len(blocks),
            "segments": len(segments),
            "terms": len(terms),
            "protect": len(protect),
            "batches": len(batches),
        },
        "block_types": {t: sum(1 for b in blocks if b["btype"] == t) for t in sorted({b["btype"] for b in blocks})},
        "terms": terms,
        "batches": [b["batch_id"] for b in batches],
        "style": STYLE_CONTRACT,
        "target_language": case["target"],
        "contract": case.get("contract") or {},
    }
    jdump(plan, work / "plan.json")

    print(json.dumps({
        "ok": True,
        "case_id": plan["case"]["case_id"],
        "blocks": len(blocks),
        "segments": len(segments),
        "terms": len(terms),
        "protect": len(protect),
        "batches": len(batches),
        "work": str(work),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args):
    """Progress report: how much of the plan already has a translation.

    Cheap (no model calls) and read-only; the agent calls it between batches to stay inside the
    request budget instead of re-reading the whole translations file.
    """
    work = Path(args.work)
    plan = jload(work / "plan.json", None)
    if not plan:
        raise InputError(f"plan not readable: {work / 'plan.json'}")
    segments = read_jsonl(work / "segments.jsonl")
    trans_path = Path(args.translations) if args.translations else work / "translations.jsonl"
    rows = read_jsonl(trans_path) if trans_path.exists() else []
    done = {r.get("sid") for r in rows if (r.get("t") or r.get("target") or "").strip()}
    paras = [s for s in segments if s.get("btype") not in VERBATIM_TYPES]
    pending = [s["sid"] for s in paras if s["sid"] not in done]
    batches = plan.get("batches") or []
    batch_pending = []
    for b in batches:
        if isinstance(b, str):
            fp = work / "batches" / f"{b}.json"
            entry = jload(fp, None) or {}
            sids = [s["sid"] for s in entry.get("segments", [])]
            bid = b
        else:
            sids = [s["sid"] for s in b.get("segments", [])]
            bid = b.get("id") or b.get("name") or "?"
        if any(sid in pending for sid in sids):
            batch_pending.append(bid)
    report = {
        "ok": True,
        "plan": str(work / "plan.json"),
        "segments": len(segments),
        "translatable": len(paras),
        "translated": len([s for s in paras if s["sid"] in done]),
        "pending": len(pending),
        "verbatim": len([s for s in segments if s.get("btype") in VERBATIM_TYPES]),
        "batches": len(batches),
        "batches_pending": batch_pending,
        "next_sids": pending[:8],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_scorecard(args):
    """Mechanical quality metrics for one run, for the final message and for review.

    Reports measured quantities only (coverage, term and literal fidelity, length spread);
    it does not invent a score.
    """
    plan = jload(args.plan, None)
    if not plan:
        raise InputError(f"plan not readable: {args.plan}")
    work = Path(args.plan).parent
    segments = read_jsonl(args.segments or (work / "segments.jsonl"))
    tpath = Path(args.translations) if args.translations else (work / "translations.jsonl")
    translations = read_jsonl(tpath) if tpath.exists() else []
    checks = jload(args.checks, None) if args.checks else None
    terms = plan.get("terms", [])

    by_sid = {}
    for row in translations:
        sid = row.get("sid")
        if sid and sid not in by_sid:
            by_sid[sid] = (row.get("t") or row.get("target") or "").strip()

    translatable = [s for s in segments if s.get("btype") not in VERBATIM_TYPES]
    translated = [s for s in translatable if by_sid.get(s["sid"])]
    missing = [s["sid"] for s in translatable if not by_sid.get(s["sid"])]

    occ = term_occurrences(segments, terms)
    locked = [t for t in terms if t.get("target") or t.get("keep_en")]
    rendered = []
    for t in locked:
        needle = t.get("target") if not t.get("keep_en") else t["source"]
        hit = any(needle and _contains_literal(by_sid.get(s["sid"], ""), needle)
                  for s in segments if by_sid.get(s["sid"]))
        if hit:
            rendered.append(t["source"])

    lit_total = lit_kept = 0
    lit_missing = []
    for seg in segments:
        tgt = by_sid.get(seg["sid"])
        if not tgt:
            continue
        for item in extract_protect(seg):
            if item["kind"] not in ("num", "cite", "ref", "doi", "url", "math"):
                continue
            lit_total += 1
            if _contains_literal(tgt, item["literal"]):
                lit_kept += 1
            else:
                lit_missing.append({"sid": seg["sid"], "kind": item["kind"], "literal": item["literal"]})

    ratios = []
    for seg in translatable:
        tgt = by_sid.get(seg["sid"])
        if tgt and seg["source"]:
            ratios.append(len(re.sub(r"\s", "", tgt)) / max(1, len(re.sub(r"\s", "", seg["source"]))))
    ratios.sort()
    median_ratio = round(ratios[len(ratios) // 2], 3) if ratios else None

    soft_n = hard_n = None
    if checks:
        hard_n = len([f for f in checks.get("findings", []) if f["severity"] == "hard"])
        soft_n = len([f for f in checks.get("findings", []) if f["severity"] == "soft"])

    warnings = []
    if missing:
        warnings.append(f"{len(missing)} segments still have no translation")
    if hard_n:
        warnings.append(f"{hard_n} hard findings remain")
    if lit_missing:
        warnings.append(f"{len(lit_missing)} protected literals are not present in the target")
    if locked and len(rendered) < len(locked):
        warnings.append(f"{len(locked) - len(rendered)} locked terms never appear in the target")
    if median_ratio is not None and not (0.15 <= median_ratio <= 1.2):
        warnings.append(f"median length ratio {median_ratio} is outside the usual range")

    report = {
        "ok": True,
        "case_id": plan.get("case", {}).get("case_id", ""),
        "coverage": {"segments": len(segments), "translatable": len(translatable),
                     "translated": len(translated), "missing": len(missing),
                     "translated_ratio": round(len(translated) / max(1, len(translatable)), 4)},
        "checks": {"hard": hard_n, "soft": soft_n},
        "terms": {"locked": len(locked), "rendered": len(rendered),
                  "rate": round(len(rendered) / max(1, len(locked)), 4),
                  "unenforced_candidates": len([t for t in terms if not (t.get("target") or t.get("keep_en"))])},
        "literals": {"total": lit_total, "kept": lit_kept,
                     "rate": round(lit_kept / lit_total, 4) if lit_total else None,
                     "missing": lit_missing[:20]},
        "length_ratio_median": median_ratio,
        "warnings": warnings,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_check(args):
    plan = jload(args.plan, None)
    if not plan:
        raise InputError(f"plan not readable: {args.plan}")
    work = Path(args.plan).parent
    segments = read_jsonl(args.segments or (work / "segments.jsonl"))
    translations = read_jsonl(args.translations)
    terms = plan.get("terms", [])
    cues = load_cues(args.cues)
    result = check_translations(segments, translations, terms, cues, plan.get("target_language", "zh"))
    summary = summarize_checks(result, segments, plan.get("target_language", "zh"))
    report = {"schema": SCHEMA + "/checks", "summary": summary, "findings": result["findings"]}
    jdump(report, args.out)

    repair = build_repair(result, segments, translations)
    rdir = work / "repair"
    for item in repair:
        path = rdir / f"{item['round']}.json"
        if item["count"]:
            jdump(item, path)
        elif path.exists():
            path.unlink()  # a stale queue must not survive a clean check
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_assemble(args):
    plan = jload(args.plan, None)
    if not plan:
        raise InputError(f"plan not readable: {args.plan}")
    work = Path(args.plan).parent
    segments = read_jsonl(args.segments or (work / "segments.jsonl"))
    translations = read_jsonl(args.translations)
    checks = jload(args.checks, None) if args.checks else None
    if args.checks and checks is None:
        raise InputError(f"checks not readable: {args.checks}")
    terms = plan.get("terms", [])
    case_meta = {
        "case_id": plan.get("case", {}).get("case_id", ""),
        "material_path": plan.get("case", {}).get("material_path", ""),
        "target": plan.get("target_language", "zh"),
        "kind": (plan.get("source_meta") or {}).get("kind", ""),
        "sha256": (plan.get("source_meta") or {}).get("sha256", ""),
    }
    contract = plan.get("contract") or {}
    payload, status = assemble(plan, segments, translations, terms, checks, case_meta, contract, args.out)
    print(json.dumps({
        "ok": True,
        "status": status,
        "segments": len(segments),
        "translated": sum(1 for r in payload["segments"] if r["target"]),
        "out": str(args.out),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_merge(args):
    """Merge a repair patch into a translations file (patch wins, order preserved)."""
    base = read_jsonl(args.base)
    patch = read_jsonl(args.patch)
    overrides = {}
    for row in patch:
        sid = row.get("sid")
        if sid:
            overrides[sid] = row
    merged = []
    seen = set()
    for row in base:
        sid = row.get("sid")
        if not sid:
            continue
        merged.append(overrides.get(sid, row))
        seen.add(sid)
    for sid, row in overrides.items():
        if sid not in seen:
            merged.append(row)
    write_jsonl(merged, args.out)
    print(json.dumps({
        "ok": True,
        "base": len(base),
        "patched": len(overrides),
        "out_rows": len(merged),
        "out": str(args.out),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_selftest(args):
    """End-to-end smoke test with a synthetic bilingual fixture."""
    cleanup = None
    base = getattr(args, "tmp", None)
    if base:
        tmp = Path(base)
        tmp.mkdir(parents=True, exist_ok=True)
    else:
        try:
            tmp = Path(tempfile.mkdtemp(prefix="scitrans-selftest-"))
        except OSError:
            tmp = Path.cwd() / f".scitrans_selftest_{os.getpid()}"
            tmp.mkdir(parents=True, exist_ok=True)
            cleanup = tmp
    src = tmp / "paper.txt"
    src.write_text(
        "Abstract\n\n"
        "The proposed model improves accuracy by 4.2% over the baseline [12]. "
        "It does not require additional labels and may generalize to other tasks.\n\n"
        "2 Methods\n\n"
        "Samples were incubated at 37 C for 48 h with 5 mg/mL compound X (Fig. 3b).\n",
        encoding="utf-8")
    case = tmp / "case.json"
    jdump({
        "case_id": "selftest-1",
        "source": str(src),
        "target_language": "zh",
        "glossary": [{"source": "compound X", "target": "化合物 X"}],
        "output_contract": {"case_id": "str", "translation": "object", "glossary": "array", "status": "str"},
    }, case)

    work = tmp / "work"
    rc = cmd_prepare(argparse.Namespace(
        case=str(case), work=str(work), target=None, seed=None, cues=None,
        pdftotext=None, batch_chars=6000, max_batch=8))
    if rc != 0:
        return rc
    segments = read_jsonl(work / "segments.jsonl")
    translations = []
    for seg in segments:
        translations.append({"sid": seg["sid"], "t": "自测译文占位。"})
    write_jsonl(translations, work / "translations.jsonl")
    rc = cmd_check(argparse.Namespace(
        plan=str(work / "plan.json"), translations=str(work / "translations.jsonl"),
        segments=None, out=str(work / "checks.json"), cues=None))
    if rc != 0:
        return rc
    rc = cmd_assemble(argparse.Namespace(
        plan=str(work / "plan.json"), translations=str(work / "translations.jsonl"),
        checks=str(work / "checks.json"), segments=None, out=str(tmp / "out")))
    if rc != 0:
        return rc
    result = jload(tmp / "out" / "result.json", {})
    checks = jload(work / "checks.json", {})
    ok = (
        result.get("case_id") == "selftest-1"
        and Path(tmp / "out" / "bilingual.md").exists()
        and Path(tmp / "out" / "glossary.tsv").exists()
        and any(f["rule"].startswith("V2_protect_missing") for f in checks.get("findings", []))
        and any(f["rule"].startswith("V5_polarity_missing") for f in checks.get("findings", []))
    )
    print(json.dumps({
        "selftest": "pass" if ok else "fail",
        "checks_hard": checks.get("summary", {}).get("hard"),
        "rules": checks.get("summary", {}).get("findings_by_rule", {}),
        "tmp": str(tmp),
    }, ensure_ascii=False, indent=2))
    if cleanup is not None:
        import shutil
        shutil.rmtree(cleanup, ignore_errors=True)
    return 0 if ok else 1


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        # A bare invocation is a question, not an error: answer it and exit 0.
        print(json.dumps({
            "ok": True,
            "tool": "sci_trans",
            "version": VERSION,
            "commands": ["prepare", "check", "assemble", "merge", "status", "selftest"],
            "hint": "sci_trans.py selftest --tmp <dir>",
        }, ensure_ascii=False, indent=2))
        return 0
    ap = argparse.ArgumentParser(prog="sci_trans", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"sci_trans {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare", help="read case + material, build plan and batches")
    p.add_argument("--case", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--target", default=None)
    p.add_argument("--seed", default=None)
    p.add_argument("--cues", default=None)
    p.add_argument("--pdftotext", default=None)
    p.add_argument("--batch-chars", type=int, default=6000)
    p.add_argument("--max-batch", type=int, default=8)
    p.add_argument("--unit", choices=["sentence", "para"], default="sentence",
                   help="translation unit: one sentence per segment, or merged paragraphs")
    p.add_argument("--unit-chars", type=int, default=1200, help="max characters per merged paragraph unit")
    p.set_defaults(func=cmd_prepare)

    c = sub.add_parser("check", help="check translations against mechanical constraints")
    c.add_argument("--plan", required=True)
    c.add_argument("--translations", required=True)
    c.add_argument("--segments", default=None)
    c.add_argument("--out", required=True)
    c.add_argument("--cues", default=None)
    c.set_defaults(func=cmd_check)

    a = sub.add_parser("assemble", help="write result.json and human-readable artifacts")
    a.add_argument("--plan", required=True)
    a.add_argument("--translations", required=True)
    a.add_argument("--checks", default=None)
    a.add_argument("--segments", default=None)
    a.add_argument("--out", required=True)
    a.set_defaults(func=cmd_assemble)

    m = sub.add_parser("merge", help="merge a repair patch into a translations file")
    m.add_argument("--base", required=True)
    m.add_argument("--patch", required=True)
    m.add_argument("--out", required=True)
    m.set_defaults(func=cmd_merge)

    s = sub.add_parser("selftest", help="internal end-to-end smoke test")
    s.add_argument("--tmp", default=None, help="directory for the smoke-test fixture")
    s.set_defaults(func=cmd_selftest)

    st = sub.add_parser("status", help="report translation progress for one work directory")
    st.add_argument("--work", required=True)
    st.add_argument("--translations", default=None)
    st.set_defaults(func=cmd_status)

    sc = sub.add_parser("scorecard", help="report mechanical quality metrics for one run")
    sc.add_argument("--plan", required=True)
    sc.add_argument("--translations", default=None)
    sc.add_argument("--segments", default=None)
    sc.add_argument("--checks", default=None)
    sc.set_defaults(func=cmd_scorecard)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except InputError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as exc:  # never crash without a diagnostic
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
