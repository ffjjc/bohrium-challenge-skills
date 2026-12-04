#!/usr/bin/env python3
"""NanoEvidence-Pro entry point.

    python3 scripts/run.py prepare   --case /input/case.json --work /app/work
    python3 scripts/run.py compile   --work /app/work --out /app/output
    python3 scripts/run.py verify    --work /app/work --out /app/output
    python3 scripts/run.py result    --case /input/case.json --work /app/work --out /app/output
    python3 scripts/run.py all       --case /input/case.json --work /app/work --out /app/output

Exit codes: 0 = complete, 2 = produced but needs review (withheld / checks failed),
1 = could not run (bad input, missing material, internal error).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from nanoev import (atomize, audit, bind, claimgen, contract, graph, ingest, link, publish,  # noqa: E402
                    quality, salience, util, verify)

DEFAULT_CASE = "/input/case.json"
DEFAULT_WORK = "/app/work"
DEFAULT_OUT = "/app/output"


def _docs_dir() -> Path:
    return HERE.parent / "docs"


def cmd_prepare(args) -> int:
    work = Path(args.work)
    index = ingest.build_index(Path(args.case), work)
    print(ingest.summarise(index))
    body, stats = salience.build_candidates(index, args.max_candidates_chars)
    util.write_atomic(work / "candidates.md", body + "\n")
    util.jdump(stats, work / "salience.json")
    print("\ncandidates: %d sentences (%d chars) -> %s"
          % (stats["kept"], stats["chars"], work / "candidates.md"))
    print("next: read candidates.md, write %s, then run 'compile'" % (work / "ledger.json"))
    return 0 if index["sources"] else 2


def cmd_compile(args) -> int:
    work, out = Path(args.work), Path(args.out)
    ledger_path = Path(args.ledger) if args.ledger else work / "ledger.json"
    if not ledger_path.exists():
        print("missing ledger: %s (write claims first, see docs/fields.md)" % ledger_path, file=sys.stderr)
        return 1
    ledger = util.jload(ledger_path)
    index = util.jload(work / "index.json")

    atomicity = atomize.run(ledger)
    util.jdump(atomicity, work / "atomicity.json")
    print("atomicity: %d/%d atomic (%.2f)"
          % (atomicity["verdicts"].get("atomic", 0), atomicity["claims"], atomicity["atomicity_rate"] or 0.0))
    for row in atomicity["results"]:
        if row["verdict"] != "atomic":
            codes = ", ".join(v["code"] for v in row["violations"])
            print("  %s: %s -> %s" % (row["cid"], row["verdict"], codes))

    bound = bind.run(ledger, index)
    util.jdump(bound, work / "bound.json")
    print("binding: %d/%d bound; support pass %.2f"
          % (bound["bound"], bound["claims"], bound["support_pass_rate"] or 0.0))
    for row in bound["results"]:
        if row["status"] != "bound":
            notes = "; ".join(n.get("detail", "") for n in row["notes"])[:160]
            print("  %s: %s (%s)" % (row["cid"], row["status"], notes))

    linked = link.run(ledger, bound, _docs_dir() / "vocabulary.json")
    util.jdump(linked, work / "linked.json")
    print("linking: %d claims, %d terms, %d duplicate(s), %d variant(s)"
          % (len(linked["claims"]), len(linked["terms"]), linked["duplicates"], linked["variants"]))

    result = publish.build(ledger, linked, index, out)
    print("published %d nanopublications (%d quads); withheld %d"
          % (len(result["published"]), result["quads"], len(result["withheld"])))
    needs_review = (atomicity["verdicts"].get("needs_split", 0) > 0
                    or bound["insufficient"] > 0 or bound["unresolved"] > 0)
    return 0 if not needs_review else 2


def cmd_verify(args) -> int:
    work, out = Path(args.work), Path(args.out)
    index = util.jload(work / "index.json")
    ledger = util.jload(args.ledger or (work / "ledger.json"))
    claims_json = util.jload(out / "claims.json")
    trig_text = util.read_text(out / "nanopubs.trig")
    # 默认用 verify.py 内嵌的 SHAPES_TTL（与 docs/shapes.ttl 原文逐字节一致）；
    # --shapes 指向外部 .ttl 时改读文件，用于自定义形状。
    shapes = Path(args.shapes) if args.shapes else None
    report = verify.verify(work, out, index, claims_json, trig_text, ledger, shapes)
    s = report["summary"]
    print("verification: %d/%d checks passed (np=%d, quads=%d)"
          % (s["checks_total"] - s["checks_failed"], s["checks_total"], s["nanopublications"], s["quads"]))
    for item in report["failed"][:10]:
        print("  FAIL %s/%s: %s" % (item["layer"], item["check"], item["detail"]))
    print("report: %s" % (out / "REPORT.md"))
    return 0 if s["pass"] else 2


def cmd_result(args) -> int:
    work, out = Path(args.work), Path(args.out)
    case = util.jload(args.case)
    index = util.jload(work / "index.json")
    claims_json = util.jload(out / "claims.json")
    audit = util.jload(out / "audit.json")
    verification = util.jload(out / "verification.json") if (out / "verification.json").exists() else {}
    result = contract.build(case, index, claims_json, audit, verification)
    contract_obj, key = contract.find_contract(case)
    issues = contract.validate(result, contract_obj)
    result["contract_check"] = {"key": key, "found": bool(contract_obj), "issues": issues}
    util.jdump(result, out / "result.json")
    print("result.json: status=%s, claims=%d, uncertainty=%d, contract=%s, issues=%d"
          % (result.get("status"), len(result.get("claims") or []), len(result.get("uncertainty") or []),
             key or "none", len(issues)))
    for issue in issues[:8]:
        print("  ISSUE %s" % json.dumps(issue, ensure_ascii=False))
    return 0 if not issues else 2


def cmd_all(args) -> int:
    rc = cmd_prepare(args)
    if rc == 1:
        return 1
    rc2 = cmd_compile(args)
    if not (Path(args.out) / "claims.json").exists():
        return rc2
    cmd_verify(args)
    rc3 = cmd_result(args)
    return 0 if max(rc2, rc3) == 0 else 2


def cmd_auto(args) -> int:
    """prepare -> mechanical ledger -> compile -> verify -> result, in one call."""
    work, out = Path(args.work), Path(args.out)
    explicit = Path(args.ledger) if args.ledger else None
    rc = cmd_prepare(args)
    if not (work / "index.json").exists():
        return 1
    index = util.jload(work / "index.json")
    if not index.get("sources"):
        print("material error: no readable source in the case", file=sys.stderr)
        return 1
    ledger = claimgen.generate(index, max_claims=args.max_claims,
                               min_support=args.min_support,
                               per_source_cap=args.per_source_cap)
    g = ledger["generator"]
    print("auto ledger: %d claims (value claims %d) from %d candidate units; rejected %s"
          % (len(ledger["claims"]), g["value_claims"], g["considered"], g["rejected"]))
    if not ledger["claims"]:
        if explicit and explicit.exists():
            print("auto found no assertable sentence; falling back to the supplied ledger %s" % explicit)
            ledger = util.jload(explicit)
        else:
            print("auto found no assertable sentence: the material may be too short, image-only or "
                  "table-only. Write work/ledger.json by hand (docs/fields.md) and run 'compile'.",
                  file=sys.stderr)
            return 2
    util.jdump(ledger, work / "ledger.json")
    if args.ledger_only:
        return 0 if ledger["claims"] else 2
    args.ledger = str(work / "ledger.json")
    rc2 = cmd_compile(args)
    if not (out / "claims.json").exists():
        return rc2 or 1
    cmd_verify(args)
    rc3 = cmd_result(args)
    return 0 if max(rc2, rc3) == 0 else 2


def cmd_lint(args) -> int:
    """Report claim-level defects with a concrete fix; also write work/claims-draft.md."""
    work = Path(args.work)
    ledger_path = Path(args.ledger) if args.ledger else work / "ledger.json"
    ledger = util.jload(ledger_path)
    index = util.jload(work / "index.json") if (work / "index.json").exists() else None
    issues = quality.lint(ledger, index)
    card = quality.score(ledger, index, issues)
    print("lint: %d claims, %d issues, quality_index=%.1f (%s)"
          % (card["claims"], card["issues"], card["quality_index"], card["verdict"]))
    for code, count in sorted(card["issues_by_code"].items(), key=lambda kv: -kv[1]):
        print("  %-20s %d" % (code, count))
    for issue in issues[:20]:
        print("  %s %s: %s -> %s" % (issue["cid"], issue["code"], issue["detail"], issue["fix"]))
    util.jdump({"quality": card, "issues": issues}, work / "lint.json")
    (work / "claims-draft.md").write_text(quality.draft_table(index or {}, ledger), encoding="utf-8") \
        if ledger.get("claims") else None
    return 0 if card["verdict"] == "pass" else 2


def cmd_score(args) -> int:
    """Quality scorecard for a finished run (out/claims.json + work/index.json)."""
    work, out = Path(args.work), Path(args.out)
    claims_json = util.jload(out / "claims.json")
    index = util.jload(work / "index.json") if (work / "index.json").exists() else None
    ledger = {"schema": "nanoev-ledger/1", "claims": claims_json.get("claims") or []}
    issues = quality.lint(ledger, index)
    card = quality.score(ledger, index, issues)
    print(json.dumps(card, ensure_ascii=False, indent=2))
    util.jdump(card, out / "scorecard.json")
    return 0 if card["verdict"] == "pass" else 2


def cmd_audit(args) -> int:
    """Run the extraction pipeline, then build the claim network and audit it."""
    rc = cmd_auto(args)
    work, out = Path(args.work), Path(args.out)
    if not (out / "claims.json").exists():
        return rc or 1
    ledger = util.jload(work / "ledger.json")
    net = graph.build(ledger)
    report = audit.audit(ledger, net)
    queries = audit.queries(ledger, limit=args.max_queries)
    util.jdump(net, out / "graph.json")
    util.jdump(report, out / "findings.json")
    util.jdump(queries, out / "queries.json")

    result_path = out / "result.json"
    result = util.jload(result_path)
    result["claim_graph"] = net["stats"]
    result["audit"] = report["summary"]
    result["findings"] = report["findings"]
    result["queries"] = queries["queries"]
    util.jdump(result, result_path)

    lines = ["# 断言网络审计（自动生成）", "",
             "| 指标 | 值 |", "|---|---|",
             "| 断言节点 | %d |" % net["stats"]["claims"],
             "| 实体节点 | %d |" % net["stats"]["entities"],
             "| 断言—断言边 | %d |" % net["stats"]["claim_edges"],
             "| 发现项 | %d（high %d / medium %d / low %d） |" % (
                 report["summary"]["total"], report["summary"]["high"],
                 report["summary"]["medium"], report["summary"]["low"]), ""]
    if report["findings"]:
        lines += ["| 发现 | 级别 | 断言 | 说明 | 处理 |", "|---|---|---|---|---|"]
        for f in report["findings"]:
            lines.append("| %s %s | %s | %s | %s | %s |" % (
                f["id"], f["kind"], f["severity"], ", ".join(f["claims"]),
                f["detail"].replace("|", "/"), f["action"].replace("|", "/")))
    (out / "AUDIT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("claim graph: %d claims, %d entities, %d claim-claim edges"
          % (net["stats"]["claims"], net["stats"]["entities"], net["stats"]["claim_edges"]))
    print("audit: %d findings (high %d / medium %d / low %d / info %d)"
          % (report["summary"]["total"], report["summary"]["high"], report["summary"]["medium"],
             report["summary"]["low"], report["summary"]["info"]))
    print("queries: %d answerable questions; artifacts graph.json / findings.json / queries.json / AUDIT.md"
          % queries["count"])
    return rc


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="run.py", description="NanoEvidence-Pro pipeline")
    ap.add_argument("command", choices=["auto", "prepare", "compile", "verify", "result", "all",
                                        "lint", "score", "audit"])
    ap.add_argument("--case", default=DEFAULT_CASE)
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--shapes", default=None)
    ap.add_argument("--max-candidates-chars", type=int, default=8000)
    ap.add_argument("--max-claims", type=int, default=24)
    ap.add_argument("--min-support", type=float, default=0.8)
    ap.add_argument("--per-source-cap", type=int, default=18)
    ap.add_argument("--max-queries", type=int, default=10)
    ap.add_argument("--ledger-only", action="store_true")
    args = ap.parse_args(argv)
    handlers = {"auto": cmd_auto, "prepare": cmd_prepare, "compile": cmd_compile, "verify": cmd_verify,
                "result": cmd_result, "all": cmd_all, "lint": cmd_lint, "score": cmd_score,
                "audit": cmd_audit}
    try:
        return handlers[args.command](args)
    except ingest.MaterialError as exc:
        print("material error: %s" % exc, file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print("missing file: %s" % exc, file=sys.stderr)
        return 1
    except Exception as exc:  # keep the pipeline honest: report, do not pretend
        import traceback
        traceback.print_exc()
        print("run failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
