"""Unit tests for consistency auditing and repairs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse.consistency import (find_duplicates, join_letter_spaced, normalize_fullwidth,  # noqa: E402
                                  order_conflicts, quality_score, repair_blocks, text_agreement)
from sciparse.layout import Block, Line  # noqa: E402
from sciparse.pdfio import Page, Word  # noqa: E402


def block(bid, text, x0=50, y0=100, x1=200, y1=110):
    words = [Word(text=t, x0=x0, y0=y0, x1=x0 + 20, y1=y1) for t in text.split()]
    line = Line(words=words)
    return Block(id=bid, page=1, kind="paragraph", lines=[line], text=text)


class TestLetterSpacing(unittest.TestCase):
    def test_joins_long_spaced_run(self):
        out, changes = join_letter_spaced("E x p e r i m e n t a l conditions")
        self.assertEqual(out, "Experimental conditions")
        self.assertTrue(changes)

    def test_leaves_short_runs(self):
        out, _ = join_letter_spaced("o f h o b wear")
        self.assertEqual(out, "o f h o b wear")


class TestFullwidth(unittest.TestCase):
    def test_ascii_alphanumerics_converted(self):
        out, changes = normalize_fullwidth("ＭＥＣＨＡＮＩＣＡＬ ２０２４")
        self.assertEqual(out, "MECHANICAL 2024")
        self.assertTrue(changes)

    def test_cjk_punctuation_preserved(self):
        out, _ = normalize_fullwidth("滚齿，机床。")
        self.assertEqual(out, "滚齿，机床。")


class TestDuplicates(unittest.TestCase):
    def test_same_text_same_place_is_duplicate(self):
        a = block("a", "this is a repeated sentence that is long enough to matter")
        b = block("b", "this is a repeated sentence that is long enough to matter")
        self.assertEqual(find_duplicates([a, b]), [("a", "b")])

    def test_same_text_far_apart_is_not(self):
        a = block("a", "this is a repeated sentence that is long enough to matter")
        b = block("b", "this is a repeated sentence that is long enough to matter", y0=400, y1=410)
        self.assertEqual(find_duplicates([a, b]), [])

    def test_repair_drops_duplicate_and_records(self):
        a = block("a", "a sentence that is long enough to be treated as a duplicate block")
        b = block("b", "a sentence that is long enough to be treated as a duplicate block")
        kept, changes = repair_blocks([a, b])
        self.assertEqual(len(kept), 1)
        self.assertEqual(changes[0]["kind"], "drop_duplicate")


class TestOrder(unittest.TestCase):
    def test_detects_upward_jump_in_same_column(self):
        a = block("a", "first block", y0=300, y1=310)
        b = block("b", "second block", y0=100, y1=110)
        self.assertEqual(len(order_conflicts([a, b])), 1)

    def test_no_conflict_when_descending(self):
        a = block("a", "first block", y0=100, y1=110)
        b = block("b", "second block", y0=300, y1=310)
        self.assertEqual(order_conflicts([a, b]), [])


class TestAgreement(unittest.TestCase):
    def test_identical_text(self):
        res = text_agreement("hob wear measurement", "hob wear measurement")
        self.assertEqual(res["ratio"], 1.0)

    def test_missing_tokens_reported(self):
        res = text_agreement("hob wear", "hob wear measurement system")
        self.assertIn("measurement", res["missing_tokens"])


class TestQuality(unittest.TestCase):
    def test_score_in_range_and_explainable(self):
        audits = [{"agreement": {"ratio": 0.95, "content_ratio": 0.95}, "duplicates": [],
                   "order_conflicts": [], "unreadable_ratio": 0.0, "evidence_ratio": 1.0,
                   "page": 1, "route": "text"}]
        q = quality_score(audits, {"blocks": 10})
        self.assertGreater(q["score"], 0.9)
        self.assertEqual(set(q["components"]),
                         {"text_agreement", "evidence_validity", "duplicate_penalty",
                          "order_penalty", "unreadable_penalty"})

    def test_low_agreement_lowers_score(self):
        audits = [{"agreement": {"ratio": 0.2, "content_ratio": 0.2},
                   "duplicates": [("a", "b")] * 3,
                   "order_conflicts": [{"kind": "order_inversion"}] * 3,
                   "unreadable_ratio": 0.2, "evidence_ratio": 0.5, "page": 1, "route": "text"}]
        q = quality_score(audits, {"blocks": 5})
        self.assertLess(q["score"], 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
