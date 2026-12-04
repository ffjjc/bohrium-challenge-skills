#!/usr/bin/env python3
"""Single entry point for SciPolish-Pro v4.

  python3 polish.py run   --case /input/case.json --task /input/task.md --work /app/work [--publish DIR]
  python3 polish.py plan  --case ... --work ...            # prepare + deterministic proposal, no final files
  python3 polish.py apply --work ... --publish ...         # verify/compose/assemble/report/selfcheck
  python3 polish.py check --work ...                       # selfcheck only
  python3 polish.py demo  [--work DIR]                     # bundled synthetic walkthrough
  python3 polish.py bench                                  # bundled benchmark, prints metrics

Two channels, one verifier:
  deterministic channel  autofix.py  - safe rule fixes, no model needed
  model channel          edits.json  - sentence rewrites proposed by a model
Both are checked by verify.py against the same invariants; anything that moves a
number, a citation, a hedge level or a causal class is rolled back.
"""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "scripts"))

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


def prepare(case: str, task: str, work: Path, auto: bool = True):
    steps = []
    for name, mod, argv in (
        ("ingest", ingest, ["--case", case, "--task", task, "--work", str(work)]),
        ("diagnose", diagnose, ["--work", str(work)]),
        ("policy", policy, ["--work", str(work)]),
        ("lock", lock, ["--work", str(work)]),
    ):
        rc, out = call(mod, argv)
        steps.append({"stage": name, "rc": rc, "out": out})
        if rc == 1 and name == "ingest":
            return steps, 1
    if auto and not (work / "edits.json").exists():
        rc, out = call(autofix, ["--work", str(work), "--write"])
        steps.append({"stage": "autofix", "rc": rc, "out": out})
    return steps, 0


def finish(work: Path, publish: Path | None):
    steps = []
    for name, mod in (("verify", verify), ("compose", compose), ("assemble", assemble),
                      ("report", report), ("selfcheck", selfcheck)):
        rc, out = call(mod, ["--work", str(work)])
        steps.append({"stage": name, "rc": rc, "out": out})
        if rc == 1 and name in {"verify", "assemble"}:
            return steps, 1
    if publish:
        publish.mkdir(parents=True, exist_ok=True)
        for name in ("manuscript.md", "changes.csv", "fidelity_checklist.md", "glossary.tsv",
                     "ledger.json", "result.json", "qa_report.md", "selfcheck.json"):
            src = work / name
            if src.exists():
                (publish / name).write_bytes(src.read_bytes())
    return steps, 0


def cmd_run(args) -> int:
    work = Path(args.work)
    steps, rc = prepare(args.case, args.task, work, auto=not args.no_auto)
    if rc:
        print(json.dumps({"stage": "prepare", "steps": steps}, ensure_ascii=False))
        return rc
    steps2, rc = finish(work, Path(args.publish) if args.publish else None)
    sc = {}
    if (work / "selfcheck.json").exists():
        sc = json.loads((work / "selfcheck.json").read_text(encoding="utf-8"))
    print(json.dumps({"steps": steps + steps2, "selfcheck": sc.get("status"),
                      "edits": len(json.loads((work / "edits.json").read_text(encoding="utf-8")).get("edits", []))
                      if (work / "edits.json").exists() else 0}, ensure_ascii=False))
    return rc


def cmd_plan(args) -> int:
    work = Path(args.work)
    steps, rc = prepare(args.case, args.task, work, auto=False)
    print(json.dumps({"steps": steps, "next": "write edits.json (or run apply to use autofix)"},
                     ensure_ascii=False))
    return rc


def cmd_apply(args) -> int:
    work = Path(args.work)
    if not (work / "edits.json").exists():
        call(autofix, ["--work", str(work), "--write"])
    steps, rc = finish(work, Path(args.publish) if args.publish else None)
    sc = {}
    if (work / "selfcheck.json").exists():
        sc = json.loads((work / "selfcheck.json").read_text(encoding="utf-8"))
    print(json.dumps({"steps": steps, "selfcheck": sc.get("status")}, ensure_ascii=False))
    return rc


def cmd_check(args) -> int:
    rc, out = call(selfcheck, ["--work", args.work])
    print(out)
    return rc


DEMO_TEXT = ("Graphene oxide membranes was prepared by vacuum filtration. "
             "The water flux of the membranes were measured at 1 bar, and the rejection "
             "of NaCl reached 92.4% (Fig. 1a). It is possible that surface charge may "
             "plays a role in ion rejection.")


def cmd_demo(args) -> int:
    root = Path(args.work) if args.work else Path(tempfile.mkdtemp(prefix="sciplish-demo-"))
    root.mkdir(parents=True, exist_ok=True)
    (root / "manuscript.md").write_text(DEMO_TEXT, encoding="utf-8")
    (root / "case.json").write_text(json.dumps({"case_id": "DEMO-1",
                                                "materials": ["manuscript.md"]},
                                               ensure_ascii=False), encoding="utf-8")
    (root / "task.md").write_text("Polish the abstract.\n", encoding="utf-8")
    work = root / "work"
    steps, rc = prepare(str(root / "case.json"), str(root / "task.md"), work)
    if rc == 0:
        steps2, rc = finish(work, root / "output")
    else:
        steps2 = []
    result = {}
    if (work / "result.json").exists():
        result = json.loads((work / "result.json").read_text(encoding="utf-8"))
    print(json.dumps({"demo_dir": str(root), "selfcheck": result.get("status"),
                      "manuscript": (work / "manuscript.md").read_text(encoding="utf-8")
                      if (work / "manuscript.md").exists() else "",
                      "steps": [s["stage"] for s in steps + steps2]}, ensure_ascii=False, indent=1))
    return rc


BENCH_CASES = [
    {"id": "B01", "text": "Graphene oxide membranes was prepared by vacuum filtration.",
     "must_fix": ["membranes were prepared"], "must_keep": []},
    {"id": "B02", "text": "These results shows that the coating is stable at 300 C.",
     "must_fix": ["results show"], "must_keep": ["300"]},
    {"id": "B03", "text": "The water flux of the membranes were measured at 1 bar and reached 92.4% (Fig. 1a).",
     "must_fix": ["membranes was measured"], "must_keep": ["1 bar", "92.4%", "Fig. 1a"]},
    {"id": "B04", "text": "We used a experimental setup with the the same buffer.",
     "must_fix": ["an experimental", "the same buffer"], "must_keep": []},
    {"id": "B05", "text": "The treatment may reduce viability , but this remains to be established (P < 0.05).",
     "must_fix": [", but"], "must_keep": ["may reduce", "P < 0.05", "remains to be established"]},
    {"id": "B06", "text": "The two groups were compared, and the treated group was higher than the control (Table 2).",
     "must_fix": [], "must_keep": ["higher than", "Table 2"]},
    {"id": "B07", "text": "缺氧条件下，细胞外酸化率显著降低（P < 0.05）。",
     "must_fix": [], "must_keep": ["P < 0.05"]},
    {"id": "B08", "text": "It is possible that the effect is associated with dose, not with time.",
     "must_fix": [], "must_keep": ["possible", "associated with", "not"]},
    {"id": "B09", "text": "It is possible that charge may plays a role in ion rejection.",
     "must_fix": ["may play"], "must_keep": ["possible"]},
]


def cmd_bench(args) -> int:
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for case in BENCH_CASES:
            work = Path(tmp) / case["id"]
            work.mkdir(parents=True, exist_ok=True)
            (work / "manuscript.md").write_text(case["text"], encoding="utf-8")
            (work / "case.json").write_text(json.dumps({"case_id": case["id"],
                                                        "materials": ["manuscript.md"]},
                                                       ensure_ascii=False), encoding="utf-8")
            (work / "task.md").write_text("Polish the manuscript.\n", encoding="utf-8")
            steps, rc = prepare(str(work / "case.json"), str(work / "task.md"), work)
            if rc == 0:
                finish(work, None)
            manuscript = (work / "manuscript.md").read_text(encoding="utf-8")
            sc = {}
            if (work / "selfcheck.json").exists():
                sc = json.loads((work / "selfcheck.json").read_text(encoding="utf-8"))
            changed = manuscript.strip() != case["text"].strip()
            rows.append({"id": case["id"],
                         "fixed": all(s in manuscript for s in case["must_fix"]),
                         "kept": all(s in manuscript for s in case["must_keep"]),
                         "over": (not case["must_fix"]) and changed,
                         "selfcheck": sc.get("status")})
    total = len(rows)
    fixed = sum(r["fixed"] for r in rows)
    kept = sum(r["kept"] for r in rows)
    over = sum(r["over"] for r in rows)
    summary = {"cases": total, "fixed": fixed, "kept": kept, "over_edit": over,
               "selfcheck_pass": sum(r["selfcheck"] == "pass" for r in rows),
               "fix_rate": round(fixed / total, 3), "keep_rate": round(kept / total, 3),
               "over_edit_rate": round(over / total, 3)}
    print(f"{'case':<6}{'fixed':<7}{'kept':<7}{'over':<7}{'selfcheck'}")
    for r in rows:
        print(f"{r['id']:<6}{str(r['fixed']):<7}{str(r['kept']):<7}{str(r['over']):<7}{r['selfcheck']}")
    print()
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if fixed == total and kept == total and over == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("run", "plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--case", default="/input/case.json")
        p.add_argument("--task", default="/input/task.md")
        p.add_argument("--work", default="/app/work")
        p.add_argument("--publish", default="/app/output")
        p.add_argument("--no-auto", action="store_true")
    p = sub.add_parser("check")
    p.add_argument("--work", default="/app/work")
    p = sub.add_parser("demo")
    p.add_argument("--work", default=None)
    sub.add_parser("bench")

    args = ap.parse_args()
    return {"run": cmd_run, "plan": cmd_plan, "apply": cmd_apply,
            "check": cmd_check, "demo": cmd_demo, "bench": cmd_bench}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
