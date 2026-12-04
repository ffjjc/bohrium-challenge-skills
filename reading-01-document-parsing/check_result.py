"""Check an agent-written case result against the supplied field declaration."""
import argparse
import json
from pathlib import Path


def field_names(contract):
    if isinstance(contract, list):
        names = [f if isinstance(f, str) else f.get("name", f.get("field")) if isinstance(f, dict) else None
                 for f in contract]
        if not all(isinstance(name, str) for name in names):
            raise ValueError("Inspect unrecognized field list manually")
        return set(names)
    if isinstance(contract, dict):
        if "properties" in contract and isinstance(contract["properties"], dict):
            return set(contract["properties"])
        for key in ("required_fields", "fields", "required"):
            if isinstance(contract.get(key), list):
                return field_names(contract[key])
        return set(contract)
    raise ValueError("Inspect free-text output_contract manually")


def check(case, result):
    if not isinstance(result, dict) or "case_id" not in case or result.get("case_id") != case["case_id"]:
        raise ValueError("case_id missing or mismatched")
    missing = field_names(case["output_contract"]) - set(result)
    if missing:
        raise ValueError("Missing result fields: " + ", ".join(sorted(missing)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case", "result"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    check(*(json.loads(path.read_text(encoding="utf-8-sig")) for path in (args.case, args.result)))
    print("case_id and declared top-level fields verified; inspect values and evidence separately")
