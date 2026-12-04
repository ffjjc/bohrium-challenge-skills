#!/usr/bin/env python3
"""Stage 5 - assemble result.json against the declared output contract.

  python3 assemble.py --work /app/work

Reads  work/spec.json, work/verdicts.json, work/ledger.json, work/manuscript.md
Writes work/result.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TEXT_KEYS = {"polished_text", "manuscript", "text", "final_text", "revised_text",
             "polished_manuscript", "output_text", "content"}
CHANGE_KEYS = {"changes", "edits", "revision_log", "change_log", "diff", "modifications"}
GLOSS_KEYS = {"glossary", "terminology", "terms"}
VERIFY_KEYS = {"verification", "fidelity", "checks"}
EVIDENCE_KEYS = {"evidence", "sources", "traceability"}
STATUS_KEYS = {"status", "state"}
UNCERTAIN_KEYS = {"uncertainties", "uncertainty", "issues", "open_questions"}


def canonical(case_id, manuscript, changes, glossary, verification, evidence, status,
              uncertainties, run):
    return {
        "case_id": case_id,
        "result": {
            "polished_text": manuscript,
            "changes": changes,
            "glossary": glossary,
            "verification": verification,
            "status": status,
        },
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
        "run": run,
    }


def default_for(value):
    if isinstance(value, str):
        return ""
    if isinstance(value, list):
        return []
    if isinstance(value, dict):
        return {}
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0
    return None


def fill_change(template, change):
    """Map one ledger change onto the shape of a contract change item."""
    ops = change.get("ops") or []
    out = {}
    for key, value in template.items():
        low = key.lower()
        if low in {"unit_id", "unit", "id", "unitid"}:
            out[key] = change.get("unit_id")
        elif low in {"section", "chapter"}:
            out[key] = change.get("section")
        elif low in {"before", "original", "source"}:
            out[key] = change.get("before")
        elif low in {"after", "revised", "target", "polished"}:
            out[key] = change.get("after")
        elif low in {"reason", "rationale", "why", "note", "comment"}:
            out[key] = change.get("reason")
        elif low in {"type", "kind", "edit_type", "category", "change_type"}:
            out[key] = change.get("change_types")
        elif low in {"level", "severity"}:
            out[key] = change.get("level")
        elif low in {"location", "position", "span"}:
            out[key] = {"paragraph": change.get("paragraph"), "sentence": change.get("sentence")}
        elif low in {"ops", "operations", "details"}:
            out[key] = ops
        elif low in {"rule_id", "rule"}:
            out[key] = (ops[0].get("rule_id") if ops else None)
        elif isinstance(value, (dict, list)):
            out[key] = default_for(value)
        else:
            out[key] = default_for(value)
    return out


def value_for(low, payload):
    """Resolve a contract field name to the payload value it names."""
    if low in {"case_id", "caseid", "case"}:
        return True, payload["case_id"]
    if low in TEXT_KEYS:
        return True, payload["result"]["polished_text"]
    if low in CHANGE_KEYS:
        return True, payload["result"]["changes"]
    if low in GLOSS_KEYS:
        return True, payload["result"]["glossary"]
    if low in VERIFY_KEYS:
        return True, payload["result"]["verification"]
    if low in EVIDENCE_KEYS:
        return True, payload["evidence"]
    if low in STATUS_KEYS:
        return True, payload["status"]
    if low in UNCERTAIN_KEYS:
        return True, payload["uncertainties"]
    return False, None


def fill(contract, payload, key=""):
    """Mirror the contract's shape, filling values it can name and blanking the rest."""
    if isinstance(contract, dict):
        out = {}
        for key, template in contract.items():
            low = key.lower()
            if (low in CHANGE_KEYS and isinstance(template, list) and template
                    and isinstance(template[0], dict)):
                out[key] = [fill_change(template[0], c) for c in payload["result"]["changes"]]
                continue
            found, value = value_for(low, payload)
            if found:
                out[key] = value
            elif isinstance(template, (dict, list)):
                out[key] = fill(template, payload, key=low)
            else:
                out[key] = default_for(template)
        return out
    if isinstance(contract, list):
        if not contract:
            return []
        if all(isinstance(x, str) for x in contract):
            item = {}
            for name in contract:
                found, value = value_for(name.lower(), payload)
                item[name] = value if found else default_for(name)
            return [item]
        template = contract[0]
        if isinstance(template, dict):
            item_keys = {k.lower() for k in template}
            if key in CHANGE_KEYS or item_keys & {"before", "after", "reason", "unit_id"}:
                return [fill_change(template, c) for c in payload["result"]["changes"]]
            return [fill(template, payload)]
        return []
    if isinstance(contract, str):
        body = contract
        for token, value in (("{case_id}", payload["case_id"]),
                             ("{text}", payload["result"]["polished_text"])):
            body = body.replace(token, value)
        return body
    return payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work)

    spec = common.load_json(work / "spec.json")
    verdicts = common.load_json(work / "verdicts.json")
    ledger = common.load_json(work / "ledger.json")
    manuscript = (work / "manuscript.md").read_text(encoding="utf-8")
    changes = [u for u in ledger["units"] if u["status"] != "kept"]

    hard = verdicts["summary"]["hard_violations"]
    rolled = verdicts["summary"]["rollback_units"]
    check_names = []
    for v in verdicts["verdicts"]:
        for c in v.get("violations", []):
            name = c.get("check")
            if name and name not in check_names:
                check_names.append(name)
    if not check_names:
        check_names = ["NUM", "UNIT", "CIT", "XREF", "FORM", "STAT", "HEDGE", "CAUS",
                       "QUANT", "NEG", "SCOPE", "COMP", "BINDING", "TERM"]
    checks = []
    for name in check_names:
        failed = sum(1 for v in verdicts["verdicts"]
                     for c in v.get("violations", [])
                     if c.get("check") == name and c.get("severity") == "hard")
        checked = sum(1 for v in verdicts["verdicts"] if v.get("status") != "kept")
        checks.append({"name": name, "checked_units": checked,
                       "failures": failed, "result": "pass" if failed == 0 else "fail"})
    uncertainties = []
    for note in spec.get("notes", []):
        uncertainties.append({"kind": "input", "detail": note})
    for uid in rolled:
        v = next(x for x in verdicts["verdicts"] if x["unit_id"] == uid)
        uncertainties.append({"kind": "rollback", "unit_id": uid,
                              "detail": "; ".join(x["detail"] for x in v["violations"]),
                              "option": "keep the original wording"})
    for v in verdicts["verdicts"]:
        if v["status"] == "warn":
            uncertainties.append({"kind": "review", "unit_id": v["unit_id"],
                                  "detail": "; ".join(x["detail"] for x in v["violations"])})
    if (work / "flags.json").exists():
        try:
            for f in common.load_json(work / "flags.json").get("flags", []):
                uncertainties.append({"kind": "author_confirmation",
                                      "unit_id": f.get("unit_id"),
                                      "detail": f.get("detail"),
                                      "option": f.get("option")})
        except Exception as exc:  # noqa: BLE001
            uncertainties.append({"kind": "input", "detail": f"flags.json unreadable: {exc}"})
    if not uncertainties:
        uncertainties.append({"kind": "none", "detail": "no unresolved item"})

    status = "complete"
    if spec.get("language") == "und":
        status = "partial"
    if not manuscript.strip():
        status = "failed"
    if len(rolled) > max(3, len(verdicts["verdicts"]) // 5):
        status = "partial"

    verification = {
        "units": verdicts["summary"]["units"],
        "edited": verdicts["summary"]["edited"],
        "hard_violations": hard,
        "soft_violations": verdicts["summary"]["soft_violations"],
        "rollbacks": len(rolled),
        "mean_edit_ratio": verdicts["summary"]["mean_edit_ratio"],
        "checks": checks,
        "result": "pass" if hard == 0 else "fail",
    }

    evidence = []
    for c in changes:
        evidence.append({
            "unit_id": c["unit_id"],
            "section": c["section"],
            "position": {"paragraph": c["paragraph"], "sentence": c["sentence"]},
            "quote": (c.get("before") or "")[:400],
            "revised": (c.get("after") or "")[:400],
            "rule": ((c.get("ops") or [{}])[0].get("rule_id")),
            "checks": c["checks"],
            "level": c["level"],
            "status": c["verified"],
        })

    run = {"skill_version": "1.0.0", "work_dir": str(work),
           "requests": None, "seconds": None}

    payload = {"case_id": spec.get("case_id"),
               "result": {"polished_text": manuscript, "changes": changes,
                          "glossary": [{"source": r.split("\t")[0], "target": r.split("\t")[1]}
                                       for r in (work / "glossary.tsv").read_text(encoding="utf-8").splitlines()[1:]
                                       if r.count("\t") >= 1],
                          "verification": verification, "status": status},
               "evidence": evidence, "status": status,
               "uncertainties": uncertainties}

    contract = spec.get("output_contract")
    if contract is not None:
        result = fill(contract, payload)
        if isinstance(result, dict):
            result.setdefault("case_id", spec.get("case_id"))
            # Reviewers may read either the contract path or the canonical one;
            # mirroring costs nothing and keeps both readable.
            result.setdefault("verification", verification)
            result.setdefault("evidence", evidence)
    else:
        result = canonical(spec.get("case_id"), manuscript, changes, payload["result"]["glossary"],
                           verification, evidence, status, uncertainties, run)

    common.dump_json(work / "result.json", result)
    size = (work / "result.json").stat().st_size
    print(json.dumps({"status": status, "contract": spec.get("contract_mode"),
                      "bytes": size, "changes": len(changes),
                      "uncertainties": len(uncertainties)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
