"""Report the capabilities available in this environment and pick a run mode.

Usage:
  python capabilities.py --work /app/work [--input /input]

Writes <work>/capabilities.json: python version, external tools, OCR availability,
whether a text layer can be expected, and the recommended mode (full | fallback).
The other scripts read this file to decide what to attempt, so a missing tool
degrades a single step instead of the whole run.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import read_json, write_json  # noqa: E402

TOOLS = ["pdftotext", "pdftoppm", "pdfinfo", "tesseract", "python3", "python"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--input", default="/input")
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)

    tools = {}
    for name in TOOLS:
        path = shutil.which(name)
        tools[name] = path or None
    has_pdftext = bool(tools["pdftotext"])
    has_ocr = bool(tools["pdftoppm"] and tools["tesseract"])

    materials = []
    case_path = os.path.join(args.input, "case.json")
    if os.path.exists(case_path):
        case = read_json(case_path) or {}
        for key in ("materials", "files", "documents", "papers", "attachments"):
            container = case.get(key) or []
            if isinstance(container, dict):
                container = list(container.values())
            for item in container:
                if isinstance(item, dict):
                    materials.append(item.get("path") or item.get("file") or "")
                elif isinstance(item, str):
                    materials.append(item)
        materials = [m for m in materials if m]
    pdf_count = sum(1 for m in materials if str(m).lower().endswith(".pdf"))

    report = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "tools": tools,
        "has_pdftext": has_pdftext,
        "has_ocr": has_ocr,
        "case_json": os.path.exists(case_path),
        "materials": materials,
        "pdf_materials": pdf_count,
        "mode": "full" if (has_pdftext or pdf_count == 0) else "fallback",
        "notes": [],
    }
    if not has_pdftext and pdf_count:
        report["notes"].append("pdftotext missing: PDFs must be read through the OCR tool or FALLBACK.md")
    if not has_ocr:
        report["notes"].append("no OCR backend: scanned pages cannot be recovered automatically")
    write_json(os.path.join(args.work, "capabilities.json"), report)
    print(f"capabilities: python={report['python']} pdftotext={has_pdftext} ocr={has_ocr} "
          f"mode={report['mode']}")
    for note in report["notes"]:
        print("   " + note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
