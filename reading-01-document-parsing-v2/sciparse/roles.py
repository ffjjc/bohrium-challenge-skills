"""Typographic role assignment: title, authors, abstract, headings, captions,
footnotes, running heads/feet, references.

Font names and sizes are unavailable in the Poppler-only path, so the word-box
height is the size proxy.  Measured on a published A4 article the median word
height is 9.08 pt with a 95th percentile of 9.19 pt, i.e. body text is tight and
headings stand out clearly; the thresholds below are expressed as ratios of the
document body height so they transfer across type sizes.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict

from .layout import Block, TERMINAL, is_cjk

ABSTRACT_RE = re.compile(r"^(abstract|summary|摘\s*要)\s*[:：.]?$", re.I)
ABSTRACT_LEAD_RE = re.compile(r"^(abstract|摘\s*要)\s*[:：.]?\s+", re.I)
REFS_RE = re.compile(r"^(references|bibliography|works\s+cited|参考文献|引用文献)\s*[:：.]?$", re.I)
APPENDIX_RE = re.compile(r"^(appendix|附录)\b", re.I)
ACK_RE = re.compile(r"^(acknowledg(e)?ments?|致\s*谢)\b", re.I)
CAPTION_RE = re.compile(r"^(fig(ure)?|table|tab\.|scheme|algorithm|图|表)\s*[0-9]+", re.I)
NUMBERED_RE = re.compile(r"^(\d+(?:[.．]\d+)*)([.．]?)\s+\S")
PAGE_NUM_RE = re.compile(r"^[\s\-–—]*(\d{1,4}|[ivxlc]{1,6})[\s\-–—]*$", re.I)
FOOTNOTE_MARK_RE = re.compile(r"^([*†‡§¶]|\d{1,2}[.)])\s*")
AFFIL_HINT = re.compile(
    r"(universit|institut(e|ional)|department|school of|laborator|college|academy|"
    r"hospital|faculty|大学|学院|研究所|实验室)", re.I)


def body_height(blocks: list[Block]) -> float:
    """Most common block height, weighted by block count: the body text dominates.

    The character-weighted mode was biased on Chinese journals: full-width Latin
    and digit runs render ~2.2x the true body height and, being long, dominated
    the histogram (R07 gave 21 pt against a true 12 pt), which hid both the title
    and the numbered headings.  Weighting each *block* equally fixes that: the
    body is the most numerous block type, while an inflated full-width run is one
    block regardless of its length.
    """
    hist: Counter = Counter()
    for b in blocks:
        if not b.lines:
            continue
        hist[round(b.h * 2) / 2.0] += 1
    if not hist:
        return 10.0
    return max(hist.items(), key=lambda kv: kv[1])[0]


def _fingerprint(text: str) -> str:
    return re.sub(r"\d+", "#", text.casefold()).strip()


def _fullwidth_ratio(b: Block) -> float:
    """Fraction of a block that was full-width alphanumerics before normalisation.

    Full-width glyphs render ~2.2x the true body height, so a size-based rule
    must discount blocks that are mostly full-width; see `body_height`.
    """
    return b.meta.get("fullwidth_chars", 0) / max(1, len(b.text))


def classify_document(pages: list, blocks_by_page: dict[int, list[Block]]) -> dict:
    """Assign `kind`/`level` in place and return document-level structure."""
    all_blocks = [b for p in pages for b in blocks_by_page.get(p.index, [])]
    bh = body_height(all_blocks)
    page_h = pages[0].height if pages else 842.0
    page_w = pages[0].width if pages else 595.0
    body_cx = statistics.median([(b.bbox[0] + b.bbox[2]) / 2 for b in all_blocks]) if all_blocks else page_w / 2

    # ---- running heads / feet: repeated fingerprint in the margin bands
    margin_hits: dict[tuple[str, str], set[int]] = defaultdict(set)
    for b in all_blocks:
        top_band = b.bbox[3] < 0.085 * page_h
        bottom_band = b.bbox[1] > 0.915 * page_h
        if top_band or bottom_band:
            side = "head" if top_band else "foot"
            margin_hits[(side, _fingerprint(b.text))].add(b.page)
    repeated = {k for k, pageset in margin_hits.items() if len(pageset) >= 2}

    for b in all_blocks:
        text = b.text.strip()
        if not text:
            b.kind = "empty"
            continue
        top_band = b.bbox[3] < 0.085 * page_h
        bottom_band = b.bbox[1] > 0.915 * page_h
        side = "head" if top_band else ("foot" if bottom_band else "")
        if side and ((side, _fingerprint(text)) in repeated or PAGE_NUM_RE.match(text)):
            b.kind = "running_head" if side == "head" else "running_foot"
            b.meta["margin_band"] = side
            continue
        # a single-page document cannot confirm a running head by repetition,
        # so a short line in the extreme margin band is taken as one
        if b.bbox[3] < 0.055 * page_h and len(text) <= 120:
            b.kind = "running_head"
            b.meta["margin_band"] = "head"
            continue
        if b.bbox[1] > 0.955 * page_h and len(text) <= 120:
            b.kind = "running_foot"
            b.meta["margin_band"] = "foot"
            continue
        # an all-caps journal name in the bottom band is a footer, not a heading
        if b.bbox[1] > 0.90 * page_h and text.isupper() and len(text) <= 80:
            b.kind = "running_foot"
            b.meta["margin_band"] = "foot"
            continue
        # publisher furniture on page 1: journal banner, "Contents lists", homepage
        if b.bbox[3] < 0.15 * page_h and BANNER_RE.search(text) and not len(text) > 120:
            b.kind = "running_head"
            b.meta["margin_band"] = "head"
            b.meta["role"] = "publisher_banner"
            continue
        if DATE_LIKE.match(text) and bottom_band:
            b.kind = "running_foot"
            continue

    # ---- title: page 1, upper area, largest type
    first = [b for b in blocks_by_page.get(1, []) if b.kind == "paragraph"]
    title_block = None
    cands = [b for b in first if b.bbox[1] < 0.32 * page_h and b.h >= 1.35 * bh
             and _fullwidth_ratio(b) < 0.5]
    # a publisher banner ("Journal of Manufacturing Processes", "Contents lists
    # available at ScienceDirect") is often set larger than the title itself;
    # among the remaining candidates the title is the visually tallest block,
    # where height counts all of its lines
    cands = [b for b in cands if not BANNER_RE.search(b.text)] or cands
    if cands:
        title_block = max(cands, key=lambda b: ((b.bbox[3] - b.bbox[1]), len(b.text)))
        # absorb immediately following same-size lines (multi-line titles)
        idx = first.index(title_block)
        group = [title_block]
        for nb in first[idx + 1: idx + 5]:
            if re.search(r"[A-Za-z\u4e00-\u9fff]", nb.text) is None:
                continue  # graphic debris ("]]]]]]") between the title lines
            # a second title line has the same type size; a tolerance of 5 % keeps
            # an author line (set a notch smaller) out of the title
            same_size = abs(nb.h - title_block.h) <= 0.05 * title_block.h
            if same_size and nb.bbox[1] - group[-1].bbox[3] < 0.35 * nb.h:
                group.append(nb)
            else:
                break
        for g in group:
            g.kind = "title"
        title_block = group[-1]

    # ---- authors / affiliations: the band between the title and the body
    if title_block is not None:
        body_left = min((b.bbox[0] for b in first if b.kind == "paragraph"), default=0.0)
        # the front-matter band ends at the first left-aligned, body-sized,
        # multi-line paragraph: without this limit an equation or a lead
        # paragraph sitting under the title is read as an author line
        front_end = title_block.bbox[3]
        for b in first:
            if b is title_block or b.kind != "paragraph":
                continue
            if b.bbox[1] <= title_block.bbox[3]:
                continue
            if (abs(b.bbox[0] - body_left) <= 6 and b.h <= 1.12 * bh and len(b.text) > 60
                    and len(b.lines) >= 2):
                front_end = b.bbox[1]
                break
            front_end = max(front_end, b.bbox[3])
        abstract_head = next((b for b in first if ABSTRACT_RE.match(b.text.strip())), None)
        if abstract_head is not None:
            front_end = min(front_end, abstract_head.bbox[1])
        page_center = page_w / 2
        for b in first:
            if b.kind != "paragraph" or b.bbox[1] < title_block.bbox[3] - 1:
                continue
            if b.bbox[1] > front_end:
                continue
            if b.h < 0.85 * bh or b.h > 1.45 * bh or len(b.lines) > 4:
                continue
            centered = abs((b.bbox[0] + b.bbox[2]) / 2 - page_center) < 0.10 * page_w
            if AFFIL_HINT.search(b.text):
                b.kind = "affiliation"
            elif centered:
                b.kind = "authors"
        # many journals left-align the author line instead of centring it; the
        # first short block directly under the title is the author line
        if not any(b.kind == "authors" for b in first):
            for b in first:
                if b.kind != "paragraph" or b.bbox[1] < title_block.bbox[3] - 1:
                    continue
                if b.bbox[1] > title_block.bbox[3] + 5.0 * bh:
                    break
                if (len(b.lines) == 1 and len(b.text) <= 160 and b.h <= 2.2 * bh
                        and not b.text.rstrip().endswith(".")):
                    b.kind = "affiliation" if AFFIL_HINT.search(b.text) else "authors"
                    # the affiliation usually follows on the next line
                    for nb in first[first.index(b) + 1: first.index(b) + 3]:
                        if (nb.kind == "paragraph" and AFFIL_HINT.search(nb.text)
                                and nb.bbox[1] - b.bbox[3] < 1.6 * bh):
                            nb.kind = "affiliation"
                            break
                    break

    # ---- abstract heading and body
    for pi, blocks in blocks_by_page.items():
        for i, b in enumerate(blocks):
            text = b.text.strip()
            # a label fused into its body ("Abstract Gear hobbing is ...") is split
            # back so that the label can act as a heading and the body as abstract
            lead = ABSTRACT_LEAD_RE.match(text)
            if lead and len(text) - lead.end() > 40:
                label = text[:lead.end()].strip()
                body = text[lead.end():].strip()
                head = Block(id=f"{b.id}-h", page=b.page, kind="heading", lines=b.lines[:1],
                             text=label, order=b.order,
                             meta={"role": "abstract_heading", "split_from": b.id})
                b.text = body
                b.meta["split_label"] = label
                b.kind = "abstract"
                b.meta["role"] = "abstract_body"
                blocks.insert(i, head)
                continue
            if ABSTRACT_RE.match(text):
                b.kind = "heading"
                b.level = 1
                b.meta["role"] = "abstract_heading"
                for nb in blocks[i + 1: i + 3]:
                    # the abstract run ends at the first section heading: a
                    # numbered line ("1 Layout") or a short label is structure,
                    # not abstract prose, and must not be relabelled
                    prose = (nb.kind == "paragraph" and nb.h <= 1.15 * bh
                             and not NUMBERED_RE.match(nb.text.strip())
                             and len(nb.text.strip()) >= 40)
                    if prose:
                        nb.kind = "abstract"
                        nb.meta["role"] = "abstract_body"
                    else:
                        break

    # ---- references section
    ref_start: dict[int, int] = {}
    for pi, blocks in blocks_by_page.items():
        for i, b in enumerate(blocks):
            if REFS_RE.match(b.text.strip()):
                b.kind = "heading"
                b.level = 1
                b.meta["role"] = "references_heading"
                ref_start[pi] = i
                break

    # ---- headings, captions, footnotes for the remaining paragraph blocks
    heading_cands: list[Block] = []
    for pi, blocks in blocks_by_page.items():
        in_refs = ref_start.get(pi)
        for i, b in enumerate(blocks):
            if b.kind != "paragraph":
                continue
            text = b.text.strip()
            if in_refs is not None and i > in_refs:
                b.kind = "reference_entry"
                continue
            if CAPTION_RE.match(text):
                b.kind = "caption"
                continue
            if b.h <= 0.86 * bh and b.bbox[1] > 0.72 * page_h and FOOTNOTE_MARK_RE.match(text):
                b.kind = "footnote"
                continue
            if APPENDIX_RE.match(text) or ACK_RE.match(text):
                b.kind = "heading"
                b.level = 1
                b.meta["role"] = "back_matter"
                heading_cands.append(b)
                continue
            m = NUMBERED_RE.match(text)
            alpha = sum(ch.isalpha() for ch in text)
            digits = sum(ch.isdigit() for ch in text)
            alnum = max(1, sum(ch.isalnum() for ch in text))
            numeric_tokens = sum(1 for t in text.split() if any(c.isdigit() for c in t))
            # a heading is words: a box holding "{", "÷", "® @" or a data row of
            # numbers is figure furniture or a table row, not a section title.
            # Two-character Chinese headings ("0 引言", "3 结论") are common and
            # must pass, so a CJK-heavy line needs only two ideographs.
            cjk = sum(1 for ch in text if is_cjk(ch))
            wordish = ((alpha >= 3 or cjk >= 2)
                       and alpha / max(1, len(text)) >= 0.50
                       and numeric_tokens <= 2)
            numbered = bool(m) and len(text) <= 110 and wordish
            # A block that held full-width alphanumerics before normalisation has
            # an inflated word box (full-width glyphs measured 1.7-2.2x the true
            # body height on R07), so its measured height cannot support a
            # size-based decision.  Numbered headings do not need the height and
            # are still recognised.
            size_signal = (b.meta.get("fullwidth_chars", 0) == 0
                           and not b.meta.get("fullwidth_digits"))
            big = (size_signal and b.h >= 1.10 * bh and len(text) <= 110 and wordish)
            short_bold = (
                wordish
                and len(text) <= 80
                and size_signal
                and b.h >= 1.02 * bh
                and not text.endswith(tuple(TERMINAL))
                and text[:1].isupper()
                and len(b.lines) <= 2
                and b.meta.get("spanning", False)
            )
            # NOTE: an ink-density rule (bold lines have ~1.4x the page's median
            # dark-pixel fraction) was implemented and measured in phase 3. It
            # promoted author lines, banners and italic labels as well, taking
            # section F1 from 0.67 to 0.50 on R02 and from 1.00 to 0.67 on R01, so
            # it was removed rather than shipped. See reports/07.
            if numbered or big or short_bold:
                b.kind = "heading"
                if m:
                    b.meta["number"] = m.group(1)
                    b.level = m.group(1).count(".") + m.group(1).count("．") + 1
                else:
                    b.level = 0  # resolved below by relative size
                heading_cands.append(b)

    # resolve unnumbered heading levels by relative size rank
    if heading_cands:
        sizes = sorted({round(b.h, 1) for b in heading_cands}, reverse=True)
        rank = {s: min(len(sizes), i + 1) for i, s in enumerate(sizes)}
        for b in heading_cands:
            if not b.level:
                b.level = rank.get(round(b.h, 1), 1)
    # a level may not jump by more than one: a size rank can put a small
    # unnumbered label five steps below its parent, which breaks any consumer
    # that walks the section tree
    prev = 0
    for p in pages:
        for b in blocks_by_page.get(p.index, []):
            if b.kind != "heading":
                continue
            lvl = b.level or 1
            if prev and lvl > prev + 1:
                b.level = prev + 1
                lvl = b.level
            prev = lvl

    # ---- sections tree
    sections: list[dict] = []
    current = None
    for p in pages:
        for b in blocks_by_page.get(p.index, []):
            if b.kind == "heading" and b.meta.get("role") not in ("references_heading",):
                current = {"title": b.text, "level": b.level or 1, "page": b.page,
                           "block_id": b.id, "bbox": b.bbox, "paragraphs": []}
                sections.append(current)
            elif b.kind == "paragraph" and current is not None:
                current["paragraphs"].append({"block_id": b.id, "page": b.page, "bbox": b.bbox,
                                              "text": b.text})

    return {
        "body_height": round(bh, 2),
        "page_size": [round(page_w, 2), round(page_h, 2)],
        "sections": sections,
        "title": next((b.text for b in all_blocks if b.kind == "title"), ""),
        "abstract": " ".join(b.text for b in all_blocks if b.kind == "abstract"),
        "running_heads": [b.text for b in all_blocks if b.kind == "running_head"],
        "running_feet": [b.text for b in all_blocks if b.kind == "running_foot"],
        "footnotes": [{"block_id": b.id, "page": b.page, "text": b.text} for b in all_blocks if b.kind == "footnote"],
        "heading_count": sum(1 for b in all_blocks if b.kind == "heading"),
    }


BANNER_RE = re.compile(
    r"(contents lists|sciencedirect|journal homepage|elsevier|springer|wiley|taylor\s*&|"
    r"doi\.org|https?://|issn|received \d|accepted \d|available online|"
    r"\b(journal|proceedings|transactions|letters|advances)\s+of\b|"
    r"\bjournal\b|\bvol\.?\s*\d|\bno\.?\s*\d+)", re.I)
DATE_LIKE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$|^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}$")
