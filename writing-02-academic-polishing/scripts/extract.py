#!/usr/bin/env python3
"""Read a manuscript from the formats a case may ship.

Supported without third-party packages:
  .md .txt .markdown        plain text
  .tex .latex               LaTeX source with preamble and comments stripped
  .docx                     WordprocessingML read straight from the zip
  .json                     strings gathered in document order
  .tsv .csv                 rendered as an aligned table
  .pdf                      pdftotext(1) when present, else pypdf if importable

`read_document` returns (text, note). `note` is a short human-readable remark
about how the text was obtained, or "" when nothing unusual happened.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
TEX_SUFFIXES = {".tex", ".latex"}
TABLE_SUFFIXES = {".tsv", ".csv"}


def _read_plain(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            note = "" if enc in ("utf-8-sig", "utf-8") else f"decoded as {enc}"
            return text.replace("\r\n", "\n").replace("\r", "\n"), note
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "decoded with replacement characters"


def _strip_tex(text: str) -> tuple[str, str]:
    """Keep prose and math, drop preamble, comments and most markup.

    Math stays verbatim so the placeholder stage can lock it: converting it to a
    bare marker would either lose the formula or leave a fake placeholder in the
    manuscript.
    """
    text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
    body = text
    m = re.search(r"\\begin\{document\}(.*?)(\\end\{document\}|$)", text, re.S)
    if m:
        body = m.group(1)
    # Display environments become $$...$$ so the same formula rule sees them.
    for env in ("equation", "align", "eqnarray", "gather", "multline"):
        body = re.sub(r"\\begin\{%s\*?\}(.*?)\\end\{%s\*?\}" % (env, env),
                      lambda mm: "\n\n$$" + mm.group(1).strip() + "$$\n\n", body, flags=re.S)

    # Split on math spans; only the prose between them is stripped of commands.
    math_re = re.compile(r"(\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\n])+?\$)")
    parts: list[str] = []
    last = 0
    for mm in math_re.finditer(body):
        parts.append(_strip_tex_prose(body[last:mm.start()]))
        parts.append(mm.group(0))
        last = mm.end()
    parts.append(_strip_tex_prose(body[last:]))
    body = "".join(parts)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip(), "LaTeX markup stripped"


def _strip_tex_prose(chunk: str) -> str:
    chunk = re.sub(r"\\(?:documentclass|usepackage|newcommand|renewcommand|def|input|include)"
                   r"\s*(?:\[[^\]]*\])?\s*\{[^}]*\}", " ", chunk)
    chunk = re.sub(r"\\(?:label|ref|cite[a-z]*|eqref)\s*\{([^}]*)\}", " ", chunk)
    chunk = re.sub(r"\\(?:section|subsection|subsubsection|paragraph|chapter)\*?\s*\{([^}]*)\}",
                   r"\n\n\1\n\n", chunk)
    chunk = re.sub(r"\\(?:textbf|textit|emph|mathrm|text|url|caption)\s*\{([^}]*)\}", r"\1", chunk)
    chunk = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", chunk)
    chunk = chunk.replace("{", "").replace("}", "")
    return chunk


def _read_docx(path: Path) -> tuple[str, str]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        target = "word/document.xml"
        if target not in names:
            return "", "docx has no word/document.xml"
        xml = z.read(target).decode("utf-8", "replace")
    # Paragraph boundaries first, then runs; tables contribute their cell text.
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    paras = re.split(r"</w:p>", xml)
    lines = []
    for para in paras:
        pieces = re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, re.S)
        if not pieces:
            continue
        line = "".join(pieces)
        line = (line.replace("&amp;", "&").replace("&lt;", "<")
                    .replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'"))
        line = line.strip()
        if line:
            lines.append(line)
    return "\n\n".join(lines), f"docx text extracted from {len(lines)} paragraphs"


def _read_pdf(path: Path) -> tuple[str, str]:
    exe = shutil.which("pdftotext")
    if exe:
        try:
            out = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                                 capture_output=True, timeout=120, check=False)
            text = out.stdout.decode("utf-8", "replace").strip()
            if len(text) >= 40:
                return text, "pdftotext -layout"
        except Exception as exc:  # noqa: BLE001
            note = f"pdftotext failed: {exc}"
        else:
            note = "pdftotext returned too little text"
    else:
        note = "pdftotext not on PATH"
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:  # noqa: BLE001
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except Exception:  # noqa: BLE001
            return "", note + "; no PDF library available"
    try:
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n\n".join(p.strip() for p in pages if p.strip())
        if text:
            return text, "pypdf extraction"
        return "", note + "; PDF has no text layer (scanned?)"
    except Exception as exc:  # noqa: BLE001
        return "", f"{note}; pypdf failed: {exc}"


def _read_json(path: Path) -> tuple[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        return "", f"json unreadable: {exc}"
    chunks: list[str] = []

    def walk(obj):
        if isinstance(obj, str):
            if len(obj.strip()) >= 2:
                chunks.append(obj)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            for key, value in obj.items():
                if key.lower() in {"materials", "files", "paths", "attachments"}:
                    continue
                walk(value)

    walk(data)
    return "\n\n".join(chunks), f"{len(chunks)} strings from json"


def _read_table(path: Path) -> tuple[str, str]:
    text, note = _read_plain(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        return "", note
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    widths = [max(len(r[i]) for r in rows) for i in range(width)]
    lines = [" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
    return "\n".join(lines), note or f"{len(rows)} rows"


def read_document(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _read_plain(path)
    if suffix in TEX_SUFFIXES:
        # LaTeX is read verbatim: the mask stage already locks $...$, \cite and
        # figure/table references, and rewriting the source here would shift
        # offsets against the edits the model produced.
        text, note = _read_plain(path)
        return text, note or "LaTeX source read verbatim"
    if suffix == ".docx":
        return _read_docx(path)
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix == ".json":
        return _read_json(path)
    if suffix in TABLE_SUFFIXES:
        return _read_table(path)
    text, note = _read_plain(path)
    return text, note or f"unknown suffix {suffix}, read as text"


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        p = Path(arg)
        body, remark = read_document(p)
        print(f"{p.name}\t{len(body)} chars\t{remark}")
