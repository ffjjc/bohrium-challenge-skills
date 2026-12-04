"""Tests for the evidence-closure layer: ink audit, routing, gate, review queue."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse import closure  # noqa: E402
from sciparse.layout import Block, Line  # noqa: E402
from sciparse.pdfio import Page, Word  # noqa: E402


def blank_page(size=(600, 800)) -> np.ndarray:
    return np.full(size, 255, dtype=np.uint8)


def paint(img, x0, y0, x1, y1, value=0):
    img[y0:y1, x0:x1] = value
    return img


def block(bbox, text="text", kind="paragraph", bid="b1") -> Block:
    """A block whose geometry is exactly `bbox` (Block.bbox derives from words)."""
    x0, y0, x1, y1 = bbox
    word = Word(text=text, x0=x0, y0=y0, x1=x1, y1=y1)
    return Block(id=bid, page=1, kind=kind, lines=[Line(words=[word])], text=text)


class TestInkAudit(unittest.TestCase):
    def setUp(self):
        self.page = Page(index=1, width=595, height=842)

    def test_full_coverage_when_block_covers_the_ink(self):
        img = paint(blank_page(), 100, 100, 200, 140)
        blk = block([0, 0, 595, 842])          # the whole page is claimed
        audit = closure.audit_ink(img, 72, self.page, [blk])
        self.assertTrue(audit["available"])
        self.assertAlmostEqual(audit["covered_ratio"], 1.0, places=3)
        self.assertEqual(audit["uncovered_regions"], [])

    def test_uncovered_ink_becomes_a_region(self):
        img = paint(blank_page(), 100, 100, 300, 160)   # 200 x 60 px of ink
        blk = block([0, 0, 90, 90])                     # claims only the top-left
        audit = closure.audit_ink(img, 72, self.page, [blk])
        self.assertLess(audit["covered_ratio"], 0.2)
        self.assertTrue(audit["uncovered_regions"])
        x0, y0, x1, y1 = audit["uncovered_regions"][0]["bbox_pt"]
        self.assertAlmostEqual(x0, 100, delta=8)
        self.assertAlmostEqual(y0, 100, delta=8)
        self.assertAlmostEqual(x1, 300, delta=8)
        self.assertAlmostEqual(y1, 160, delta=8)

    def test_specks_are_ignored(self):
        img = paint(blank_page(), 100, 100, 106, 106)   # one 6x6 cell
        audit = closure.audit_ink(img, 72, self.page, [])
        self.assertEqual(audit["uncovered_regions"], [])

    def test_extra_rects_cover_a_ruled_table(self):
        img = paint(blank_page(), 100, 300, 400, 304)   # a long horizontal rule
        audit = closure.audit_ink(img, 72, self.page, [], extra_rects=[[90, 290, 410, 314]])
        self.assertAlmostEqual(audit["covered_ratio"], 1.0, places=3)

    def test_blank_page_is_not_a_failure(self):
        audit = closure.audit_ink(blank_page(), 72, self.page, [])
        self.assertIsNone(audit["covered_ratio"])
        self.assertEqual(audit["uncovered_regions"], [])


class TestRouting(unittest.TestCase):
    def test_no_words(self):
        page = Page(index=1, width=595, height=842)
        self.assertEqual(closure.classify_route(page, [])["route"], "no_text_layer")

    def test_side_by_side_blocks_are_two_column(self):
        page = Page(index=1, width=595, height=842,
                    words=[Word("a", 50, 100, 60, 110), Word("b", 320, 100, 330, 110)])
        blocks = []
        for i in range(4):
            b1 = block([50, 100 + 20 * i, 290, 110 + 20 * i], text="left column line " + "x" * 20)
            b2 = block([320, 100 + 20 * i, 550, 110 + 20 * i], text="right column line " + "y" * 20)
            blocks += [b1, b2]
        self.assertEqual(closure.classify_route(page, blocks)["route"], "two_column")

    def test_short_labels_are_a_form(self):
        page = Page(index=1, width=595, height=842, words=[Word("a", 50, 100, 60, 110)])
        blocks = [block([50, 100 + 18 * i, 200, 110 + 18 * i], text=f"label {i}", bid=f"b{i}")
                  for i in range(8)]
        self.assertEqual(closure.classify_route(page, blocks)["route"], "form_kv")


class TestGate(unittest.TestCase):
    def audit(self, page, content=0.95, evidence=1.0, comparable=True):
        return {"page": page,
                "agreement": {"content_ratio": content, "comparable": comparable},
                "evidence_ratio": evidence}

    def test_pass(self):
        doc = {"title": "A title", "sections": [{"level": 1}, {"level": 2}]}
        gate = closure.run_gate(doc, [Page(1, 595, 842)], {}, [self.audit(1)], {}, [])
        self.assertEqual(gate["verdict"], "pass")
        self.assertEqual(gate["failed"], 0)

    def test_unbound_evidence_is_a_hard_failure(self):
        doc = {"title": "A title", "sections": []}
        gate = closure.run_gate(doc, [Page(1, 595, 842)], {}, [self.audit(1, evidence=0.5)], {}, [])
        self.assertEqual(gate["verdict"], "fail")
        self.assertIn("evidence_validity", gate["failed_ids"])

    def test_single_page_loss_is_caught_by_the_floor(self):
        doc = {"title": "A title", "sections": []}
        audits = [self.audit(1, content=0.90), self.audit(2, content=0.10)]
        gate = closure.run_gate(doc, [Page(1, 595, 842)], {}, audits, {}, [])
        self.assertIn("page_content_floor", gate["failed_ids"])

    def test_non_comparable_pages_are_excluded(self):
        doc = {"title": "A title", "sections": []}
        audits = [self.audit(1, content=0.95), self.audit(2, content=0.05, comparable=False)]
        gate = closure.run_gate(doc, [Page(1, 595, 842)], {}, audits, {}, [])
        self.assertEqual(gate["failed"], 0)

    def test_missing_title_is_soft(self):
        doc = {"title": "", "sections": []}
        gate = closure.run_gate(doc, [Page(1, 595, 842)], {}, [self.audit(1)], {}, [])
        self.assertEqual(gate["verdict"], "degraded")
        self.assertEqual(gate["failed"], 0)
        self.assertIn("title_present", gate["soft_failed_ids"])


class TestReviewQueue(unittest.TestCase):
    def test_failed_check_and_region_produce_items(self):
        gate = {"checks": [{"id": "title_present", "status": "fail", "value": False,
                            "threshold": "non-empty", "detail": "no title"}]}
        ink = {1: {"covered_ratio": 0.5,
                   "uncovered_regions": [{"cells": 100, "bbox_pt": [0, 0, 10, 10],
                                          "size_pt": [10, 10]}]}}
        q = closure.build_review_queue(gate, {1: {"route": "single_column"}}, ink, {})
        kinds = {i["kind"] for i in q["items"]}
        self.assertIn("gate:title_present", kinds)
        self.assertIn("uncovered_ink", kinds)
        self.assertEqual(q["count"], len(q["items"]))

    def test_empty_queue(self):
        q = closure.build_review_queue({"checks": []}, {}, {}, {})
        self.assertEqual(q["count"], 0)


if __name__ == "__main__":
    unittest.main()
