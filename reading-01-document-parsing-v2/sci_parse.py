#!/usr/bin/env python3
"""SciParse-Pro entry point.

Works from any working directory and from any install location (including a
read-only skill directory), because the package directory is resolved from this
file rather than from the current directory.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sciparse.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
