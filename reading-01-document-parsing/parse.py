"""Build an evidence index for one scientific PDF. Coordinates use top-left PDF points."""
import argparse
import bisect
import collections
import hashlib
import json
import re
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def extent(items):
    boxes = [i["bbox"] for i in items]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def item(text, box, kind, **extra):
    return dict(text=text, bbox=[round(float(v), 2) for v in box], kind=kind, **extra)


def plumber_pages(pdf):
    import pdfplumber
    with pdfplumber.open(pdf) as doc:
        for page in doc.pages:
            words = [item(w["text"], (w["x0"], w["top"], w["x1"], w["bottom"]), "word")
                     for w in page.dedupe_chars().extract_words(x_tolerance=2, y_tolerance=2)]
            tables = []
            for t in page.find_tables():
                values = t.extract()
                if len(values) < 2 or len(t.columns) < 2:
                    continue
                cells = []
                for row, (boxes, fields) in enumerate(zip(t.rows, values), 1):
                    for col, (box, field) in enumerate(zip(boxes.cells, fields), 1):
                        if box is not None:
                            cells.append(item(field or "", box, "cell", row=row, column=col))
                tables.append(item("", t.bbox, "table", grid=values, cells=cells))
            yield float(page.width), float(page.height), words, tables
            page.close()


def poppler_pages(pdf):
    xml = subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", str(pdf), "-"],
                         check=True, stdout=subprocess.PIPE, timeout=240).stdout
    for page in ET.fromstring(xml).iterfind(".//{*}page"):
        words = [item(w.text or "", [w.get(k) for k in ("xMin", "yMin", "xMax", "yMax")],
                      "word") for w in page.iterfind(".//{*}word")]
        yield float(page.get("width")), float(page.get("height")), words, []


def layout_only(pdf):
    text = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"],
                          check=True, capture_output=True, timeout=240).stdout.decode("utf-8")
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return dict(source=pdf.name, sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                engine="pdftotext -layout", status="partial",
                pages=[dict(page=i, layout_text=p, blocks=[]) for i,p in enumerate(pages,1)],
                warnings=["Page-level text only. Verify order and cells on rendered pages; no box coordinates available."])


def inside(word, box):
    x, y, u, v = word["bbox"]
    return box[0] <= (x+u)/2 < box[2] and box[1] <= (y+v)/2 < box[3]


def line(parts):
    text = " ".join(w["text"] for w in parts)
    text = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", text)
    return item(text, extent(parts), "line")


def lines(words, width):
    rows = []
    for w in sorted(words, key=lambda w: (w["bbox"][1], w["bbox"][0])):
        top = w["bbox"][1]
        if not rows or top - rows[-1][0]["bbox"][1] > 3:
            rows.append([])
        rows[-1].append(w)
    for row in rows:
        parts = []
        for w in sorted(row, key=lambda w: w["bbox"][0]):
            if parts and w["bbox"][0] - parts[-1]["bbox"][2] > max(8, width*.014):
                yield line(parts)
                parts = []
            parts.append(w)
        yield line(parts)


def reading_order(blocks, width):
    """Find a persistent interior gutter with horizontally opposing lines.

    Crossing objects reset the column traversal. Isolated indents cannot vote.
    """
    key = lambda b: (b["bbox"][1], b["bbox"][0])
    by_y = sorted(blocks, key=key)
    best, split = 0, None
    for pct in range(40, 161):
        x = width*pct/200
        left = [b["bbox"] for b in by_y if b["bbox"][2] < x-2]
        right = [b["bbox"] for b in by_y if b["bbox"][0] > x+2]
        if min(len(left), len(right)) < 3:
            continue
        tops = [r[1] for r in right]
        paired = sum(bisect.bisect_left(tops, l[1]-7) < bisect.bisect_right(tops, l[3]+2)
                     for l in left)
        cross = len(by_y)-len(left)-len(right)
        score = paired - .35*cross
        if paired >= 3 and score > best:
            best, split = score, x
    if split is None:
        return by_y, None
    starts = [min(b["bbox"][1] for b in by_y if condition(b["bbox"]))
              for condition in (lambda box: box[2] < split, lambda box: box[0] > split)]
    ordered, left, right = [], [], []
    for b in by_y:
        if b["bbox"][3] < max(starts):
            ordered.append(b)
            continue
        x0, _, x1, _ = b["bbox"]
        if x1 < split:
            left.append(b)
        elif x0 > split:
            right.append(b)
        else:
            ordered.extend(left + right + [b])
            left, right = [], []
    return ordered + left + right, round(split, 2)


def classify(block, body_height):
    if block["kind"] != "line":
        return
    text = block["text"].strip()
    box = block["bbox"]
    if re.match(r"^(?:(?:figure|fig\.|table)\s*\d|[图表]\s*\d)", text, re.I):
        block["kind"] = "caption_candidate"
    elif re.fullmatch(r"abstract|summary|references|introduction|conclusions?|摘要|参考文献", text, re.I):
        block["kind"] = "heading"
    elif re.match(r"^\d+(?:\.\d+)*\.?\s+[A-Za-z\u3400-\u9fff]", text) and len(text)<80:
        block.update(kind="heading_candidate", level=len(text.split()[0].rstrip(".").split(".")))
    elif box[3]-box[1] > body_height*1.18 and len(text)<120:
        block["kind"] = "heading_candidate"


def parse(pdf):
    try:
        import pdfplumber
        pages, engine = plumber_pages(pdf), "pdfplumber "+pdfplumber.__version__
    except ImportError:
        help_text = subprocess.run(["pdftotext", "-h"], capture_output=True, timeout=15)
        if b"-bbox-layout" not in help_text.stdout + help_text.stderr:
            return layout_only(pdf)
        pages, engine = poppler_pages(pdf), "pdftotext -bbox-layout"
    output, notes = [], []
    for n, (width, height, words, tables) in enumerate(pages, 1):
        outside = [w for w in words if not any(inside(w,t["bbox"]) for t in tables)]
        blocks, split = reading_order(list(lines(outside, width))+tables, width)
        typical = statistics.median([w["bbox"][3]-w["bbox"][1] for w in words] or [1])
        for i,b in enumerate(blocks, 1):
            b["id"] = f"p{n}-b{i}"
            classify(b, typical)
        if not words:
            notes.append(f"p{n}: no extractable words; render page and inspect or OCR")
        if any("\ufffd" in w["text"] or "(cid:" in w["text"] for w in words):
            notes.append(f"p{n}: inspect suspect character mapping against rendered page")
        output.append(dict(page=n, width=width, height=height, gutter_x=split, blocks=blocks))
    repeated = collections.defaultdict(set)
    margins = []
    for p in output:
        for b in p["blocks"]:
            if b["bbox"][3] < p["height"]*.09 or b["bbox"][1] > p["height"]*.91:
                fingerprint = re.sub(r"\d+", "#", b["text"].casefold())
                side = "header" if b["bbox"][1] < p["height"]/2 else "footer"
                repeated[(side,fingerprint)].add(p["page"])
                margins.append((b,side,fingerprint))
    for b,side,key in margins:
        if key and len(repeated[(side,key)]) >= 2:
            b["kind"] = side+"_candidate"
    return dict(source=pdf.name, sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                coordinates="points from top left; physical pages start at 1", engine=engine,
                pages=output, warnings=notes, status="partial" if notes or not output else "extracted")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("index", type=Path)
    args = cli.parse_args()
    try:
        result = parse(args.pdf)
    except Exception as exc:
        result = dict(source=args.pdf.name, status="failed", pages=[],
                      warnings=[f"{type(exc).__name__}: {exc}"])
    args.index.parent.mkdir(parents=True, exist_ok=True)
    args.index.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{args.pdf.name}: {result['status']}, {len(result['pages'])} pages")
    return int(result["status"] == "failed")


if __name__ == "__main__":
    sys.exit(main())
