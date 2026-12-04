#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SciGraph-Pro shared utilities. Pure Python standard library only.

No third-party dependencies: the evaluation runtime's preinstalled Python
packages are not guaranteed, so graph storage, matching, and validation are
all implemented with the standard library.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ENCODING = "utf-8"


def read_json(path):
    # utf-8-sig transparently strips a leading BOM if present (harmless otherwise)
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding=ENCODING) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    tmp.replace(path)
    return str(path)


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def norm_quote(s):
    """Normalize a quote for verbatim-ish evidence matching.

    Tolerates: whitespace collapse, unicode dash/quote variance, micro sign,
    and JATS-linearized formula artifacts (spaces around punctuation).
    """
    s = norm_ws(s)
    for a, b in [("\u2212", "-"), ("\u2013", "-"), ("\u2014", "-"),
                 ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
                 ("\u00b5", "u"), ("\u03bc", "u"), ("\u00d7", "x")]:
        s = s.replace(a, b)
    s = re.sub(r"\s*([,.;:()\[\]{}<>])\s*", r"\1", s)
    return s.lower()


def norm_name(s):
    s = norm_ws(s)
    s = s.lower()
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = s.strip(" ,.;:()[]{}")
    return s


def tokens(s):
    return re.findall(r"[a-z0-9][a-z0-9\-\.\+]*", norm_quote(s))


def jaccard(a, b):
    a, b = set(a), set(b)
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def token_coverage(seq, text_tokens):
    """Fraction of seq tokens that appear in text_tokens in order."""
    if not seq:
        return 0.0
    it = iter(text_tokens)
    matched = 0
    for t in seq:
        for x in it:
            if x == t:
                matched += 1
                break
    return matched / len(seq)


def find_best_quote(quote, para_text):
    """Return (hit: bool, matched_substring_or_None).

    Level 1: normalized substring containment.
    Level 2: ordered token subsequence coverage >= 0.9 (tolerates minor
    linearization differences). Level 2 does NOT invent text; it only reports
    whether the quote's tokens are substantially present in order.
    """
    nq = norm_quote(quote)
    nt = norm_quote(para_text)
    if nq and nq in nt:
        return True, quote
    cov = token_coverage(tokens(nq), tokens(nt))
    if nq and cov >= 0.9:
        return True, quote
    return False, None


def sha256_text(s):
    return hashlib.sha256(s.encode(ENCODING)).hexdigest()


def ensure_list(x):
    if x is None:
        return []
    if isinstance(x, list):
        return x
    return [x]


def fail(msg, code=2):
    print(msg, file=sys.stderr)
    sys.exit(code)
