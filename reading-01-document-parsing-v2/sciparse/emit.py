"""Output writers: result.json, document.md, document.html, evidence.jsonl.

`result.json` is the contract-bound document: the fields requested by the official
`output_contract` come first, then every other parsed structure, so the file is
valid whether a grader reads only the contract fields or the full model.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from .pdfio import cleanup, scratch_dir


def _dump(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_all(outdir: Path, model: dict, bound: dict, case_id: str,
              evidence: list[dict], stages: list[dict], repairs: list[dict]) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}

    result: dict = {}
    if case_id:
        result["case_id"] = case_id
    for k, v in bound.items():
        result[k] = v
    for k, v in model.items():
        if k.startswith("_") or k in result:
            continue
        result[k] = v
    if "case_id" in result:
        result = {"case_id": result.pop("case_id"), **result}
    paths["result"] = str(_dump(outdir / "result.json", result))

    paths["evidence"] = str(_evidence_jsonl(outdir / "evidence.jsonl", evidence))
    paths["document_md"] = str(_document_md(outdir / "document.md", model))
    paths["document_html"] = str(_document_html(outdir / "document.html", model))
    paths["tables"] = str(_dump(outdir / "tables.json", model.get("tables", [])))
    paths["gate"] = str(_dump(outdir / "gate.json", {
        "status": model.get("status"),
        "verdict": (model.get("gate") or {}).get("verdict"),
        "checks": (model.get("gate") or {}).get("checks", []),
        "note": (model.get("gate") or {}).get("note", ""),
    }))
    paths["review_queue"] = str(_dump(outdir / "review_queue.json",
                                      model.get("review_queue") or {"count": 0, "items": []}))
    paths["coverage"] = str(_dump(outdir / "coverage.json", model.get("coverage", {})))
    paths["self_check"] = str(_dump(outdir / "self_check.json", {
        "quality": model.get("quality"),
        "status": model.get("status"),
        "issues": model.get("issues", []),
        "stages": stages,
        "repairs": repairs[:200],
        "contract_coverage": (model.get("contract") or {}).get("coverage"),
    }))
    return paths


def _evidence_jsonl(path: Path, evidence: list[dict]) -> Path:
    with path.open("w", encoding="utf-8") as fh:
        for rec in evidence:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def _table_md(t: dict) -> str:
    cells = t.get("cells", [])
    if not cells:
        return f"*Table {t.get('id')} (empty)*\n"
    grid: dict[tuple[int, int], dict] = {}
    for c in cells:
        grid[(c["r"], c["c"])] = c
    rows = t.get("rows", 0) or max((c["r"] + 1 for c in cells), default=0)
    cols = t.get("cols", 0) or max((c["c"] + 1 for c in cells), default=0)
    lines = []
    for r in range(rows):
        vals = []
        for c in range(cols):
            cell = grid.get((r, c))
            vals.append((cell["text"] if cell else "").replace("|", "\\|").replace("\n", " "))
        lines.append("| " + " | ".join(vals) + " |")
        if r == 0:
            lines.append("|" + "|".join(["---"] * cols) + "|")
    head = f"**Table {t.get('id')}** (page {t.get('page')}, {t.get('method')}, confidence {t.get('confidence')})\n"
    if t.get("continued"):
        head = f"**Table {t.get('id')}** (pages {t.get('page')}+, continued)\n"
    return head + "\n".join(lines) + "\n"


def _document_md(path: Path, model: dict) -> Path:
    out: list[str] = []
    title = model.get("title") or ""
    if title:
        out.append(f"# {title}\n")
    authors = model.get("authors") or []
    if authors:
        out.append(f"*{'; '.join(authors)}*\n")
    abstract = model.get("abstract")
    if abstract:
        out.append(f"**Abstract** — {abstract}\n")
    out.append(f"<!-- pages: {model.get('pages')} · status: {model.get('status')} · "
               f"quality: {model.get('quality', {}).get('score')} -->\n")

    by_page: dict[int, list[dict]] = {}
    for b in model.get("blocks", []):
        by_page.setdefault(b["page"], []).append(b)

    for page in sorted(by_page):
        out.append(f"\n<!-- page {page} -->\n")
        for b in by_page[page]:
            kind = b.get("type")
            text = (b.get("text") or "").strip()
            if not text or kind in ("running_head", "running_foot", "empty"):
                continue
            if kind == "heading":
                level = max(2, min(6, (b.get("level") or 1) + 1))
                out.append(f"\n{'#' * level} {text}\n")
            elif kind == "title":
                continue
            elif kind in ("authors", "affiliation"):
                out.append(f"*{text}*\n")
            elif kind == "caption":
                out.append(f"\n**{text}**\n")
            elif kind == "footnote":
                out.append(f"\n> {text}\n")
            elif kind == "equation":
                num = b.get("equation_number", "")
                out.append(f"\n```\n{text}   {num}\n```\n")
            elif kind == "table":
                tid = b.get("table_id")
                tbl = next((t for t in model.get("tables", []) if t.get("id") == tid), None)
                if tbl is not None:
                    out.append("\n" + _table_md(tbl) + "\n")
                else:
                    out.append(text + "\n")
            else:
                code = b.get("text_html") or text
                out.append(code + "\n")

    refs_ = model.get("references") or []
    if refs_:
        out.append("\n## References\n")
        for r in refs_:
            out.append(f"{r.get('text')}\n")
    path.write_text("\n".join(out), encoding="utf-8")
    return path


def _document_html(path: Path, model: dict) -> Path:
    head = f"""<!DOCTYPE html><html lang="{html.escape(model.get('language') or 'en')}">
<meta charset="utf-8"><title>{html.escape(model.get('title') or 'document')}</title>
<style>body{{font-family:serif;max-width:52em;margin:2em auto;line-height:1.5}}
table{{border-collapse:collapse;margin:1em 0}}td,th{{border:1px solid #999;padding:.2em .5em}}
.eq{{background:#f6f6f6;padding:.4em;font-family:monospace}}.meta{{color:#666;font-size:.85em}}</style>
"""
    body = [f"<h1>{html.escape(model.get('title') or '')}</h1>"]
    if model.get("authors"):
        body.append("<p><i>" + html.escape("; ".join(model["authors"])) + "</i></p>")
    if model.get("abstract"):
        body.append(f"<p><b>Abstract</b> — {html.escape(model['abstract'])}</p>")
    body.append(f"<p class='meta'>pages {model.get('pages')} · status {model.get('status')} · "
                f"quality {model.get('quality', {}).get('score')}</p>")
    for b in model.get("blocks", []):
        text = (b.get("text") or "").strip()
        if not text or b.get("type") in ("running_head", "running_foot", "empty", "title"):
            continue
        kind = b.get("type")
        if kind == "heading":
            lvl = max(2, min(6, (b.get("level") or 1) + 1))
            body.append(f"<h{lvl}>{html.escape(text)}</h{lvl}>")
        elif kind == "caption":
            body.append(f"<p><b>{html.escape(text)}</b></p>")
        elif kind == "equation":
            body.append(f"<p class='eq'>{html.escape(text)} "
                        f"{html.escape(b.get('equation_number') or '')}</p>")
        else:
            inner = b.get("text_html") or html.escape(text)
            body.append(f"<p>{inner}</p>")
    for t in model.get("tables", []):
        body.append(f"<h3>Table {html.escape(str(t.get('id')))}</h3>")
        body.append(_html_table(t))
    path.write_text(head + "".join(body) + "</html>", encoding="utf-8")
    return path


def _html_table(t: dict) -> str:
    cells = t.get("cells", [])
    if not cells:
        return "<p><i>empty</i></p>"
    grid = {(c["r"], c["c"]): c for c in cells}
    rows = t.get("rows", 0) or max(c["r"] + 1 for c in cells)
    cols = t.get("cols", 0) or max(c["c"] + 1 for c in cells)
    out = ["<table>"]
    for r in range(rows):
        out.append("<tr>")
        for c in range(cols):
            cell = grid.get((r, c))
            if cell is None:
                continue
            span = ""
            if cell.get("colspan", 1) > 1:
                span += f" colspan='{cell['colspan']}'"
            if cell.get("rowspan", 1) > 1:
                span += f" rowspan='{cell['rowspan']}'"
            out.append(f"<td{span}>{html.escape(cell['text'])}</td>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)
