"""Integration tests: run the CLI on real PDF fixtures and check the artefacts.

The synthetic fixtures live outside the skill bundle, so these tests skip
themselves when the fixtures are not present (a bare skill install, for example).
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
FIXTURES = SKILL.parent / "benchmarks" / "cases" / "synthetic"
HAVE_FIXTURES = (FIXTURES / "S2.pdf").exists() or (FIXTURES / "S6.pdf").exists()

sys.path.insert(0, str(SKILL))

from sciparse.contract import bind  # noqa: E402
from sciparse.pdfio import cleanup, scratch_dir  # noqa: E402


def run_cli(*args, cwd=None):
    return subprocess.run([sys.executable, str(SKILL / "sci_parse.py"), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=cwd)


@unittest.skipUnless(HAVE_FIXTURES, "synthetic fixtures are not bundled with the skill")
class TestTwoColumn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = scratch_dir("sciparse-it-")
        cls.out = Path(cls.tmp) / "S2"
        cls.proc = run_cli(str(FIXTURES / "S2.pdf"), "--out", str(cls.out), "--quiet")
        cls.result = json.loads((cls.out / "result.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cleanup(Path(cls.tmp))

    def test_exit_code_and_status(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertEqual(self.result["status"], "complete")

    def test_reading_order_follows_columns(self):
        blocks = [b for b in self.result["blocks"] if b["type"] == "paragraph"]
        xs = [b["bbox"][0] for b in blocks]
        left = [x for x in xs if x < 300]
        right = [x for x in xs if x >= 300]
        self.assertTrue(len(left) >= 2 and len(right) >= 2, xs)
        first_right = xs.index(right[0])
        self.assertTrue(all(x < 300 for x in xs[:first_right]),
                        f"left column must finish before the right column starts: {xs}")
        self.assertTrue(all(x >= 300 for x in xs[first_right:]), xs)

    def test_artefacts_exist(self):
        for name in ("result.json", "document.md", "document.html", "evidence.jsonl",
                     "coverage.json", "self_check.json", "run_manifest.json"):
            self.assertTrue((self.out / name).exists(), name)

    def test_evidence_matches_result_blocks(self):
        lines = (self.out / "evidence.jsonl").read_text(encoding="utf-8").strip().splitlines()
        records = [json.loads(l) for l in lines]
        self.assertEqual(len(records), len(self.result["blocks"]))
        for rec in records:
            self.assertIn("bbox", rec)
            self.assertEqual(len(rec["bbox"]), 4)
            self.assertEqual(rec["coordinate_system"], "pdf_points_top_left")
            self.assertIn("char_offset", rec)

    def test_quality_and_manifest(self):
        self.assertGreater(self.result["quality"]["score"], 0.5)
        manifest = json.loads((self.out / "run_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["model_requests"], 0)
        self.assertGreater(manifest["wall_ms"], 0)


@unittest.skipUnless((FIXTURES / "S6.pdf").exists(), "S6 fixture missing")
class TestTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = scratch_dir("sciparse-it-")
        cls.out = Path(cls.tmp) / "S6"
        cls.proc = run_cli(str(FIXTURES / "S6.pdf"), "--out", str(cls.out), "--quiet")
        cls.result = json.loads((cls.out / "result.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cleanup(Path(cls.tmp))

    def test_two_tables_found(self):
        self.assertEqual(len(self.result["tables"]), 2, self.proc.stderr)

    def test_ruled_grid_shape_and_span(self):
        ruled = [t for t in self.result["tables"] if t["method"] == "ruled"][0]
        self.assertEqual((ruled["rows"], ruled["cols"]), (4, 3))
        header = [c for c in ruled["cells"] if c["r"] == 0]
        self.assertEqual(sum(c["colspan"] for c in header), 3)
        self.assertEqual(header[0]["text"], "Dataset")

    def test_borderless_booktabs(self):
        sepd = [t for t in self.result["tables"] if t["method"] == "rule-separated"][0]
        self.assertEqual((sepd["rows"], sepd["cols"]), (5, 4))
        cells = {(c["r"], c["c"]): c["text"] for c in sepd["cells"]}
        self.assertEqual(cells[(0, 1)], "Precision")
        self.assertEqual(cells[(4, 1)], "0.93")

    def test_table_block_replaces_rows(self):
        table_blocks = [b for b in self.result["blocks"] if b["type"] == "table"]
        self.assertEqual(len(table_blocks), 2)
        for tb in table_blocks:
            self.assertIn("table_id", tb)


class TestContractBinding(unittest.TestCase):
    def test_case_file_drives_output(self):
        tmp = scratch_dir("sciparse-case-")
        try:
            case = Path(tmp) / "case.json"
            case.write_text(json.dumps({
                "case_id": "demo-001",
                "output_contract": {"title": "string", "tables": "array", "pages": "int"},
            }), encoding="utf-8")
            self.assertTrue(case.exists())
            model = {"title": "T", "tables": [{"id": "T1"}], "pages": 3, "_pages": [1, 2, 3]}
            bound, cov = bind(model, ["title", "tables", "pages"], "demo-001")
            self.assertEqual(bound["case_id"], "demo-001")
            self.assertEqual(bound["pages"], 3)
            self.assertEqual(cov["ratio"], 1.0)
        finally:
            cleanup(Path(tmp))

    def test_missing_input_returns_nonzero(self):
        proc = run_cli("does-not-exist.pdf", "--out", "unused")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("input not found", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
