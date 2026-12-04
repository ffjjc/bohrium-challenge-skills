"""Build a typed, citation-carrying knowledge base from one or more notes.json.

Usage:
  python kb.py --work WORK_DIR [--work WORK_DIR ...] --out kb.jsonl

Each output line is one knowledge unit: {id, paper, section, kind, state, text,
anchors:[{page, lines, block, quote, verified}]} plus a companion kb-index.json that
maps normalised terms to unit ids for later retrieval.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import tokenize  # noqa: E402


def load(path):
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", action="append", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    units, index = [], {}
    for work in args.work:
        path = os.path.join(work, "notes.json")
        if not os.path.exists(path):
            continue
        doc = load(path)
        paper = (doc.get("paper") or {}).get("title") or os.path.basename(os.path.abspath(work))
        for note in doc.get("notes", []):
            text = (note.get("claim") or "").strip()
            if not text:
                continue
            anchors = [{"page": a.get("page"), "lines": a.get("lines"), "block": a.get("block"),
                        "quote": a.get("quote"), "verified": a.get("verified")}
                       for a in note.get("evidence", [])]
            uid = f"{os.path.basename(os.path.abspath(work))}:{note.get('id')}"
            units.append({"id": uid, "paper": paper, "section": note.get("section"),
                          "kind": note.get("kind"), "state": note.get("state"),
                          "text": text, "anchors": anchors})
            for tok in tokenize(text):
                index.setdefault(tok, []).append(uid)

    out = args.out or os.path.join(args.work[0], "kb.jsonl")
    with open(out, "w", encoding="utf-8") as fh:
        for u in units:
            fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    idx_path = os.path.join(os.path.dirname(out), "kb-index.json")
    with open(idx_path, "w", encoding="utf-8") as fh:
        json.dump({k: sorted(set(v)) for k, v in index.items()}, fh, ensure_ascii=False)
    print(f"kb: units={len(units)} terms={len(index)} -> {out}")


if __name__ == "__main__":
    main()
