"""Coverage-aware reading pack and gap ledger.

Usage:
  python coverage.py --work /app/work                 # plan: reading_pack.md + coverage.json
  python coverage.py --work /app/work --stage check --draft /app/work/draft.json

The plan stage compresses the paper into the passages a reader actually needs:
per section the opening claim, the closing claim, numeric sentences, comparisons,
limitation cues and captions, each tagged with its block id so the note writer can
quote exactly. The check stage compares a draft against the per-role field template
and lists what is still missing instead of silently accepting a thin note.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import (ROLE_FIELDS, numbers_in, read_json, sentences, write_json,  # noqa: E402
                      write_text)

NUM_CUES = ["%", "higher", "lower", "improve", "increase", "decrease", "reduce", "than",
            "compared", "baseline", "achiev", "outperform", "error", "accuracy", "f1", "bleu",
            "提高", "降低", "优于", "相比", "达到"]
LIMIT_CUES = ["limitation", "limited", "only when", "assume", "assumption", "fail", "cannot",
              "unable", "future work", "局限", "不足", "仅在", "假设", "无法", "未来"]
COND_CUES = ["under", "when", "condition", "setting", "dataset", "split", "seed", "epoch",
             "temperature", "pressure", "ph ", "条件下", "设置", "数据集"]
PRIORITY = {"abstract": 0, "results": 1, "method": 2, "data": 2, "discussion": 3,
            "limitation": 3, "conclusion": 4, "intro": 5, "related": 6, "unknown": 6,
            "appendix": 8, "references": 9, "front_matter": 9}


def pick_sentences(blocks, max_numeric=4, max_cue=3, limit=320):
    picked = []

    def add(tag, block_id, sent):
        s = sent.strip()
        if not s or len(s) < 25:
            return False
        key = re.sub(r"\W+", " ", s.lower())[:80]
        if any(key == k for _t, _b, k, _s in picked):
            return False
        picked.append((tag, block_id, key, s[:limit]))
        return True

    body = [b for b in blocks if b["kind"] == "body"]
    caps = [b for b in blocks if b["kind"] == "caption"]
    if body:
        for s in sentences(body[0]["text"])[:2]:
            add("OPEN", body[0]["id"], s)
        for s in sentences(body[-1]["text"])[-1:]:
            add("CLOSE", body[-1]["id"], s)
    n_num = n_cue = 0
    for b in body:
        for s in sentences(b["text"]):
            low = s.lower()
            numeric = bool(numbers_in(s)) and ((" " in s and any(c in low for c in NUM_CUES))
                                               or any(u in s for u in ("%", "×", "±")))
            if n_num < max_numeric and numeric:
                if add("NUM", b["id"], s):
                    n_num += 1
                continue
            if n_cue < max_cue and (any(c in low for c in LIMIT_CUES) or any(c in low for c in COND_CUES)):
                if add("COND", b["id"], s):
                    n_cue += 1
    for b in caps[:3]:
        add("FIG", b["id"], b["text"])
    return picked


def guess_title(blocks):
    """Heuristic title: early block with the highest proportion of capitalised words."""
    best, best_score = "", 0.0
    for b in blocks[:12]:
        text = b["text"].strip()
        if not (8 <= len(text) <= 200) or b["kind"] != "body":
            continue
        if text.count(",") > 2 or re.search(r"@|arxiv|copyright|permission", text, re.I):
            continue
        words = text.split()
        caps = sum(1 for w in words if w[:1].isupper())
        score = caps / max(len(words), 1) - (0.2 if len(words) > 25 else 0)
        if score > best_score:
            best, best_score = text, score
    return best[:180]


def build_pack(material, sections, mat_blocks, budget=45000):
    by_section = {}
    for b in mat_blocks:
        by_section.setdefault(b.get("section") or "?", []).append(b)

    title = ""
    for b in mat_blocks[:6]:
        if b["kind"] == "body" and len(b["text"]) > 20:
            title = b["text"][:180]
            break

    lines = []
    lines.append(f"# READING PACK — {material['source']}")
    lines.append("")
    lines.append(f"- pages: {material.get('pages', '?')}  two_column: {material.get('two_column')}  "
                 f"blocks: {len(mat_blocks)}")
    lines.append(f"- candidate title (verify against page 1): {guess_title(mat_blocks)}")
    lines.append("")
    lines.append("## Document map")
    lines.append("| id | level | role | pages | chars | title |")
    lines.append("|-|-|-|-|-|-|")
    for sec in sections:
        lines.append(f"| {sec['id']} | {sec['level']} | {sec['role']} | "
                     f"{sec['page_start']}-{sec['page_end']} | {sec['chars']} | {sec['title'][:70]} |")
    lines.append("")

    order = sorted(sections, key=lambda s: (PRIORITY.get(s["role"], 6), s["page_start"] or 0))
    used = sum(len(x) for x in lines)
    for sec in order:
        if sec["role"] in ("front_matter", "references"):
            continue
        blks = [b for b in by_section.get(sec["id"], []) if b["kind"] in ("body", "caption")]
        if not blks:
            continue
        head = [f"### {sec['id']} · {sec['title']} · role={sec['role']} · p{sec['page_start']}-{sec['page_end']}"]
        body_lines = ["- blocks: " + ", ".join(b["id"] for b in blks[:12])]
        if sec["role"] == "abstract":
            text = " ".join(b["text"] for b in blks)[:1500]
            body_lines.append("- FULL: " + text)
        else:
            for tag, bid, _key, sent in pick_sentences(blks):
                body_lines.append(f"- {tag} [{bid}] {sent}")
        chunk = "\n".join(head + body_lines) + "\n"
        if used + len(chunk) > budget:
            continue
        lines.append(chunk)
        used += len(chunk)

    # number inventory, section by section (for numeric fidelity)
    lines.append("## Numbers in results-like sections")
    for sec in sections:
        if sec["role"] not in ("results", "abstract", "conclusion"):
            continue
        nums = []
        for b in by_section.get(sec["id"], []):
            if b["kind"] != "body":
                continue
            for n in numbers_in(b["text"]):
                if n["unit"] or "%" in n["raw"]:
                    nums.append(f"{n['raw']} [{b['id']}]")
        if nums:
            lines.append(f"- {sec['id']}: " + "; ".join(dict.fromkeys(nums))[:600])

    lines.append("")
    lines.append("## Coverage targets (fill or declare not_reported)")
    for sec in sections:
        if sec["role"] in ("front_matter", "references"):
            continue
        fields = ROLE_FIELDS.get(sec["role"])
        if fields:
            lines.append(f"- {sec['id']} ({sec['role']}): " + ", ".join(fields))
    return "\n".join(lines) + "\n"


def check_draft(material, sections, draft):
    by_section = {}
    for note in draft.get("notes", []):
        by_section.setdefault(note.get("section"), []).append(note)
    rows = []
    for sec in sections:
        if sec["role"] in ("front_matter", "references"):
            continue
        notes = by_section.get(sec["id"], [])
        fields_needed = ROLE_FIELDS.get(sec["role"], [])
        rows.append({
            "section": sec["id"], "title": sec["title"], "role": sec["role"],
            "notes": len(notes), "required_fields": fields_needed,
            "covered": bool(notes),
        })
    empty = [r for r in rows if r["notes"] == 0 and r["role"] not in ("unknown",)]
    return {"sections": rows, "sections_without_notes": [r["section"] for r in empty],
            "coverage_ratio": round(sum(1 for r in rows if r["notes"]) / max(len(rows), 1), 3)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--stage", choices=["plan", "check"], default="plan")
    ap.add_argument("--draft", default=None)
    ap.add_argument("--budget", type=int, default=45000)
    args = ap.parse_args()

    outline = read_json(os.path.join(args.work, "outline.json"))
    blocks = read_json(os.path.join(args.work, "blocks.json"))
    if not outline or not blocks:
        print("coverage: run outline.py first")
        return 2
    blocks_by_id = {}
    for m in blocks["materials"]:
        for b in m.get("blocks", []):
            blocks_by_id[b["id"]] = b

    if args.stage == "plan":
        packs = []
        ledger = {"materials": [], "stage": "plan"}
        mat_blocks = [m.get("blocks", []) for m in blocks["materials"]]
        for mi, mat in enumerate(outline["materials"]):
            pack = build_pack(mat, mat["sections"], mat_blocks[mi] if mi < len(mat_blocks) else [], args.budget)
            packs.append(pack)
            ledger["materials"].append({
                "source": mat["source"],
                "sections": [{"id": s["id"], "title": s["title"], "role": s["role"],
                              "required_fields": ROLE_FIELDS.get(s["role"], [])}
                             for s in mat["sections"] if s["role"] not in ("front_matter", "references")],
                "structure_warnings": mat.get("warnings", []),
            })
        write_text(os.path.join(args.work, "reading_pack.md"), "\n\n---\n\n".join(packs))
        write_json(os.path.join(args.work, "coverage.json"), ledger)
        print(f"coverage: reading pack {sum(len(p) for p in packs)} chars -> {args.work}/reading_pack.md")
        return 0

    draft_path = args.draft or os.path.join(args.work, "draft.json")
    draft = read_json(draft_path)
    if not draft:
        print("coverage: no draft at", draft_path)
        return 2
    report = {"stage": "check", "materials": []}
    for mat_idx, mat in enumerate(outline["materials"]):
        mat_draft = draft if mat_idx == 0 else draft
        report["materials"].append({"source": mat["source"], **check_draft(mat, mat["sections"], mat_draft)})
    write_json(os.path.join(args.work, "coverage.json"), report)
    for m in report["materials"]:
        print(f"coverage: {m['source']} sections_with_notes={m['coverage_ratio']} "
              f"missing={m['sections_without_notes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
