"""Unit tests for output-contract adaptation and evidence records."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse.contract import bind, contract_fields, find_contract, resolve  # noqa: E402
from sciparse.evidence import (block_evidence, detect_language, normalize_glyphs,  # noqa: E402
                               page_text_and_offsets, verify_block)
from sciparse.layout import Block, Line  # noqa: E402
from sciparse.pdfio import Page, Word  # noqa: E402


class TestContractDiscovery(unittest.TestCase):
    def test_finds_nested_contract(self):
        case = {"case_id": "c-1", "input": {"pdf": "x.pdf"},
                "task": {"output_contract": {"title": "str", "blocks": "list"}}}
        path, value = find_contract(case)
        self.assertEqual(path, "task.output_contract")
        self.assertEqual(sorted(contract_fields(value)), ["blocks", "title"])

    def test_camel_case_key(self):
        case = {"outputContract": ["pages", "tables"]}
        _path, value = find_contract(case)
        self.assertEqual(contract_fields(value), ["pages", "tables"])

    def test_json_schema_properties(self):
        value = {"type": "object", "properties": {"title": {"type": "string"},
                                                  "sections": {"type": "array"}}}
        self.assertEqual(contract_fields(value), ["title", "sections"])

    def test_list_of_dicts(self):
        value = [{"name": "blocks"}, {"field": "tables"}]
        self.assertEqual(contract_fields(value), ["blocks", "tables"])

    def test_free_text_contract(self):
        self.assertIn("tables", contract_fields("return an object with title, blocks and tables"))

    def test_missing_contract(self):
        self.assertEqual(find_contract({"input": {}}), ("", None))


class TestResolve(unittest.TestCase):
    def setUp(self):
        self.model = {"blocks": [1, 2], "tables": [{"id": "T1"}], "title": "T",
                      "pages": 3, "_pages": [1, 2, 3], "text": "body"}

    def test_exact(self):
        value, method, conf = resolve("title", self.model)
        self.assertEqual((value, method), ("T", "exact"))
        self.assertEqual(conf, 1.0)

    def test_alias(self):
        value, method, _ = resolve("text_blocks", self.model)
        self.assertEqual(value, [1, 2])
        self.assertTrue(method.startswith("alias"))

    def test_normalized(self):
        value, method, _ = resolve("Block_S", {"Blocks": [1]})
        self.assertEqual(method, "normalized")
        self.assertEqual(value, [1])

    def test_unbound(self):
        value, method, conf = resolve("completely_unknown_field", self.model)
        self.assertIsNone(value)
        self.assertEqual((method, conf), ("unbound", 0.0))

    def test_not_available_is_explicit(self):
        bound, cov = bind(self.model, ["title", "mystery"], "case-9")
        self.assertEqual(bound["title"], "T")
        self.assertEqual(bound["mystery"]["status"], "not_available")
        self.assertEqual(bound["case_id"], "case-9")
        self.assertEqual(cov["ratio"], round(2 / 3, 4))


class TestEvidence(unittest.TestCase):
    def _block(self):
        ws = [Word(text="Hello", x0=50, y0=100, x1=80, y1=110),
              Word(text="world", x0=82, y0=100, x1=110, y1=110)]
        line = Line(words=ws)
        return Block(id="p01-b001", page=1, kind="paragraph", lines=[line], text=line.text)

    def test_verify_ok(self):
        page = Page(index=1, width=595, height=842, words=list(self._block().words))
        self.assertTrue(verify_block(self._block(), page)["ok"])

    def test_verify_detects_word_not_on_page(self):
        b = self._block()
        page = Page(index=1, width=595, height=842, words=list(b.words))
        b.lines[0].words.append(Word(text="fabricated", x0=50, y0=300, x1=90, y1=310))
        result = verify_block(b, page)
        self.assertFalse(result["ok"])
        self.assertEqual(result["unaccounted"], 1)

    def test_verify_detects_off_page_box(self):
        b = self._block()
        b.lines[0].words[0].x1 = 900
        page = Page(index=1, width=595, height=842, words=list(b.words))
        self.assertFalse(verify_block(b, page)["ok"])

    def test_offsets(self):
        b1, b2 = self._block(), self._block()
        b2.id = "p01-b002"
        text, offsets = page_text_and_offsets([b1, b2])
        self.assertEqual(offsets["p01-b001"][0], 0)
        self.assertEqual(offsets["p01-b002"][0], len(b1.text) + 1)
        self.assertEqual(offsets["p01-b002"][1], 2)

    def test_px_bbox_scaling(self):
        rec = block_evidence(self._block(), Page(index=1, width=595, height=842), 144, 0, [0, 1])
        self.assertAlmostEqual(rec["px_bbox"][0], 100.0, places=1)

    def test_ligature(self):
        text, changes = normalize_glyphs("e\ufb03cient")
        self.assertEqual(text, "efficient")
        self.assertTrue(changes)

    def test_language(self):
        self.assertEqual(detect_language("hello world"), "en")
        self.assertEqual(detect_language("滚齿机床热误差补偿"), "zh")


if __name__ == "__main__":
    unittest.main(verbosity=2)
