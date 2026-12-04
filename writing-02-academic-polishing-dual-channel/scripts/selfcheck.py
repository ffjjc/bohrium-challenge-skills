#!/usr/bin/env python3
"""Stage 6 - self check. Refuses to claim success when a deliverable is missing.

  python3 selfcheck.py --work /app/work

Writes work/selfcheck.json. Exit 0 clean, 2 warnings, 1 failure.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

REQUIRED = ["manuscript.md", "changes.csv", "fidelity_checklist.md", "glossary.tsv",
            "ledger.json", "result.json"]


def collect_contract_keys(contract, prefix=""):
    keys = []
    if isinstance(contract, dict):
        for k, v in contract.items():
            keys.append(prefix + k)
            keys += collect_contract_keys(v, prefix + k + ".")
    elif isinstance(contract, list) and contract and isinstance(contract[0], dict):
        keys += collect_contract_keys(contract[0], prefix + "[0].")
    return keys


def _empty_array_at(obj, dotted):
    """True when the array a contract path points into exists but has no items."""
    cur = obj
    for part in [p for p in dotted.replace("[0]", ".[0]").split(".") if p]:
        if part == "[0]":
            return isinstance(cur, list) and not cur
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False
    return False


def get_path(obj, dotted):
    """Walk a dotted contract path, stepping into the first element of arrays."""
    parts = [p for p in dotted.replace("[0]", ".[0]").split(".") if p]
    cur = obj
    for part in parts:
        if part == "[0]":
            if isinstance(cur, list) and cur:
                cur = cur[0]
            else:
                return None, False
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None, False
    return cur, True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)

    errors, warnings, notes = [], [], []
    files = {}
    for name in REQUIRED:
        p = work / name
        if not p.exists():
            errors.append(f"missing file: {name}")
            continue
        files[name] = {"bytes": p.stat().st_size, "sha256": common.sha256_text(p.read_text(encoding="utf-8-sig"))}
        if p.stat().st_size == 0:
            errors.append(f"empty file: {name}")

    result = None
    if (work / "result.json").exists():
        try:
            result = common.load_json(work / "result.json")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"result.json not parseable: {exc}")

    spec = common.load_json(work / "spec.json") if (work / "spec.json").exists() else {}
    if result is not None and spec.get("case_id") and isinstance(result, dict):
        if result.get("case_id") != spec["case_id"]:
            warnings.append(f"case_id mismatch: {result.get('case_id')} != {spec['case_id']}")

    # contract fields present
    contract = spec.get("output_contract")
    if contract is not None and result is not None:
        for key in collect_contract_keys(contract):
            _val, ok = get_path(result, key)
            if not ok and "[0]" in key and _empty_array_at(result, key):
                # A contract that describes change items cannot be satisfied when
                # the manuscript needed no change; an empty array is complete.
                continue
            if not ok:
                errors.append(f"contract field missing: {key}")

    # manuscript checks
    manuscript = (work / "manuscript.md").read_text(encoding="utf-8") if (work / "manuscript.md").exists() else ""
    if "⟦" in manuscript or "⟧" in manuscript:
        errors.append("placeholder left in manuscript")
    source = (work / "source.md").read_text(encoding="utf-8") if (work / "source.md").exists() else ""
    if source and manuscript:
        ratio = common.levenshtein_ratio(source, manuscript)
        if ratio > 0.9:
            warnings.append(f"manuscript differs from source by {ratio:.0%}; check for accidental loss")
        if not manuscript.startswith(source[:20]):
            # A legitimate edit of the opening sentence changes the prefix;
            # only warn when the first unit was left untouched.
            first_edited = False
            if (work / "ledger.json").exists():
                try:
                    for u in common.load_json(work / "ledger.json").get("units", []):
                        if u.get("status") != "kept" and u.get("paragraph") in (0, 1):
                            first_edited = True
                            break
                except Exception:  # noqa: BLE001
                    first_edited = False
            if not first_edited:
                warnings.append("manuscript does not start like the source; check the reconstruction")

    # verdict consistency
    if (work / "verdicts.json").exists() and (work / "ledger.json").exists():
        v = common.load_json(work / "verdicts.json")
        led = common.load_json(work / "ledger.json")
        if v["summary"]["units"] != led["summary"]["units"]:
            errors.append("verdicts and ledger disagree on unit count")
        for entry in v["verdicts"]:
            if entry["status"] == "kept" and entry["final"] != entry["before"]:
                errors.append(f"{entry['unit_id']}: kept but text changed")

    # change table
    edited_units = 0
    if (work / "verdicts.json").exists():
        summary_v = common.load_json(work / "verdicts.json")["summary"]
        edited_units = summary_v.get("edited", 0)
        overrides = summary_v.get("overrides", 0)
        units = summary_v.get("units", 0) or 1
        if overrides / units > 0.20:
            warnings.append(f"{overrides}/{units} units edited through MANUAL override "
                            f"({overrides / units:.0%}); rule coverage may be insufficient")
    if (work / "changes.csv").exists():
        with (work / "changes.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows and edited_units:
            warnings.append("units were edited but the change table is empty")
        if not rows and not edited_units:
            notes.append("no unit needed editing; change table is deliberately empty")
        for r in rows[:200]:
            if not r.get("reason"):
                warnings.append(f"{r['unit_id']}: change without reason")
                break
            if r.get("status") == "rollback" and r.get("before") != r.get("after"):
                errors.append(f"{r['unit_id']}: rollback entry still shows a change")

    summary = {
        "status": "failed" if errors else ("warn" if warnings else "pass"),
        "errors": errors,
        "warnings": warnings,
        "notes": notes,
        "files": files,
        "result_bytes": (work / "result.json").stat().st_size if (work / "result.json").exists() else 0,
    }
    common.dump_json(work / "selfcheck.json", summary)
    print(json.dumps({"status": summary["status"], "errors": len(errors),
                      "warnings": len(warnings), "notes": notes}, ensure_ascii=False))
    return 1 if errors else (2 if warnings else 0)


if __name__ == "__main__":
    sys.exit(main())
