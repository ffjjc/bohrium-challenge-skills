"""Pipeline orchestration: probe -> triage -> layout -> structure -> tables ->
formulas -> evidence -> contract -> emit.

Every stage records what it did and how long it took; a stage that cannot run
(no raster backend, no OCR adapter, unreadable page) degrades to a documented
alternative and adds an entry to `issues[]` instead of failing the document.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, refs, formulas as formulas_mod, tables as tables_mod
from . import closure
from .consistency import audit_page, quality_score, repair_blocks, repair_text_blocks
from .contract import bind, contract_fields, find_contract, load_case
from .evidence import (block_evidence, detect_language, file_sha256, page_text_and_offsets,
                       verify_block)
from .formulas import annotate_scripts, build_symbol_table, detect_equations
from .layout import Block, layout_page, median_height
from .ocr import ocr_page, probe_ocr
from .pdfio import PdfSource, extract_layout_text, extract_pages, render_page
from .roles import classify_document

UNREADABLE_RE = None


@dataclass
class Stage:
    name: str
    t0: float
    ms: float = 0.0
    ok: bool = True
    detail: str = ""


@dataclass
class ParseResult:
    model: dict
    outdir: Path
    stages: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)


def _now() -> float:
    return time.perf_counter()


def page_stats(page) -> dict:
    words = page.words
    chars = page.chars
    area = max(1.0, page.width * page.height / 1000.0)
    garbage = sum(w.text.count("(cid:") + w.text.count("\ufffd") for w in words)
    return {
        "page": page.index,
        "words": len(words),
        "chars": chars,
        "median_h": round(median_height(words), 2) if words else 0.0,
        "chars_per_1000pt2": round(chars / area, 2),
        "garbage_words": garbage,
        "garbage_ratio": round(garbage / max(1, len(words)), 4),
        "cjk_layer_broken": page.cjk_layer_broken,
    }


def decide_route(stats: dict, has_ocr: bool) -> tuple[str, str]:
    if stats["words"] == 0 or stats["chars"] < 20:
        return ("ocr", "no text layer") if has_ocr else ("failed", "no text layer and no OCR adapter")
    if stats.get("cjk_layer_broken"):
        return ("ocr", "CJK text layer has punctuation but no ideographs") if has_ocr else (
            "text", "CJK text layer is missing its ideographs; OCR would be required")
    if stats["garbage_ratio"] > 0.05:
        return ("hybrid", "suspicious character ratio; OCR used as a second path") if has_ocr else (
            "text", "suspicious characters but no OCR adapter")
    if stats["chars_per_1000pt2"] < 1.2:
        return ("ocr", "text density far below a normal page") if has_ocr else (
            "text", "low text density but no OCR adapter")
    return "text", "text layer usable"


def parse(pdf_path: str | Path, outdir: str | Path, case_path: str | Path | None = None,
          dpi: int = 150, max_pages: int | None = None, render: bool = True,
          audit: bool = True, force_text: bool = False, formulas: bool = True,
          verbose: bool = True) -> ParseResult:
    t_start = _now()
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    issues: list[dict] = []
    stages: list[dict] = []

    def mark(name: str, t0: float, ok: bool = True, detail: str = "") -> None:
        stages.append({"stage": name, "ms": round((_now() - t0) * 1000.0, 1), "ok": ok, "detail": detail})
        if verbose:
            print(f"[sciparse] {name:14s} {stages[-1]['ms']:8.1f} ms {'ok' if ok else 'DEGRADED'} {detail}")

    # ---- L0 probe ------------------------------------------------------- #
    t0 = _now()
    src = PdfSource(pdf_path)
    ocr_caps = probe_ocr()
    caps = {"text_tool": "pdftotext", "render_tool": "pdftoppm", "ocr": ocr_caps,
            "python": __import__("sys").version.split()[0]}
    mark("probe", t0, True, f"ocr={ocr_caps.get('adapter') or 'none'}")

    # ---- L1 extract + triage -------------------------------------------- #
    t0 = _now()
    pages, err = extract_pages(src)
    if max_pages:
        pages = pages[:max_pages]
    layout_texts = extract_layout_text(src)
    for p in pages:
        p.layout_text = layout_texts[p.index - 1] if p.index - 1 < len(layout_texts) else ""
    if not pages:
        issues.append({"code": "no_pages", "message": f"no pages could be parsed: {err[:200]}",
                       "page": None, "severity": "error"})
    stats = [page_stats(p) for p in pages]
    has_ocr = bool(ocr_caps.get("available"))
    routes = {s["page"]: decide_route(s, has_ocr) for s in stats}
    if force_text:
        routes = {k: ("text", "forced: text layer only (diagnostic)") for k in routes}
    for p in pages:
        p.route, why = routes[p.index]
        p.notes.append(why)
        if p.route == "failed" or "CJK text layer" in why:
            p.degraded = True
        if "CJK text layer" in why:
            issues.append({"code": "cjk_text_layer_broken", "page": p.index, "severity": "warn",
                           "message": "the text layer holds CJK punctuation and full-width Latin but no "
                                      "ideographs; the content is incomplete and OCR would be required"})
    mark("extract", t0, bool(pages), f"pages={len(pages)} err={err[:60]!r}")

    # ---- L2/L3 layout + OCR --------------------------------------------- #
    t0 = _now()
    blocks_by_page: dict[int, list[Block]] = {}
    ocr_used = []
    for p in pages:
        if p.route in ("ocr", "hybrid"):
            res = ocr_page(src, p.index, dpi=dpi, tmpdir=outdir)
            if res and res.get("words"):
                p.words = res["words"]
                p.notes.append(f"OCR via {res['adapter']} ({len(res['words'])} words)")
                ocr_used.append(p.index)
                p.source = f"poppler-bbox+{res['adapter']}"
            elif p.route == "ocr":
                p.route = "failed"
                issues.append({"code": "ocr_failed", "message": "page routed to OCR but no adapter produced text",
                               "page": p.index, "severity": "warn"})
        blocks, info = layout_page(p)
        blocks_by_page[p.index] = blocks
        p.notes.append(f"layout: {info.get('v_cuts', 0)} column cuts, {info.get('h_cuts', 0)} block cuts")
    mark("layout", t0, True, f"blocks={sum(len(v) for v in blocks_by_page.values())}")

    # glyph repair must precede classification: letter-spaced set text ("A B S T R
    # A C T") would otherwise hide the abstract heading
    t0 = _now()
    early_repairs: list[dict] = []
    for p in pages:
        _, changes = repair_text_blocks(blocks_by_page[p.index])
        for c in changes:
            c["page"] = p.index
        early_repairs.extend(changes)
    mark("normalise", t0, True, f"changes={len(early_repairs)}")

    # ---- L4 equations, then tables (the raster also feeds the ink signal) --- #
    t0 = _now()
    page_w0 = pages[0].width if pages else 595.0
    for p in pages:
        blocks_by_page[p.index] = formulas_mod.merge_equation_numbers(
            blocks_by_page.get(p.index, []), p.width)
    all_blocks = [b for p in pages for b in blocks_by_page.get(p.index, [])]
    if formulas:
        equations = formulas_mod.detect_equations(all_blocks, page_w0 / 2, page_w0)
    else:
        equations = []
    mark("equations", t0, True, f"equations={len(equations)}")

    # ---- L5 tables (rendering also yields the boldness signal) ------------ #
    t0 = _now()
    all_tables: list = []
    page_images: dict[int, tuple] = {}
    if render:
        for p in pages:
            if p.route == "failed":
                continue
            img, used_dpi = render_page(src, p.index, dpi=dpi, tmpdir=outdir)
            if img is None:
                continue
            page_images[p.index] = (img, used_dpi)
            from .layout import make_lines
            line_words = [l.words for l in make_lines(p.words)] if p.words else []
            found = tables_mod.detect_tables(p.index, p.words, line_words, img, used_dpi,
                                             p.width, p.height)
            all_tables.extend(found)
    else:
        issues.append({"code": "render_disabled", "message": "table detection limited to text gaps",
                       "page": None, "severity": "info"})
        from .layout import make_lines
        for p in pages:
            line_words = [l.words for l in make_lines(p.words)] if p.words else []
            all_tables.extend(tables_mod.detect_tables(p.index, p.words, line_words, None, dpi,
                                                       p.width, p.height))
    all_tables = tables_mod.merge_cross_page(all_tables)
    # a table's own cells carry its content; keeping the row-level blocks as well
    # would duplicate every number in `blocks[]` and inflate the text
    for t in all_tables:
        for page_i, bbox, r0, r1 in tables_mod.table_regions(t):
            page_blocks = blocks_by_page.get(page_i, [])
            inside = [b for b in page_blocks if _inside(b.bbox, bbox)]
            if not inside:
                continue
            anchor = inside[0]
            merged = Block(
                id=anchor.id, page=page_i, kind="table", level=0,
                lines=[l for b in inside for l in b.lines],
                text=tables_mod.block_text_for(t, r0, r1),
                meta={"table_id": t.id, "method": f"table:{t.method}"},
            )
            idx = page_blocks.index(anchor)
            rest = [b for b in page_blocks if b not in inside]
            rest.insert(min(idx, len(rest)), merged)
            blocks_by_page[page_i] = rest
    all_blocks = [b for p in pages for b in blocks_by_page.get(p.index, [])]
    for b in all_blocks:
        if b.kind == "paragraph" and b.meta.get("table_id"):
            b.kind = "table"
    mark("tables", t0, True, f"tables={len(all_tables)}")

    # ---- structure (after tables, so a heading inside a table cannot leak) -- #
    t0 = _now()
    doc = classify_document(pages, blocks_by_page)
    all_blocks = [b for p in pages for b in blocks_by_page.get(p.index, [])]
    mark("structure", t0, True,
         f"title={'yes' if doc.get('title') else 'no'} headings={doc.get('heading_count')}")

    # ---- L6 script recovery + symbol table ------------------------------- #
    t0 = _now()
    if formulas:
        for b in all_blocks:
            if b.kind != "table":
                b.meta.setdefault("text_html", annotate_scripts(b))
        symbols = build_symbol_table(all_blocks, equations)
    else:
        symbols = []
    mark("formulas", t0, True, f"symbols={len(symbols)}")

    # ---- L7 references --------------------------------------------------- #
    t0 = _now()
    references = refs.collect(all_blocks)
    mark("references", t0, True, f"entries={len(references)}")

    # ---- L8 consistency + evidence --------------------------------------- #
    t0 = _now()
    repairs: list[dict] = list(early_repairs)
    if audit:
        for p in pages:
            kept, changes = repair_blocks(blocks_by_page[p.index])
            blocks_by_page[p.index] = kept
            for c in changes:
                c["page"] = p.index
            repairs.extend(changes)
    all_blocks = [b for p in pages for b in blocks_by_page.get(p.index, [])]

    audits: list[dict] = []
    evidence: list[dict] = []
    ev_checks: list[dict] = []
    for p in pages:
        page_blocks = blocks_by_page.get(p.index, [])
        _, offsets = page_text_and_offsets(page_blocks)
        checks = []
        for b in page_blocks:
            off = offsets.get(b.id, [0, 0, -1])
            rec = block_evidence(b, p, dpi, off[0], [off[1], off[2]])
            evidence.append(rec)
            chk = verify_block(b, p)
            ev_checks.append(chk)
            checks.append(chk)
        if audit:
            audits.append(audit_page(p, page_blocks, p.layout_text, checks))
    doc_metrics = {"pages": len(pages), "blocks": len(all_blocks),
                   "tables": len(all_tables), "equations": len(equations),
                   "references": len(references)}
    if audit:
        quality = quality_score(audits, doc_metrics)
        # per-page detail, so a reader can see *which* page drove the score
        quality["pages"] = [{"page": a["page"],
                             "content_ratio": a["agreement"].get("content_ratio"),
                             "content_basis": a["agreement"].get("content_basis"),
                             "sequence_ratio": a["agreement"].get("ratio"),
                             "evidence_ratio": a["evidence_ratio"]}
                            for a in audits]
        mark("verify", t0, True, f"quality={quality['score']}")
    else:
        quality = {"score": None, "components": {}, "audits": [],
                   "note": "multi-path audit disabled by --no-audit"}
        mark("verify", t0, True, "audit disabled")

    # ---- L9 evidence closure: routing + ink audit (gate runs after contract) #
    t0 = _now()
    pages_routes = {p.index: closure.classify_route(p, blocks_by_page.get(p.index, []))
                    for p in pages}
    ink_audit: dict[int, dict] = {}
    table_rects: dict[int, list] = {}
    for t in all_tables:
        for page_i, bbox, _r0, _r1 in tables_mod.table_regions(t):
            table_rects.setdefault(page_i, []).append(bbox)
    for p in pages:
        if p.index not in page_images:
            ink_audit[p.index] = {"available": False,
                                  "reason": "rasterisation disabled or unavailable for this page"}
            continue
        img, used_dpi = page_images[p.index]
        try:
            ink_audit[p.index] = closure.audit_ink(
                img, used_dpi, p, blocks_by_page.get(p.index, []),
                extra_rects=table_rects.get(p.index))
        except Exception as exc:                     # audit must never break a parse
            ink_audit[p.index] = {"available": False,
                                  "reason": f"{type(exc).__name__}: {exc}"}
    mark("closure", t0, True,
         f"ink_pages={sum(1 for v in ink_audit.values() if v.get('available'))}")

    # ---- cross-page continuity ------------------------------------------- #
    for prev_page, next_page in zip(pages, pages[1:]):
        pb = blocks_by_page.get(prev_page.index, [])
        nb = blocks_by_page.get(next_page.index, [])
        if not pb or not nb:
            continue
        last, first = pb[-1], nb[0]
        if last.kind == "paragraph" and first.kind == "paragraph":
            tail = last.text.rstrip()
            if tail and tail[-1] not in ".?!:;。！？：；" and first.text[:1].islower():
                last.continued_in = first.id
                first.continued = True
                last.meta["continues"] = True

    # ---- figures --------------------------------------------------------- #
    figures = _collect_figures(pages, blocks_by_page, dpi)

    # ---- assemble model -------------------------------------------------- #
    full_text = "\n\n".join(b.text for b in all_blocks if b.kind not in ("running_head", "running_foot"))
    language = detect_language(full_text)
    status = _status(pages, all_blocks, quality)
    model = {
        "schema_version": f"sciparse-pro/{__version__}",
        "status": status,
        "pages": len(pages),
        "page_size": doc.get("page_size"),
        "language": language,
        "title": doc.get("title", ""),
        "authors": [b.text for b in all_blocks if b.kind == "authors"],
        "abstract": doc.get("abstract", ""),
        "body_height": doc.get("body_height"),
        "sections": doc.get("sections", []),
        "blocks": [_block_dict(b, dpi) for b in all_blocks],
        "tables": [t.to_dict() for t in all_tables],
        "equations": [{k: v for k, v in e.items()} for e in equations],
        "symbols": symbols,
        "references": references,
        "figures": figures,
        "footnotes": doc.get("footnotes", []),
        "structure_inventory": _inventory(doc, all_blocks, all_tables, equations, references, figures),
        "coverage": _coverage(pages, stats, routes, ocr_used, all_tables, repairs),
        "page_routes": {str(k): v for k, v in pages_routes.items()},
        "ink_audit": {str(k): v for k, v in ink_audit.items()},
        "quality": quality,
        "issues": issues,
        "metadata": {
            "input_name": src.original.name,
            "input_sha256": file_sha256(src.original),
            "input_bytes": src.original.stat().st_size,
            "tool": f"sciparse-pro/{__version__}",
            "caps": caps,
            "render_dpi": dpi,
            "staged_input": src.staged,
        },
        "text": full_text,
        "_pages": [p.index for p in pages],
        "_text": full_text,
    }
    model["document"] = {k: model[k] for k in ("title", "authors", "abstract", "page_size", "language")}

    # ---- contract -------------------------------------------------------- #
    t0 = _now()
    case = load_case(case_path) if case_path else {}
    case_id = ""
    for k in ("case_id", "caseId", "id", "task_id"):
        if isinstance(case.get(k), str):
            case_id = case[k]
            break
    cpath, contract = find_contract(case) if case else ("", None)
    fields = contract_fields(contract)
    bound, cov = bind(model, fields, case_id)
    model["contract"] = {"path": cpath, "fields": fields, "coverage": cov}
    if case_path and not fields:
        issues.append({"code": "contract_not_found",
                       "message": f"no output_contract found in {Path(case_path).name}; emitting the default schema",
                       "page": None, "severity": "warn"})
    mark("contract", t0, True, f"path={cpath or 'none'} fields={len(fields)} bound={cov['bound']}")

    # ---- L10 quality gate + review queue (needs the bound contract) ------- #
    t0 = _now()
    closure_gate = closure.run_gate(doc, pages, blocks_by_page, audits, ink_audit,
                                    [t.to_dict() for t in all_tables])
    if cov.get("fields"):
        closure_gate["checks"].append({
            "id": "contract_bound", "level": "hard",
            "status": "pass" if cov.get("ratio") == 1.0 else "fail",
            "value": cov.get("ratio"), "threshold": "== 1.0",
            "detail": "share of output_contract fields bound to a parsed structure"})
        hard = [c for c in closure_gate["checks"] if c["status"] == "fail" and c["level"] == "hard"]
        soft = [c for c in closure_gate["checks"] if c["status"] == "fail" and c["level"] == "soft"]
        closure_gate["failed"] = len(hard)
        closure_gate["failed_ids"] = [c["id"] for c in hard]
        closure_gate["soft_failed"] = len(soft)
        closure_gate["soft_failed_ids"] = [c["id"] for c in soft]
        closure_gate["verdict"] = ("pass" if not hard and not soft
                                   else ("degraded" if not hard else "fail"))
    review_queue = closure.build_review_queue(
        closure_gate, pages_routes, ink_audit, (cov or {}).get("per_field"))
    model["gate"] = closure_gate
    model["review_queue"] = review_queue
    if closure_gate["failed"]:
        issues.append({"code": "gate_failed",
                       "message": "measured check(s) failed: " + ", ".join(closure_gate["failed_ids"]),
                       "page": None, "severity": "warn"})
        if status == "complete":
            # a failed gate is a measured limitation, not a cosmetic warning: the
            # result stays usable but must not be reported as complete
            status = "partial"
            model["status"] = status
    mark("gate", t0, True,
         f"verdict={closure_gate['verdict']} failed={closure_gate['failed']} "
         f"review={review_queue['count']}")

    # ---- emit ------------------------------------------------------------ #
    t0 = _now()
    from . import emit
    paths = emit.write_all(outdir, model, bound, case_id, evidence, stages, repairs)
    model["artifact_paths"] = paths
    mark("emit", t0, True, f"files={len(paths)}")

    manifest = {
        "tool": f"sciparse-pro/{__version__}",
        "input": str(src.original),
        "output_dir": str(outdir),
        "wall_ms": round((_now() - t_start) * 1000.0, 1),
        "stages": stages,
        "model_requests": 0,
        "pages": len(pages),
        "blocks": len(all_blocks),
        "tables": len(all_tables),
        "equations": len(equations),
        "quality": quality["score"],
        "status": status,
    }
    (outdir / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
    src.close()
    return ParseResult(model=model, outdir=outdir, stages=stages, issues=issues)


def _inside(inner: list[float], outer: list[float], tol: float = 2.0) -> bool:
    cx = (inner[0] + inner[2]) / 2
    cy = (inner[1] + inner[3]) / 2
    return outer[0] - tol <= cx <= outer[2] + tol and outer[1] - tol <= cy <= outer[3] + tol


def _block_dict(b: Block, dpi: int) -> dict:
    bb = b.bbox
    scale = dpi / 72.0
    text = b.text
    html_text = b.meta.get("text_html")
    if html_text and ("<sup>" in html_text or "<sub>" in html_text):
        # a script run is set flush against its base glyph in the PDF, so the
        # plain-text projection must not introduce a word space there
        text = re.sub(r"</?su[pb]>", "", html_text)
    if b.kind == "equation":
        num = b.meta.get("equation_number") or ""
        if num and text.rstrip().endswith(num):
            text = text.rstrip()[: -len(num)].strip()
    d = {
        "id": b.id,
        "page": b.page,
        "type": b.kind,
        "level": b.level,
        "text": text,
        "bbox": bb,
        "px_bbox": [round(bb[0] * scale, 1), round(bb[1] * scale, 1),
                    round(bb[2] * scale, 1), round(bb[3] * scale, 1)],
        "method": b.meta.get("method", "poppler-bbox+xycut"),
    }
    if html_text and html_text != text:
        d["text_html"] = html_text
    if b.level:
        d["level"] = b.level
    if b.continued:
        d["continued"] = True
    if b.continued_in:
        d["continued_in"] = b.continued_in
    if b.meta.get("equation_number"):
        d["equation_number"] = b.meta["equation_number"]
    if b.meta.get("table_id"):
        d["table_id"] = b.meta["table_id"]
    if b.meta.get("unreadable"):
        d["unreadable"] = True
    if b.meta.get("changes"):
        d["changes"] = b.meta["changes"][:6]
    return d


def _collect_figures(pages, blocks_by_page, dpi: int) -> list[dict]:
    figures: list[dict] = []
    n = 0
    for p in pages:
        blocks = blocks_by_page.get(p.index, [])
        for i, b in enumerate(blocks):
            if b.kind != "caption":
                continue
            text = b.text.strip()
            if not text.lower().startswith(("fig", "scheme", "图")):
                continue
            n += 1
            top = blocks[i - 1].bbox[3] if i > 0 else 0.0
            region = [b.bbox[0], max(top, b.bbox[1] - 260), b.bbox[2], b.bbox[1]]
            figures.append({
                "id": f"F{n}",
                "page": b.page,
                "label": text.split(".")[0][:40],
                "caption": text,
                "caption_bbox": b.bbox,
                "proposed_region": [round(v, 1) for v in region],
                "note": "region proposed from the gap above the caption; no raster crop is stored",
            })
    return figures


def _inventory(doc, blocks, tables, equations, references, figures) -> dict:
    kinds: dict[str, int] = {}
    for b in blocks:
        kinds[b.kind] = kinds.get(b.kind, 0) + 1
    return {
        "title": 1 if doc.get("title") else 0,
        "authors": kinds.get("authors", 0),
        "abstract": 1 if doc.get("abstract") else 0,
        "headings": kinds.get("heading", 0),
        "paragraphs": kinds.get("paragraph", 0),
        "captions": kinds.get("caption", 0),
        "tables": len(tables),
        "equations": len(equations),
        "figures": len(figures),
        "references": len(references),
        "footnotes": kinds.get("footnote", 0),
        "running_heads": kinds.get("running_head", 0),
        "running_feet": kinds.get("running_foot", 0),
        "by_type": kinds,
    }


def _coverage(pages, stats, routes, ocr_used, all_tables, repairs) -> dict:
    by_route: dict[str, int] = {}
    for p in pages:
        by_route[p.route] = by_route.get(p.route, 0) + 1
    chars = sum(s["chars"] for s in stats)
    return {
        "pages": len(pages),
        "pages_by_route": by_route,
        "pages_ocr": ocr_used,
        "chars": chars,
        "chars_per_page": round(chars / max(1, len(pages)), 1),
        "pages_without_text": sum(1 for s in stats if s["words"] == 0),
        "tables_detected": len(all_tables),
        "repairs_applied": len(repairs),
        "note": "routes are recorded per page; a 'failed' page contributes no text and is listed in issues[]",
    }


def _status(pages, blocks, quality) -> str:
    if not pages:
        return "failed"
    failed = sum(1 for p in pages if p.route == "failed")
    if failed == len(pages):
        return "failed"
    degraded = sum(1 for p in pages if p.degraded)
    if failed or degraded or not blocks:
        return "partial"
    score = quality.get("score")
    if score is not None and score < 0.55:
        return "partial"
    return "complete"
