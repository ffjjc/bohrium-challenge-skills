# Known limits, measured

Every limitation below was observed on a real document during development, with
the numbers from that run. They are listed so that a consumer of the output can
recognise the failure instead of trusting it, and so that the next iteration knows
what to attack.

## 1. Text inside figures is extracted as body text

Figure labels, axis ticks and block-diagram annotations sit in the text layer and
therefore become blocks.

*Measured*: on `Effect of hob wear on the sounds emitted in the gearhobbing
process.pdf`, page 1, 13 consecutive blocks are diagram labels (`Level recorder`,
`ampliTier`, `Magnetic recorder type 7004(BK)`) placed where a paragraph would be.

There is no image segmentation in the pipeline, so the only mitigation is the
`figures[]` record, which proposes a region above each caption. A future version
would need connected-component analysis on the raster to classify these blocks.

## 2. Tables that exist only as raster

A scanned page whose table is a photograph has no vector rules; the detected lines
are image edges.

*Measured*: the same document, page 3, yields `tables: 0` while a 10-row data
table is visible on the page. On a born-digital page with vector rules the same
code finds the grid exactly (4×3 with a merged header).

Mitigation: `detect_tables` refuses candidates whose grid is mostly empty, so the
image edges do not produce a false table. The content of such a table is lost
unless an OCR backend is present.

## 3. Headings set in the same size as the body are not detected

Poppler exposes no font weight, so a bold heading at body size is
indistinguishable from a paragraph.

*Measured*: in the same document, `Effect of hob wear on the broad-band acoustic
signals` is a heading but is emitted as a paragraph (level 0). Headings that are
larger than the body, or numbered (`2.1 Sample preparation`), are detected
reliably.

## 4. Chinese PDFs whose font has no Unicode mapping

Some Chinese journals embed a legacy font without a `ToUnicode` map. The text
layer keeps the punctuation and the full-width Latin but drops every ideograph.

*Measured*: `基于DOE实验设计的高速双切滚刀寿命研究_李刚.pdf`, page 1 —
344 characters, **0 ideographs**, 128 CJK punctuation marks, 308 full-width
characters. The document is reported as `status: partial` with issue
`cjk_text_layer_broken`, and the parser does not pretend to have the text.

Recovery requires OCR of the page image; the adapter exists (`tesseract` CLI) but
was not installed on the development machine, so this path is implemented and
untested end-to-end. Treat it as unverified.

## 5. A full-width element that is narrower than the measure

The XY-cut accepts a vertical cut where an x-band is empty for every line. If a
spanning figure starts well inside the page, the empty band to its left can be
mistaken for a column gutter, and the element then reads after the left column
instead of between the columns.

*Measured*: reproduced with a synthetic page whose "caption" starts at 1/3 of the
width; with a caption that starts at the left margin (the usual case in the
corpus) the order is correct. The eight synthetic fixtures score 1.000
reading-order accuracy; on the real papers the column order was checked by hand
and was correct, which is not a measured accuracy.

## 6. `quality.score` is a heuristic, not a probability

It is a weighted mix of content agreement with `pdftotext -layout`, evidence
provenance, duplicates, order conflicts and unreadable characters. A score of 0.86
does not mean "86 % correct". Its purpose is to rank pages and to make degradation
visible; do not quote it as an accuracy.

## 7. The second extraction path is not independent for tables

`pdftotext -layout` is an independent *ordering* of the same glyph stream, not an
independent recogniser. If the PDF's text layer itself is wrong (OCR noise, bad
glyph map), both paths agree on the wrong content and the audit stays silent. Only
a raster comparison could catch that, and it is not implemented.

## 8. Same-page continuation of a paragraph across a column break

A paragraph that continues from the bottom of one column to the top of the next is
kept as two blocks, linked by `continued_in` / `continued`. They are not merged,
because merging would destroy the per-block bbox evidence. A consumer that wants
continuous prose must join them itself.

## 9. Throughput

Rasterisation dominates: about 0.3 s per page at 150 dpi. A 6-page paper takes
2–4 s end to end; a 200-page thesis would take several minutes. `--max-pages` and
`--no-render` are the escapes.
