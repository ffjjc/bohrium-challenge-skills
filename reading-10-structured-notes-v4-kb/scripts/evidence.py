"""Bind every claim to a verbatim source anchor and verify that it exists.

Usage:
  python evidence.py --work /app/work [--draft /app/work/draft.json]

Reads draft.json + blocks.json, writes notes.json and index.json. A quote is accepted
only if, after Unicode/whitespace normalisation, it occurs inside the cited block
(exact) or matches a window of it above FUZZY_MIN (fuzzy, and the verbatim window is
recorded). Failures are written to evidence_errors and leave the claim marked
unverified; they never abort the run, so the audit stage can decide what to do.

Exit code 0 = every anchor verified, 2 = at least one anchor failed.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import (norm_match, norm_space, read_json, sentences, similarity,  # noqa: E402
                      write_json)

FUZZY_MIN = 0.90
STATES = ("reported", "author_interpretation", "agent_inference", "unknown")


def windows(text, qlen, step=None):
    """Coarse sliding windows used for fuzzy quote localisation."""
    qlen = max(20, qlen)
    step = step or max(4, qlen // 4)
    sizes = sorted({max(20, int(qlen * 0.85)), qlen, int(qlen * 1.15) + 2})
    out = []
    for start in range(0, max(1, len(text) - sizes[0] + 1), step):
        for size in sizes:
            out.append(text[start:start + size])
    return out


def verify_quote(quote, block_text):
    """Return (ok, match_type, verbatim)."""
    q = norm_match(quote)
    b = norm_match(block_text)
    if not q:
        return False, "empty", ""
    if q in b:
        return True, "exact", quote
    if len(q) > len(b) + 20:
        parts = [p for p in sentences(quote) if len(norm_match(p)) > 25]
        if len(parts) >= 2 and all(norm_match(p) in b for p in parts):
            return True, "exact_parts", quote
    best, best_raw = 0.0, ""
    raw = norm_space(block_text)
    qlen = min(len(norm_space(quote)), len(raw))
    for win in windows(raw, qlen):
        score = similarity(q, norm_match(win))
        if score > best:
            best, best_raw = score, win
    if best >= FUZZY_MIN:
        return True, "fuzzy", best_raw
    return False, f"fuzzy_best={best:.2f}", ""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--draft", default=None)
    args = ap.parse_args()

    draft_path = args.draft or os.path.join(args.work, "draft.json")
    draft = read_json(draft_path)
    blocks_store = read_json(os.path.join(args.work, "blocks.json"))
    if not draft:
        print("evidence: no draft at", draft_path)
        return 2
    if not blocks_store:
        print("evidence: blocks.json missing; run layout.py first")
        return 2

    blocks = {}
    mat_of = {}
    for mat in blocks_store["materials"]:
        for b in mat.get("blocks", []):
            blocks[b["id"]] = b
            mat_of[b["id"]] = mat["source"]
    default_source = blocks_store["materials"][0]["source"] if blocks_store["materials"] else ""

    errors = []
    counter = [0]

    def resolve(anchor, owner):
        bid = anchor.get("block") or anchor.get("block_id") or anchor.get("id")
        if bid in blocks:
            return blocks[bid]
        # tolerate "p3.b4" style ids given for a prefixed store
        cands = [k for k in blocks if k.endswith(":" + str(bid))]
        if len(cands) == 1:
            return blocks[cands[0]]
        if len(cands) > 1:
            src = anchor.get("source")
            for k in cands:
                if mat_of[k] == src:
                    return blocks[k]
        return None

    def enrich(anchor, owner):
        blk = resolve(anchor, owner)
        if blk is None:
            errors.append({"item": owner, "code": "E_BLOCK", "message": f"unknown block {anchor.get('block')!r}"})
            return None
        quote = anchor.get("quote") or anchor.get("text") or ""
        ok, match, verbatim = verify_quote(quote, blk["text"])
        if not ok:
            errors.append({"item": owner, "code": "E_QUOTE", "block": blk["id"], "message": match,
                           "quote": quote[:160]})
        return {
            "source": anchor.get("source") or mat_of.get(blk["id"], default_source),
            "block": blk["id"], "page": blk["page"], "lines": blk.get("lines"),
            "section": blk.get("section"), "kind": blk.get("kind"),
            "quote": quote[:400], "verbatim": verbatim[:400], "match": match, "verified": ok,
            "type": anchor.get("type") or "text",
        }

    notes_out = []
    for note in draft.get("notes", []) or []:
        counter[0] += 1
        nid = note.get("id") or f"n{counter[0]}"
        anchors = note.get("evidence") or []
        new_anchors = [a for a in (enrich(a, nid) for a in anchors) if a]
        state = note.get("state") or "reported"
        if state not in STATES:
            errors.append({"item": nid, "code": "E_STATE", "message": f"invalid state {state!r}"})
            state = "unknown"
        verified = bool(new_anchors) and all(a["verified"] for a in new_anchors)
        if not new_anchors:
            errors.append({"item": nid, "code": "E_NO_EVIDENCE",
                           "message": "claim has no evidence anchor"})
        notes_out.append({
            "id": nid, "section": note.get("section"), "kind": note.get("kind") or "claim",
            "claim": norm_space(note.get("claim") or ""), "detail": norm_space(note.get("detail") or ""),
            "state": state, "reason": note.get("reason") or "",
            "conditions": note.get("conditions") or [], "numbers": note.get("numbers") or [],
            "terms": note.get("terms") or [], "evidence": new_anchors, "verified": verified,
        })

    answers = []
    for i, ans in enumerate(draft.get("answers", []) or [], 1):
        a = dict(ans)
        a["id"] = ans.get("id") or f"a{i}"
        a["evidence"] = [x for x in (enrich(e, a["id"]) for e in (ans.get("evidence") or [])) if x]
        answers.append(a)

    notes_path = os.path.join(args.work, "notes.json")
    out = {
        "case_id": draft.get("case_id"),
        "paper": draft.get("paper") or {},
        "status": str(draft.get("status") or "success").lower(),
        "notes": notes_out,
        "card": draft.get("card") or {},
        "answers": answers,
        "uncertainty": draft.get("uncertainty") or [],
        "evidence_errors": errors,
        "stats": {
            "notes": len(notes_out), "anchors": sum(len(n["evidence"]) for n in notes_out),
            "verified_notes": sum(1 for n in notes_out if n["verified"]),
            "failed_anchors": len([e for e in errors if e["code"] == "E_QUOTE"]),
            "unverified_notes": [n["id"] for n in notes_out if not n["verified"]],
        },
    }
    write_json(notes_path, out)

    # index: which claims cite which block, plus results that nobody cites
    cited = {}
    for n in notes_out:
        for a in n["evidence"]:
            cited.setdefault(a["block"], []).append(n["id"])
    outline = read_json(os.path.join(args.work, "outline.json")) or {"materials": []}
    result_sections = set()
    for mat in outline["materials"]:
        for sec in mat["sections"]:
            if sec["role"] in ("results", "conclusion", "abstract"):
                result_sections.add(sec["id"])
    unreferenced = []
    for bid, b in blocks.items():
        if b.get("section") in result_sections and b["kind"] == "body" and len(b["text"]) > 120:
            if bid not in cited and re.search(r"\d", b["text"]):
                unreferenced.append({"block": bid, "page": b["page"], "section": b["section"],
                                     "preview": b["text"][:160]})
    index = {
        "blocks": {bid: {"page": b["page"], "section": b.get("section"), "lines": b.get("lines"),
                         "notes": cited.get(bid, [])} for bid, b in blocks.items()},
        "sections": {},
        "unreferenced_result_blocks": unreferenced,
        "notes_by_section": {},
    }
    for n in notes_out:
        index["notes_by_section"].setdefault(n["section"] or "?", []).append(n["id"])
    write_json(os.path.join(args.work, "index.json"), index)

    st = out["stats"]
    print(f"evidence: notes={st['notes']} anchors={st['anchors']} verified_notes={st['verified_notes']} "
          f"failed_anchors={st['failed_anchors']} unreferenced_result_blocks={len(unreferenced)}")
    for e in errors[:12]:
        print(f"   [{e['code']}] {e.get('item')} {e.get('block', '')} {e['message']}")
    if errors:
        print(f"evidence: {len(errors)} problem(s); fix the draft or accept them as uncertainty")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
