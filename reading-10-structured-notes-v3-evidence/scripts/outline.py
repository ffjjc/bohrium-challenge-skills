"""Build the section tree from heading blocks and assign every block to a section.

Usage:
  python outline.py --work /app/work

Reads <work>/blocks.json, writes <work>/outline.json and rewrites blocks.json
with a `section` field on every block. Section ids are s1..sN in reading order,
with s0 reserved for an inferred abstract when the paper has none as a heading.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import classify_role, norm_space, read_json, write_json  # noqa: E402

FOOTNOTE_RE = re.compile(
    r"^(?:[\u2217*\u2020\u2021\u00a7]|equal contribution|these authors|work performed|"
    r"corresponding author|now at\b|present address)", re.IGNORECASE)


def number_of(title):
    m = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,2})\.?\s", title or "")
    return m.group(1) if m else None


def level_of(title, fallback=1):
    num = number_of(title)
    if num:
        return num.count(".") + 1
    return fallback


def build_sections(blocks):
    headings = [i for i, b in enumerate(blocks) if b["kind"] == "heading"]
    sections = []
    warnings = []

    if not headings:
        sections.append({"id": "s1", "title": "(whole document)", "level": 1, "role": "unknown",
                         "number": None, "blocks": [b["id"] for b in blocks],
                         "page_start": blocks[0]["page"] if blocks else None,
                         "page_end": blocks[-1]["page"] if blocks else None, "title_block": None})
        warnings.append("no heading detected; the document is treated as one section")
        return sections, warnings

    # Abstract without a heading: the longest body paragraph on the first page before
    # the first content heading. Only that paragraph is taken; front matter stays separate.
    first = headings[0]
    pre = blocks[:first]
    abstract_done = any("abstract" in (b.get("title") or "").lower() for b in blocks if b["kind"] == "heading")
    pre_body = [b for b in pre if b["kind"] == "body" and len(b["text"]) > 200]
    abstract_block = None
    if pre_body and not abstract_done:
        abstract_block = max(pre_body, key=lambda b: len(b["text"]))

    current = None
    idx = 0
    last_top = None
    last_minor = {}
    for i, blk in enumerate(blocks):
        if blk["kind"] == "heading":
            idx += 1
            title = blk.get("text_clean") or blk["text"]
            lvl = int(blk.get("level") or level_of(title))
            num = number_of(title)
            role = classify_role(title)
            sec = {"id": f"s{idx}", "title": norm_space(title), "title_clean": blk.get("title") or title,
                   "level": lvl, "role": role, "number": num, "blocks": [],
                   "page_start": blk["page"], "page_end": blk["page"], "title_block": blk["id"]}
            sections.append(sec)
            current = sec
            if num:
                parts = num.split(".")
                top = parts[0]
                if top.isdigit():
                    if last_top is not None and int(top) < last_top:
                        warnings.append(f"section {num} follows section {last_top}; numbering is not monotone")
                    last_top = int(top)
                if len(parts) >= 2 and parts[1].isdigit():
                    prefix = parts[0]
                    prev = last_minor.get(prefix)
                    if prev is not None and int(parts[1]) < prev:
                        warnings.append(
                            f"subsection {num} appears after {prefix}.{prev}; reading order may be broken "
                            f"(check column split with layout.py)")
                    last_minor[prefix] = int(parts[1])
            blk["section"] = sec["id"]
            continue
        if current is None:
            idx += 1
            role = "abstract" if (abstract_block is not None and blk["id"] == abstract_block["id"]) else "front_matter"
            current = {"id": f"s{idx}", "title": "Abstract" if role == "abstract" else "(front matter)",
                       "title_clean": "Abstract" if role == "abstract" else "(front matter)",
                       "level": 1, "role": role, "number": None, "blocks": [],
                       "page_start": blk["page"], "page_end": blk["page"], "title_block": None,
                       "inferred": role == "abstract"}
            sections.append(current)
        elif current["role"] == "front_matter" and abstract_block is not None and blk["id"] == abstract_block["id"]:
            # the abstract paragraph starts inside the front-matter run: open a new section
            idx += 1
            current = {"id": f"s{idx}", "title": "Abstract", "title_clean": "Abstract", "level": 1,
                       "role": "abstract", "number": None, "blocks": [], "page_start": blk["page"],
                       "page_end": blk["page"], "title_block": None, "inferred": True}
            sections.append(current)
        if current["role"] == "abstract" and blk["kind"] == "body" and FOOTNOTE_RE.match(blk["text"].strip()):
            # author footnotes follow the abstract on page 1; they are not part of it
            idx += 1
            current = {"id": f"s{idx}", "title": "(footnotes)", "title_clean": "(footnotes)", "level": 1,
                       "role": "front_matter", "number": None, "blocks": [], "page_start": blk["page"],
                       "page_end": blk["page"], "title_block": None}
            sections.append(current)
        blk["section"] = current["id"]
        current["blocks"].append(blk["id"])
        current["page_end"] = blk["page"]

    # Sub-sections without a lexical cue inherit the parent role (a subsection of a
    # methods chapter is methods unless its title says otherwise); a parent whose
    # title gives no cue takes the majority role of its children.
    def inherit_children():
        stack = []
        for sec in sections:
            while stack and stack[-1]["level"] >= sec["level"]:
                stack.pop()
            parent = stack[-1] if stack else None
            sec["parent"] = parent["id"] if parent else None
            if sec["role"] == "unknown" and parent and parent["role"] not in ("unknown", "front_matter"):
                sec["role"] = parent["role"]
                sec["role_inherited"] = True
            stack.append(sec)

    def infer_parents():
        for sec in reversed(sections):
            if sec["role"] != "unknown":
                continue
            kids = [s for s in sections if s.get("parent") == sec["id"] and s["role"] not in ("unknown", "front_matter")]
            if not kids:
                continue
            counts = {}
            for k in kids:
                counts[k["role"]] = counts.get(k["role"], 0) + 1
            role, n = max(counts.items(), key=lambda kv: kv[1])
            if n >= max(1, int(0.5 * len(kids))):
                sec["role"] = role
                sec["role_inferred"] = True

    inherit_children()
    infer_parents()
    inherit_children()

    # structural checks
    seen = {}
    for sec in sections:
        key = sec["title"].casefold()
        if key in seen:
            warnings.append(f"duplicate section title: {sec['title']}")
        seen[key] = True
    has_child_content = set()
    for sec in sections:
        if sec.get("parent"):
            has_child_content.add(sec["parent"])
    for sec in sections:
        if sec["role"] not in ("front_matter",) and not sec["blocks"] and sec["id"] not in has_child_content:
            warnings.append(f"empty section: {sec['title']}")
    return sections, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    store = read_json(os.path.join(args.work, "blocks.json"))
    if not store or not store.get("materials"):
        print("outline: blocks.json missing; run layout.py first")
        return 2

    out = {"materials": [], "counts": {}}
    for mat in store["materials"]:
        blocks = mat.get("blocks", [])
        if not blocks:
            out["materials"].append({"source": mat["source"], "sections": [], "warnings": ["no blocks"]})
            continue
        sections, warnings = build_sections(blocks)
        by_id = {b["id"]: b for b in blocks}
        for sec in sections:
            sec["chars"] = sum(len(by_id[i]["text"]) for i in sec["blocks"] if i in by_id)
            sec["words"] = sum(len(by_id[i]["text"].split()) for i in sec["blocks"] if i in by_id)
        out["materials"].append({
            "source": mat["source"], "two_column": mat.get("two_column"),
            "sections": sections, "warnings": warnings, "block_count": len(blocks),
            "pages": mat.get("pages"),
        })
        mat["blocks"] = blocks
        out["counts"][mat["source"]] = {"sections": len(sections), "warnings": len(warnings)}
        print(f"outline: {mat['source']} sections={len(sections)} warnings={len(warnings)}")
        for sec in sections:
            print(f"   {sec['id']:>3} L{sec['level']} {sec['role']:<11} p{sec['page_start']}-{sec['page_end']} "
                  f"{sec['chars']:>6}c  {sec['title'][:60]}")

    write_json(os.path.join(args.work, "outline.json"), out)
    write_json(os.path.join(args.work, "blocks.json"), store)
    print("wrote", os.path.join(args.work, "outline.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
