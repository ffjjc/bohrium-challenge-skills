"""Evidence closure: pixel-level ink audit, page routing, quality gate, review queue.

The parser in `layout` / `roles` infers structure from the text layer.  Inference
can be wrong in a way the text layer cannot show: a line that was never extracted,
a table cell whose text is a vector outline, a page whose text layer holds only
half the page.  This module adds an *independent* witness — the rendered page —
and turns its verdict into three artifacts:

* `ink_audit`      per page: how much ink is covered by the parsed blocks, and
                   where the uncovered ink sits (page number + bbox in points).
* `gate`           hard checks with measured values; a failing check forces
                   `status=partial` upstream rather than a silent "complete".
* `review_queue`   the ambiguous decisions an agent should look at, each with the
                   minimal context and the candidate readings.

Nothing here guesses: an uncovered region is reported, not filled.  The raster is
the same one table detection already uses, so the extra cost is one pass over the
image, no second render.
"""
from __future__ import annotations

from collections import deque

INK_THRESHOLD = 200          # grey level below which a pixel counts as ink
CELL_PX = 6                  # audit grid resolution (6 px at the render dpi)
MARGIN_CELLS = 1             # blocks are grown by one cell before testing
MIN_REGION_CELLS = 24        # ignore specks (24 cells = 864 px^2 at 150 dpi)
MAX_REGIONS = 8              # keep the report readable


def _grid(img, cell: int = CELL_PX):
    import numpy as np
    h, w = img.shape[:2]
    gh, gw = h // cell, w // cell
    if gh == 0 or gw == 0:
        return None
    crop = img[: gh * cell, : gw * cell].astype(np.int16)
    crop = crop.reshape(gh, cell, gw, cell)
    # a cell counts as ink when its darkest pixel is clearly darker than paper
    return (crop.min(axis=(1, 3)) < INK_THRESHOLD), gh, gw


def audit_ink(img, dpi: float, page, blocks, extra_rects: list | None = None,
              max_regions: int = MAX_REGIONS) -> dict:
    """Coverage of the rendered page's ink by the parsed blocks.

    `extra_rects` carries regions that belong to a parsed structure but are not
    text, such as a table's ruled grid: the rules are ink with no word box, so
    without them a correctly parsed ruled table would look like uncovered ink.
    """
    import numpy as np
    grid = _grid(img)
    if grid is None:
        return {"available": False, "reason": "page raster too small to audit"}
    ink, gh, gw = grid
    total_ink = int(ink.sum())
    if total_ink == 0:
        return {"available": True, "ink_cells": 0, "covered_ratio": None,
                "uncovered_regions": [],
                "note": "no ink above the threshold; blank or vector-only page"}

    covered = np.zeros_like(ink)
    scale = dpi / 72.0
    rects = [b.bbox for b in blocks] + list(extra_rects or [])
    for x0, y0, x1, y1 in rects:
        c0 = max(0, int(x0 * scale / CELL_PX) - MARGIN_CELLS)
        c1 = min(gw, int(x1 * scale / CELL_PX) + 1 + MARGIN_CELLS)
        r0 = max(0, int(y0 * scale / CELL_PX) - MARGIN_CELLS)
        r1 = min(gh, int(y1 * scale / CELL_PX) + 1 + MARGIN_CELLS)
        if c0 < c1 and r0 < r1:
            covered[r0:r1, c0:c1] = True

    uncovered = ink & ~covered
    uncovered_n = int(uncovered.sum())
    regions = _regions(uncovered, gh, gw, scale, max_regions)
    return {
        "available": True,
        "ink_cells": total_ink,
        "covered_ink_cells": total_ink - uncovered_n,
        "covered_ratio": round((total_ink - uncovered_n) / total_ink, 4),
        "uncovered_ink_cells": uncovered_n,
        "uncovered_regions": regions,
        "grid": {"cell_px": CELL_PX, "rows": gh, "cols": gw, "dpi": dpi},
    }


def _regions(uncovered, gh: int, gw: int, scale: float, max_regions: int) -> list[dict]:
    """Connected components of uncovered ink, largest first."""
    seen = [[False] * gw for _ in range(gh)]
    out: list[dict] = []
    for r in range(gh):
        row = uncovered[r]
        for c in range(gw):
            if not row[c] or seen[r][c]:
                continue
            q = deque([(r, c)])
            seen[r][c] = True
            cells = 0
            r0 = r1 = r
            c0 = c1 = c
            while q:
                y, x = q.popleft()
                cells += 1
                r0, r1 = min(r0, y), max(r1, y)
                c0, c1 = min(c0, x), max(c1, x)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < gh and 0 <= nx < gw and not seen[ny][nx] and uncovered[ny][nx]:
                            seen[ny][nx] = True
                            q.append((ny, nx))
            if cells < MIN_REGION_CELLS:
                continue
            px = CELL_PX / scale
            out.append({
                "cells": cells,
                "bbox_pt": [round(c0 * px, 1), round(r0 * px, 1),
                            round((c1 + 1) * px, 1), round((r1 + 1) * px, 1)],
                "size_pt": [round((c1 - c0 + 1) * px, 1), round((r1 - r0 + 1) * px, 1)],
            })
    out.sort(key=lambda d: -d["cells"])
    return out[:max_regions]


def classify_route(page, blocks: list) -> dict:
    """Page family from geometry only; recorded so a wrong route is visible."""
    if not page.words:
        return {"route": "no_text_layer", "reasons": ["page has no extracted words"]}
    reasons: list[str] = []
    ys = [b.bbox[1] for b in blocks]
    gap_rows = 0
    for i, b in enumerate(blocks):
        for other in blocks[i + 1:]:
            overlap = min(b.bbox[3], other.bbox[3]) - max(b.bbox[1], other.bbox[1])
            if overlap <= 0:
                continue
            left, right = sorted((b.bbox, other.bbox), key=lambda bb: bb[0])
            if right[0] - left[2] > 12.0:
                gap_rows += 1
    n = max(1, len(blocks))
    if gap_rows >= max(2, n // 6):
        reasons.append(f"{gap_rows} block pairs stand side by side with a ≥12 pt gap")
        route = "two_column"
    else:
        route = "single_column"
        reasons.append("no consistent side-by-side block pairs")
    short = [b for b in blocks if len(b.text) <= 24 and not b.text.rstrip().endswith((".", "。", ":", "："))]
    if len(short) >= 5 and len(short) / n >= 0.45:
        route = "form_kv"
        reasons.append(f"{len(short)}/{n} blocks are short label-like lines")
    tables = [b for b in blocks if b.kind == "table"]
    if tables:
        area = sum((b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1]) for b in tables)
        page_area = max(1.0, page.width * page.height)
        if area / page_area >= 0.15:
            route = "table_heavy"
            reasons.append(f"tables cover {area / page_area:.0%} of the page")
    if len(ys) > 3 and (max(ys) - min(ys)) < 0.5 * page.height:
        reasons.append("text confined to the upper half (possible fragment page)")
    return {"route": route, "reasons": reasons}


# --------------------------------------------------------------------------- #
# quality gate
# --------------------------------------------------------------------------- #
def run_gate(doc: dict, pages: list, blocks_by_page: dict, audits: list[dict],
             ink: dict, tables: list) -> dict:
    """Hard checks with measured values.  A *hard* failure makes the result partial.

    Thresholds come from the measured range of this implementation, not from a
    target (see references/CLOSURE.md).  A check that cannot be measured returns
    `n/a`, never `pass`.  Level matters: `hard` means the result cannot be called
    complete (a block's words are untraceable, or content was lost relative to
    the independent path); `soft` means the result is usable but a structure
    expectation was missed (no title, a table with empty cells, a page whose
    figures leave ink uncovered) and is reported rather than downgraded — a
    photograph on a page legitimately covers ink that no text block owns.
    """
    checks: list[dict] = []

    def add(cid: str, value, threshold, ok: bool | None, detail: str = "",
            level: str = "soft") -> None:
        status = "n/a" if ok is None else ("pass" if ok else "fail")
        checks.append({"id": cid, "level": level, "status": status, "value": value,
                       "threshold": threshold, "detail": detail})

    title = (doc.get("title") or "").strip()
    add("title_present", bool(title), "non-empty", bool(title),
        "" if title else "no title block was recognised on page 1")

    levels = [s["level"] for s in doc.get("sections", []) if s.get("level")]
    jumps = [f"{a}->{b}" for a, b in zip(levels, levels[1:]) if b - a > 1]
    add("heading_levels", len(jumps), "no jump > 1", not jumps,
        "; ".join(jumps[:3]))

    ev = [a["evidence_ratio"] for a in audits if a.get("evidence_ratio") is not None]
    mean_ev = round(sum(ev) / len(ev), 4) if ev else None
    add("evidence_validity", mean_ev, ">= 0.98",
        None if mean_ev is None else mean_ev >= 0.98,
        "share of blocks whose words are traceable to the page word list", level="hard")

    agree = [a["agreement"].get("content_ratio") for a in audits
             if a["agreement"].get("content_ratio") is not None
             and a["agreement"].get("comparable", True)]
    mean_ag = round(sum(agree) / len(agree), 4) if agree else None
    add("content_agreement", mean_ag, ">= 0.70",
        None if mean_ag is None else mean_ag >= 0.70,
        "order-insensitive overlap with the independent -layout path; below 0.70 "
        "means content was lost, not merely reordered. Pages whose second path is "
        "not comparable (broken font, empty page) are excluded",
        level="hard")

    # A document mean hides a single page that lost most of its text (measured:
    # one page dropped 93 % while the document mean stayed near 0.75), so each
    # comparable page is also checked on its own.
    per_page = [(a["page"], a["agreement"].get("content_ratio")) for a in audits
                if a["agreement"].get("comparable", True)
                and a["agreement"].get("content_ratio") is not None]
    worst = min(per_page, key=lambda t: t[1]) if per_page else None
    add("page_content_floor", round(worst[1], 4) if worst else None, ">= 0.35",
        None if worst is None else worst[1] >= 0.35,
        f"worst comparable page: {worst[0]}" if worst else "no comparable page",
        level="hard")

    ratios = [v.get("covered_ratio") for v in ink.values()
              if isinstance(v, dict) and v.get("covered_ratio") is not None]
    # Ink coverage is deliberately NOT a pass/fail check.  A photograph, a chart
    # or a coloured header bar covers ink that no text block owns, and without
    # OCR there is no way to tell that ink apart from text that failed to
    # extract.  The measurement stays in the output and every large uncovered
    # region becomes a review item with its bbox, which is honest; a threshold
    # here would only punish pages that legitimately carry figures.
    if ratios:
        checks.append({"id": "ink_coverage", "level": "info", "status": "measured",
                       "value": round(min(ratios), 4), "threshold": "not gated",
                       "detail": f"min over {len(ratios)} page(s); see ink_audit and "
                                 f"review_queue for the uncovered regions"})

    occ = []
    for t in tables:
        cells = t.get("cells", [])
        rows, cols = t.get("rows", 0), t.get("cols", 0)
        if rows and cols:
            occ.append(len(cells) / (rows * cols))
    min_occ = round(min(occ), 4) if occ else None
    add("table_cells", min_occ, ">= 0.50",
        None if min_occ is None else min_occ >= 0.50,
        "lowest table: filled cells / rows x cols")

    hard_failed = [c for c in checks if c["status"] == "fail" and c["level"] == "hard"]
    soft_failed = [c for c in checks if c["status"] == "fail" and c["level"] == "soft"]
    return {
        "checks": checks,
        "failed": len(hard_failed),
        "failed_ids": [c["id"] for c in hard_failed],
        "soft_failed": len(soft_failed),
        "soft_failed_ids": [c["id"] for c in soft_failed],
        "verdict": "pass" if not hard_failed and not soft_failed
                   else ("degraded" if not hard_failed else "fail"),
        "note": "fail = a hard check failed (status becomes partial); degraded = only "
                "soft checks failed and are reported in review_queue",
    }


def build_review_queue(gate: dict, routes: dict, ink: dict,
                       contract_cov: dict | None = None) -> dict:
    """Ambiguous items an agent should look at, with minimal context."""
    items: list[dict] = []
    for c in gate.get("checks", []):
        if c["status"] == "fail":
            items.append({
                "kind": f"gate:{c['id']}",
                "question": f"{c['id']} failed (measured {c['value']}, required {c['threshold']}). "
                            "Decide whether to report the limitation or to re-run with a "
                            "flag that addresses it (e.g. --dpi 200 for small type).",
                "context": c.get("detail", ""),
                "candidates": [],
            })
    for page, audit in ink.items():
        if not isinstance(audit, dict):
            continue
        for reg in audit.get("uncovered_regions", [])[:3]:
            items.append({
                "kind": "uncovered_ink",
                "page": page,
                "bbox": reg["bbox_pt"],
                "question": "Ink exists here but no parsed block covers it. It may be a figure "
                            "interior, a vector table, a logo, or text that was not extracted. "
                            "Check the page image before reporting anything about this area.",
                "context": f"{reg['cells']} uncovered cells, {reg['size_pt'][0]}x{reg['size_pt'][1]} pt",
                "candidates": ["figure_interior", "vector_text", "decorative"],
            })
    for page, r in routes.items():
        if r.get("route") in ("no_text_layer",):
            items.append({
                "kind": "route",
                "page": page,
                "question": "This page has no text layer. Report it as unreadable rather than "
                            "summarising what the document 'probably' says.",
                "context": "; ".join(r.get("reasons", [])),
                "candidates": ["scanned_page", "broken_font"],
            })
    for field, cov in (contract_cov or {}).items():
        if isinstance(cov, dict) and not cov.get("bound"):
            items.append({
                "kind": "contract_field",
                "field": field,
                "question": f"Contract field '{field}' could not be bound to any parsed "
                            "structure. Emit it as not_available with this reason.",
                "context": str(cov.get("method", "")),
                "candidates": [],
            })
    return {"count": len(items), "items": items,
            "note": "the agent must either resolve an item against the page image or report "
                    "it as a limitation; an empty queue is a valid result"}

