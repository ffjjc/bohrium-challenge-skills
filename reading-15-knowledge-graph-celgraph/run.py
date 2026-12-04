#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CelGraph single entry point.

    python3 <SKILL>/run.py            # /input -> /app/work -> /app/output
    python3 <SKILL>/run.py --input /input --work /app/work --out /app/output
    python3 <SKILL>/run.py --selftest

Five stages, each isolated in its own process:

    parse     -> papers.json, paragraphs.json, meta.json
    extract   -> entities.json (typed mentions, verbatim spans)
    frames    -> frames.json, alignments.json, lattice.json, queries/answers.json
    coverage  -> coverage.json (13 entity types / 15 predicates: instantiated or not)
    deliver   -> result.json + graph-report.md

Contract: a failing stage never aborts the run; a contract-shaped result.json is
always written; the process exits 0 and the deliverable's own ``status`` field
carries the honest state.
"""
import argparse
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "scripts"

INPUT_CANDIDATES = ("/input", "/app/input", "/workspace/input", "/input/data", "input")
WORK_CANDIDATES = ("/app/work", "/workspace/work", "/tmp/work", "work")
OUT_CANDIDATES = ("/app/output", "/app/outputs", "/workspace/output", "/tmp/output", "output")
if os.name == "nt":
    INPUT_CANDIDATES = ("input",)
    WORK_CANDIDATES = ("work",)
    OUT_CANDIDATES = ("output", "out")

STAGES = [
    ("parse", "parse_input.py", ["--input", "@IN", "--work", "@WORK"]),
    ("extract", "extract_auto.py", ["--work", "@WORK"]),
    ("frames", "cel.py", ["--work", "@WORK"]),
    ("coverage", "coverage.py", ["--work", "@WORK"]),
    ("deliver", "deliver.py", ["--work", "@WORK", "--out", "@OUT"]),
]


def _looks_like_input(p):
    if not p.is_dir():
        return False
    try:
        names = {x.name for x in p.iterdir()}
    except Exception:
        return False
    return bool({"case.json", "material.json"} & names
                or any(n.endswith("-material.json") for n in names))


def _find_input(explicit):
    for c in ([explicit] if explicit else []) + list(INPUT_CANDIDATES):
        if c and _looks_like_input(Path(c)):
            return Path(c)
    return Path.cwd() if _looks_like_input(Path.cwd()) else None


def _writable(candidates, explicit):
    for c in ([explicit] if explicit else []) + list(candidates):
        if not c:
            continue
        p = Path(c)
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".w"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return p
        except Exception:
            continue
    return None


def _run(name, script, argv, log_dir):
    path = SCRIPTS / script
    if not path.exists():
        return {"stage": name, "ok": False, "error": f"missing {script}"}
    try:
        p = subprocess.run([sys.executable, str(path)] + argv, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=600,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        if log_dir:
            try:
                (log_dir / f"{name}.out").write_text(p.stdout or "", encoding="utf-8")
                (log_dir / f"{name}.err").write_text(p.stderr or "", encoding="utf-8")
            except Exception:
                pass
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-1:] or [""]
        return {"stage": name, "ok": p.returncode == 0,
                "error": None if p.returncode == 0 else tail[0][:300]}
    except subprocess.TimeoutExpired:
        return {"stage": name, "ok": False, "error": "timeout 600s"}
    except Exception as exc:
        return {"stage": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _fallback(work, case_id, failures):
    def load(n, k):
        p = work / n
        try:
            return json.loads(p.read_text(encoding="utf-8-sig")).get(k) or []
        except Exception:
            return []
    frames = load("frames.json", "frames")
    return {
        "case_id": case_id,
        "status": "partial" if frames else "unable",
        "status_reason": "入口回退：" + "; ".join(
            f"{f['stage']} {f.get('error') or ''}".strip() for f in failures),
        "input_manifest": {"papers": load("papers.json", "papers")},
        "graph": {"nodes": load("entities.json", "entities"), "edges": []},
        "frames": frames,
        "lattice": load("lattice.json", "lattice"),
        "alignments": load("alignments.json", "alignments"),
        "conflicts": [], "queries": load("answers.json", "queries"),
        "answers": [], "uncertainty": [{"kind": "stage_failure", "item": f} for f in failures],
        "change_records": [{"step": "entrypoint_fallback", "kind": "stage_failed",
                            "item_id": f["stage"], "reason": f.get("error")} for f in failures],
        "evidence": {"verified": 0, "miss": 0, "total": len(frames), "unverified": []},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="CelGraph entry point")
    ap.add_argument("--input"), ap.add_argument("--work"), ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    inp = _find_input(args.input)
    work = _writable(WORK_CANDIDATES, args.work) or Path.cwd()
    out = _writable(OUT_CANDIDATES, args.out)

    if args.selftest:
        print(json.dumps({"python": sys.version.split()[0], "skill_root": str(HERE),
                          "scripts": sorted(p.name for p in SCRIPTS.glob("*.py")),
                          "input": str(inp) if inp else None,
                          "work": str(work), "out": str(out) if out else None,
                          "cwd": str(Path.cwd())}, ensure_ascii=False, indent=2))
        return 0 if (inp and out) else 1
    if out is None:
        print("ERROR: no writable output directory", file=sys.stderr)
        return 1

    log_dir = work / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        log_dir = None

    case_id = ""
    if inp:
        try:
            case_id = json.loads((inp / "case.json").read_text(encoding="utf-8-sig")).get("case_id", "")
        except Exception:
            case_id = ""

    results = []
    if inp:
        subst = {"@IN": str(inp), "@WORK": str(work), "@OUT": str(out)}

        def expand(a):
            for k, v in subst.items():
                a = a.replace(k, v)
            return a

        for name, script, argv_t in STAGES:
            r = _run(name, script, [expand(a) for a in argv_t], log_dir)
            results.append(r)
            print(("[ok  ] " if r["ok"] else "[FAIL] ") + name +
                  ("" if r["ok"] else f"  ({r.get('error')})"))
    else:
        print("WARNING: no input directory found", file=sys.stderr)

    rp = out / "result.json"
    good = False
    if rp.exists():
        try:
            good = json.loads(rp.read_text(encoding="utf-8-sig")).get("case_id") is not None
        except Exception:
            good = False
    if not good:
        failures = [r for r in results if not r["ok"]] or [
            {"stage": "deliver", "ok": False, "error": "no result.json produced"}]
        try:
            rp.write_text(json.dumps(_fallback(work, case_id, failures),
                                     ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            print("ERROR: cannot write result.json", file=sys.stderr)
            return 1

    data = json.loads(rp.read_text(encoding="utf-8-sig"))
    g = data.get("graph", {})
    print(f"result.json: status={data.get('status')}, nodes={len(g.get('nodes', []))}, "
          f"edges={len(g.get('edges', []))}, frames={len(data.get('frames', []))}, "
          f"queries={len(data.get('queries', []))}")
    print(f"out={out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(0)
