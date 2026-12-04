"""Stage 1b - mechanical pre-selection of candidate sentences.

The 16k-token response budget means the model cannot read a full paper. This
stage ranks sentences by how claim-like they are and emits a compact digest with
stable block handles (``p5-b3#s2``) that the ledger must cite. The digest is a
*view*; the full text stays in index.json and every quote is re-located there.
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Dict, List

from . import util

SECTION_WEIGHT = {
    "abstract": 3.0,
    "results": 3.0,
    "conclusion": 2.5,
    "discussion": 2.0,
    "introduction": 0.5,
    "methods": 0.8,
    "front": 1.0,
    "back": 0.2,
    "references": -10.0,
}

BOILERPLATE = (
    "author contributions", "competing interests", "data availability",
    "correspondence", "peer review", "publisher", "reprints", "permissions",
    "supplementary", "acknowledg", "orcid", "creative commons", "open access",
    "received:", "accepted:", "published:", "check for updates",
)


FRAGMENT_CUES = (
    "arb. units", "intensity (", "binding energy", "2 theta", "fft in", "enlarged region",
    "scale bar", "wavenumber", "z' (ohm", "z''", "potential (v", "specific capacity (mah",
)

NUM_RE = re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?(?![A-Za-z])")


def is_prose(sentence: str) -> bool:
    """Reject figure/axis fragments that the PDF text layer interleaves with prose.

    A claim-bearing sentence has enough words, mostly letters, and few bare numbers.
    Without this gate the candidate digest fills up with axis labels such as
    "Derivative mass (x10-4 % min-1) 0 90 13.7% 17.8% 0.02".
    """
    s = util.ws_norm(sentence)
    low = s.lower()
    if any(cue in low for cue in FRAGMENT_CUES):
        return False
    words = s.split()
    if len(words) < 8:
        return False
    letters = sum(1 for ch in s if ch.isalpha() or ord(ch) > 0x2E80)
    if letters / max(1, len(s)) < 0.62:
        return False
    if len(NUM_RE.findall(s)) > 0.45 * len(words):
        return False
    if not re.search(r"[a-z]{3,}", low):
        return False
    return True


def score_sentence(sentence: str, section: str, page: int, n_pages: int) -> float:
    s = util.ws_norm(sentence)
    low = s.lower()
    score = SECTION_WEIGHT.get(section, 0.5)
    if any(b in low for b in BOILERPLATE):
        score -= 6.0
    if re.search(r"https?://|www\.|@\w+\.", low):
        score -= 3.0
    if len(s) < 40:
        score -= 1.5
    if len(s) > 400:
        score -= 1.0
    if util.numeric_values(s):
        score += 2.0
    if re.search(r"\b(?:than|compared (?:to|with)|versus|vs\.?)\b|比|相比|高于|低于", low):
        score += 2.0
    if re.search(r"\b(?:increase|decrease|reduce|improve|enhance|retain|remain|lead|result|attribute|cause)\w*\b|提高|降低|保持|导致", low):
        score += 1.0
    if re.search(r"\b(?:we|our)\b|本文|本研究|我们", low):
        score += 0.5
    if re.search(r"\b(?:p\s*[<=>]|95%\s*ci|±|standard deviation|s\.d\.)\b", low):
        score += 1.0
    if re.search(r"\b(?:Figure|Fig\.|Table)\s*\d", s):
        score -= 1.0
    if section == "references":
        score -= 10.0
    return score


def _pick_tables(src: dict) -> List[dict]:
    out = []
    for table in src.get("tables", []):
        if table["n_rows"] < 2:
            continue
        out.append(table)
    return out


def build_candidates(index: dict, max_chars: int = 8000) -> tuple[str, dict]:
    entries: List[dict] = []
    skipped = 0
    for src in index["sources"]:
        text = src["text"]
        n_pages = max(1, len(src["pages"]))
        for block in src["blocks"]:
            if block["kind"] in ("table",):
                continue
            sents = util.split_sentences(text, block["start"], block["end"])
            for k, (s, e) in enumerate(sents, start=1):
                sentence = text[s:e]
                if not is_prose(sentence):
                    skipped += 1
                    continue
                sc = score_sentence(sentence, block["section"], block["page"], n_pages)
                if sc < 1.0:
                    continue
                entries.append({
                    "sid": src["sid"], "handle": f"{block['bid']}#s{k}", "bid": block["bid"],
                    "page": block["page"], "section": block["section"],
                    "score": round(sc, 2), "start": s, "end": e,
                    "text": util.ws_norm(sentence),
                })
    entries.sort(key=lambda x: (-x["score"], x["sid"], x["start"]))

    lines = ["# Candidate sentences (mechanical pre-selection)", ""]
    lines.append("Handle format: `p<page>-b<block>#s<sentence>`. Quote exactly as printed; the verifier "
                 "re-locates every quote in the original text.")
    lines.append("")
    used = 0
    kept = 0
    omitted = 0
    by_source: Dict[str, List[dict]] = {}
    for e in entries:
        by_source.setdefault(e["sid"], []).append(e)
    for sid, items in by_source.items():
        src = next(s for s in index["sources"] if s["sid"] == sid)
        header = f"## {sid}: {src['title'] or '(untitled)'}"
        lines.append(header)
        lines.append("")
        current_section = None
        for e in items:
            block = f"- [{e['handle']}] {e['text']}"
            if used + len(block) > max_chars:
                omitted += 1
                continue
            if e["section"] != current_section:
                lines.append(f"### {e['section']}")
                current_section = e["section"]
                used += len(current_section) + 6
            lines.append(block)
            used += len(block) + 1
            kept += 1
        lines.append("")

    tables = []
    for src in index["sources"]:
        for t in _pick_tables(src):
            head = " | ".join(t["header"][:6])
            rows = [" | ".join(r[:6]) for r in t["rows"][:3]]
            block = f"- [{t['bid']}] TABLE {t['tid']} rows={t['n_rows']} cols={t['n_cols']}: {head} || " + " ;; ".join(rows)
            if used + len(block) > max_chars:
                omitted += 1
                continue
            tables.append(block)
            used += len(block) + 1
            kept += 1
    if tables:
        lines.append("## Table digests")
        lines.append("")
        lines.extend(tables)
        lines.append("")

    body = "\n".join(lines)
    stats = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "scored_sentences": len(entries),
        "skipped_as_fragment": skipped,
        "kept": kept,
        "omitted_for_budget": omitted,
        "chars": len(body),
        "max_chars": max_chars,
        "by_source": {sid: len(v) for sid, v in by_source.items()},
        "blocks_total": sum(len(s["blocks"]) for s in index["sources"]),
        "blocks_scanned": sum(1 for s in index["sources"] for b in s["blocks"] if b["kind"] != "table"),
    }
    return body, stats


def main(argv: List[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="build the candidate digest")
    ap.add_argument("--work", required=True)
    ap.add_argument("--max-chars", type=int, default=8000)
    args = ap.parse_args(argv)
    work = Path(args.work)
    index = util.jload(work / "index.json")
    body, stats = build_candidates(index, args.max_chars)
    util.write_atomic(work / "candidates.md", body + "\n")
    util.jdump(stats, work / "salience.json")
    print("candidates: %d sentences kept, %d omitted for budget, %d chars -> %s"
          % (stats["kept"], stats["omitted_for_budget"], stats["chars"], work / "candidates.md"))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
