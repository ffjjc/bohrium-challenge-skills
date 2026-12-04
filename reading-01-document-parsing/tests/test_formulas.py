"""Unit tests for script recovery, equation detection and the symbol table."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse.formulas import (annotate_scripts, build_symbol_table, detect_equations,  # noqa: E402
                               merge_equation_numbers)
from sciparse.layout import Block, Line  # noqa: E402
from sciparse.pdfio import Word  # noqa: E402


def w(text, x0, y0, x1, y1):
    return Word(text=text, x0=x0, y0=y0, x1=x1, y1=y1)


def block_of(words, page=1, kind="paragraph"):
    line = Line(words=words)
    return Block(id=f"p{page:02d}-b001", page=page, kind=kind, lines=[line], text=line.text)


class TestScripts(unittest.TestCase):
    def test_superscript_detected_by_geometry(self):
        words = [w("E", 100, 100, 108, 112), w("=", 112, 100, 120, 112),
                 w("mc", 124, 100, 140, 112), w("2", 140, 100, 145, 107)]
        html = annotate_scripts(block_of(words))
        self.assertIn("<sup>2</sup>", html)
        self.assertTrue(html.replace("<sup>", "").replace("</sup>", "").startswith("E = mc2"))

    def test_subscript_detected_by_geometry(self):
        words = [w("v", 100, 100, 106, 112), w("=", 108, 100, 116, 112),
                 w("v", 118, 100, 124, 112), w("0", 124, 105, 129, 112)]
        html = annotate_scripts(block_of(words))
        self.assertIn("<sub>0</sub>", html)

    def test_plain_text_untouched(self):
        words = [w("Hob", 50, 100, 70, 110), w("wear", 72, 100, 92, 110)]
        self.assertEqual(annotate_scripts(block_of(words)), "Hob wear")


class TestEquations(unittest.TestCase):
    def test_centered_equation_with_number(self):
        words = [w("E", 270, 100, 278, 112), w("=", 278, 100, 286, 112),
                 w("mc", 290, 100, 306, 112), w("2", 306, 100, 311, 107),
                 w("(1)", 520, 100, 540, 112)]
        b = block_of(words)
        eqs = detect_equations([b], body_center_x=297.0, page_width=595.0)
        self.assertEqual(len(eqs), 1)
        self.assertEqual(eqs[0]["number"], "(1)")
        self.assertEqual(b.kind, "equation")

    def test_two_digit_number(self):
        words = [w("x", 270, 100, 278, 112), w("=", 278, 100, 286, 112),
                 w("y", 290, 100, 298, 112), w("(12)", 520, 100, 545, 112)]
        eqs = detect_equations([block_of(words)], 297.0, 595.0)
        self.assertEqual(eqs[0]["number"], "(12)")

    def test_prose_is_not_an_equation(self):
        words = [w("the", 50, 100, 66, 110), w("value", 68, 100, 92, 110),
                 w("is", 94, 100, 102, 110)]
        self.assertEqual(detect_equations([block_of(words)], 297.0, 595.0), [])

    def test_number_block_merged_by_vertical_overlap(self):
        eq = block_of([w("F", 270, 100, 278, 112), w("=", 278, 100, 286, 112),
                       w("ma", 290, 100, 306, 112)])
        num = Block(id="p01-b002", page=1, kind="paragraph",
                    lines=[Line(words=[w("(3)", 520, 100, 540, 112)])], text="(3)")
        merged = merge_equation_numbers([eq, num], page_width=595.0)
        self.assertEqual(len(merged), 1)
        self.assertIn("(3)", merged[0].text)

    def test_symbol_table_reports_first_occurrence(self):
        words = [w("ρ", 270, 100, 278, 112), w("=", 278, 100, 286, 112),
                 w("m", 290, 100, 298, 112)]
        b = block_of(words)
        eqs = detect_equations([b], 297.0, 595.0)
        table = build_symbol_table([b], eqs)
        self.assertTrue(table)
        self.assertEqual(table[0]["symbol"], "ρ")
        self.assertEqual(table[0]["status"], "not_defined_in_text")

    def test_symbol_definition_found(self):
        body = block_of([w("where", 50, 200, 76, 210), w("ρ", 78, 200, 86, 210),
                         w("is", 88, 200, 96, 210), w("the", 98, 200, 110, 210),
                         w("density", 112, 200, 140, 210)])
        eq_words = [w("ρ", 270, 100, 278, 112), w("=", 278, 100, 286, 112),
                    w("m", 290, 100, 298, 112)]
        eq = block_of(eq_words)
        eqs = detect_equations([eq], 297.0, 595.0)
        table = build_symbol_table([body, eq], eqs)
        self.assertEqual(table[0]["meaning"], "the density")
        self.assertEqual(table[0]["status"], "defined")


if __name__ == "__main__":
    unittest.main(verbosity=2)
