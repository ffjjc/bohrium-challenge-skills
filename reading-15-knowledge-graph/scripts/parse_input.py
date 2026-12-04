#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 1: literature parsing and source indexing.

Reads the official input bundle and produces canonical intermediate files:
  papers.json     - per-paper metadata (DOI/authors/license/hash/role)
  paragraphs.json - normalized paragraph stream with (source_id, paragraph_id, text)
  meta.json       - case_id, task path, any declared output_contract fields

Usage:
  python parse_input.py --input /input --work /app/work
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TEXT_KEYS = ("text", "content", "body", "p", "para_text", "section_text", "value")
ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "para")
SECTION_KEYS = ("section", "section_title", "sec", "heading", "label")


def _find_str(d, keys, default=""):
    for k in keys:
        if k in d and isinstance(d[k], str) and d[k].strip():
            return d[k].strip()
        if k in d and d[k] is not None:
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
        if text:
            out.append({
                "source_id": source_id,
                "paragraph_id": pid,
                "section": section,
                "text": text,
            })
        return
    # recurse into known container keys first, then any dict values
    for key in ("paragraphs", "paras", "sections", "body", "content", "items", "entries"):
        if key in obj:
            _extract_paragraphs(obj[key], source_id, out)
            return
    for v in obj.values():
        _extract_paragraphs(v, source_id, out)


def _load_material(path, source_id):
    if not path or not Path(path).exists():
        return []
    data = common.read_json(path)
    paras = []
    _extract_paragraphs(data, source_id, paras)
    # de-duplicate preserving order
    seen, unique = set(), []
    for p in paras:
        key = (p["source_id"], p["paragraph_id"], p["text"])
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _load_manifest(path):
    if not path or not Path(path).exists():
        return []
    data = common.read_json(path)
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="directory with case.json/task.md/material files")
    ap.add_argument("--work", required=True, help="work directory for intermediate files")
    args = ap.parse_args()

    src = Path(args.input)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    if not src.exists():
        common.fail(f"input directory not found: {src}")

    # meta / case
    meta = {"case_id": "", "task_file": "", "output_contract": None}
    case_file = src / "case.json"
    if case_file.exists():
        case = common.read_json(case_file)
        meta["case_id"] = str(case.get("case_id", case.get("id", "")))
        meta["output_contract"] = case.get("output_contract", case.get("outputContract"))
        if isinstance(meta["output_contract"], dict):
            meta["output_contract"] = sorted(meta["output_contract"].keys())
    if (src / "task.md").exists():
        meta["task_file"] = "task.md"
    common.write_json(meta, work / "meta.json")

    papers = _load_manifest(src / "corpus-manifest.json")
    if not papers:
        # fallback: two hard-coded roles with whatever manifests exist
        papers = [{"source_id": "primary", "role": "primary_material"},
                  {"source_id": "secondary", "role": "secondary_material"}]
    common.write_json({"papers": papers}, work / "papers.json")

    paragraphs = []
    paragraphs += _load_material(src / "primary-material.json", "primary")
    paragraphs += _load_material(src / "secondary-material.json", "secondary")
    # material.json is a summary index of both papers; use it only as a fallback
    # text source when the per-paper material files are absent.
    if not paragraphs and (src / "material.json").exists():
        extra = []
        _extract_paragraphs(common.read_json(src / "material.json"), "", extra)
        for p in extra:
            p["source_id"] = p.get("source_id") or "primary"
            paragraphs.append(p)

    # ensure every paragraph has a non-empty id
    for i, p in enumerate(paragraphs):
        if not p["paragraph_id"]:
            p["paragraph_id"] = f"para-{i + 1}"

    common.write_json({"paragraphs": paragraphs}, work / "paragraphs.json")
    print(f"parsed {len(papers)} papers, {len(paragraphs)} paragraphs -> {work}")


if __name__ == "__main__":
    main()
