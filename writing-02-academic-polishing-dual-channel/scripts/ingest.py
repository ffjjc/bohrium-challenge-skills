#!/usr/bin/env python3
"""Stage 0 - read the case, detect the contract, segment the manuscript.

Usage:
  python3 ingest.py --case /input/case.json --task /input/task.md --work /app/work

Writes work/spec.json, work/units.json, work/source.md and prints a short summary.
Exit codes: 0 complete, 2 partial (some material could not be read), 1 failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import extract  # noqa: E402

DOC_SUFFIXES = {".md", ".markdown", ".txt", ".tex", ".latex", ".docx", ".pdf",
                ".json", ".tsv", ".csv"}
MAX_UNIT_CHARS = 1200
ABBREV = {
    "e.g", "i.e", "et al", "fig", "figs", "eq", "eqs", "vs", "etc", "dr", "prof",
    "no", "nos", "approx", "cf", "resp", "ref", "refs", "tab", "sec", "min", "max",
    "ca", "al", "st", "sp", "spp", "vol", "pp", "ed", "eds", "inc", "ltd", "co",
}

SECTION_MAP = [
    (r"abstract|摘\s*要", "abstract"),
    (r"introduction|引\s*言|前\s*言|背\s*景", "introduction"),
    (r"materials?\s+and\s+methods?|methods?|experimental|方\s*法|材料与方法|实验部分", "methods"),
    (r"results?|结\s*果", "results"),
    (r"discussion|讨\s*论", "discussion"),
    (r"conclusions?|结\s*论", "conclusion"),
    (r"references?|bibliography|参考文献", "references"),
    (r"acknowledg|致\s*谢", "acknowledgments"),
    (r"supplementary|补充材料", "supplementary"),
]


def section_function(title: str) -> str | None:
    low = (title or "").strip().lower()
    for pattern, name in SECTION_MAP:
        if re.search(pattern, low, flags=re.I):
            return name
    return None


# ---------------------------------------------------------------- discovery

def discover_case(case_path: Path, task_path: Path, work: Path):
    """Return (case_obj, materials, notes)."""
    notes = []
    case = {}
    if case_path and case_path.exists() and case_path.suffix.lower() == ".json":
        try:
            case = common.load_json(case_path)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"case.json unreadable: {exc}")
    elif case_path and case_path.exists():
        notes.append(f"case path is not JSON ({case_path.suffix}); treated as material")
    else:
        notes.append("case.json missing")

    # Sibling product-arena layout: environment/cases/*/input.json
    if not case:
        for base in (Path("/input"), Path("/app/input"), Path.cwd()):
            for cand in sorted(base.glob("environment/cases/*/input.json")) + sorted(base.glob("cases/*/input.json")):
                try:
                    case = common.load_json(cand)
                    notes.append(f"case loaded from {cand}")
                    break
                except Exception:  # noqa: BLE001
                    continue
            if case:
                break
    if not isinstance(case, dict):
        case = {"raw": case}

    materials = []
    bases = [Path("/input/materials"), Path("/input"), Path("/app/input")]
    if case_path:
        local = case_path.parent / "materials"
        if local.is_dir():
            bases = [local] + bases
        else:
            # A single stand-alone document next to case.json is unambiguous;
            # a directory full of fixtures is not, so it is left alone.
            cands = [p for p in sorted(case_path.parent.glob("*"))
                     if p.is_file() and p.suffix.lower() in DOC_SUFFIXES
                     and p.name not in {"task.md"} and not p.name.endswith(".case.json")]
            if len(cands) == 1:
                bases = cands + bases
    for base in bases:
        if base.is_file():
            if base not in materials:
                materials.append(base)
            continue
        if base.exists():
            for p in sorted(base.rglob("*")):
                if p.is_file() and p.suffix.lower() in DOC_SUFFIXES:
                    if p.name in {"case.json", "task.md"} or p.name.endswith(".case.json"):
                        continue
                    if p not in materials:
                        materials.append(p)
    declared = case.get("materials") if isinstance(case, dict) else None
    if isinstance(declared, list) and case_path:
        for item in declared:
            if not isinstance(item, str):
                continue
            p = (case_path.parent / item).resolve()
            if p.is_file() and p not in materials:
                materials.insert(0, p)
    return case, materials, notes


def guess_case_id(case: dict, task_text: str) -> str:
    for key in ("case_id", "caseId", "id", "task_id", "sample_id"):
        val = case.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val)
    m = re.search(r"\bcase[_ -]?id\W{0,3}([A-Za-z0-9\-_]+)", task_text, flags=re.I)
    return m.group(1) if m else "case-unknown"


def collect_text(case: dict, materials, task_text: str, notes: list[str]):
    """Return list of (label, text, origin)."""
    found: list[tuple[str, str, str]] = []

    def walk(obj, path="case"):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k.lower() in {"materials", "files", "paths", "attachments"}:
                    continue
                walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            if obj and all(isinstance(x, str) for x in obj):
                joined = "\n\n".join(obj)
                found.append((path, joined, "case.json"))
            else:
                for i, v in enumerate(obj):
                    walk(v, f"{path}[{i}]")
        elif isinstance(obj, str):
            found.append((path, obj, "case.json"))

    walk(case)

    keys = ("text", "manuscript", "draft", "source_text", "content", "abstract",
            "paragraphs", "sentences", "sections", "body", "input")
    priority = [f for f in found if any(k in f[0].lower() for k in keys)]
    long_strings = [f for f in found if len(f[1]) >= 120]
    chosen = priority or long_strings

    # Attachments first when the case points to them.
    attach = []
    for p in materials:
        text, remark = extract.read_document(p)
        text = text.strip()
        # CJK packs more meaning per character; 20 characters is already a
        # complete Chinese abstract sentence, while Latin text needs ~40.
        floor = 20 if re.search(r"[\u4e00-\u9fff]", text) else 40
        if len(text) >= floor:
            attach.append((f"file:{p.name}", text, str(p)))
            if remark and remark not in ("", "LaTeX markup stripped", "LaTeX source read verbatim"):
                notes.append(f"{p.name}: {remark}")
    if attach:
        # Longest document is the manuscript; keep the rest as material records.
        attach.sort(key=lambda x: -len(x[1]))
        return attach

    if chosen:
        # Merge distinct payloads, longest first, drop near-duplicates.
        chosen.sort(key=lambda x: -len(x[1]))
        picked = []
        for label, text, origin in chosen:
            if any(text[:80] == other[1][:80] for other in picked):
                continue
            if len(text.strip()) < 40:
                continue
            picked.append((label, text, origin))
        if picked:
            return picked

    # Last resort: quoted block in task.md
    m = re.search(r"```[a-zA-Z]*\n([\s\S]{80,}?)\n```", task_text)
    if m:
        return [("task.md:code-block", m.group(1), "task.md")]
    notes.append("no manuscript payload found in case.json or materials")
    return []


def extract_spec(task_text: str, text: str) -> dict:
    lang = common.detect_language(text)
    genre = "journal_article"
    genre_rules = [
        (r"摘\s*要|abstract", "abstract"),
        (r"基金|申请书|grant|specific aims|研究计划", "grant"),
        (r"审稿|回复|response to review|rebuttal", "response"),
        (r"学位论文|thesis|dissertation", "thesis"),
        (r"讨论|discussion", "discussion_section"),
        (r"方法|methods", "methods_section"),
        (r"引言|introduction", "introduction_section"),
    ]
    for pattern, name in genre_rules:
        if re.search(pattern, task_text, flags=re.I):
            genre = name
            break

    intensity = None
    m = re.search(r"(L[0-3])\b|(最小修改|轻度润色|标准润色|深度润色|深度改写|轻度校对)", task_text)
    if m:
        token = (m.group(1) or m.group(2) or "").upper()
        intensity = {"最小修改": "L1", "轻度校对": "L1", "轻度润色": "L1",
                     "标准润色": "L2", "深度润色": "L3", "深度改写": "L3"}.get(token, token)

    scope = None
    ids = [x.upper() for x in re.findall(r"\b[Ee]\d{2}\b", task_text)]
    if ids:
        scope = sorted(set(ids))
    else:
        m = re.search(r"(?:仅|只)(?:修改|处理|润色|改写)([^。；\n]{2,40})", task_text)
        if m and re.search(r"段|节|行|paragraph|section|第\s*\d|E\d{2}", m.group(1)):
            scope = m.group(1).strip()

    required = []
    for m in re.finditer(r"(\d+)\s*(?:处|项|条|个)\s*(?:主要)?(?:改动|修改|问题|差异)", task_text):
        required.append({"kind": "change_count", "count": int(m.group(1))})
    if re.search(r"术语表|glossary|terminology table", task_text, flags=re.I):
        required.append({"kind": "glossary"})
    if re.search(r"双语|bilingual|对照", task_text):
        required.append({"kind": "bilingual"})
    limit = re.search(r"(\d+)\s*(?:词|words?|字)", task_text)
    if limit:
        required.append({"kind": "length_limit", "value": int(limit.group(1))})

    glossary = []
    for line in task_text.splitlines():
        if "|" in line and line.count("|") >= 3:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and cells[1] and not set(cells[0]) <= set("-: "):
                if re.search(r"[\u4e00-\u9fff]", cells[0]) != re.search(r"[\u4e00-\u9fff]", cells[1]):
                    glossary.append({"source": cells[0], "target": cells[1], "origin": "task.md table"})
    return {"language": lang, "genre": genre, "intensity": intensity,
            "scope_ids": scope, "required": required, "glossary_from_task": glossary}


def contract_of(case: dict):
    for key in ("output_contract", "outputContract", "contract", "outputs"):
        if isinstance(case.get(key), (dict, list, str)):
            return case[key]
    return None


def glossary_of(case: dict):
    for key in ("glossary", "terms", "terminology"):
        val = case.get(key)
        if isinstance(val, list):
            out = []
            for item in val:
                if isinstance(item, dict):
                    src = item.get("source") or item.get("zh") or item.get("src")
                    tgt = item.get("target") or item.get("en") or item.get("tgt")
                    aliases = item.get("aliases") or []
                    if src and tgt:
                        out.append({"source": str(src), "target": str(tgt),
                                    "aliases": aliases, "origin": f"case.{key}"})
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    out.append({"source": str(item[0]), "target": str(item[1]),
                                "aliases": [], "origin": f"case.{key}"})
            return out
        if isinstance(val, dict):
            return [{"source": k, "target": v, "aliases": [], "origin": f"case.{key}"}
                    for k, v in val.items() if isinstance(v, str)]
    return []


# ---------------------------------------------------------------- segmentation

def protected_ranges(text: str) -> list[tuple[int, int]]:
    spans = []
    for fn in (common.iter_formulas, common.iter_citations, common.iter_urls):
        spans += [(s.start, s.end) for s in fn(text)]
    return spans


def inside(pos: int, ranges) -> bool:
    return any(a <= pos < b for a, b in ranges)


def split_sentences(par: str, base: int):
    """Split one paragraph into (start, end) absolute ranges."""
    ranges = protected_ranges(par)
    spans = []
    start = 0
    i = 0
    n = len(par)
    while i < n:
        ch = par[i]
        if ch in ".!?。！？" and not inside(i, ranges):
            if ch == ".":
                # decimal or abbreviation or initial
                prev = par[max(0, i - 1)]
                nxt = par[i + 1] if i + 1 < n else ""
                if prev.isdigit() and nxt.isdigit():
                    i += 1
                    continue
                word = re.search(r"([A-Za-z.]{1,12})$", par[max(0, i - 12):i])
                token = word.group(1).lower() if word else ""
                token = token.rstrip(".")
                if token in ABBREV or (len(token) == 1 and token.isalpha()):
                    i += 1
                    continue
            j = i + 1
            while j < n and par[j] in " \t\r\n":
                j += 1
            if j < n and (par[j].islower() or par[j].isdigit()):
                # likely not a sentence boundary (e.g. "Fig. 3", "p = 0.05")
                i += 1
                continue
            spans.append((start, i + 1))
            start = j
            i = j
            continue
        i += 1
    if start < n and par[start:].strip():
        spans.append((start, n))
    out = []
    for a, b in spans:
        while a < b and par[a].isspace():
            a += 1
        while b > a and par[b - 1].isspace():
            b -= 1
        if par[a:b].strip():
            out.append((base + a, base + b))
    return out


def is_heading(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if re.match(r"^#{1,6}\s+\S", s):
        return True
    if re.match(r"^\\(?:sub)*section\*?\{", s):
        return True
    if re.match(r"^(?:\d+(?:\.\d+)*)[\.\s]\s*\S{2,60}$", s) and len(s) < 80 and not s.endswith((".", "。")):
        return True
    if re.match(r"^[一二三四五六七八九十]+[、.]\s*\S{2,40}$", s):
        return True
    return False


def clean_heading(line: str) -> str:
    s = line.strip()
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^\\(?:sub)*section\*?\{([^}]*)\}.*$", r"\1", s)
    s = re.sub(r"^(?:\d+(?:\.\d+)*)[\.\s]\s*", "", s)
    s = re.sub(r"^[一二三四五六七八九十]+[、.]\s*", "", s)
    return s.strip()


def segment(text: str):
    """Return list of unit dicts with absolute offsets."""
    units = []
    lines = text.splitlines(keepends=True)
    pos = 0
    heading = ""
    section = "Body"
    para_no = 0
    sent_no = 0
    block = []

    def flush(block_lines, block_start, section_name, heading_name, para_index):
        par = "".join(block_lines)
        if not par.strip():
            return []
        if section_name in {"references", "acknowledgments"}:
            a = block_start
            b = block_start + len(par.rstrip("\r\n"))
            while a < b and text[a].isspace():
                a += 1
            return [(a, b, "raw", 1)]
        offsets = split_sentences(par, block_start)
        out = []
        for k, (a, b) in enumerate(offsets, 1):
            body = text[a:b]
            kind = "sentence"
            if heading_name and a == block_start and len(body) < 90 and is_heading(body):
                kind = "heading"
            out.append((a, b, kind, k))
        return out

    for line in lines:
        stripped = line.strip()
        if is_heading(stripped):
            if block:
                block_start = pos - sum(len(l) for l in block)
                for (a, b, kind, k) in flush(block, block_start, section, heading, para_no):
                    units.append({"start": a, "end": b, "kind": kind, "section": section,
                                  "heading": heading, "para": para_no, "sent": k})
                block = []
                para_no += 1
                sent_no = 0
            heading = clean_heading(stripped)
            fn = section_function(heading)
            if fn:
                section = fn
            elif stripped.startswith("# ") or stripped.startswith("#\t"):
                section = "title"
            elif re.match(r"^#\s", stripped):
                section = "title"
            else:
                section = heading or section
            a, b = pos, pos + len(line.rstrip("\r\n"))
            units.append({"start": a, "end": b, "kind": "heading", "section": section,
                          "heading": heading, "para": 0, "sent": 0})
            pos += len(line)
            para_no = 0
            sent_no = 0
            continue
        if not stripped:
            if block:
                block_start = pos - sum(len(l) for l in block)
                for (a, b, kind, k) in flush(block, block_start, section, heading, para_no):
                    units.append({"start": a, "end": b, "kind": kind, "section": section,
                                  "heading": heading, "para": para_no, "sent": k})
                block = []
                para_no += 1
                sent_no = 0
            pos += len(line)
            continue
        if not block:
            para_no += 1
        block.append(line)
        pos += len(line)

    if block:
        block_start = pos - sum(len(l) for l in block)
        for (a, b, kind, k) in flush(block, block_start, section, heading, para_no):
            units.append({"start": a, "end": b, "kind": kind, "section": section,
                          "heading": heading, "para": para_no, "sent": k})

    # drop empty / whitespace-only
    units = [u for u in units if text[u["start"]:u["end"]].strip()]
    # split oversized units on semicolons
    out = []
    for u in units:
        body = text[u["start"]:u["end"]]
        if len(body) <= MAX_UNIT_CHARS:
            out.append(u)
            continue
        pieces = re.split(r"(?<=[;；])\s*", body)
        cur = u["start"]
        idx = 0
        for piece in pieces:
            if not piece:
                continue
            a = cur
            b = cur + len(piece)
            idx += 1
            v = dict(u)
            v.update({"start": a, "end": b, "sent": u["sent"] + idx - 1})
            out.append(v)
            cur = b
    return out


def label_units(units, text, scope_ids, notes):
    counters: dict[str, int] = {}
    STRUCTURAL = re.compile(
        r"\\documentclass|\\begin\{document\}|\\end\{document\}"
        r"|\\begin\{thebibliography|\\bibitem|\\end\{thebibliography\}"
        r"|^\\begin\{(?:equation|align|eqnarray)\*?\}[\s\S]*\\end\{(?:equation|align|eqnarray)\*?\}$"
        r"|^\\maketitle$|^\\end\{abstract\}$"
    )
    for u in units:
        fn = u.get("section") or "Body"
        if fn not in {"title", "abstract", "introduction", "methods", "results",
                      "discussion", "conclusion", "references", "acknowledgments",
                      "supplementary", "Body"}:
            slug = re.sub(r"[^A-Za-z0-9]+", "", fn)[:10] or "sec"
            fn = "x-" + slug.lower()
        counters[fn] = counters.get(fn, 0) + 1
        u["unit_id"] = f"{fn}-{counters[fn]:03d}"
        body = text[u["start"]:u["end"]]
        editable = True
        if u["section"] in {"references", "acknowledgments"}:
            editable = False
        if STRUCTURAL.search(body.strip()):
            editable = False
        if scope_ids:
            editable = editable and (any(re.search(r"\b" + re.escape(sid) + r"\b", body) for sid in scope_ids)
                                     or u["kind"] == "heading")
        u["editable"] = bool(editable)
        u["text"] = body
    return units


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--material", action="append", default=None,
                    help="extra material path (repeatable)")
    args = ap.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    case_path = Path(args.case)
    task_path = Path(args.task)
    task_text = ""
    if task_path.exists():
        task_text, _enc, _bad = common.read_text(task_path)
    else:
        notes.append("task.md missing")

    case, materials, more = discover_case(case_path, task_path, work)
    notes += more
    if case_path.exists() and case_path.suffix.lower() in {".md", ".txt", ".tex"}:
        materials.insert(0, case_path)
        case.setdefault("id", case_path.stem)
        case.setdefault("text", common.read_text(case_path)[0])
    if args.material:
        materials += [Path(p) for p in args.material if Path(p).exists()]

    payloads = collect_text(case, materials, task_text, notes)
    if not payloads:
        common.dump_json(work / "spec.json",
                         {"status": "failed", "case_id": guess_case_id(case, task_text),
                          "notes": notes})
        print("ingest: no manuscript payload found", file=sys.stderr)
        return 1

    # choose the longest payload as the manuscript
    payloads.sort(key=lambda x: -len(x[1]))
    label, manuscript, origin = payloads[0]
    if len(payloads) > 1:
        notes.append("multiple payloads; longest used: " + label + f" ({len(manuscript)} chars)")

    spec_auto = extract_spec(task_text, manuscript)
    glossary = glossary_of(case) or spec_auto["glossary_from_task"]
    contract = contract_of(case)
    spec = {
        "case_id": guess_case_id(case, task_text),
        "source": {"label": label, "origin": origin, "chars": len(manuscript),
                   "sha256": common.sha256_text(manuscript)},
        "language": spec_auto["language"],
        "genre": spec_auto["genre"],
        "intensity": spec_auto["intensity"],
        "scope_ids": spec_auto["scope_ids"],
        "required": spec_auto["required"],
        "glossary": glossary,
        "output_contract": contract,
        "contract_mode": "given" if contract is not None else "canonical",
        "notes": notes,
        "materials": [str(p) for p in materials],
    }

    text = manuscript
    units = segment(text)
    units = label_units(units, text, spec_auto["scope_ids"], notes)

    # Drop units inside references/acknowledgments from the edit set entirely.
    editable_units = [u for u in units if u.get("editable", True)]
    if len(editable_units) < len(units):
        notes.append(f"{len(units) - len(editable_units)} units are read-only context")

    spec["units_total"] = len(units)
    spec["units_editable"] = len(editable_units)

    (work / "source.md").write_text(text, encoding="utf-8", newline="\n")
    common.dump_json(work / "spec.json", spec)
    common.dump_json(work / "units.json", {"source_sha256": spec["source"]["sha256"],
                                           "language": spec["language"], "units": units})
    print(json.dumps({"case_id": spec["case_id"], "chars": len(text), "units": len(units),
                      "editable": len(editable_units), "language": spec["language"],
                      "genre": spec["genre"], "contract": spec["contract_mode"],
                      "notes": notes}, ensure_ascii=False))
    soft = any(("no manuscript" in n) or ("replacement characters" in n) or ("unreadable" in n) for n in notes)
    return 2 if soft else 0


if __name__ == "__main__":
    sys.exit(main())
