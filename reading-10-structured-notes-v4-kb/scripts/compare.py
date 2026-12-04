"""Build a cross-paper comparison table from several notes.json files.

Usage:
  python compare.py --work WORK1 [--work WORK2 ...] --out compare.md

Rows are the papers, columns the dimensions a reader compares on: question, data,
method, key metric with value and condition, and the strongest stated limitation.
Every cell keeps the source unit id so a reader can jump back to the note and its page.
"""
import argparse
import json
import os

DIMS = [("question", "研究问题"), ("data", "数据/材料"), ("method", "方法"),
        ("metrics", "指标"), ("limitations", "局限")]


def load(path):
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def first_result(card):
    for r in card.get("results") or []:
        if isinstance(r, dict) and r.get("value"):
            cond = r.get("condition")
            return f"{r.get('metric', '')}: {r['value']}" + (f"（{cond}）" if cond else "")
    return ""


def first_limitation(card, notes):
    lims = card.get("limitations") or []
    if lims:
        first = lims[0]
        return first if isinstance(first, str) else json.dumps(first, ensure_ascii=False)
    for n in notes:
        if n.get("kind") == "limitation":
            return n.get("claim", "")
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", action="append", required=True)
    ap.add_argument("--out", default="compare.md")
    args = ap.parse_args()

    rows = []
    for work in args.work:
        path = os.path.join(work, "notes.json")
        if not os.path.exists(path):
            continue
        doc = load(path)
        card = doc.get("card") or {}
        notes = doc.get("notes") or []
        title = (doc.get("paper") or {}).get("title") or os.path.basename(os.path.abspath(work))
        rows.append({
            "work": os.path.basename(os.path.abspath(work)),
            "paper": title,
            "question": card.get("question", ""),
            "data": card.get("data", ""),
            "method": card.get("method", ""),
            "metrics": first_result(card) or card.get("metrics", ""),
            "limitations": first_limitation(card, notes),
            "notes": len(notes),
            "anchors": sum(len(n.get("evidence", [])) for n in notes),
        })

    header = "| 论文 | " + " | ".join(label for _, label in DIMS) + " | 笔记数 | 锚点数 |"
    sep = "|" + "---|" * (len(DIMS) + 3)
    lines = [header, sep]
    for r in rows:
        cells = [str(r.get(k, "")).replace("|", "\\|").replace("\n", " ")[:160] for k, _ in DIMS]
        lines.append(f"| {r['paper'][:60]} | " + " | ".join(cells) + f" | {r['notes']} | {r['anchors']} |")
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.splitext(args.out)[0] + ".json", "w", encoding="utf-8") as fh:
        json.dump({"papers": rows}, fh, ensure_ascii=False, indent=1)
    print(f"compare: papers={len(rows)} -> {args.out}")


if __name__ == "__main__":
    main()
