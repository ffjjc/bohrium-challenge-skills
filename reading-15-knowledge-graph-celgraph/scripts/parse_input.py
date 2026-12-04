#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 1: literature parsing and source indexing.

Reads the official input bundle and produces canonical intermediate files:
  papers.json     - per-paper metadata (DOI/authors/license/hash/role)
  paragraphs.json - normalized paragraph stream with (source_id, paragraph_id, text)
  meta.json       - case_id, task path, any declared output_contract fields

Input priority per paper:
  1. primary-material.json / secondary-material.json   (JATS-derived JSON)
  2. material.json                                     (summary index, with per-entry source)
  3. <name>.xml                                        (JATS XML fallback)
  4. <name>.txt / <name>.md / <name>.text              (plain text fallback)

Robustness contract: this module never raises on unexpected input. Anything it
cannot parse is reported on stdout, and it still writes the three files above
(possibly with an empty paragraph list) so later stages can decide what the case
supports instead of the whole run dying here.

Usage:
  python3 parse_input.py --input /input --work /app/work
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TEXT_KEYS = ("text", "content", "body", "p", "para_text", "section_text", "value",
             "sentence", "paragraph", "abstract", "caption")
ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "para", "index", "idx")
SECTION_KEYS = ("section", "section_title", "sec", "heading", "label")
SRC_KEYS = ("source_id", "paper_id", "src", "role")
CONTAINER_KEYS = ("paragraphs", "paras", "sections", "body", "content", "items",
                  "entries", "records", "documents", "papers", "material")


def _find_str(d, keys, default=""):
    for k in keys:
        if k in d and isinstance(d[k], str) and d[k].strip():
            return d[k].strip()
        if k in d and d[k] is not None and not isinstance(d[k], (dict, list)):
            v = str(d[k]).strip()
            if v:
                return v
    return default


def _is_paragraph_like(d):
    if not isinstance(d, dict):
        return False
    return any(k in d for k in TEXT_KEYS) and any(k in d for k in ID_KEYS)


def _extract_paragraphs(obj, source_id, out):
    if isinstance(obj, list):
        for item in obj:
            _extract_paragraphs(item, source_id, out)
        return
    if not isinstance(obj, dict):
        return
    if _is_paragraph_like(obj):
        text = _find_str(obj, TEXT_KEYS)
        pid = _find_str(obj, ID_KEYS)
        section = _find_str(obj, SECTION_KEYS)
        src = _find_str(obj, SRC_KEYS, source_id) or source_id
        if text:
            out.append({
                "source_id": src,
                "paragraph_id": pid,
                "section": section,
                "text": text,
            })
        return
    for key in CONTAINER_KEYS:
        if key in obj:
            _extract_paragraphs(obj[key], source_id, out)
            return
    for v in obj.values():
        _extract_paragraphs(v, source_id, out)


def _extract_loose(obj, source_id, out, min_len=40):
    """Last-resort walk: any reasonably long string under a text-ish key.

    Used only when the strict pass found (almost) nothing, so entries without an
    id field still reach the graph instead of being dropped silently.
    """
    if isinstance(obj, list):
        for item in obj:
            _extract_loose(item, source_id, out, min_len)
        return
    if not isinstance(obj, dict):
        return
    for k, v in obj.items():
        if isinstance(v, str):
            if k.lower() in TEXT_KEYS and len(v.strip()) >= min_len:
                out.append({"source_id": source_id,
                            "paragraph_id": "", "section": "",
                            "text": v.strip()})
        else:
            _extract_loose(v, source_id, out, min_len)


def _dedup(paras):
    seen, unique = set(), []
    for p in paras:
        key = (p["source_id"], p["paragraph_id"], p["text"])
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _parse_xml(text, source_id):
    """JATS-like XML: collect <p> elements (and text-bearing leaves) with ids."""
    paras = []
    try:
        root = ET.fromstring(text)
    except Exception:
        return paras
    for elem in root.iter():
        try:
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag not in ("p", "title", "abstract", "label", "caption"):
                continue
            txt = "".join(elem.itertext()).strip()
            if not txt:
                continue
            pid = elem.get("id") or elem.get("{http://www.w3.org/XML/1998/namespace}id") or ""
            paras.append({"source_id": source_id, "paragraph_id": pid,
                          "section": "", "text": txt})
        except Exception:
            continue
    return paras


def _parse_text(text, source_id, prefix):
    """Plain text / markdown: split on blank lines and headings."""
    paras = []
    for i, b in enumerate(re.split(r"\n\s*\n", text)):
        b = b.strip()
        if not b:
            continue
        section = ""
        m = re.match(r"^#{1,6}\s*(.*)", b)
        if m:
            section = m.group(1).strip()
            b = b[m.end():].strip() or b
        paras.append({"source_id": source_id,
                      "paragraph_id": f"{prefix}-{i + 1}",
                      "section": section, "text": b})
    return paras


def _safe_text(raw):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _load_material(path, source_id, loose=False):
    if not path or not Path(path).exists():
        return []
    p = Path(path)
    try:
        raw = p.read_bytes()
    except Exception as exc:
        print(f"warning: cannot read {p.name}: {exc}", file=sys.stderr)
        return []
    text = _safe_text(raw)
    # 1) JSON
    try:
        data = json.loads(text)
    except Exception:
        data = None
    if data is not None:
        paras = []
        _extract_paragraphs(data, source_id, paras)
        if not paras and loose:
            _extract_loose(data, source_id, paras)
        return _dedup(paras)
    # 2) XML (BOM already stripped by _safe_text)
    if text.lstrip().startswith("<"):
        return _parse_xml(text.lstrip(), source_id)
    # 3) plain text / markdown
    return _parse_text(text, source_id, source_id or "doc")


def _load_manifest(path):
    if not path or not Path(path).exists():
        return []
    try:
        data = common.read_json(path)
    except Exception as exc:
        print(f"warning: manifest unreadable ({exc}); using defaults", file=sys.stderr)
        return []
    if isinstance(data, dict) and "papers" in data:
        data = data["papers"]
    if not isinstance(data, list):
        data = [data]
    papers = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            continue
        src = _find_str(item, ("source_id", "id", "role", "paper_id"), "")
        if not src:
            src = "primary" if i == 0 else "secondary"
        papers.append({
            "source_id": src,
            "doi": _find_str(item, ("doi", "DOI"), ""),
            "title": _find_str(item, ("title", "title_zh"), ""),
            "authors": item.get("authors", []),
            "license": _find_str(item, ("license", "licence"), ""),
            "hash": _find_str(item, ("sha256", "hash", "source_hash"), ""),
            "role": _find_str(item, ("role",), "primary_material" if i == 0 else "secondary_material"),
        })
    return papers


def _load_material_index(path):
    """material.json = summary index over both papers. Prefer per-entry source_id."""
    if not path or not Path(path).exists():
        return []
    try:
        data = common.read_json(path)
    except Exception:
        return []
    paras = []
    _extract_paragraphs(data, "", paras)
    for p in paras:
        if not p.get("source_id"):
            p["source_id"] = "primary"
    return _dedup(paras)


def _read_case(src):
    meta = {"case_id": "", "task_file": "", "output_contract": None}
    case_file = src / "case.json"
    if case_file.exists():
        try:
            case = common.read_json(case_file)
        except Exception:
            case = {}
        if isinstance(case, dict):
            meta["case_id"] = str(case.get("case_id", case.get("id", "")) or "")
            oc = case.get("output_contract", case.get("outputContract"))
            if isinstance(oc, dict):
                oc = sorted(oc.keys())
            elif not isinstance(oc, list):
                oc = None
            meta["output_contract"] = oc
    if (src / "task.md").exists():
        meta["task_file"] = "task.md"
    return meta


def collect(src, work):
    """Parse the input directory; never raises. Returns (papers, paragraphs)."""
    meta = {"case_id": "", "task_file": "", "output_contract": None}
    papers, paragraphs = [], []
    try:
        meta = _read_case(src)
    except Exception as exc:
        print(f"warning: case.json unreadable: {exc}", file=sys.stderr)
    try:
        common.write_json(meta, work / "meta.json")
    except Exception:
        pass

    try:
        papers = _load_manifest(src / "corpus-manifest.json")
    except Exception as exc:
        print(f"warning: manifest failed: {exc}", file=sys.stderr)
    if not papers:
        papers = [{"source_id": "primary", "role": "primary_material"},
                  {"source_id": "secondary", "role": "secondary_material"}]
    try:
        common.write_json({"papers": papers}, work / "papers.json")
    except Exception:
        pass

    for name, sid in (("primary-material.json", "primary"),
                      ("secondary-material.json", "secondary")):
        try:
            paragraphs += _load_material(src / name, sid)
        except Exception as exc:
            print(f"warning: {name} failed: {exc}", file=sys.stderr)

    if len(paragraphs) < 3:
        # retry with the loose walk (entries without id fields), then the index
        for name, sid in (("primary-material.json", "primary"),
                          ("secondary-material.json", "secondary")):
            try:
                paragraphs += _load_material(src / name, sid, loose=True)
            except Exception:
                pass
        if len(paragraphs) < 3:
            try:
                paragraphs += _load_material_index(src / "material.json")
            except Exception as exc:
                print(f"warning: material.json index failed: {exc}", file=sys.stderr)

    if len(paragraphs) < 3:
        # any other textual material in the directory
        try:
            candidates = sorted(src.iterdir())
        except Exception:
            candidates = []
        for cand in candidates:
            if not cand.is_file() or cand.name in ("case.json", "task.md",
                                                   "corpus-manifest.json",
                                                   "material.json"):
                continue
            try:
                name = cand.name.lower()
                if name.endswith((".json", ".xml", ".txt", ".md", ".text")):
                    if "primary" in name or "first" in name:
                        sid = "primary"
                    elif "secondary" in name or "second" in name:
                        sid = "secondary"
                    else:
                        sid = "primary"
                    got = _load_material(cand, sid, loose=True)
                    paragraphs += got
                    print(f"fallback: {cand.name} -> {len(got)} paragraphs")
            except Exception as exc:
                print(f"warning: {cand.name} failed: {exc}", file=sys.stderr)

    paragraphs = _dedup(paragraphs)
    for i, p in enumerate(paragraphs):
        if not p.get("source_id"):
            p["source_id"] = "primary"
        if not p.get("paragraph_id"):
            p["paragraph_id"] = f"para-{i + 1}"
    return papers, paragraphs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="directory with case.json/task.md/material files")
    ap.add_argument("--work", required=True, help="work directory for intermediate files")
    args = ap.parse_args()

    src = Path(args.input)
    work = Path(args.work)
    try:
        work.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        common.fail(f"cannot create work dir {work}: {exc}")

    if not src.exists():
        common.fail(f"input directory not found: {src}")

    papers, paragraphs = collect(src, work)
    try:
        common.write_json({"paragraphs": paragraphs}, work / "paragraphs.json")
    except Exception as exc:
        common.fail(f"cannot write paragraphs.json: {exc}")
    print(f"parsed {len(papers)} papers, {len(paragraphs)} paragraphs -> {work}")
    if not paragraphs:
        print("warning: no paragraph text found; downstream stages will report "
              "status=unable rather than inventing content", file=sys.stderr)


if __name__ == "__main__":
    main()
