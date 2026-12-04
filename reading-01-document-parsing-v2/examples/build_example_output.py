"""Build examples/example_output.json from a real run on the generated example.

The excerpt keeps every structural field of result.json, with block text clipped
to 120 characters so the file stays readable inside a skill bundle.  It is
generated, never hand-written, so the example cannot drift from the code.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(os.environ.get("TEMP", "/tmp")) / "sciparse-example"
EX = ROOT / "examples"
PDF = TMP / "example.pdf"
OUT = TMP / "out"

subprocess.run([sys.executable, str(EX / "make_example_pdf.py"), str(PDF)], check=True)
subprocess.run([sys.executable, str(ROOT / "sci_parse.py"), str(PDF), "--out", str(OUT),
                "--quiet"], check=True)
model = json.loads((OUT / "result.json").read_text(encoding="utf-8"))

excerpt = {
    "_note": ("示意输出：由 examples/make_example_pdf.py 生成的合成 PDF 经本次提交的代码运行得到，"
              "不是正式测试案例结果，也不代表任何评测分数。块文本按 120 字符截断，其余字段原样保留。"),
    "case_id": model.get("case_id"),
    "status": model["status"],
    "pages": model["pages"],
    "language": model["language"],
    "title": model["title"],
    "authors": model["authors"],
    "abstract": model["abstract"],
    "sections": [{"title": s["title"], "level": s["level"], "page": s["page"]}
                 for s in model["sections"]],
    "blocks": [{"id": b["id"], "page": b["page"], "type": b["type"], "level": b["level"],
                "bbox": b["bbox"], "text": b["text"][:120]} for b in model["blocks"]],
    "tables": [{"id": t["id"], "page": t["page"], "rows": t["rows"], "cols": t["cols"],
                "method": t["method"], "cells": [{"r": c["r"], "c": c["c"], "text": c["text"]}
                                                 for c in t["cells"]]}
               for t in model["tables"]],
    "equations": model["equations"],
    "quality": {"score": model["quality"]["score"],
                "components": model["quality"]["components"]},
    "gate": {"verdict": model["gate"]["verdict"],
             "failed": model["gate"]["failed"],
             "checks": [{"id": c["id"], "level": c["level"], "status": c["status"],
                         "value": c["value"], "threshold": c["threshold"]}
                        for c in model["gate"]["checks"]]},
    "review_queue": {"count": model["review_queue"]["count"],
                     "kinds": sorted({i["kind"] for i in model["review_queue"]["items"]})},
    "ink_audit": {pg: {"covered_ratio": v.get("covered_ratio"),
                       "uncovered_regions": len(v.get("uncovered_regions", []))}
                  for pg, v in model["ink_audit"].items()},
    "coverage": {k: model["coverage"][k] for k in ("pages_by_route", "repairs_applied")
                 if k in model["coverage"]},
    "evidence_first_record": json.loads(
        (OUT / "evidence.jsonl").read_text(encoding="utf-8").splitlines()[0]),
}
target = EX / "example_output.json"
target.write_text(json.dumps(excerpt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"wrote {target} ({target.stat().st_size} bytes)")
