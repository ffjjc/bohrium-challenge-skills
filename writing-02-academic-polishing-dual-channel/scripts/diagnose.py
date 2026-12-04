#!/usr/bin/env python3
"""Stage 1 - rule-based language diagnosis.

  python3 diagnose.py --work /app/work

Reads  work/units.json, work/spec.json
Writes work/diagnosis.json

The rules are deliberately narrow: every hit names the span it matched, so the
editor can accept or reject it. The module does not judge scientific meaning and
does not rewrite text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

PLURAL_NOUNS = ("results", "findings", "studies", "experiments", "cells", "samples",
                "membranes", "values", "measurements", "analyses", "genes", "proteins",
                "mice", "patients", "levels", "rates", "data")
SINGULAR_HEADS = ("level", "rate", "activity", "expression", "amount", "analysis",
                  "increase", "decrease", "observation", "study", "experiment", "sample",
                  "flux", "concentration", "production", "content", "value", "ratio", "yield",
                  "capacity", "efficiency", "intensity", "volume", "mass", "density",
                  "temperature", "pressure", "count", "fraction", "percentage", "index")

MISSPELLINGS = {
    "recieve": "receive", "seperate": "separate", "occured": "occurred",
    "analize": "analyse", "significent": "significant", "threapy": "therapy",
    "tumore": "tumour", "criterias": "criteria", "comprised of": "composed of",
    "dependant": "dependent", "prefered": "preferred", "occurence": "occurrence",
}

PREP_ERRORS = {
    "consistent to": "consistent with",
    "associated to": "associated with",
    "depend of": "depend on",
    "depends of": "depends on",
    "depend from": "depend on",
    "in the basis of": "on the basis of",
    "on the basis of the fact": "because",
    "according to our knowledge": "to our knowledge",
    "in the literature it is": "the literature reports",
}

REDUNDANCY = [
    (r"\bin order to\b", "to"),
    (r"\bdue to the fact that\b", "because"),
    (r"\bit is important to note that\b", ""),
    (r"\bit should be noted that\b", ""),
    (r"\bas well as\b", "and"),
    (r"\bthe the\b", "the"),
    (r"\bmay possibly\b", "may"),
    (r"\bcompletely eliminate\b", "eliminate"),
    (r"\bnecessary requirements\b", "requirements"),
    (r"\bvery unique\b", "unique"),
    (r"\b(is|are|was|were) (?:also )?(?:additionally)\b", r"\1"),
]

NOMINALIZATION = [
    r"\bthe\s+\w{4,}(?:tion|ment|ance|ence|ity)\s+of\s+the\s+\w{4,}(?:tion|ment|ance|ence|ity)\s+of\b",
    r"\bthe\s+(?:implementation|utilization|performance|observation|determination)\s+of\s+the\s+\w+(?:tion|ment|ance|ence|ity)\b",
    r"\bcarry out the (?:detection|measurement|analysis) of\b",
    r"\bperform the (?:detection|measurement|analysis) of\b",
]

ZH_TERM_PAIRS = [
    ("表达量", "表达水平"),
    ("敲低", "敲降"),
    ("敲除", "敲除基因"),
    ("显著性差异", "显著差异"),
    ("糖酵解通量", "糖酵解速率"),
]

CONNECTIVES = ("however", "moreover", "furthermore", "therefore", "thus", "consequently",
               "in contrast", "by contrast", "nevertheless", "in addition", "similarly",
               "accordingly", "meanwhile", "although", "whereas", "because", "since")

ZH_REDUNDANCY = [
    (r"进行了[^，。；]{1,12}的研究", "删去空泛的“进行研究”表述"),
    (r"具有[^，。；]{0,8}的作用", "改为具体动词"),
    (r"起到了[^，。；]{0,8}的作用", "改为具体动词"),
    (r"众所周知", "删去或改写为具体依据"),
    (r"在一定程度上[^，。；]{0,10}", "视证据决定保留或删除"),
]


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z][A-Za-z\-']+|[\u4e00-\u9fff]", text))


def find(pattern: str, text: str, flags=re.I):
    return [m.group(0) for m in re.finditer(pattern, text, flags)]


def defect(unit, category, severity, rule_id, message, span, suggestion):
    return {"unit_id": unit["unit_id"], "section": unit["section"],
            "category": category, "severity": severity, "rule_id": rule_id,
            "span": span, "message": message, "suggestion": suggestion}


def agreement_hits(text: str, nouns, verbs):
    """Noun + optional 'of X' + verb, skipping nouns that are themselves objects of 'of'."""
    noun_alt = "|".join(sorted(nouns, key=len, reverse=True))
    verb_alt = "|".join(sorted(verbs, key=len, reverse=True))
    pattern = re.compile(
        r"\b(?P<noun>" + noun_alt + r")\b(?P<mid>\s+of\s+[^,;.]{2,30})?\s+(?P<verb>" + verb_alt + r")\b",
        re.I,
    )
    hits = []
    for m in pattern.finditer(text):
        pre = text[max(0, m.start() - 35):m.start()]
        if re.search(r"\bof\b[^,;.]{0,30}$", pre, re.I):
            continue
        if re.search(r"\band\b\s+(?:the\s+)?[a-z\-]*\s*$", pre, re.I):
            continue  # second conjunct of a compound subject: "rate and lactate production were"
        hits.append(m.group(0))
    return hits


def diagnose_unit(unit, lang: str):
    text = unit["text"]
    out = []
    low = text.lower()

    # --- mechanics -------------------------------------------------------
    if re.search(r"  +", text):
        out.append(defect(unit, "grammar", "minor", "PUNCT-DOUBLE-SPACE",
                          "连续空格", "  ", "删除多余空格"))
    if re.search(r"\s+[.,;:!?]", text):
        out.append(defect(unit, "grammar", "critical", "PUNCT-SPACE-BEFORE",
                          "标点前有空格", re.search(r"\s+[.,;:!?]", text).group(0),
                          "删除标点前空格"))
    if text.count("(") != text.count(")"):
        out.append(defect(unit, "grammar", "critical", "PUNCT-PAREN",
                          "括号不配对", "(", "补齐括号"))
    if re.search(r"[,;]\s*\.", text):
        out.append(defect(unit, "grammar", "critical", "PUNCT-DOUBLE",
                          "标点重复", re.search(r"[,;]\s*\.", text).group(0), "删除多余标点"))
    for bad, good in MISSPELLINGS.items():
        if re.search(r"\b" + re.escape(bad) + r"\b", low):
            out.append(defect(unit, "grammar", "critical", "SPELL-" + bad.upper().replace(" ", "-"),
                              f"拼写/搭配错误：{bad}", bad, f"改为 {good}"))

    # --- agreement -------------------------------------------------------
    plural_nouns = [n for n in PLURAL_NOUNS if n != "data"]
    for hit in agreement_hits(text, plural_nouns, ("was", "is", "has", "shows", "indicates", "suggests")):
        out.append(defect(unit, "grammar", "critical", "SVA-PLURAL",
                          "复数主语与单数谓语不一致", hit,
                          "改为复数谓语（were/are/have/show）"))
    for hit in agreement_hits(text, SINGULAR_HEADS, ("were", "are", "have", "show", "indicate", "suggest")):
        out.append(defect(unit, "grammar", "critical", "SVA-SINGULAR",
                          "单数中心词与复数谓语不一致", hit,
                          "改为单数谓语（was/is/has/shows）"))
    for hit in base_verb_hits(text):
        out.append(defect(unit, "grammar", "critical", "SVA-BASE",
                          "单数主语后用了动词原形或复数谓语", hit,
                          "改为第三人称单数形式"))
    m = re.search(r"\b(may|might|can|could|should|would|must|will)\s+"
                  r"(plays|shows|suggests|indicates|demonstrates|confirms|remains|provides|"
                  r"causes|leads|means|seems|appears|increases|decreases|reduces|improves|"
                  r"exhibits|reveals|displays|contributes|represents|requires|allows|yields|"
                  r"achieves|depends)\b", low)
    if m:
        out.append(defect(unit, "grammar", "critical", "MODAL-BASE",
                          f"情态动词后接第三人称单数：{m.group(0)}", m.group(0),
                          "改为动词原形"))
    m = re.search(r"\b(\d{2,})\s+(scores?|shows?|indicates?|suggests?|provides?|yields?|reaches?)\b", text)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-NUM",
                          f"大于 1 的数值作主语时谓语应为复数：{m.group(0)}", m.group(0),
                          "改为复数谓语"))
    m = re.search(r"\b(?:a|an)\s+[a-z]+\s+([a-z]+s)\b", text)
    if m and m.group(1) not in {"series", "species", "means", "process", "basis", "analysis",
                                "physics", "focus", "status", "lens", "consensus"} \
            and not m.group(1).endswith(("sis", "ics")):
        out.append(defect(unit, "grammar", "critical", "ART-PLURAL",
                          f"不定冠词后接了复数名词：{m.group(0)}", m.group(0),
                          "改为单数或删去冠词"))
    m = re.search(r"\b([a-z]+s)\s+(is|was|has|remains|shows|indicates|suggests|provides|yields|comprises|occupies)\b", text, re.I)
    window = [w.lower() for w in text[:m.start()].split()[-4:]] if m else []
    if m and "'" not in m.group(1) and m.group(1).lower() not in PLURAL_SUBJ_EXC \
            and not m.group(1).lower().endswith(("ics", "sis")) \
            and not any(w in {"of", "in", "for", "with", "from", "among", "between"} for w in window):
        out.append(defect(unit, "grammar", "critical", "SVA-PLURAL",
                          f"复数主语后用了单数谓语：{m.group(0)}", m.group(0),
                          "谓语改为复数形式"))
    m = re.search(r"\b(this|that|a|an)\s+[a-z][a-z\-]*\s+(have|were|are)\b", text, re.I)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-DET",
                          f"单数限定词短语后用了复数谓语：{m.group(0)}", m.group(0),
                          "谓语改为单数形式"))
    m = re.search(r"\b(these|those|many|several|two|three|four|five)\s+(?:[a-z][a-z\-]*\s+)?(has|is|was)\b", text, re.I)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-DET2",
                          f"复数限定词短语后用了单数谓语：{m.group(0)}", m.group(0),
                          "谓语改为复数形式"))
    m = re.search(r"\b(we|they)\s+([a-z]+s)\b", text, re.I)
    if m and m.group(2)[:-1].lower() in SVA_BASE_VERBS:
        out.append(defect(unit, "grammar", "critical", "SVA-PRON",
                          f"复数主语后用了第三人称单数谓语：{m.group(0)}", m.group(0),
                          "谓语改为动词原形"))
    m = re.search(r"\b([A-Z][a-z]{3,})\s+(improve|show|provide|yield|exceed|record|cost|offer|generate|require|remain)\b", text)
    if m and not m.group(1).lower().endswith("s"):
        out.append(defect(unit, "grammar", "critical", "SVA-PROPER",
                          f"单数专名主语后用了动词原形：{m.group(0)}", m.group(0),
                          "谓语改为第三人称单数形式"))
    m = re.search(r"\b(Two|Three|Four|Five|Several|Many)\s+([a-z][a-z\-]*[^s])\s+(stand|are|were|show|have|remain)\b", text)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-NUMWORD",
                          f"数量词后名词未用复数：{m.group(0)}", m.group(0),
                          "名词改为复数形式"))
    m = re.search(r"\b(it|this|that)\s+(generate|make|show|provide|yield|exceed|remain|become|increase|decrease|occur|exist|appear|indicate|suggest|demonstrate|report|require|allow|enable|contain|cost)\b", text, re.I)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-PRONOUN",
                          f"第三人称单数主语后用了动词原形：{m.group(0)}", m.group(0),
                          "改为第三人称单数形式"))
    m = re.search(r"\bdata\s+(is|was|has|occupies|shows|indicates|suggests|remains|comprises)\b", text, re.I)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-DATA",
                          f"data 作复数主语时谓语不一致：{m.group(0)}", m.group(0),
                          "改为复数谓语（are/were/have/occupy/show/indicate/suggest/remain）"))
    m = re.search(r"\b(?:there|There)\s+(?:is|was)\s+\w+s\b", text)
    if m:
        out.append(defect(unit, "grammar", "critical", "SVA-THERE",
                          "there is + 复数", m.group(0), "改为 there are/were"))
    for modal in ("may", "might", "could", "should", "would", "will", "can", "must"):
        m = re.search(r"\b" + modal + r"\s+([a-z]+(?:s|ed))\b", text, re.I)
        if m and m.group(1) not in {"is", "was", "has", "does", "this", "thus", "us",
                                    "need", "feed", "speed", "exceed", "proceed", "succeed",
                                    "bias", "gas", "class", "process", "access", "focus",
                                    "analysis", "basis", "consensus", "status", "species",
                                    "series", "means", "lens", "plus", "versus"}:
            out.append(defect(unit, "grammar", "critical", "MODAL-INFLECT",
                              f"情态动词后接限定形式：{m.group(0)}", m.group(0),
                              "改为动词原形"))

    # --- articles / prepositions ----------------------------------------
    m = re.search(r"\b(?:a)\s+([aeio][a-z]{2,})", text)
    if m and m.group(1) not in {"one", "once", "euler"}:
        out.append(defect(unit, "grammar", "major", "ART-A",
                          f"冠词可能应为 an：{m.group(0)}", m.group(0), "改为 an"))
    m = re.search(r"\ban\s+([bcdfgjklmnpqrstvwxyz][a-z]{2,})", text)
    if m and m.group(1) not in {"hour", "honest", "hono"}:
        out.append(defect(unit, "grammar", "major", "ART-AN",
                          f"冠词可能应为 a：{m.group(0)}", m.group(0), "改为 a"))
    # Sentence-initial bare singular head noun: "Extracellular acidification rate and ..."
    m = re.match(r"([A-Z][a-z]{2,}(?:\s+[a-z][a-z\-]{2,})?\s+"
                 r"(?:rate|level|expression|activity|amount|concentration|production|"
                 r"content|value|number|increase|decrease|analysis))\b", text)
    if m and not re.match(r"(?:The|A|An|This|These|Our|Its|Their|Each|Every|All|Both|Such)\b", text):
        out.append(defect(unit, "grammar", "major", "ART-MISSING",
                          "句首单数名词短语缺限定词", m.group(1), "补 the 或改为复数"))
    for bad, good in PREP_ERRORS.items():
        if re.search(r"\b" + re.escape(bad) + r"\b", low):
            out.append(defect(unit, "grammar", "major", "PREP-" + bad.upper().replace(" ", "-"),
                              f"介词搭配不当：{bad}", bad, f"改为 {good}"))

    # --- tense -----------------------------------------------------------
    if unit["section"] == "methods":
        m = re.search(r"\bwe\s+(measure|collect|perform|incubate|transfect|culture|extract|calculate)\b", text, re.I)
        if m:
            out.append(defect(unit, "grammar", "major", "TENSE-METHODS",
                              "方法部分叙述已完成的操作用了现在时", m.group(0),
                              "改为过去时"))

    # --- sentence-level style -------------------------------------------
    words = count_words(text)
    and_count = len(re.findall(r"\band\b", text, re.I))
    if lang != "zh" and (words > 45 or (words > 32 and and_count >= 4)):
        out.append(defect(unit, "style", "major", "LONG-SENTENCE",
                          f"句子过长（{words} 词，{and_count} 个 and）", text[:40] + "…",
                          "拆分或压缩为两个句子"))
    if text.count(";") >= 2:
        out.append(defect(unit, "style", "major", "SEMICOLON-CHAIN",
                          "分号串联过多分句", ";", "改为独立句或并列结构"))
    passives = len(re.findall(r"\b(?:is|are|was|were|be|been|being)\s+\w+(?:ed|en)\b", text, re.I))
    if passives >= 3 and words <= 40 and unit["section"] != "methods":
        out.append(defect(unit, "style", "major", "PASSIVE-CHAIN",
                          f"连续被动结构（{passives} 处）", "passive", "部分改为主动或调整主语"))

    for idx, (pattern, replacement) in enumerate(REDUNDANCY, 1):
        m = re.search(pattern, text, re.I)
        if m:
            out.append(defect(unit, "style", "major", f"REDUND-{idx:02d}",
                              f"冗余表达：{m.group(0)}", m.group(0),
                              f"改为 {replacement!r}" if replacement else "直接删除"))
    for pattern in NOMINALIZATION:
        m = re.search(pattern, text, re.I)
        if m:
            out.append(defect(unit, "style", "major", "NOMINAL",
                              "名词化堆叠，动作被抽象名词掩盖", m.group(0),
                              "改用动词表达"))

    # --- register --------------------------------------------------------
    for category, phrase in common.register_marks(text):
        if category == "absolute" and phrase in {"完全", "completely", "entirely", "totally"}:
            idx = text.find(phrase)
            if idx > 0 and text[idx - 1] in "不未":
                continue  # "不完全清楚" is a hedge, not an absolute claim
        sev = "major" if category in {"promotional", "absolute"} else "minor"
        out.append(defect(unit, "style", sev, "REG-" + category.upper(),
                          f"语域不符（{category}）：{phrase}", phrase,
                          "改为中性、可核查的学术表述"))
    if lang == "zh":
        for pattern, suggestion in ZH_REDUNDANCY:
            m = re.search(pattern, text)
            if m:
                out.append(defect(unit, "style", "major", "ZH-REDUND",
                                  f"中文套式表达：{m.group(0)}", m.group(0), suggestion))
        if len(text) > 95 and unit["section"] not in {"title"}:
            out.append(defect(unit, "style", "major", "ZH-LONG",
                              f"句子过长（{len(text)} 字）", text[:30] + "…", "拆为两到三个句子"))
        if text.count("的") >= 4:
            out.append(defect(unit, "style", "minor", "ZH-DE",
                              f"“的”字连用 {text.count('的')} 次，修饰关系堆叠", "的…的…的",
                              "改写为动宾结构或拆句"))
        if text.count("被") >= 2:
            out.append(defect(unit, "style", "minor", "ZH-BEI",
                              f"“被”字句 {text.count('被')} 处，主语被弱化", "被",
                              "改为主动句，明确实施者"))
        if text.count("，") >= 5:
            out.append(defect(unit, "style", "major", "ZH-COMMA",
                              f"逗号连缀 {text.count('，')} 处，一句话承担多个命题", "，…，…",
                              "按逻辑切分为独立句"))
        for a, b in ZH_TERM_PAIRS:
            if a in text and b in text:
                out.append(defect(unit, "style", "major", "TERM-VARIANT",
                                  f"同一概念两种写法：{a} / {b}", f"{a} … {b}",
                                  "全文统一为一种写法"))

    # --- reference clarity ----------------------------------------------
    m = re.search(r"(?:^|[.。]\s+)This\s+(?:is|was|shows|suggests|indicates|means|result)\b", text)
    if m:
        out.append(defect(unit, "discourse", "major", "REF-THIS",
                          "句首 This 指代不明", m.group(0).strip(), "补出所指名词"))
    # "These results" at a paragraph start has the paragraph as its antecedent and
    # is standard in a Results section; only genuinely ambiguous "This + verb" is flagged above.

    # --- terminology consistency ----------------------------------------
    variants = [("expression level", "expression abundance"),
                ("knockdown", "knock-down"),
                ("up-regulated", "upregulated"),
                ("down-regulated", "downregulated"),
                ("fold", "folds"),
                ("in vivo", "in-vivo"),
                ("single-cell", "single cell")]
    for a, b in variants:
        if re.search(r"\b" + re.escape(a) + r"\b", low) and re.search(r"\b" + re.escape(b) + r"\b", low):
            out.append(defect(unit, "style", "major", "TERM-VARIANT",
                              f"同一术语两种写法：{a} / {b}", f"{a} … {b}",
                              "统一为一种写法"))

    # --- semantic risk markers (not errors; flags for the audit) --------
    hedges = common.hedge_marks(text)
    levels = {lvl for lvl, _ in hedges}
    if 0 in levels and 4 in levels:
        out.append(defect(unit, "semantic_risk", "major", "HEDGE-MIX",
                          "同句出现推测与证明两级情态", ", ".join(p for _, p in hedges),
                          "统一到同一强度，不得升级"))
    causal = common.causal_marks(text)
    if any(c == "assoc" for c, _ in causal) and any(c == "strong" for c, _ in causal):
        out.append(defect(unit, "semantic_risk", "major", "CAUS-MIX",
                          "同句混用相关与因果表述", ", ".join(p for _, p in causal),
                          "保留原文的因果强度，不升级"))
    stats = common.stat_marks(text)
    if "significant" in low or "显著" in text:
        if not re.search(r"p\s*[<>=]|P\s*[<>=]|95%\s*ci|置信区间|n\s*=", text, re.I):
            if unit["section"] in {"results", "abstract"}:
                out.append(defect(unit, "semantic_risk", "minor", "STAT-NO-TEST",
                                  "出现显著性表述但未给统计量（可能在其他句）", "significant",
                                  "确认同段是否已有统计量；无则保留原表述，不擅自加强"))
    return out


SVA_BASE_VERBS = ["offer", "exceed", "yield", "cost", "record", "improve", "provide",
                  "generate", "remain", "depend", "consist", "result", "allow", "enable",
                  "require", "contain", "show", "make", "give", "use", "occupy", "comprise",
                  "demonstrate", "indicate", "suggest", "reduce", "increase", "support",
                  "ask", "propose", "report", "observe", "find", "compare", "test",
                  "are", "were", "have"]
SINGULAR_S = {"synthesis", "analysis", "basis", "hypothesis", "series", "species", "physics",
              "mathematics", "gas", "class", "process", "status", "focus", "consensus", "bias",
              "campus", "census", "chaos", "lens"}
PLURAL_EXC = {"data", "media", "criteria", "phenomena", "bacteria", "dynamics"}
PRONOUN_PLURAL = {"we", "they", "i", "you"}
SKIP_BEFORE_VERB = {"will", "can", "may", "might", "could", "would", "should", "must", "to",
                    "not", "also", "then", "which", "that", "who", "and", "or"}
CLAUSE_WORDS = {"that", "which", "who", "and", "of", "in", "with", "by", "to"}
PLURAL_SUBJ_EXC = SINGULAR_S | {"as", "this", "his", "its", "was", "has", "is", "does", "yes",
                                "plus", "versus", "across", "unless", "whereas", "nevertheless",
                                "always", "perhaps", "thus", "less", "regardless", "towards"}


def base_verb_hits(text: str):
    verbs = "|".join(sorted(SVA_BASE_VERBS, key=len, reverse=True))
    patterns = [
        re.compile(r"\b(?:Each|A|An|This|That|Its|Their|Our)\s+"
                   r"([A-Za-z][A-Za-z\-]*(?:\s+[a-z][A-Za-z\-]*){0,1})\s+"
                   r"(?:[a-z]+ly\s+)?(" + verbs + r")\b", re.I),
    ]
    hits = []
    for pattern in patterns:
        for m in pattern.finditer(text):
            words = m.group(1).split()
            head = words[-1].lower()
            if any(w.lower() in CLAUSE_WORDS for w in words):
                continue
            if head in PRONOUN_PLURAL or head in PLURAL_EXC:
                continue
            if head.endswith("s") and head not in SINGULAR_S:
                continue
            if head.endswith("ing"):
                continue
            verb_at = m.end() - len(m.group(2))
            before = text[max(0, verb_at - 18):verb_at].lower().split()
            if before and before[-1] in SKIP_BEFORE_VERB:
                continue
            hits.append(m.group(0))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)
    units = common.load_json(work / "units.json")["units"]
    spec = common.load_json(work / "spec.json")
    lang = spec.get("language", "en")

    records = []
    for u in units:
        if u["kind"] == "raw" or not u.get("editable", True):
            continue
        records += diagnose_unit(u, lang)

    # Document-level terminology consistency: a variant pair matters even when the
    # two forms sit in different sentences, which per-unit checks cannot see.
    full = "\n".join(u["text"] for u in units if u.get("editable", True))
    variant_pairs = [("expression level", "expression abundance"),
                     ("knockdown", "knock-down"),
                     ("up-regulated", "upregulated"),
                     ("down-regulated", "downregulated"),
                     ("in vivo", "in-vivo"),
                     ("single-cell", "single cell")]
    if lang == "zh":
        variant_pairs += ZH_TERM_PAIRS
    for a, b in variant_pairs:
        if re.search(re.escape(a), full, re.I) and re.search(re.escape(b), full, re.I):
            for u in units:
                if u["kind"] == "raw" or not u.get("editable", True):
                    continue
                if re.search(re.escape(a), u["text"], re.I) or re.search(re.escape(b), u["text"], re.I):
                    if not any(d["rule_id"] == "TERM-VARIANT" and d["unit_id"] == u["unit_id"]
                               for d in records):
                        records.append(defect(u, "style", "major", "TERM-VARIANT",
                                              f"全文同一概念两种写法：{a} / {b}",
                                              a if re.search(re.escape(a), u["text"], re.I) else b,
                                              f"全文统一为一种写法（{a} 或 {b}）"))

    by_type: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    for d in records:
        by_type[d["rule_id"].split("-")[0]] = by_type.get(d["rule_id"].split("-")[0], 0) + 1
        by_sev[d["severity"]] = by_sev.get(d["severity"], 0) + 1
        by_cat[d["category"]] = by_cat.get(d["category"], 0) + 1

    units_with = {d["unit_id"] for d in records}
    summary = {"defects": len(records), "units_total": len(units),
               "units_with_defects": len(units_with), "by_type": by_type,
               "by_severity": by_sev, "by_category": by_cat}
    common.dump_json(work / "diagnosis.json", {"summary": summary, "defects": records})
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
