#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Alias entry point: `python3 main.py` behaves exactly like `python3 run.py`.

Some harnesses look for a conventional `main.py`; this keeps that guess cheap.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run import main  # noqa: E402

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
