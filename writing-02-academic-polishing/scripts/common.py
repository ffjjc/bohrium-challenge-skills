"""Shared text utilities for SciPolish-Pro.

Standard library only. Every extractor returns spans so that callers can
compare multisets and locate violations. Nothing here writes files.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

# ---------------------------------------------------------------- io helpers

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "cp1252")


def decode_bytes(data: bytes) -> tuple[str, str, int]:
    """Return (text, encoding, replacement_count) choosing the least damaged decode."""
    best = None
    for enc in ENCODINGS:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        bad = text.count("\ufffd")
        if best is None or bad < best[2]:
            best = (text, enc, bad)
        if bad == 0:
            break
    if best is None:
        return data.decode("utf-8", "replace"), "utf-8/replace", data.count(b"\xef\xbf\xbd")
    return best


def read_text(path: str | Path) -> tuple[str, str, int]:
    return decode_bytes(Path(path).read_bytes())


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dump_json(path: str | Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def levenshtein_ratio(a: str, b: str) -> float:
    """Normalised edit distance in [0, 1]; 0 = identical."""
    if a == b:
        return 0.0
    if not a or not b:
        return 1.0
    return 1.0 - difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


# ---------------------------------------------------------------- language

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def detect_language(text: str) -> str:
    cjk = len(CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk == 0:
        return "en" if latin else "und"
    # Chinese manuscripts carry many Latin terms (gene names, units, statistics).
    if latin <= cjk * 0.5:
        return "zh"
    if cjk >= latin * 0.5:
        return "mixed"
    return "en"


# ---------------------------------------------------------------- spans

class Span:
    __slots__ = ("kind", "start", "end", "text")

    def __init__(self, kind: str, start: int, end: int, text: str):
        self.kind, self.start, self.end, self.text = kind, start, end, text

    def as_dict(self):
        return {"kind": self.kind, "start": self.start, "end": self.end, "text": self.text}


def _overlaps(a: tuple[int, int], spans) -> bool:
    return any(a[0] < s.end and s.start < a[1] for s in spans)


# Identifiers such as HIF-1α, IL-6, p53, COVID-19, miR-21 must not yield numbers.
IDENT_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,6}[\-–]\d{1,3}[A-Za-zα-ωΑ-Ω0-9]?|p\d{2}|[A-Z]{2,}\d{1,3}|\d+[αβγδεζηθικλμνξοπρστυφχψωΑ-Ω])(?![A-Za-z0-9])")

NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])[+\-−±]?\d+(?:[.,]\d+)?(?:\s*[×x]\s*10\s*\^?\s*[−\-]?\d+)?"
    r"(?:\s*(?:[–−]|-{1,2})\s*\d+(?:[.,]\d+)?)?%?"
)
# A unit only counts directly after a number: avoids "A549", "manufacturer's".
UNIT_RE = re.compile(
    r"(?<=\d)\s?(?:mg|g|kg|µg|μg|ng|mL|ml|L|µL|μL|nM|µM|μM|mM|M|mol|mmol|"
    r"Pa|kPa|MPa|GPa|Hz|kHz|MHz|eV|keV|MeV|W|kW|J|kJ|V|mV|mA|K|°C|°F|"
    r"ms|min|h|d|wk|yr|Da|kDa|bp|kb|rpm|g/L|mg/L|mg/kg|mg/mL|µg/mL|"
    r"cells/mL|copies/mL|%|‰)(?![A-Za-z0-9])"
)

CIT_RE = re.compile(
    r"\\cite[a-zA-Z]*\s*(?:\[[^\]]*\])?\s*\{[^}]*\}"
    r"|\[\s*\d+(?:\s*[,;–\-−]\s*\d+)*\s*\]"
    r"|\(\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?(?:\s*,\s*\d{4}[a-z]?)(?:\s*[;,]\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?(?:\s*,\s*\d{4}[a-z]?))*\s*\)"
)

XREF_RE = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?|Tab(?:le)?s?\.?|Eqs?\.?|Equations?|Sections?|Sec\.)\s*"
    r"[A-Z]?\d+[a-z]?(?:\.\d+)?(?:[a-z])?(?:\s*,\s*[A-Z]?\d+[a-z]?)*"
    r"|\\ref\{[^}]*\}|\\eqref\{[^}]*\}"
    r"|[图表式]\s*\d+[a-z]?(?:\.\d+)?(?:\s*[、,，]\s*\d+[a-z]?)*"
)

FORM_RE = re.compile(
    r"\$\$[\s\S]*?\$\$"
    r"|(?<!\\)\$(?:\\.|[^$\n])+?\$"
    r"|\\\([\s\S]*?\\\)"
    r"|\\\[[\s\S]*?\\\]"
    r"|\\begin\{(equation|align|eqnarray)\*?\}[\s\S]*?\\end\{\1\*?\}"
)

URL_RE = re.compile(r"https?://[^\s)>\]]+|www\.[^\s)>\]]+")

QUOTE_RE = re.compile(r"“[^”]{2,200}”|\"[^\"]{2,200}\"")


def spans_from(regex: re.Pattern, text: str, kind: str, skip=()) -> list[Span]:
    out = []
    for m in regex.finditer(text):
        if _overlaps(m.span(), skip):
            continue
        out.append(Span(kind, m.start(), m.end(), m.group(0)))
    return out


# ---------------------------------------------------------------- lexicons

HEDGE_LEXICON_PATH = Path(__file__).resolve().parent.parent / "resources" / "hedge_lexicon.json"
CAUSAL_LEXICON_PATH = Path(__file__).resolve().parent.parent / "resources" / "causal_lexicon.json"
REGISTER_LEXICON_PATH = Path(__file__).resolve().parent.parent / "resources" / "register_lexicon.json"

_LEX_CACHE: dict[str, list[tuple[str, int]]] = {}


def load_lexicon(path: Path, value_key: str = "level") -> list[tuple[str, int]]:
    """Load a JSON lexicon: {"entries": [{"phrase": ..., "<value_key>": ...}]}.

    Also accepts a bare list of such objects or of [phrase, value] pairs.
    Entries are sorted longest-first so that phrase_spans can prefer the
    longest surface form.
    """
    key = f"{path}#{value_key}"
    if key in _LEX_CACHE:
        return _LEX_CACHE[key]
    items: list[tuple[str, int]] = []
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        entries = data.get("entries", []) if isinstance(data, dict) else data
        for entry in entries:
            if isinstance(entry, dict):
                phrase = str(entry.get("phrase", "")).strip()
                raw = entry.get(value_key, entry.get("value"))
            elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                phrase, raw = str(entry[0]).strip(), entry[1]
            else:
                continue
            try:
                value = int(float(raw))
            except (TypeError, ValueError):
                continue
            if phrase:
                items.append((phrase, value))
    items.sort(key=lambda pair: -len(pair[0]))
    _LEX_CACHE[key] = items
    return items


def phrase_spans(text: str, items: list[tuple[str, int]], kind: str) -> list[Span]:
    """Longest-first, non-overlapping matching with word boundaries."""
    taken: list[tuple[int, int]] = []
    out: list[Span] = []
    low = text.lower()
    for phrase, _value in items:
        p = phrase.lower()
        if p.isascii():
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])")
            matches = [m.span() for m in pattern.finditer(low)]
        else:
            matches = [(m.start(), m.end()) for m in re.finditer(re.escape(p), text)]
        for a, b in matches:
            if _overlaps((a, b), [Span(kind, x, y, "") for x, y in taken]):
                continue
            taken.append((a, b))
            out.append(Span(kind, a, b, text[a:b]))
    out.sort(key=lambda s: s.start)
    return out


NEG_CUES = [
    "did not", "does not", "do not", "was not", "were not", "is not", "are not",
    "has not", "have not", "had not", "cannot", "can not", "could not", "failed to",
    "fail to", "unable to", "without", "neither", "nor", "never", "none", "no",
    "not", "并未", "未见", "没有", "不能", "不是", "并非", "无机", "不", "未", "无", "非",
]
NEG_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(p) for p in sorted(NEG_CUES, key=len, reverse=True)) + r")(?![A-Za-z])"
)

QUANT_TERMS = [
    "all", "most", "majority", "many", "some", "several", "few", "none", "only",
    "solely", "at least", "at most", "up to", "minority", "approximately",
    "全部", "所有", "大多数", "多数", "部分", "少数", "仅", "只", "至少", "至多", "约",
]
QUANT_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(p) for p in sorted(QUANT_TERMS, key=len, reverse=True)) + r")(?![A-Za-z])"
    r"|(?:全部|所有|大多数|多数|部分|少数|仅|只|至少|至多|约)"
)

COMP_TERMS = [
    "higher", "lower", "greater", "smaller", "larger", "increased", "decreased",
    "elevated", "reduced", "more than", "less than", "fewer than", "as high as",
    "as low as", "高于", "低于", "大于", "小于", "升高", "降低", "增加", "减少", "上升", "下降",
]
COMP_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(p) for p in sorted(COMP_TERMS, key=len, reverse=True)) + r")(?![A-Za-z])"
    r"|(?:高于|低于|大于|小于|升高|降低|增加|减少|上升|下降)"
)

STAT_TERMS = [
    "significant", "significantly", "significance", "non-significant", "n.s.",
    "p < 0.05", "p<0.05", "p = 0.05", "95% ci", "confidence interval", "trend",
    "显著", "显著性", "不显著",
]
STAT_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(p) for p in sorted(STAT_TERMS, key=len, reverse=True)) + r")"
    r"|(?:显著|不显著|显著性)"
)

SCOPE_RE = re.compile(
    r"\bin vitro\b|\bin vivo\b|\bex vivo\b|\bin silico\b"
    r"|\bin (?:mice|rats|patients|cells|humans|zebrafish|yeast)\b"
    r"|\bat \d+(?:\.\d+)?\s*(?:K|°C|%)\b"
    r"|\bunder [a-z][a-z\s]{2,30}conditions?\b"
    r"|\bfor \d+(?:\.\d+)?\s*(?:h|hours|days|weeks|months)\b"
    r"|\bamong [a-z][a-z\s]{2,20}\b"
    r"|在[^，。；、]{1,14}(?:中|条件下|组内)"
    r"|于\s*\d+(?:\.\d+)?\s*(?:K|℃|°C|%|小时|天|周)"
)

GROUP_RE = re.compile(r"\b(?:group|Group|arm|Arm)\s*([A-D])\b|([A-D])\s*组|(治疗组|对照组|模型组|给药组|缺氧组|常氧组|vehicle|control|treated)\b")


def norm_number(text: str) -> str:
    s = text.replace("−", "-").replace("–", "-").replace(" ", "")
    s = s.replace(",", ".")
    return s


def iter_numbers(text: str) -> list[Span]:
    ids = spans_from(IDENT_RE, text, "ident")
    cits = spans_from(CIT_RE, text, "cit")
    forms = spans_from(FORM_RE, text, "form")
    skip = ids + cits + forms
    return spans_from(NUM_RE, text, "num", skip=skip)


def iter_units(text: str) -> list[Span]:
    return spans_from(UNIT_RE, text, "unit")


def iter_citations(text: str) -> list[Span]:
    return spans_from(CIT_RE, text, "cit")


def iter_xrefs(text: str) -> list[Span]:
    return spans_from(XREF_RE, text, "xref")


def iter_formulas(text: str) -> list[Span]:
    return spans_from(FORM_RE, text, "form")


def iter_urls(text: str) -> list[Span]:
    return spans_from(URL_RE, text, "url")


def iter_quotes(text: str) -> list[Span]:
    return [s for s in spans_from(QUOTE_RE, text, "quote") if len(s.text) > 4]


def hedge_marks(text: str) -> list[tuple[int, str]]:
    items = load_lexicon(HEDGE_LEXICON_PATH)
    out = []
    for span in phrase_spans(text, items, "hedge"):
        level = next(v for p, v in items if p.lower() == span.text.lower())
        # "May 2021" is a date, not a modal.
        if span.text.lower() == "may" and re.match(r"\s+\d{4}\b", text[span.end:span.end + 6]):
            continue
        out.append((level, span.text))
    return out


def causal_marks(text: str) -> list[tuple[str, str]]:
    """Returns (class, phrase); class in {strong, weak, assoc}."""
    items = load_lexicon(CAUSAL_LEXICON_PATH, value_key="class")
    classes = {1: "strong", 2: "weak", 3: "assoc"}
    out = []
    for span in phrase_spans(text, items, "causal"):
        code = next(v for p, v in items if p.lower() == span.text.lower())
        out.append((classes.get(code, "assoc"), span.text))
    return out


def register_marks(text: str) -> list[tuple[str, str]]:
    """Returns (category, phrase) for informal/promotional/absolute wording."""
    path = REGISTER_LEXICON_PATH
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    entries = data.get("entries", []) if isinstance(data, dict) else data
    out = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        phrase = str(entry.get("phrase", "")).strip()
        category = str(entry.get("category", "")).strip()
        if not phrase or not category:
            continue
        if phrase.isascii():
            pat = re.compile(r"(?<![A-Za-z])" + re.escape(phrase) + r"(?![A-Za-z])", re.I)
        else:
            pat = re.compile(re.escape(phrase))
        for m in pat.finditer(text):
            out.append((category, m.group(0)))
    return out


def negation_marks(text: str) -> list[tuple[int, str]]:
    """Negation cues. Single CJK characters are skipped: 不/未/无/非 are also
    word-forming prefixes (不良, 不同, 无机), so they only count inside a
    multi-character cue such as 不能/未见/并非."""
    out = []
    for m in NEG_RE.finditer(text):
        cue = m.group(0)
        if len(cue) == 1 and CJK_RE.match(cue):
            continue
        out.append((m.start(), cue))
    return out


def quantifier_marks(text: str) -> list[str]:
    return [m.group(0).lower() for m in QUANT_RE.finditer(text)]


def comparative_marks(text: str) -> list[str]:
    return [m.group(0).lower() for m in COMP_RE.finditer(text)]


COMP_DIRECTION = {
    "above": "gt", "exceed": "gt", "exceeds": "gt", "exceeded": "gt", "exceeding": "gt",
    "higher": "gt", "greater": "gt", "larger": "gt", "more than": "gt", "increased": "gt",
    "increases": "gt", "elevated": "gt", "at least": "gt", "up to": "gt",
    "高于": "gt", "大于": "gt", "升高": "gt", "增加": "gt", "上升": "gt", "以上": "gt",
    "below": "lt", "lower": "lt", "smaller": "lt", "less than": "lt", "fewer than": "lt",
    "reduced": "lt", "decreased": "lt", "decreases": "lt", "at most": "lt", "no more than": "lt",
    "低于": "lt", "小于": "lt", "降低": "lt", "减少": "lt", "下降": "lt", "以下": "lt",
}


COMP_DIRECTION_RE = re.compile(
    "|".join(re.escape(p) for p in sorted(COMP_DIRECTION, key=len, reverse=True)))


def comparative_directions(text: str) -> list[str]:
    return [COMP_DIRECTION[m.group(0).lower()] for m in COMP_DIRECTION_RE.finditer(text.lower())]


STAT_CANON = {"significant": "sig", "significantly": "sig", "significance": "sig",
              "non-significant": "ns", "n.s.": "ns", "不显著": "ns",
              "显著": "sig", "显著性": "sig", "trend": "trend", "趋势": "trend"}


def stat_marks(text: str) -> list[str]:
    out = []
    for m in STAT_RE.finditer(text):
        tok = m.group(0).lower().replace(" ", "")
        out.append(STAT_CANON.get(tok, tok))
    return out


SCOPE_DOMAIN = re.compile(r"条件|模型|细胞|小鼠|大鼠|患者|样本|组织|培养|缺氧|常氧|体内|体外|浓度|温度|剂量|组")


def scope_marks(text: str) -> list[str]:
    out = []
    for m in SCOPE_RE.finditer(text):
        s = re.sub(r"\s+", " ", m.group(0).lower())
        if CJK_RE.search(s) and not SCOPE_DOMAIN.search(s):
            continue  # "在其中" / "在此基础上" 是代词性短语，不是实验范围
        out.append(s)
    return out


def group_label_sequence(text: str) -> list[str]:
    out = []
    for m in GROUP_RE.finditer(text):
        label = next((g for g in m.groups() if g), None)
        if label:
            out.append(label.lower())
    return out


def clause_split(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？；])|(?<=[.!?;])\s+", text)
    return [p for p in parts if p and p.strip()]


def content_words(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z\-]{2,}|[\u4e00-\u9fff]{2,}", text.lower())
    stop = {"the", "and", "that", "with", "were", "was", "for", "from", "this", "these",
            "have", "has", "had", "not", "but", "are", "its", "their", "which", "than"}
    return [w for w in words if w not in stop]
