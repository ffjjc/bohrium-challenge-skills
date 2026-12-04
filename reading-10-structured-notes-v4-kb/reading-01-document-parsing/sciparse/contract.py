"""Official output-contract adaptation.

The real `case.json` shape is not published, so nothing here assumes a fixed
schema: the contract is located anywhere in the case file (key `output_contract`
or its camelCase variant), flattened into field names, and each field is bound to
the parse model by an explicit chain of strategies whose outcome is recorded.
Fields that cannot be bound are emitted as `{"status": "not_available"}` with a
reason — never as invented content.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

CONTRACT_KEYS = ("output_contract", "outputContract", "output", "expected_output",
                 "result_schema", "schema")
CASE_ID_KEYS = ("case_id", "caseId", "id", "task_id", "slug", "name")

# canonical model keys and the names a contract is likely to use for them
ALIASES = {
    "blocks": ["blocks", "text_blocks", "elements", "items", "layout", "paragraphs",
               "segments", "spans", "content_blocks"],
    "tables": ["tables", "table", "tabular", "table_data"],
    "equations": ["equations", "formulas", "math", "formulae"],
    "sections": ["sections", "outline", "structure", "headings", "toc"],
    "references": ["references", "bibliography", "citations", "refs"],
    "figures": ["figures", "images", "pictures", "captions"],
    "symbols": ["symbols", "symbol_table", "notation", "glossary"],
    "title": ["title", "document_title", "paper_title"],
    "authors": ["authors", "author", "creators"],
    "abstract": ["abstract", "summary"],
    "text": ["text", "content", "full_text", "plain_text", "markdown", "body"],
    "pages": ["pages", "page_count", "num_pages", "n_pages", "page_number"],
    "status": ["status", "state", "outcome"],
    "coverage": ["coverage", "stats", "statistics", "metrics"],
    "quality": ["quality", "confidence", "score", "self_check"],
    "issues": ["issues", "warnings", "errors", "problems"],
    "metadata": ["metadata", "meta", "info", "document_info"],
    "document": ["document", "doc", "result", "output", "parsed"],
}

NESTED = {
    "pages": lambda m: len(m.get("_pages", [])),
    "text": lambda m: m.get("_text", ""),
    "metadata": lambda m: m.get("document", {}),
}


def load_case(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}


def find_contract(case: dict) -> tuple[str, object]:
    """Depth-first search for the contract, returning (dotted_path, value)."""
    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in CONTRACT_KEYS and isinstance(v, (dict, list, str)):
                    if k in ("output", "schema") and not _looks_like_contract(v):
                        pass
                    else:
                        return f"{path}.{k}" if path else k, v
                found = walk(v, f"{path}.{k}" if path else k)
                if found:
                    return found
        elif isinstance(node, list):
            for i, v in enumerate(node):
                found = walk(v, f"{path}[{i}]")
                if found:
                    return found
        return None
    return walk(case, "") or ("", None)


def _looks_like_contract(v) -> bool:
    if isinstance(v, dict):
        keys = " ".join(map(str, v.keys())).lower()
        return any(t in keys for t in ("field", "block", "pages", "table", "output", "result",
                                       "text", "title", "section", "properties"))
    if isinstance(v, list):
        return all(isinstance(x, (str, dict)) for x in v)
    return isinstance(v, str) and len(v) < 400


def contract_fields(value) -> list[str]:
    """Flatten any plausible contract shape into a list of field names."""
    if value is None:
        return []
    if isinstance(value, str):
        names = re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,40}", value)
        return _dedup([n for n in names if n.lower() not in ("the", "and", "with", "for", "page")])
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if isinstance(item.get(k), str):
                        out.append(item[k])
                        break
        return _dedup(out)
    if isinstance(value, dict):
        if isinstance(value.get("properties"), dict):
            return list(value["properties"].keys())
        if isinstance(value.get("fields"), (list, dict)):
            return contract_fields(value["fields"])
        return [k for k in value.keys() if k not in ("description", "notes", "version")]
    return []


def _dedup(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for it in items:
        key = it.strip()
        if key and key.lower() not in seen:
            seen.add(key.lower())
            out.append(key)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def resolve(field: str, model: dict) -> tuple[object, str, float]:
    """Bind one contract field.  Returns (value, method, confidence)."""
    if field in model:
        return model[field], "exact", 1.0
    nf = _norm(field)
    for k, v in model.items():
        if _norm(k) == nf:
            return v, "normalized", 0.95
    for canonical, names in ALIASES.items():
        if nf in {_norm(n) for n in names} or nf == _norm(canonical):
            if canonical in model:
                return model[canonical], f"alias:{canonical}", 0.9
            if canonical in NESTED:
                return NESTED[canonical](model), f"alias:{canonical}", 0.85
    for canonical in ALIASES:
        if canonical in model and (nf and (nf in _norm(canonical) or _norm(canonical) in nf) and len(nf) > 3):
            return model[canonical], f"substring:{canonical}", 0.7
    candidates = difflib.get_close_matches(nf, [_norm(k) for k in model], n=1, cutoff=0.72)
    if candidates:
        target = candidates[0]
        for k, v in model.items():
            if _norm(k) == target:
                return v, f"fuzzy:{k}", 0.6
    return None, "unbound", 0.0


def bind(model: dict, fields: list[str], case_id: str) -> tuple[dict, dict]:
    out: dict = {}
    coverage: dict = {}
    for f in fields:
        value, method, conf = resolve(f, model)
        if value is None:
            out[f] = {"status": "not_available",
                      "reason": "the contract field could not be mapped to any parsed structure"}
            coverage[f] = {"bound": False, "method": method, "confidence": 0.0}
        else:
            out[f] = value
            coverage[f] = {"bound": True, "method": method, "confidence": conf}
    if case_id:
        out.setdefault("case_id", case_id)
        coverage.setdefault("case_id", {"bound": True, "method": "case_file", "confidence": 1.0})
    bound = sum(1 for c in coverage.values() if c["bound"])
    summary = {
        "fields": len(coverage),
        "bound": bound,
        "ratio": round(bound / len(coverage), 4) if coverage else 0.0,
        "per_field": coverage,
    }
    return out, summary
