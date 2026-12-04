#!/usr/bin/env python3
"""Run the SciPolish-Pro pipeline end to end in one process.

  python3 run_all.py --case /input/case.json --task /input/task.md --work /app/work

Stages: ingest -> diagnose -> policy -> lock -> (edits.json) -> verify -> compose
        -> assemble -> selfcheck

If work/edits.json is absent the run stops after lock and prints the editing
brief, because producing the polished text is the model's job, not the scripts'.
"""
from __future__ import annotations

import argparse
import io
import shutil
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assemble  # noqa: E402
import autofix  # noqa: E402
import compose  # noqa: E402
import diagnose  # noqa: E402
import ingest  # noqa: E402
import lock  # noqa: E402
import policy  # noqa: E402
import report  # noqa: E402
import selfcheck  # noqa: E402
import verify  # noqa: E402


def call(mod, argv):
    buf = io.StringIO()
    old = sys.argv
    sys.argv = ["x"] + argv
    try:
        with redirect_stdout(buf):
            rc = mod.main()
    finally:
        sys.argv = old
    return rc, buf.getvalue().strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--publish", default=None,
                    help="copy deliverables here (default: /app/output when it exists)")
    ap.add_argument("--no-auto", action="store_true",
                    help="stop after lock even when no edits.json exists (default: apply deterministic fixes)")
    args = ap.parse_args()

    work = Path(args.work)
    steps = []
    rc, out = call(ingest, ["--case", args.case, "--task", args.task, "--work", str(work)])
    steps.append(("ingest", rc, out))
    if rc == 1:
        print(json.dumps({"stage": "ingest", "status": "failed", "detail": out}, ensure_ascii=False))
        return 1

    rc, out = call(diagnose, ["--work", str(work)])
    steps.append(("diagnose", rc, out))
    rc, out = call(policy, ["--work", str(work)])
    steps.append(("policy", rc, out))
    rc, out = call(lock, ["--work", str(work)])
    steps.append(("lock", rc, out))

    if not (work / "edits.json").exists():
        if args.no_auto:
            print(json.dumps({"stage": "await_edits", "work": str(work),
                              "steps": steps,
                              "next": "read masked.json, write edits.json, then rerun"},
                             ensure_ascii=False))
            return 0
        # Deterministic first pass: the pipeline must produce a usable
        # manuscript even when no model contributes. A model-written
        # edits.json, if present, always wins.
        rc, out = call(autofix, ["--work", str(work), "--write"])
        steps.append(("autofix", rc, out))

    for name, mod in (("verify", verify), ("compose", compose), ("assemble", assemble)):
        rc, out = call(mod, ["--work", str(work)])
        steps.append((name, rc, out))
        if rc == 1 and name != "compose":
            print(json.dumps({"stage": name, "status": "failed", "steps": steps},
                             ensure_ascii=False))
            return 1

    rc, out = call(selfcheck, ["--work", str(work)])
    steps.append(("selfcheck", rc, out))

    rc_report, out = call(report, ["--work", str(work)])
    steps.append(("report", rc_report, out))

    # Publish the deliverables where the harness looks for them.
    dest = Path(args.publish) if args.publish else (
        Path("/app/output") if Path("/app/output").is_dir() else None)
    published = []
    if dest and dest.resolve() != work.resolve():
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("manuscript.md", "changes.csv", "fidelity_checklist.md",
                     "glossary.tsv", "ledger.json", "result.json", "qa_report.md",
                     "selfcheck.json"):
            src = work / name
            if src.exists():
                shutil.copyfile(src, dest / name)
                published.append(name)
        steps.append(("publish", 0, json.dumps({"dest": str(dest), "files": published},
                                               ensure_ascii=False)))

    print(json.dumps({"steps": steps, "selfcheck_rc": rc, "published": published},
                     ensure_ascii=False, indent=1))
    return rc


if __name__ == "__main__":
    sys.exit(main())
