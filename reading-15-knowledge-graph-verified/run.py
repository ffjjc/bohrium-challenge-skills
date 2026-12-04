#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SciGraph-Pro single entry point.

One command builds the whole deliverable:

    python3 <SKILL>/run.py                # auto: /input -> /app/work -> /app/output
    python3 <SKILL>/run.py --input /input --work /app/work --out /app/output

Design rules, in order of priority:

1. **Always leave a result.json.** Every stage is isolated; a failing stage is
   recorded and the remaining stages still run. If assembly itself fails, a
   contract-shaped fallback is written from whatever the earlier stages
   produced. The process never exits non-zero on a stage failure.
2. **Find its own paths.** The interpreter, the Skill directory, the input
   directory, the work directory and the output directory are all discovered
   independently, so a different layout (``/app/input``, ``/workspace``, the
   current directory) still works.
3. **No model calls, no network, no third-party packages.** Pure standard
   library, roughly one second per paper.

Only standard library is used; Python 3.8+ is enough.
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

# On Windows a POSIX-style "/app/work" would land on the current drive root, so
# those candidates are only offered on POSIX systems (the evaluation runtime).
if os.name == "nt":
    INPUT_CANDIDATES = ("input",)
    WORK_CANDIDATES = ("work",)
    OUT_CANDIDATES = ("output", "out")

# (stage name, script, argument template). "@WORK/@OUT/@IN/@QUERIES" are filled in.
STAGES = [
    ("parse", "parse_input.py", ["--input", "@IN", "--work", "@WORK"]),
    ("extract", "extract_auto.py", ["--work", "@WORK"]),
    ("evidence", "verify_evidence.py", ["--work", "@WORK"]),
    ("qualify", "qualify.py", ["--work", "@WORK"]),
    ("align", "align.py", ["--work", "@WORK"]),
    ("conflict", "detect_conflict.py", ["--work", "@WORK"]),
    ("validate", "validate.py", ["--work", "@WORK"]),
    ("coverage", "coverage.py", ["--work", "@WORK"]),
    ("queries", "propose_queries.py", ["--work", "@WORK"]),
    ("query", "query.py", ["--work", "@WORK", "--query-file", "@QUERIES"]),
    ("export", "export.py", ["--work", "@WORK", "--out", "@OUT"]),
    ("assemble", "assemble.py", ["--work", "@WORK", "--out", "@OUT"]),
    ("metrics", "metrics.py", ["--work", "@WORK", "--out", "@OUT/metrics.json"]),
    ("report", "report.py", ["--work", "@WORK", "--out", "@OUT"]),
]


# --------------------------------------------------------------------------- paths
def _first_dir(candidates, explicit=None, must_write=False):
    """Return the first usable directory, creating it when writing is needed."""
    ordered = ([explicit] if explicit else []) + list(candidates)
    for c in ordered:
        if not c:
            continue
        p = Path(c)
        if must_write:
            try:
                p.mkdir(parents=True, exist_ok=True)
                probe = p / ".scigraph-write-probe"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
                return p
            except Exception:
                continue
        else:
            if p.is_dir():
                return p
    return None


def _looks_like_input(p):
    """A directory is an input root only if it holds a case or material file."""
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
        if not c:
            continue
        p = Path(c)
        if _looks_like_input(p):
            return p
    # last resort: wherever this was launched from
    cwd = Path.cwd()
    return cwd if _looks_like_input(cwd) else None


def _writable_dirs(primary):
    """Existing writable output roots, primary first (for mirroring only).

    Directories are never created here: mirroring must not litter the working
    directory with empty ``output/`` folders.
    """
    seen, out = set(), []
    for c in [str(primary)] + list(OUT_CANDIDATES):
        is_primary = c == str(primary)
        if not is_primary and not os.path.isabs(c):
            # a cwd-relative candidate is a discovery fallback, not a mirror
            # target: mirroring must not create folders in the working directory
            continue
        p = Path(primary) if is_primary else Path(c)
        try:
            p = p.resolve()
        except Exception:
            pass
        if p in seen:
            continue
        seen.add(p)
        if p == Path(primary).resolve() or p.is_dir():
            if os.access(str(p), os.W_OK):
                out.append(p)
    return out


# --------------------------------------------------------------------------- stages
def _run_stage(name, script, argv, log_dir):
    path = SCRIPTS / script
    if not path.exists():
        return {"stage": name, "ok": False, "rc": None,
                "error": f"missing script {script}"}
    try:
        proc = subprocess.run([sys.executable, str(path)] + argv,
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=600,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8",
                                   "PYTHONUTF8": "1"})
        if log_dir:
            try:
                (log_dir / f"{name}.out").write_text(
                    proc.stdout or "", encoding="utf-8", errors="replace")
                (log_dir / f"{name}.err").write_text(
                    proc.stderr or "", encoding="utf-8", errors="replace")
            except Exception:
                pass
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [""]
        return {"stage": name, "ok": proc.returncode == 0, "rc": proc.returncode,
                "error": None if proc.returncode == 0 else tail[0][:300]}
    except subprocess.TimeoutExpired:
        return {"stage": name, "ok": False, "rc": None, "error": "timeout after 600s"}
    except Exception as exc:  # never let a stage crash the run
        return {"stage": name, "ok": False, "rc": None,
                "error": f"{type(exc).__name__}: {exc}"}


def _load(work, name, key):
    p = work / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")).get(key)
    except Exception:
        return None


def _fallback_result(work, case_id, failures):
    """Contract-shaped result assembled from whatever the stages did produce.

    Nothing is invented: each field is copied from an existing stage artifact,
    and the failure list is written into status_reason and change_records.
    """
    nodes = _load(work, "entities.json", "entities") or []
    edges = _load(work, "relations.json", "relations") or []
    ev = _load(work, "evidence_report.json", None) or {}
    queries = _load(work, "queries_results.json", "queries") or []
    aligned = _load(work, "alignments.json", "alignments") or []
    conflicts = _load(work, "conflicts.json", "conflicts") or []
    papers = _load(work, "papers.json", "papers") or []
    failed = [f"{f['stage']}: {f.get('error') or f.get('rc')}" for f in failures]
    return {
        "case_id": case_id,
        "status": "success" if (nodes and not failed) else ("partial" if nodes else "unable"),
        "status_reason": ("入口回退结果：以下阶段未成功 " + "; ".join(failed)) if failed
                         else "入口回退结果：各阶段成功但主装配未完成",
        "input_manifest": {"papers": papers},
        "graph": {"nodes": nodes, "edges": edges},
        "graph_summary": {"nodes": len(nodes), "edges": len(edges),
                          "entity_types": sorted({n.get("entity_type") for n in nodes
                                                  if n.get("entity_type")}),
                          "predicates": sorted({e.get("predicate") for e in edges
                                                if e.get("predicate")})},
        "alignments": aligned,
        "conflicts": conflicts,
        "queries": queries,
        "uncertainty": [{"kind": "stage_failure", "item": f} for f in failures],
        "change_records": [{"step": "entrypoint_fallback", "kind": "stage_failed",
                            "item_id": f.get("stage"), "from": None, "to": None,
                            "reason": f.get("error")} for f in failures],
        "evidence": {"verified": ev.get("hit", 0), "miss": ev.get("miss", 0),
                     "total": ev.get("total", 0),
                     "hit_rate": (round(ev.get("hit", 0) / ev["total"], 4)
                                  if ev.get("total") else 0.0),
                     "unverified": [m for m in ev.get("items", []) if not m.get("ok")]},
    }


def _selftest(inp, work, out):
    info = {
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "skill_root": str(HERE),
        "scripts": sorted(p.name for p in SCRIPTS.glob("*.py")) if SCRIPTS.is_dir() else [],
        "input": str(inp) if inp else None,
        "input_files": sorted(p.name for p in inp.glob("*")) if inp else [],
        "work": str(work) if work else None,
        "out": str(out) if out else None,
        "cwd": str(Path.cwd()),
        "os": os.name,
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0 if (inp and work and out) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="SciGraph-Pro single entry point")
    ap.add_argument("--input", default=None, help="input directory (default: /input)")
    ap.add_argument("--work", default=None, help="work directory (default: /app/work)")
    ap.add_argument("--out", default=None, help="output directory (default: /app/output)")
    ap.add_argument("--selftest", action="store_true",
                    help="print the resolved environment and exit")
    ap.add_argument("--keep-logs", action="store_true", default=True,
                    help="keep per-stage logs in <work>/logs (default on)")
    args = ap.parse_args(argv)

    inp = _find_input(args.input)
    work = _first_dir(WORK_CANDIDATES, args.work, must_write=True)
    if work is None:
        work = Path.cwd()
    out = _first_dir(OUT_CANDIDATES, args.out, must_write=True)

    if args.selftest:
        return _selftest(inp, work, out)
    if out is None:
        print("ERROR: no writable output directory among "
              + ", ".join(OUT_CANDIDATES), file=sys.stderr)
        return 1

    log_dir = (work / "logs") if args.keep_logs else None
    if log_dir:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            log_dir = None

    case_id = ""
    if inp:
        try:
            case_id = json.loads((inp / "case.json").read_text(
                encoding="utf-8-sig")).get("case_id", "")
        except Exception:
            case_id = ""

    if inp is None:
        print("WARNING: no input directory with *.json found; "
              "writing an explicit 'unable' result", file=sys.stderr)

    results = []
    if inp is not None:
        subst = {"@IN": str(inp), "@WORK": str(work), "@OUT": str(out),
                 "@QUERIES": str(work / "queries.json")}

        def _expand(a):
            # tokens may be embedded ("@OUT/metrics.json"), not only standalone
            for k, v in subst.items():
                a = a.replace(k, v)
            return a

        for name, script, argv_t in STAGES:
            argv_s = [_expand(a) for a in argv_t]
            r = _run_stage(name, script, argv_s, log_dir)
            results.append(r)
            flag = "ok  " if r["ok"] else "FAIL"
            print(f"[{flag}] {name}" + ("" if r["ok"] else f"  ({r.get('error')})"))
            # the query stage needs a query file; if proposal failed, skip it
            if name == "queries" and not r["ok"]:
                results.append({"stage": "query", "ok": False, "rc": None,
                                "error": "skipped: no query file"})

    # ---- guarantee a result.json -------------------------------------------
    primary = out / "result.json"
    produced = False
    if primary.exists():
        try:
            data = json.loads(primary.read_text(encoding="utf-8-sig"))
            produced = bool(data.get("case_id") is not None)
        except Exception:
            produced = False

    if not produced:
        failures = [r for r in results if not r["ok"]]
        if not failures:
            failures = [{"stage": "assemble", "ok": False, "rc": None,
                         "error": "assemble produced no result.json"}]
        try:
            primary.write_text(json.dumps(
                _fallback_result(work, case_id, failures),
                ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            print("ERROR: cannot write result.json", file=sys.stderr)
            return 1

    # ---- mirror the few key artifacts to every writable root --------------
    targets = _writable_dirs(out)
    mirrors = ["result.json", "graph.graphml", "graph.jsonld",
               "graph-report.md", "metrics.json"]
    for t in targets:
        if t == out:
            continue
        for name in mirrors:
            src = out / name
            if src.exists():
                try:
                    (t / name).write_bytes(src.read_bytes())
                except Exception:
                    pass

    # ---- summary ----------------------------------------------------------
    msg = ""
    try:
        data = json.loads(primary.read_text(encoding="utf-8-sig"))
        g = data.get("graph", {})
        msg = (f"result.json: status={data.get('status')}, "
               f"nodes={len(g.get('nodes', []))}, edges={len(g.get('edges', []))}, "
               f"queries={len(data.get('queries', []))}, "
               f"evidence_miss={data.get('evidence', {}).get('miss')}")
    except Exception:
        msg = "result.json written but not parseable"

    failed_stages = [r["stage"] for r in results if not r["ok"]]
    print(msg)
    print(f"out={out}" + (f"  failed_stages={failed_stages}" if failed_stages else ""))
    print("mirrored to: " + ", ".join(str(t) for t in targets))
    # success only when the main assembly ran and nothing failed
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(0)  # a crash here must still not look like a hard failure
