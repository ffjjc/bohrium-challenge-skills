"""One entry point for the three stages of a case run.

Usage:
  python run.py prepare --input /input --work /app/work
  python run.py verify  --work /app/work            # after draft.json is written
  python run.py deliver --work /app/work --input /input

prepare : capabilities -> extract -> layout -> outline -> coverage (reading pack)
verify  : evidence -> audit -> repair (automatic fixes only) -> prints the next action
deliver : contract -> check (writes result.json, notes.md, contract_report.json)

Every stage prints the single next command, so the caller never has to guess the
pipeline order, and a stage that cannot do its job exits non-zero with the reason.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(script, *args, allow=(0,)):
    cmd = [sys.executable, os.path.join(HERE, script)] + [str(a) for a in args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = (proc.stdout or "") + (proc.stderr or "")
    sys.stdout.write(out)
    if proc.returncode not in allow:
        print(f"[run] {script} exited {proc.returncode}")
    return proc.returncode


def prepare(args):
    rc = run("capabilities.py", "--work", args.work, "--input", args.input)
    rc = run("extract.py", "--input", args.input, "--work", args.work, allow=(0, 2))
    if rc != 0:
        print("[run] no readable material: use FALLBACK.md and write draft.json by hand")
        return 2
    run("layout.py", "--work", args.work)
    run("outline.py", "--work", args.work)
    run("coverage.py", "--work", args.work, "--stage", "plan")
    print(f"[run] next: read {args.work}/reading_pack.md, then write {args.work}/draft.json")
    return 0


def verify(args):
    run("evidence.py", "--work", args.work, allow=(0, 2))
    rc = run("audit.py", "--work", args.work, allow=(0, 3))
    run("repair.py", "--work", args.work, "--round", args.round, "--max-rounds", args.max_rounds,
        "--apply", allow=(0, 3))
    brief = os.path.join(args.work, "repair_brief.md")
    if os.path.exists(brief):
        with open(brief, encoding="utf-8") as fh:
            text = fh.read()
        if "No judgement-level repair" not in text:
            print(f"[run] next: edit draft.json following {brief}, then re-run verify")
            return 3
    print(f"[run] next: python run.py deliver --work {args.work} --input {args.input}")
    return 0


def resolve_out(args):
    """Final deliverables go to /app/output when the runtime provides it.

    The official runtime contract asks for the final result under /app/output. Local
    runs keep everything inside the work directory unless --out is given.
    """
    if args.out:
        return args.out
    official = "/app/output"
    if os.path.isdir("/app"):
        try:
            os.makedirs(official, exist_ok=True)
            probe = os.path.join(official, ".write_test")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
            return official
        except OSError:
            pass
    return os.path.join(args.work, "output")


def deliver(args):
    out = resolve_out(args)
    rc = run("contract.py", "--work", args.work, "--input", args.input,
             "--output", out, allow=(0, 4))
    cr = run("check.py", "--work", args.work, "--input", args.input,
             "--output", out, allow=(0, 5))
    # An allowed non-zero code (e.g. soft contract gaps) must not look like a crash.
    if rc in (0, 4):
        rc = 0
    if cr not in (0, 5):
        rc = cr or rc
    # keep a copy inside the work dir so intermediate inspection still works
    mirror = os.path.join(args.work, "output")
    if os.path.abspath(mirror) != os.path.abspath(out):
        os.makedirs(mirror, exist_ok=True)
        for name in ("result.json", "notes.md", "contract_report.json"):
            src = os.path.join(out, name)
            if os.path.exists(src):
                with open(src, "rb") as fh:
                    data = fh.read()
                with open(os.path.join(mirror, name), "wb") as fh:
                    fh.write(data)
    print(f"[run] deliver: {out}/result.json and {out}/notes.md")
    return rc


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=["prepare", "verify", "deliver"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None,
                    help="final deliverable directory (default: /app/output when available, "
                         "otherwise <work>/output)")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--max-rounds", type=int, default=2)
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    if args.stage == "prepare":
        return prepare(args)
    if args.stage == "verify":
        return verify(args)
    return deliver(args)


if __name__ == "__main__":
    raise SystemExit(main())
