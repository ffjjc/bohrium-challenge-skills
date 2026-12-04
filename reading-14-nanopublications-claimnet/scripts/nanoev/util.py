"""Shared helpers: text normalisation, tokenisation, hashing, atomic IO.

Standard library only. No module in this package may import rdflib, pyshacl,
jsonschema, yaml or requests: the evaluation image does not provide them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

SCHEMA_INDEX = "nanoev-index/1"
SCHEMA_LEDGER = "nanoev-ledger/1"
SCHEMA_BOUND = "nanoev-bound/1"
SCHEMA_REPORT = "nanoev-verification/1"

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "by", "from",
    "and", "or", "but", "as", "is", "are", "was", "were", "be", "been", "being",
    "this", "that", "these", "those", "it", "its", "their", "our", "we", "they",
    "which", "who", "whom", "whose", "than", "then", "also", "such", "can", "may",
    "may", "might", "could", "would", "should", "has", "have", "had", "do", "does",
    "did", "not", "no", "into", "onto", "over", "under", "between", "among",
    "after", "before", "during", "while", "whereas", "however", "more", "most",
    "less", "least", "very", "much", "many", "some", "any", "all", "both", "each",
    "的", "了", "在", "和", "与", "及", "以及", "是", "为", "对", "中", "上", "下",
    "有", "被", "将", "可", "能", "会", "该", "其", "此", "这", "那", "并", "且",
}

# Words that carry a relation direction; used by the support check.
DIRECTION_CUES = {
    "increase": ("increase", "increases", "increased", "increasing", "enhance",
                 "enhances", "enhanced", "improve", "improves", "improved",
                 "raise", "raises", "raised", "higher", "grow", "grows", "grew",
                 "提高", "增加", "提升", "增强", "升高"),
    "decrease": ("decrease", "decreases", "decreased", "decreasing", "reduce",
                 "reduces", "reduced", "reduction", "lower", "lowers", "lowered",
                 "decline", "declines", "declined", "drop", "drops", "dropped",
                 "降低", "减少", "下降", "抑制", "减弱"),
    "associate": ("associate", "associated", "correlate", "correlated",
                  "correlation", "relate", "related", "link", "linked",
                  "相关", "关联", "有关"),
    "stable": ("stable", "stability", "retain", "retains", "retained",
               "retention", "maintain", "maintains", "maintained", "unchanged",
               "保持", "稳定", "维持", "不变"),
    "cause": ("cause", "causes", "caused", "lead", "leads", "led", "result",
              "results", "resulted", "attribute", "attributed", "due",
              "导致", "引起", "造成", "归因"),
}

NEGATION_CUES = ("not", "no", "never", "none", "neither", "nor", "without",
                 "fail", "failed", "fails", "cannot", "unable", "absence",
                 "不", "没有", "未", "无", "非", "并未", "不能", "未见")

HEDGE_CUES = ("may", "might", "could", "suggest", "suggests", "suggested",
              "indicate", "indicates", "likely", "possibly", "probably",
              "appear", "appears", "seem", "seems", "propose", "hypothesise",
              "hypothesize", " speculate", "possible", "potential",
              "expect", "expects", "expected", "approximately", "roughly",
              "about", "estimate", "estimated", "assume", "assumed", "would",
              "可能", "或许", "推测", "提示", "有望", "潜在", "预计", "约")

CONDITION_WORDS = ("temperature", "pressure", "dose", "concentration", "ph",
                   "rate", "time", "cycles", "cycle", "atmosphere", "solvent",
                   "humidity", "voltage", "current", "temperature-dependent",
                   "温度", "压力", "剂量", "浓度", "时间", "循环", "气氛", "溶剂",
                   "湿度", "电压", "电流", "条件")

CONDITION_IN_OBJECT_PATTERNS = (
    r"\d+\s*(?:°c|℃|k\b|mm\b|m\b|mol\b|wt%|at%|vol%|mpa|gpa|ph\b)",
    r"\d+\s*(?:h|min|s|hours?|minutes?|days?|cycles?)\b",
    r"\bat\s+(?:room\s+temperature|rt\b|\d+\s*°c)",
    r"\bunder\s+\w+\s+(?:atmosphere|conditions?)\b",
    r"在.{0,8}(?:下|条件|温度|压力)",
)

_NUM_CORE = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
MAGNITUDE_RE = re.compile(
    r"(?<![\w.-])(?P<v>" + _NUM_CORE + r")"
    r"(?:\s*\(\s*\d+(?:\.\d+)?\s*\)|\s*±\s*\d+(?:\.\d+)?)?"
    r"\s*(%|°\s?C|◦\s?C|℃|C|K|mA h g[−-]1|mAh g[−-]1|mAh/g|mAh|mV|V|MPa|GPa|"
    r"nm|µm|um|mm|cm|h[−-]1|min[−-]1|h|min|s|seconds?|minutes?|hours?|days?|cycles?|times?|"
    r"ppm|mol L[−-]1|M|mM|µM|wt%|at%|mg|g|kg|"
    r"mL|L|J|kJ|eV|Hz|kHz|MHz|GHz|Ω|ohm|S cm[−-]1|mS cm[−-]1|HV)(?![A-Za-z])",
    re.IGNORECASE,
)


def read_text(path: Path | str) -> str:
    """Read UTF-8 text, tolerating a BOM and normalising CRLF to LF."""
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_atomic(path: Path | str, text: str) -> None:
    """Write text through a temporary file in the same directory, then replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".nanoev-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def jload(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def jdump(obj, path: Path | str) -> None:
    write_atomic(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n")


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "st", "\ufb06": "st",
}


def fold_ligatures(text: str) -> str:
    """Expand typographic ligatures that PDF text layers emit (speciﬁc -> specific)."""
    if not text:
        return ""
    for src, dst in LIGATURES.items():
        if src in text:
            text = text.replace(src, dst)
    return text


def ws_norm(text: str) -> str:
    """Collapse all whitespace runs to one space; used for tolerant matching."""
    return re.sub(r"\s+", " ", fold_ligatures(text)).strip()


def norm_label(label: str) -> str:
    """Normalise a label for identity: NFKC, case fold, strip punctuation noise."""
    s = unicodedata.normalize("NFKC", fold_ligatures(label or "")).casefold()
    s = s.replace("µ", "u").replace("μ", "u")
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def slug(label: str, maxlen: int = 48) -> str:
    s = norm_label(label)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", s).strip("-")
    if not s:
        s = "term"
    return s[:maxlen].strip("-")


def stem(word: str) -> str:
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and not w.endswith("ses"):
        return w[:-1]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


_CJK = re.compile(r"[\u4e00-\u9fff]")


def content_tokens(text: str) -> List[str]:
    """Content tokens: latin words (len>=3, non-stopword, stemmed) plus CJK bigrams."""
    text = fold_ligatures(text or "")
    out: List[str] = []
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9]{2,}", text or ""):
        w = m.group(0).lower()
        if w in STOPWORDS:
            continue
        out.append(stem(w))
    for run in _CJK.findall(text or ""):
        out.append(run)
    if _CJK.search(text or ""):
        for seg in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
            for i in range(len(seg) - 1):
                out.append(seg[i:i + 2])
    return out


def word_spans(text: str, start: int = 0, end: int | None = None) -> List[Tuple[int, int, str]]:
    end = len(text) if end is None else end
    seg = text[start:end]
    out = []
    for m in re.finditer(r"\S+", seg):
        out.append((start + m.start(), start + m.end(), m.group(0)))
    return out


_SENT_END = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\u4e00-\u9fff(\[])|(?:\r?\n){2,}")


def split_sentences(text: str, start: int = 0, end: int | None = None) -> List[Tuple[int, int]]:
    """Sentence boundaries as (start, end) offsets, trimmed of surrounding space."""
    end = len(text) if end is None else end
    seg = text[start:end]
    bounds = [0]
    for m in _SENT_END.finditer(seg):
        bounds.append(m.end())
    bounds.append(len(seg))
    out = []
    for a, b in zip(bounds, bounds[1:]):
        piece = seg[a:b]
        left = len(piece) - len(piece.lstrip())
        right = len(piece.rstrip())
        if right > left:
            out.append((start + a + left, start + a + right))
    return out


def numeric_values(text: str) -> List[Tuple[float, str, int, int]]:
    """Return (value, unit, start, end) for every magnitude found in text.

    Handles thousands separators (414,000 cycles), parenthesised uncertainty
    (136(42) s) and the plus-minus form (72 ± 2 um); the main value is kept.
    """
    out = []
    for m in MAGNITUDE_RE.finditer(text or ""):
        raw = m.group("v").replace(",", "")
        try:
            val = float(raw)
        except ValueError:
            continue
        unit = re.sub(r"\s+", " ", m.group(2)).strip()
        out.append((val, unit, m.start(), m.end()))
    return out


def has_negation(text: str) -> bool:
    low = (text or "").lower()
    return any(re.search(r"(?<![a-z])" + re.escape(cue) + r"(?![a-z])", low) for cue in NEGATION_CUES if cue.isascii()) \
        or any(cue in (text or "") for cue in NEGATION_CUES if not cue.isascii())


def has_hedge(text: str) -> bool:
    low = (text or "").lower()
    return any(re.search(r"(?<![a-z])" + re.escape(cue.strip()) + r"(?![a-z])", low) for cue in HEDGE_CUES if cue.isascii()) \
        or any(cue in (text or "") for cue in HEDGE_CUES if not cue.isascii())


def direction_class(text: str) -> str | None:
    low = (text or "").lower()
    for name, cues in DIRECTION_CUES.items():
        for cue in cues:
            if cue.isascii():
                if re.search(r"(?<![a-z])" + re.escape(cue) + r"(?![a-z])", low):
                    return name
            elif cue in text:
                return name
    return None


def norm_unit(unit: str) -> str:
    """Comparable form of a unit: fold dashes, case, spaces and the usual aliases.

    "mAh g-1", "mAh g−1" (U+2212 from the PDF), "mA h g-1" and "mAh/g" all denote
    the same unit and must compare equal.
    """
    s = unicodedata.normalize("NFKC", unit or "").casefold()
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = re.sub(r"\s+", "", s)
    aliases = {
        "mah/g": "mahg-1", "mag-1": "mahg-1", "mahg^-1": "mahg-1",
        "ma h g-1": "mahg-1", "wt.%": "wt%", "at.%": "at%", "degreec": "°c",
        "degrees": "°", "degc": "°c",
        # spelled-out units met in the corpus ("136(42) seconds", "four times")
        "seconds": "s", "second": "s", "sec": "s",
        "minutes": "min", "minute": "min",
        "hours": "h", "hour": "h", "hr": "h", "hrs": "h",
        "days": "day", "d": "day",
        "cycles": "cycle", "times": "x", "time": "x", "fold": "x",
        "percent": "%", "pct": "%",
        "megahertz": "mhz", "kilohertz": "khz", "gigahertz": "ghz", "hertz": "hz",
    }
    return aliases.get(s, s)


def coverage(needles: Sequence[str], haystack_tokens: Iterable[str]) -> float:
    """Fraction of needle stems present in the haystack token multiset.

    A needle also counts as covered when it is a substring of a haystack token of
    length >= 3. pdftotext sometimes merges hyphenated compounds across a line
    break ("R-LFP" + "Li2DHBN" -> "RLFPLi2DHBN"), and the claim's term then only
    appears as part of a longer token.
    """
    if not needles:
        return 1.0
    bag = list(haystack_tokens)
    hit = 0
    for n in needles:
        if n in bag:
            hit += 1
            bag.remove(n)
        elif len(n) >= 3 and any(n in t for t in bag):
            hit += 1
    return hit / len(needles)


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def human_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"
