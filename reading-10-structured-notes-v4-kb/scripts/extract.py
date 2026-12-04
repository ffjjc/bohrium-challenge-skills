"""Extract text from the case materials into a page/line store.

Usage:
  python extract.py --input /input --work /app/work [--source NAME]

Writes <work>/pages.json:
  {"materials": [{"source", "path", "sha256", "kind", "pages": [{"page", "lines", "width"}],
                  "chars", "warnings"}]}

PDF text comes from `pdftotext -layout` (file output, no pipes). When the text
layer is missing or too thin the page is flagged as needing OCR; OCR runs only
if a backend is available, and its output is marked as such.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import clean_unicode, norm_space, read_json, sha256_file, write_json  # noqa: E402

TEXT_EXT = {".txt", ".md", ".markdown", ".text", ".csv", ".tsv", ".xml", ".html", ".htm"}
MIN_CHARS_PER_PAGE = 120


def which(name):
    return shutil.which(name) or shutil.which(name + ".exe")


def run(cmd, timeout=180):
    """Run a tool writing to files; never rely on piped stdout."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def pdf_to_text(pdf_path, work_tmp):
    exe = which("pdftotext")
    if not exe:
        return None, "pdftotext not available"
    out = os.path.join(work_tmp, "raw.txt")
    rc, err = run([exe, "-layout", "-enc", "UTF-8", pdf_path, out])
    if rc != 0 or not os.path.exists(out):
        return None, f"pdftotext failed rc={rc} {err[:200]}"
    text = open(out, encoding="utf-8", errors="replace").read()
    if len(text.strip()) < 50:
        rc2, err2 = run([exe, "-enc", "UTF-8", pdf_path, out])
        if rc2 == 0:
            alt = open(out, encoding="utf-8", errors="replace").read()
            if len(alt.strip()) > len(text.strip()):
                text = alt
    return text, ""


def ocr_pdf(pdf_path, work_tmp, max_pages=6):
    """Render the first pages and OCR them when a backend exists."""
    pdftoppm = which("pdftoppm")
    tess = which("tesseract")
    if not pdftoppm or not tess:
        return None, "no OCR backend (pdftoppm + tesseract not both available)"
    prefix = os.path.join(work_tmp, "page")
    rc, err = run([pdftoppm, "-r", "200", "-png", "-f", "1", "-l", str(max_pages), pdf_path, prefix])
    if rc != 0:
        return None, f"pdftoppm failed: {err[:120]}"
    texts = []
    for name in sorted(os.listdir(work_tmp)):
        if not name.startswith("page") or not name.endswith(".png"):
            continue
        base = os.path.join(work_tmp, os.path.splitext(name)[0])
        rc2, err2 = run([tess, os.path.join(work_tmp, name), base])
        txt = base + ".txt"
        if rc2 == 0 and os.path.exists(txt):
            texts.append(open(txt, encoding="utf-8", errors="replace").read())
    if not texts:
        return None, "tesseract produced no text"
    return "\f".join(texts), ""


KEEP_HYPHEN_TAILS = re.compile(r"^(?:to|of|and|in|on|for|with|vs|per|like|based|free|aware)-", re.IGNORECASE)


def dehyphenate(lines):
    """Join words broken across lines; keep compounds such as English-to-German."""
    out = []
    skip = False
    for i, line in enumerate(lines):
        if skip:
            skip = False
            continue
        stripped = line.rstrip()
        nxt = lines[i + 1].lstrip() if i + 1 < len(lines) else ""
        if re.search(r"[A-Za-z]-$", stripped):
            connector = bool(KEEP_HYPHEN_TAILS.match(nxt))
            capital = bool(nxt[:1].isupper())
            if connector or capital:
                out.append(stripped + nxt)
                skip = True
                continue
            if nxt[:1].islower():
                out.append(stripped[:-1] + nxt)
                skip = True
                continue
        out.append(line)
    return out


def split_pages(text):
    pages = []
    for idx, chunk in enumerate(text.split("\f"), 1):
        raw_lines = chunk.split("\n")
        # Keep leading and internal spacing: column positions are the only layout
        # signal available from pdftotext -layout. Text is collapsed only when
        # blocks are assembled.
        lines = [clean_unicode(ln.replace("\t", "    ")).rstrip() for ln in raw_lines]
        lines = dehyphenate(lines)
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        width = max((len(ln) for ln in lines), default=0)
        pages.append({"page": idx, "lines": lines, "width": width})
    return pages


def collect_materials(input_dir, case):
    """Return [{'source','path'}]; case.json materials win, directory scan fills gaps."""
    found = []
    seen = set()

    def walk(node, hint=""):
        if isinstance(node, dict):
            for key in ("materials", "files", "documents", "papers", "attachments", "inputs"):
                if key in node:
                    walk(node[key], key)
            for key in ("path", "file", "filepath", "pdf", "pdf_path", "local_path", "content_path"):
                val = node.get(key)
                if isinstance(val, str) and os.path.isfile(val):
                    add(val, hint)
            for key, val in node.items():
                if key in ("materials", "files", "documents", "papers", "attachments", "inputs"):
                    continue
                if isinstance(val, (dict, list)):
                    walk(val, key)
        elif isinstance(node, list):
            for item in node:
                walk(item, hint)

    def add(path, hint):
        real = os.path.realpath(path)
        if real in seen:
            return
        seen.add(real)
        found.append({"source": os.path.basename(path), "path": real, "hint": hint})

    if case:
        walk(case)
    base = input_dir or "."
    for root, _dirs, files in os.walk(base):
        for name in sorted(files):
            low = name.lower()
            if low.endswith(".pdf") or os.path.splitext(low)[1] in TEXT_EXT:
                add(os.path.join(root, name), "scan")
    # copy.md / task.md are instructions, not materials
    found = [m for m in found if os.path.basename(m["path"]).lower() not in
             ("task.md", "readme.md", "instructions.md", "copy.md")]
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--case", default=None, help="case.json path (default: <input>/case.json)")
    ap.add_argument("--source", action="append", default=None, help="explicit material path")
    args = ap.parse_args()

    os.makedirs(args.work, exist_ok=True)
    case_path = args.case or os.path.join(args.input, "case.json")
    case = read_json(case_path) if os.path.exists(case_path) else None

    if args.source:
        materials = [{"source": os.path.basename(p), "path": os.path.realpath(p), "hint": "cli"} for p in args.source]
    else:
        materials = collect_materials(args.input, case)

    if not materials:
        write_json(os.path.join(args.work, "pages.json"), {"materials": [], "error": "no material found"})
        print("extract: no material found under", args.input)
        return 2

    out = {"materials": [], "case_path": case_path if os.path.exists(case_path) else None}
    for mat in materials:
        path = mat["path"]
        ext = os.path.splitext(path.lower())[1]
        record = {
            "source": mat["source"], "path": path, "hint": mat.get("hint", ""),
            "sha256": sha256_file(path), "bytes": os.path.getsize(path),
            "kind": "pdf" if ext == ".pdf" else "text",
            "pages": [], "warnings": [], "chars": 0, "ocr_pages": [],
        }
        if ext == ".pdf":
            tmp = os.path.join(args.work, "_extract_tmp", re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(path)))
            os.makedirs(tmp, exist_ok=True)
            text, err = pdf_to_text(path, tmp)
            if text is None:
                record["warnings"].append(f"text layer unavailable: {err}")
                text, oerr = ocr_pdf(path, tmp)
                if text:
                    record["warnings"].append("text recovered by OCR; verify against page images")
                    record["ocr_pages"] = list(range(1, 7))
                else:
                    record["warnings"].append(f"OCR unavailable: {oerr}")
                    text = ""
            pages = split_pages(text) if text else []
            for idx, pg in enumerate(pages, 1):
                chars = sum(len(ln) for ln in pg["lines"])
                if chars < MIN_CHARS_PER_PAGE:
                    record["warnings"].append(f"page {idx}: only {chars} chars; scan may be unreadable")
        else:
            text = open(path, encoding="utf-8", errors="replace").read()
            if ext in (".html", ".htm"):
                text = re.sub(r"<[^>]+>", " ", text)
            pages = split_pages(clean_unicode(text))
            if len(pages) == 1:
                record["warnings"].append("single text block; page numbers are unavailable")
        record["pages"] = pages
        record["chars"] = sum(sum(len(ln) for ln in pg["lines"]) for pg in pages)
        if record["chars"] == 0:
            record["warnings"].append("no text extracted")
        out["materials"].append(record)
        print(f"extract: {mat['source']} kind={record['kind']} pages={len(pages)} chars={record['chars']} "
              f"warnings={len(record['warnings'])}")

    write_json(os.path.join(args.work, "pages.json"), out)
    print("wrote", os.path.join(args.work, "pages.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
