#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harbor bundle health check: resource limits + SKILL.md frontmatter.

Usage:
  python bundle_check.py --dir /path/to/submission
Exit code 0 = pass, 1 = violations.
"""
import argparse
import re
import sys
from pathlib import Path

MAX_FILES = 50
MAX_SINGLE = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    args = ap.parse_args()
    root = Path(args.dir)
    if not root.exists():
        print("FAIL: directory not found", file=sys.stderr)
        sys.exit(1)

    files = [p for p in root.rglob("*") if p.is_file()]
    problems = []
    total = 0
    for p in files:
        if p.is_symlink():
            problems.append(f"symlink not allowed: {p}")
        sz = p.stat().st_size
        total += sz
        if sz > MAX_SINGLE:
            problems.append(f"file >500KB: {p} ({sz})")
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {p}")

    if len(files) > MAX_FILES:
        problems.append(f"file count {len(files)} > {MAX_FILES}")
    if total > MAX_TOTAL:
        problems.append(f"total size {total} > {MAX_TOTAL}")

    skill = root / "SKILL.md"
    if not skill.exists():
        problems.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        m = re.match(r"\A---\s*\n(.*?)\n---\s*\n", text, re.S)
        if not m:
            problems.append("SKILL.md missing YAML frontmatter (--- ... ---)")
        else:
            fm = m.group(1)
            if not re.search(r"^name:\s*\S", fm, re.M):
                problems.append("frontmatter missing non-empty 'name'")
            if not re.search(r"^description:\s*\S", fm, re.M):
                problems.append("frontmatter missing non-empty 'description'")

    print(f"files={len(files)} total={total} bytes limit={MAX_TOTAL}")
    if problems:
        for p in problems:
            print("FAIL:", p)
        sys.exit(1)
    print("PASS: bundle within Harbor limits and SKILL.md valid")


if __name__ == "__main__":
    main()
