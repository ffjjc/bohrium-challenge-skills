"""SciNotes-KB runner: one or many papers, note cards plus a queryable knowledge base.

Stages
  prepare  decompose the input into one work directory per material and parse each
  verify   bind evidence, audit and repair every paper that has a draft.json
  kb       merge all papers into kb.jsonl (typed units with citations)
  compare  build the cross-paper comparison table
  deliver  adapt to the case contract and write the final result

Single-material cases keep the single-paper deliver path, so any output_contract that
worked before still works; multi-material cases add a papers[] array and a comparison.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = {"case.json", "task.md", "readme.md", "github_url.txt", "notes.md"}


def run(script, *args, allow=(0,)):
    cmd = [sys.executable, os.path.join(HERE, script)] + [str(a) for a in args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode not in allow:
        print(f"[run] {script} exited {proc.returncode}")
    return proc.returncode


def materials_of(input_dir, case):
    files = []
    for key in ("materials", "files", "documents", "papers", "attachments"):
        val = (case or {}).get(key)
        if isinstance(val, dict):
            val = val.get("files") or val.get("paths") or []
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    files.append(item)
                elif isinstance(item, dict):
                    files.append(item.get("path") or item.get("file") or "")
    files = [f for f in files if f]
    if not files and os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            low = name.lower()
            if low in SKIP or low.endswith(".json"):
                continue
            if low.endswith((".pdf", ".txt", ".md")):
                files.append(name)
    out = []
    for f in files:
        base = os.path.basename(f)
        if base.lower() in SKIP:
            continue
        path = f if os.path.isabs(f) else os.path.join(input_dir, base)
        if os.path.exists(path):
            out.append(path)
    return out


def slug_of(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    keep = [c if (c.isalnum() or c in "-_") else "-" for c in stem]
    return "".join(keep)[:40] or "paper"


def paper_dirs(work):
    if not os.path.isdir(work):
        return []
    return [os.path.join(work, d) for d in sorted(os.listdir(work))
            if os.path.isdir(os.path.join(work, d)) and os.path.exists(os.path.join(work, d, "blocks.json"))]


def prepare(args):
    case = None
    case_path = os.path.join(args.input, "case.json")
    if os.path.exists(case_path):
        with open(case_path, encoding="utf-8-sig") as fh:
            case = json.load(fh)
    mats = materials_of(args.input, case)
    if not mats:
        print("[run] no material found under", args.input)
        return 2
    os.makedirs(args.work, exist_ok=True)
    for path in mats:
        slug = slug_of(path)
        sub = os.path.join(args.work, slug)
        indir = os.path.join(sub, "input")
        os.makedirs(indir, exist_ok=True)
        target = os.path.join(indir, os.path.basename(path))
        if os.path.abspath(target) != os.path.abspath(path):
            shutil.copy2(path, target)
        if case:
            with open(os.path.join(indir, "case.json"), "w", encoding="utf-8") as fh:
                json.dump(case, fh, ensure_ascii=False, indent=1)
        run("capabilities.py", "--work", sub, "--input", indir, allow=(0, 2))
        run("extract.py", "--input", indir, "--work", sub, "--source", target, allow=(0, 2))
        run("layout.py", "--work", sub, allow=(0, 2))
        run("outline.py", "--work", sub, allow=(0, 2))
        run("coverage.py", "--work", sub, "--stage", "plan", allow=(0, 2))
        print(f"[run] paper {slug}: read {sub}/reading_pack.md, write {sub}/draft.json")
    print(f"[run] prepared {len(mats)} paper(s) under {args.work}")
    return 0


def verify(args):
    rc = 0
    for sub in paper_dirs(args.work):
        if not os.path.exists(os.path.join(sub, "draft.json")):
            print(f"[run] skip {sub}: no draft.json")
            continue
        run("evidence.py", "--work", sub, allow=(0, 2))
        r = run("audit.py", "--work", sub, allow=(0, 3))
        run("repair.py", "--work", sub, "--round", args.round,
            "--max-rounds", args.max_rounds, allow=(0, 3))
        rc = max(rc, r if r in (0,) else 3)
    return rc


def kb(args):
    subs = [s for s in paper_dirs(args.work) if os.path.exists(os.path.join(s, "notes.json"))]
    if not subs:
        print("[run] no notes.json yet")
        return 2
    cmd = []
    for s in subs:
        cmd += ["--work", s]
    return run("kb.py", *cmd, "--out", os.path.join(args.work, "kb.jsonl"))


def compare(args):
    subs = [s for s in paper_dirs(args.work) if os.path.exists(os.path.join(s, "notes.json"))]
    if not subs:
        print("[run] no notes.json yet")
        return 2
    cmd = []
    for s in subs:
        cmd += ["--work", s]
    return run("compare.py", *cmd, "--out", os.path.join(args.work, "compare.md"))


def resolve_out(args):
    if args.out:
        return args.out
    official = "/app/output"
    if os.path.isdir("/app"):
        try:
            os.makedirs(official, exist_ok=True)
            return official
        except OSError:
            pass
    return os.path.join(args.work, "output")


def deliver(args):
    subs = paper_dirs(args.work)
    if not subs:
        print("[run] nothing to deliver")
        return 2
    out = resolve_out(args)
    os.makedirs(out, exist_ok=True)
    if len(subs) == 1:
        run("contract.py", "--work", subs[0], "--input", args.input, "--output", out, allow=(0, 4))
        run("check.py", "--work", subs[0], "--input", args.input, "--output", out, allow=(0, 5))
        mirror = os.path.join(args.work, "output")
        if os.path.abspath(mirror) != os.path.abspath(out):
            os.makedirs(mirror, exist_ok=True)
            for name in ("result.json", "notes.md", "contract_report.json"):
                src = os.path.join(out, name)
                if os.path.exists(src):
                    shutil.copy2(src, os.path.join(mirror, name))
        print(f"[run] deliver: {out}/result.json")
        return 0

    papers = []
    for sub in subs:
        sub_out = os.path.join(out, "papers", os.path.basename(sub))
        os.makedirs(sub_out, exist_ok=True)
        run("contract.py", "--work", sub, "--input", args.input, "--output", sub_out, allow=(0, 4))
        res_path = os.path.join(sub_out, "result.json")
        if os.path.exists(res_path):
            with open(res_path, encoding="utf-8") as fh:
                papers.append(json.load(fh))
    combined = {"case_id": (papers[0].get("case_id") if papers else None),
                "papers": papers,
                "status": "success" if all(p.get("status") == "success" for p in papers) else "partial",
                "uncertainty": [p.get("uncertainty") for p in papers if p.get("uncertainty")]}
    cmp_md = os.path.join(args.work, "compare.md")
    if os.path.exists(cmp_md):
        with open(cmp_md, encoding="utf-8") as fh:
            combined["comparison"] = fh.read()
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(combined, fh, ensure_ascii=False, indent=1)
    print(f"[run] deliver: {out}/result.json ({len(papers)} papers)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["prepare", "verify", "kb", "compare", "deliver"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None)
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--max-rounds", type=int, default=2)
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    return {"prepare": prepare, "verify": verify, "kb": kb,
            "compare": compare, "deliver": deliver}[args.stage](args)


if __name__ == "__main__":
    raise SystemExit(main())
