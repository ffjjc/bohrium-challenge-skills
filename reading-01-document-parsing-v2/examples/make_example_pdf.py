#!/usr/bin/env python3
"""Generate the tiny example PDF used by `examples/README.md`.

The example input has to be reproducible without shipping a binary, because the
skill's resource bundle only carries UTF-8 text files.  This script writes a
valid two-page PDF with a title, an abstract, a ruled table and a two-column
body, using nothing but the standard library, so the documented command can be
re-run byte-for-byte by anyone.

    python3 examples/make_example_pdf.py examples/example.pdf
    python3 sci_parse.py examples/example.pdf --out /tmp/example-out

The PDF uses the standard Helvetica font, so it holds Latin text only; CJK
handling is measured separately (see references/BENCHMARK.md).
"""
from __future__ import annotations

import sys
from pathlib import Path


def esc(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def text_block(x: float, y: float, size: float, lines: list[str], leading: float = 1.25) -> str:
    out = [f"BT /F1 {size} Tf {x:.1f} {y:.1f} Td"]
    for i, line in enumerate(lines):
        if i:
            out.append(f"0 {-size * leading:.2f} Td")
        out.append(f"({esc(line)}) Tj")
    out.append("ET")
    return "\n".join(out)


def rule(x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> str:
    return f"{width} w {x0:.1f} {y0:.1f} m {x1:.1f} {y1:.1f} l S"


PAGE_W, PAGE_H = 595, 842

# ---- page 1: front matter, abstract, one section heading, a ruled table ----
p1 = [
    text_block(72, 770, 17, ["Reading Order and Table Structure in Two-Column Pages"]),
    text_block(72, 742, 10, ["A. Author, B. Author, C. Author"]),
    text_block(72, 728, 9, ["Department of Mechanical Engineering, Example University"]),
    text_block(72, 700, 9, ["Abstract"]),
    text_block(72, 686, 9, [
        "Column-major reading order is the first thing a parser gets wrong on a",
        "two-column page. This example is a synthetic document: it exists only to",
        "show the interface of the parser, not to report a measurement.",
    ]),
    text_block(72, 636, 10, ["1  Layout"]),
    text_block(72, 620, 9, [
        "A full-width element interrupts the column flow, so the reading order has",
        "to be decided from the geometry of empty bands rather than from a fixed",
        "left-to-right rule.",
    ]),
    text_block(72, 560, 10, ["Table 1  Measured heights"]),
]
# ruled table: header row + two data rows, three columns
x0, x1 = 72, 380
rows = [556, 538, 520, 502]
p1 += [rule(x0, y, x1, y) for y in rows]
p1 += [rule(x, rows[0], x, rows[-1]) for x in (x0, 175, 278, x1)]
p1 += [
    text_block(78, 542, 9, ["sample"]),
    text_block(180, 542, 9, ["height (pt)"]),
    text_block(283, 542, 9, ["note"]),
    text_block(78, 524, 9, ["body"]),
    text_block(180, 524, 9, ["9.6"]),
    text_block(283, 524, 9, ["two columns"]),
    text_block(78, 506, 9, ["heading"]),
    text_block(180, 506, 9, ["11.2"]),
    text_block(283, 506, 9, ["numbered"]),
]

# ---- page 2: two columns, with a heading at the top of the right column ----
# the column measure is 44 characters at 9 pt (~200 pt wide), so the left column
# ends well before the right column starts at x=310: the gutter has to be empty
left = [
    "The left column continues the",
    "argument from the previous page.",
    "Each line is set to a fixed",
    "measure, so the gutter between",
    "the columns is empty for the",
    "whole height of the page. A",
    "parser that ignores the gutter",
    "will interleave these lines with",
    "the ones on the right and",
    "produce sentences that never",
    "appeared in the document.",
]
right = [
    "2  Method",
    "The right column starts with a",
    "numbered heading that sits level",
    "with body text on the left. Its",
    "position is a property of the",
    "column, not of the line, and it",
    "is the case that a line-based",
    "extractor fuses into the",
    "paragraph.",
]
p2 = [text_block(56, 760, 9, left), text_block(310, 760, 9, right)]
# second heading further down the right column
p2.append(text_block(310, 660, 10, ["2.1  Columns"]))
p2.append(text_block(310, 644, 9, [
    "A vertical cut is taken only",
    "where the band is empty for",
    "every line of the region, which",
    "is why the heading above keeps",
    "its own block.",
]))
p2.append(text_block(56, 660, 9, [
    "The left column keeps running",
    "while the right column starts a",
    "new section: the two are",
    "independent flows and must be",
    "read one after the other.",
]))

pages = [p1, p2]
objects: list[bytes] = []


def add(obj: str) -> int:
    objects.append(obj.encode("latin-1"))
    return len(objects)


font = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
pages_id = len(objects) + 1 + 2 * len(pages)  # reserved below
content_ids, page_ids = [], []
for body in pages:
    stream = "\n".join(body)
    content_ids.append(add(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"))
for cid in content_ids:
    page_ids.append(add(
        f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
        f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {cid} 0 R >>"))
kids = " ".join(f"{pid} 0 R" for pid in page_ids)
add(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>")
catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")

out = bytearray(b"%PDF-1.4\n")
offsets = [0]
for i, obj in enumerate(objects, start=1):
    offsets.append(len(out))
    out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
xref_at = len(out)
out += f"xref\n0 {len(objects) + 1}\n".encode()
out += b"0000000000 65535 f \n"
for off in offsets[1:]:
    out += f"{off:010d} 00000 n \n".encode()
out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n").encode()

target = Path(sys.argv[1] if len(sys.argv) > 1 else "examples/example.pdf")
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(bytes(out))
print(f"wrote {target} ({len(out)} bytes, {len(pages)} pages)")
