"""Shared helpers for SciNotes-Pro scripts (standard library only).

Every script in this package imports from here so that normalisation, block
naming and quote matching behave identically in extraction, audit and delivery.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import tempfile
import unicodedata

# ---------------------------------------------------------------- IO helpers


def read_text(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid JSON in {path}: {exc}")


def write_json(path, obj):
    path = str(path)
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_text(path, text):
    parent = os.path.dirname(str(path)) or "."
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------ text cleaning

_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "ft", "\ufb06": "st",
}
_DASHES = {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-"}
_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"'}
_SPACES = {"\u00a0": " ", "\u2007": " ", "\u2009": " ", "\u202f": " ", "\u3000": " "}


def clean_unicode(text):
    """Fold ligatures, dashes, quotes and exotic spaces; keep line structure."""
    for src, dst in {**_LIGATURES, **_DASHES, **_QUOTES, **_SPACES}.items():
        text = text.replace(src, dst)
    text = text.replace("\u00ad", "")  # soft hyphen
    text = text.replace("\x00", "")
    return unicodedata.normalize("NFC", text)


def join_hyphenated(lines):
    """Merge 'exam-\\nple' into 'example' while keeping one line per source line."""
    out = []
    for i, line in enumerate(lines):
        if (
            i + 1 < len(lines)
            and re.search(r"[A-Za-z]-$", line)
            and lines[i + 1][:1].islower()
        ):
            out.append(line[:-1] + lines[i + 1].lstrip())
            lines[i + 1] = ""
        else:
            out.append(line)
    return [ln for ln in out if ln != "" or True]


def norm_space(text):
    return re.sub(r"[ \t]+", " ", text).strip()


def norm_match(text):
    """Normalisation used for quote containment checks on both sides."""
    text = clean_unicode(text or "")
    text = text.replace("-\n", "").replace("\n", " ")
    text = norm_space(text)
    text = text.replace('"', '"').replace("'", "'")
    text = re.sub(r"\s*([,;:!?])\s*", r"\1", text)
    return text.casefold()


def strip_accents(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def similarity(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\"'\u4e00-\u9fff])|(?<=[\u3002\uff01\uff1f])\s*")


def sentences(text):
    parts = [s.strip() for s in SENT_SPLIT.split(text or "") if s and s.strip()]
    return parts or ([text.strip()] if text and text.strip() else [])


# ------------------------------------------------------------------- numbers

_UNIT = (
    r"(?:%|‰|°C|°F|degC|degF|deg\s?C|deg\s?F|per\s?mille|permille|per\s?cent|"
    r"mAh/g|mAh g-1|Wh/kg|Wh kg-1|W/kg|mg/L|g/L|mg/mL|g/mL|mmol/L|mol/L|"
    r"tokens?/s|samples?/s|MB/s|"
    r"hours?|hrs?|hr|min|ms|µs|us|ns|ps|days?|weeks?|months?|years?|yr|"
    r"million|billion|thousand|"
    r"mmol|µmol|μmol|nmol|pmol|kDa|MDa|Da|"
    r"mM|µM|μM|nM|pM|mol|"
    r"kHz|MHz|GHz|THz|Hz|kW|MW|GW|mV|kV|mA|µA|μA|kPa|MPa|GPa|kJ|MJ|keV|MeV|GeV|TeV|"
    r"nm|µm|μm|mm|cm|km|mL|µL|μL|nL|kg|µg|μg|ng|pg|mg|"
    r"GB|GiB|MB|KB|TB|PB|fps|FPS|ppm|ppb|ppt|Mbp|bp|kb|"
    r"epochs?|steps?|iterations?|layers?|parameters?|params?|"
    r"points?|pts?|fold|times|x|gpus?|seeds?|runs?|trials?|images?|samples?|"
    r"sentences?|pairs?|tokens?|batches?|subjects?|patients?|participants?|"
    r"s|h|K|W|V|A|J|M|L|m|g)"
)
_NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
NUM_RE = re.compile(
    r"(?<![\w.])(-?" + _NUM + r")(?:\s?(?:[×x]\s?10\s?\^?\s?([-+]?\d+)))?\s?(" + _UNIT + r")?(?![\w])",
    re.IGNORECASE,
)


def numbers_in(text):
    """Return numeric mentions with value, unit and a canonical key."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        raw = m.group(1)
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        exp = m.group(2)
        if exp:
            try:
                value = value * (10 ** int(exp))
            except ValueError:
                pass
        unit = (m.group(3) or "").strip()
        unit_key = unit.casefold().replace(" ", "")
        canon_unit = {
            "percent": "%", "per cent": "%", "per mille": "permille", "permille": "permille",
            "degc": "degC", "deg c": "degC", "°c": "degC", "degf": "degF", "deg f": "degF",
            "": "", "s": "s", "sec": "s", "seconds": "s",
            "mins": "min", "minute": "min", "minutes": "min",
            "h": "h", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
            "μg": "ug", "µg": "ug", "um": "um", "µm": "um", "μm": "um",
            "μl": "ul", "µl": "ul", "μm": "um",
        }.get(unit_key, unit_key)
        out.append({
            "raw": m.group(0).strip(),
            "value": value,
            "unit": unit,
            "unit_key": canon_unit,
            "start": m.start(),
            "end": m.end(),
        })
    return out


def number_keys(text):
    return {(round(n["value"], 6), n["unit_key"]) for n in numbers_in(text)}


# ------------------------------------------------------------------- lexicon

UP_WORDS = [
    "increase", "increased", "increases", "higher", "improve", "improved", "improves",
    "improvement", "gain", "gains", "outperform", "outperforms", "outperformed", "better",
    "superior", "rise", "rises", "grow", "grows", "boost", "boosts", "surpass", "faster",
    "提高", "增加", "提升", "改善", "优于", "高于", "更强", "增长", "加快",
]
DOWN_WORDS = [
    "decrease", "decreased", "decreases", "lower", "lowered", "reduce", "reduced",
    "reduces", "degrade", "degrades", "degraded", "worsen", "worse", "underperform",
    "underperforms", "inferior", "decline", "declines", "drop", "drops", "fall", "falls",
    "slower", "降低", "减少", "下降", "劣于", "低于", "更差", "减弱", "减慢",
]
DIR_ZH_UP = re.compile(r"(?:高于|较高|偏高|更高|提高|升高|增大|高)\s*\d")
DIR_ZH_DOWN = re.compile(r"(?:低于|较低|偏低|更低|降低|下降|减小|低)\s*\d")
NEG_WORDS = ["not", "no", "never", "none", "without", "fail", "fails", "failed", "cannot",
    "doesn't", "don't", "isn't", "aren't", "wasn't", "unable",
    "未", "无", "不", "没有", "未能", "无法", "并非",
]
_NEG_EN = re.compile(r"\b(?:not|no|never|none|without|cannot|"
                     r"isn't|aren't|wasn't|doesn't|don't|unable)\b")
_NEG_ZH = ["未", "没有", "无法", "并非", "并未", "不存在", "未能", "不具有", "无明显", "未显著",
           "不表明", "不支持", "不构成", "不能", "不足以", "不认为"]


def negation_present(text):
    """Negation that survives 'not only' / '不仅' and bare-不 false positives."""
    low = (text or "").casefold().replace("not only", "").replace("不仅", "")
    return bool(_NEG_EN.search(low)) or any(w in low for w in _NEG_ZH)


def has_cjk(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))
SIG_WORDS = ["significant", "significantly", "显著"]
NONSIG_WORDS = ["not significant", "no significant", "non-significant", "不显著", "无显著"]
MODAL_LADDER = [
    ("may", 1), ("might", 1), ("could", 1), ("can", 1), ("possible", 1), ("possibly", 1),
    ("suggest", 2), ("suggests", 2), ("suggested", 2), ("imply", 2), ("implies", 2),
    ("indicate", 3), ("indicates", 3), ("indicated", 3), ("consistent with", 3),
    ("show", 4), ("shows", 4), ("showed", 4), ("find", 4), ("found", 4), ("observe", 4),
    ("demonstrate", 5), ("demonstrates", 5), ("demonstrated", 5), ("establish", 5),
    ("established", 5), ("prove", 5), ("proves", 5), ("proven", 5), ("confirm", 5),
    ("confirms", 5), ("confirmed", 5),
    ("可能", 1), ("或许", 1), ("提示", 2), ("表明", 3), ("显示", 4), ("证明", 5), ("证实", 5),
]
CAUSAL_WORDS = [
    "cause", "causes", "caused", "lead to", "leads to", "led to", "result in",
    "results in", "resulted in", "due to", "because", "therefore", "thus", "drives",
    "导致", "引起", "造成", "因此", "因而", "使得",
]
CORREL_WORDS = [
    "associated with", "correlat", "related to", "co-occur", "linked to",
    "相关", "关联", "伴随",
]
HYPOTHESIS_WORDS = ["hypothes", "we assume", "assume", "assumption", "may", "might", "could",
                    "假设", "猜测", "可能"]

CAPTION_RE = re.compile(
    r"^\s*(figure|fig\.?|table|scheme|algorithm|listing|chart|exhibit|图|表|附图|附表)\s*"
    r"[\dIVX]+[.:\s]",
    re.IGNORECASE,
)
PAGE_NO_RE = re.compile(r"^\s*(?:page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?\s*$", re.IGNORECASE)

ROLE_LEXICON = [
    ("abstract", ["abstract", "summary", "摘要"]),
    ("intro", ["introduction", "background", "motivation", "引言", "前言", "背景"]),
    ("related", ["related work", "related works", "prior work", "literature review", "相关工作", "研究现状"]),
    ("method", ["method", "methods", "methodology", "approach", "model", "architecture",
                "framework", "algorithm", "implementation", "experimental setup", "materials and methods",
                "training", "optimizer", "optimization", "regularization", "hyperparameter",
                "configuration", "experimental design", "procedure",
                "方法", "模型", "算法", "架构", "实验设置", "训练", "优化"]),
    ("data", ["data", "dataset", "datasets", "corpus", "participants", "subjects", "samples",
              "数据", "数据集", "样本", "受试者"]),
    ("results", ["result", "results", "experiment", "experiments", "evaluation", "findings",
                 "ablation", "结果", "实验", "评估", "消融"]),
    ("discussion", ["discussion", "analysis", "interpretation", "why ", "empirical study",
                    "ablation study", "case study", "讨论", "分析", "讨论与"]),
    ("conclusion", ["conclusion", "conclusions", "concluding remarks", "summary and outlook",
                    "结论", "总结", "展望"]),
    ("limitation", ["limitation", "limitations", "threats to validity", "局限", "不足"]),
    ("appendix", ["appendix", "appendices", "supplementary", "supplemental", "附录", "补充材料"]),
    ("references", ["references", "bibliography", "参考文献"]),
]

ROLE_FIELDS = {
    "intro": ["background", "problem", "gap", "objective"],
    "related": ["prior_approaches", "gap"],
    "method": ["principle", "procedure", "parameters", "design"],
    "data": ["source", "size", "split", "preprocessing"],
    "results": ["comparison", "metric", "value", "condition", "significance"],
    "discussion": ["interpretation", "conditions", "failure_cases", "limitations"],
    "conclusion": ["contributions", "significance", "future_work"],
    "limitation": ["author_stated"],
    "abstract": ["objective", "method", "key_result", "conclusion"],
}


def _stem(word):
    """Crude English stemmer: enough for improve/improving/improves to collide."""
    w = word
    for suf in ("ingly", "edly", "ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def contains_any(text, words):
    low = (text or "").casefold()
    hits = [w for w in words if w.casefold() in low]
    if hits:
        return hits
    tokens = set(re.findall(r"[a-z]+", low))
    stems = {_stem(t) for t in tokens}
    for w in words:
        wl = w.casefold()
        if re.fullmatch(r"[a-z]+", wl) and len(wl) >= 4 and _stem(wl) in stems:
            hits.append(w)
    return hits


def modality_level(text):
    low = (text or "").casefold()
    level = 0
    for word, lv in MODAL_LADDER:
        if word in low:
            level = max(level, lv)
    return level


def tokenize(text):
    return re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", (text or "").casefold())


def jaccard(a, b):
    sa, sb = set(tokenize(a)), set(tokenize(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


HEADING_WORDS = {
    "abstract", "summary", "introduction", "background", "related work", "related works",
    "prior work", "methods", "method", "materials and methods", "methodology",
    "experimental setup", "experiments", "results", "results and discussion", "discussion",
    "conclusion", "conclusions", "concluding remarks", "limitations", "future work",
    "references", "bibliography", "appendix", "appendices", "acknowledgments",
    "acknowledgements", "supplementary material", "supplementary information",
    "摘要", "引言", "前言", "背景", "相关工作", "方法", "实验", "结果", "讨论", "结论",
    "局限", "参考文献", "附录",
}


SMALLCAPS_RE = re.compile(r"(?<![A-Za-z])([A-Z]) (?=[A-Z][A-Z])")
SMALLCAPS_LOWER_RE = re.compile(r"(?<![A-Za-z])([A-Z]) (?=[a-z])")


def repair_smallcaps(text):
    """Undo the PDF extra-space artefact of small-caps headings.

    'R ELATED W ORK' -> 'RELATED WORK', 'B ag of Words' -> 'Bag of Words'.
    Applied only to headings, never to body text that is quoted as evidence.
    """
    out = text or ""
    for _ in range(3):
        new = SMALLCAPS_RE.sub(r"\1", out)
        new = SMALLCAPS_LOWER_RE.sub(r"\1", new)
        if new == out:
            break
        out = new
    return out


ROMAN_RE = re.compile(r"^(I{1,3}|IV|V|VI{0,3}|IX|X)\.?\s+([A-Z][A-Za-z0-9\-\s]{2,60})$")


def heading_candidates(line):
    """Return (level, title) if the line looks like a numbered or named heading."""
    text = norm_space(line)
    if not text or len(text) > 90:
        return None
    if CAPTION_RE.match(text) or PAGE_NO_RE.match(text):
        return None
    if re.match(r"^\(?[A-Za-z0-9]{1,3}\)?$", text):  # panel labels such as (A), (B)
        return None
    if re.search(r"[<>=×÷±]|https?:|@", text):
        return None
    text = repair_smallcaps(text)
    m = ROMAN_RE.match(text)
    if m and not re.search(r"[.;:!?]$", text):
        return 1, m.group(2).strip()
    m = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,2})\.?\s+(\S.*)$", text)
    if m and not re.search(r"[.;:!?]$", text) and len(text) <= 62:
        title = m.group(2).strip()
        parts = [int(p) for p in m.group(1).split(".")]
        if any(p > 20 for p in parts):  # 50, 60, 75 are table rows and figure labels
            return None
        if re.search(r"[()]|e\.g\.|i\.e\.", title):
            return None
        if re.search(r"\b(19|20)\d{2}\b", title):  # dates such as "12 FEBRUARY 2016"
            return None
        if title[:1].isupper() or re.match(r"^[\u4e00-\u9fff]", title):
            if len(re.findall(r"\d+(?:\.\d+)?", title)) <= 2 and len(title.split()) <= 11:
                level = m.group(1).count(".") + 1
                return level, title
    m = re.match(r"^(?:Chapter|Section|Part)\s+(\d+|[IVX]+)\.?\s+(\S.*)$", text, re.IGNORECASE)
    if m:
        return 1, m.group(2).strip()
    if re.match(r"^[\u4e00-\u9fff]+[、.]\s*\S", text) and len(text) <= 40:
        return 1, text
    if re.match(r"^[A-Z][A-Z\-\s]{2,60}$", text):
        words = text.split()
        if len(words) == 1:
            if text.casefold() in HEADING_WORDS:
                return 1, text.title()
            return None
        if (len(words) <= 8 and all(len(w) >= 2 for w in words)
                and not all(len(w) <= 6 for w in words)):
            return 1, text.title()
    low = text.casefold().rstrip(":").strip()
    if low in HEADING_WORDS:
        if text[:1].isupper() or text.isupper() or re.match(r"^[\u4e00-\u9fff]", text):
            return 1, text.rstrip(":").strip()
    return None


def classify_role(title):
    low = (title or "").casefold()
    # unambiguous cues that would otherwise be shadowed by a broader keyword
    # ("Model Variations" is an ablation, not a description of the model)
    for w in ("variation", "variations", "ablation", "sensitivity", "comparison with",
              "对比实验", "消融实验"):
        if w in low:
            return "results"
    for role, words in ROLE_LEXICON:
        for w in words:
            if w in low:
                return role
    return "unknown"
