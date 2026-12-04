"""Command line interface.

    python sci_parse.py INPUT.pdf --out OUT [--case case.json] [--dpi 150]

The command is the only entry point the evaluation agent needs; `--help` is
self-describing and every failure returns a non-zero exit code with a one-line
reason on stderr.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .pipeline import parse


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sci_parse.py",
        description="SciParse-Pro: parse a scientific PDF into contract-bound JSON with evidence.",
    )
    p.add_argument("pdf", nargs="?", help="input PDF path")
    p.add_argument("--out", "-o", default="out", help="output directory (default: ./out)")
    p.add_argument("--case", help="path to the official case.json (its output_contract is honoured)")
    p.add_argument("--dpi", type=int, default=150, help="raster resolution for tables/OCR (default 150)")
    p.add_argument("--max-pages", type=int, default=None, help="only parse the first N pages")
    p.add_argument("--no-render", action="store_true", help="skip rasterisation (text-gap tables only)")
    p.add_argument("--no-audit", action="store_true",
                   help="skip the multi-path audit and its repairs (diagnostic)")
    p.add_argument("--force-text", action="store_true",
                   help="use the text layer on every page, never fall back to OCR (diagnostic)")
    p.add_argument("--no-formulas", action="store_true",
                   help="skip script recovery and equation detection (diagnostic)")
    p.add_argument("--quiet", "-q", action="store_true", help="suppress stage progress")
    p.add_argument("--json", action="store_true", help="print the result JSON to stdout")
    p.add_argument("--version", action="version", version=f"sciparse-pro {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.pdf:
        print("error: an input PDF is required (try --help)", file=sys.stderr)
        return 2
    pdf = Path(args.pdf)
    if not pdf.exists():
        print(f"error: input not found: {pdf}", file=sys.stderr)
        return 2
    try:
        res = parse(pdf, args.out, case_path=args.case, dpi=args.dpi,
                    max_pages=args.max_pages, render=not args.no_render,
                    audit=not args.no_audit, force_text=args.force_text,
                    formulas=not args.no_formulas, verbose=not args.quiet)
    except Exception as exc:  # pragma: no cover - top-level guard
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    model = res.model
    if args.json:
        print(json.dumps({k: v for k, v in model.items() if not k.startswith("_")},
                         ensure_ascii=False, indent=2))
    if not args.quiet:
        print(f"[sciparse] status={model['status']} pages={model['pages']} "
              f"blocks={len(model['blocks'])} tables={len(model['tables'])} "
              f"equations={len(model['equations'])} quality={model['quality']['score']}")
        print(f"[sciparse] wrote {res.outdir / 'result.json'}")
    return 0 if model["status"] in ("complete", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
