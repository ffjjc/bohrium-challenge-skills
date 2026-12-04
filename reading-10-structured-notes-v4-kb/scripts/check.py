"""Final gate: does result.json satisfy the case contract and its own rules?

Usage:
  python check.py --work /app/work [--input /input] [--output /app/output]

Checks JSON validity, required fields, case id, status vocabulary, evidence
integrity, placeholder text and the presence of the Markdown note. Prints one
line per check and exits 0 only when every check passes, so the skill can treat a
non-zero exit as "do not deliver".
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sncommon import read_json  # noqa: E402

STATUS_OK = {"success", "partial", "undetermined", "refused", "ok", "done", "complete", "completed"}
PLACEHOLDER = re.compile(r"\bTODO\b|\bTBD\b|\?\?\?|<placeholder>|待补充|待填写", re.IGNORECASE)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--output", default=None)
    ap.add_argument("--case", default=None)
    ap.add_argument("--min-md-chars", type=int, default=400)
    args = ap.parse_args()

    out_dir = args.output or os.path.join(args.work, "output")
    result_path = os.path.join(out_dir, "result.json")
    report_path = os.path.join(out_dir, "contract_report.json")
    checks = []

    def ok(name, detail=""):
        checks.append((True, name, detail))

    def fail(name, detail):
        checks.append((False, name, detail))

    if not os.path.exists(result_path):
        print("check: FAIL result.json missing at", result_path)
        return 5
    try:
        result = json.load(open(result_path, encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print("check: FAIL result.json is not valid JSON:", exc)
        return 5
    ok("json_parses", f"{os.path.getsize(result_path)} bytes")
    if not isinstance(result, dict):
        fail("json_object", "result.json must be an object")
        result = {}

    report = read_json(report_path) or {}
    required = report.get("fields_required") or list((report.get("mapping") or {}))
    status_l = str(result.get("status") or "").lower()
    # An honest "nothing usable in this material" answer may legitimately have no
    # notes or anchors; what it must carry is the reason. Fabricating notes to fill
    # these fields would be worse than an empty, explained result.
    relaxed = status_l not in ("success", "ok", "done", "complete", "completed", "")
    soft = {"summary", "notes", "evidence", "results", "findings"} if relaxed else set()
    for name in required:
        val = result.get(name)
        if val in (None, "", [], {}):
            if name in soft:
                ok("required_present", f"{name} empty (status={status_l})")
            else:
                fail("required_present", f"{name} is empty")
        else:
            ok("required_present", name)

    case_path = args.case or os.path.join(args.input, "case.json")
    case = read_json(case_path) if os.path.exists(case_path) else None
    case_id = (case or {}).get("case_id") or (case or {}).get("id")
    if case_id:
        got = result.get("case_id") or (result.get("id") if "case_id" not in result else None)
        if str(got) == str(case_id):
            ok("case_id", str(case_id))
        else:
            fail("case_id", f"expected {case_id!r}, got {got!r}")

    status = result.get("status")
    if status is None:
        fail("status", "no status field")
    elif str(status).lower() in STATUS_OK:
        ok("status", str(status))
    else:
        fail("status", f"unexpected status {status!r}")

    if relaxed:
        reason = result.get("uncertainty") or result.get("reason") or result.get("notes_absent_reason")
        if reason:
            ok("status_reason", "explained")
        else:
            fail("status_reason", f"status={status_l} but no uncertainty/reason given")

    ev = result.get("evidence")
    ev_list = ev if isinstance(ev, list) else (ev.get("items") if isinstance(ev, dict) else [])
    if ev_list:
        bad = [e for e in ev_list if not isinstance(e, dict) or not (e.get("quote") or e.get("text"))
               or not isinstance(e.get("page", 0), int)]
        if bad:
            fail("evidence_shape", f"{len(bad)} entr(ies) without quote/page")
        else:
            ok("evidence_shape", f"{len(ev_list)} anchors")
    else:
        if relaxed:
            ok("evidence_shape", f"no anchors (status={status_l})")
        else:
            fail("evidence_shape", "no evidence entries in the result")

    blob = json.dumps(result, ensure_ascii=False)
    if PLACEHOLDER.search(blob):
        fail("no_placeholder", "placeholder text found")
    else:
        ok("no_placeholder")
    if len(blob.strip()) < 120:
        fail("content_size", f"result.json content is only {len(blob)} chars")
    else:
        ok("content_size", f"{len(blob)} chars")

    md_path = os.path.join(out_dir, "notes.md")
    if os.path.exists(md_path):
        md = open(md_path, encoding="utf-8").read()
        # A non-success run only needs a short explanation, not a full note set.
        need = 80 if relaxed else args.min_md_chars
        if len(md) >= need:
            ok("markdown_note", f"{len(md)} chars")
        else:
            fail("markdown_note", f"note is only {len(md)} chars")
    else:
        fail("markdown_note", "notes.md missing")

    audit = read_json(os.path.join(args.work, "audit.json")) or {}
    if str(status).lower() in ("success", "ok", "done", "complete", "completed") and audit.get("blocking"):
        fail("status_honesty", f"status=success but {audit['blocking']} blocking audit finding(s) remain")
    else:
        ok("status_honesty")

    failed = [c for c in checks if not c[0]]
    for good, name, detail in checks:
        print(f"  {'PASS' if good else 'FAIL'}  {name:<16} {detail}")
    print(f"check: {len(checks) - len(failed)}/{len(checks)} passed")
    return 0 if not failed else 5


if __name__ == "__main__":
    raise SystemExit(main())
