"""Unit tests for layout reconstruction: lines, XY-cut order, text joining."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse.layout import Block, Line, join_fragments, make_lines  # noqa: E402
from sciparse.pdfio import Page, Word  # noqa: E402


def word(text: str, x0: float, y0: float, x1: float, y1: float) -> Word:
    return Word(text=text, x0=x0, y0=y0, x1=x1, y1=y1)


def col_words(x: float, ys, texts, width=220.0, h=9.0) -> list[Word]:
    """Words for one column: `texts` become the words of each line, spaced 5 pt."""
    out = []
    for line, y in zip(texts, ys):
        cx = x
        for token in line.split():
            w = 5.0 * max(1, len(token)) * 0.55
            out.append(word(token, cx, y, cx + w, y + h))
            cx += w + 2.5
    return out


class TestLines(unittest.TestCase):
    def test_groups_by_baseline_and_splits_on_gap(self):
        ws = [word("Alpha", 50, 100, 90, 110), word("beta", 95, 100, 130, 110),
              word("Right", 320, 101, 360, 111), word("column", 365, 101, 400, 111)]
        lines = make_lines(ws)
        self.assertEqual(len(lines), 2, "two columns must not fuse into one line")
        self.assertEqual([l.text for l in lines], ["Alpha beta", "Right column"])

    def test_y_order(self):
        ws = [word("second", 50, 130, 100, 140), word("first", 50, 100, 90, 110)]
        self.assertEqual([l.text for l in make_lines(ws)], ["first", "second"])


class TestJoin(unittest.TestCase):
    def test_hyphen_join(self):
        text, changes = join_fragments(["distribu-", "tion"])
        self.assertEqual(text, "distribution")
        self.assertTrue(any(c["kind"] == "hyphen_join" for c in changes))

    def test_hyphen_joins_lowercase_continuation(self):
        text, _ = join_fragments(["state-", "of-the-art"])
        self.assertEqual(text, "state-of-the-art")

    def test_hyphen_kept_before_uppercase(self):
        text, _ = join_fragments(["the USA-", "Europe axis"])
        self.assertEqual(text, "the USA- Europe axis")

    def test_cjk_no_space(self):
        text, _ = join_fragments(["滚齿", "机床"])
        self.assertEqual(text, "滚齿机床")

    def test_latin_space(self):
        text, _ = join_fragments(["hob", "wear"])
        self.assertEqual(text, "hob wear")


class TestXYCut(unittest.TestCase):
    def _page(self, words):
        p = Page(index=1, width=595, height=842, words=words)
        return p

    def test_two_column_flow_then_right_column(self):
        ws = []
        ws += col_words(50, [100, 112, 124, 136],
                        ["left col line one text", "left col line two text",
                         "left col line three here", "left col line four"])
        ws += col_words(320, [100, 112, 124],
                        ["right col line one", "right col line two", "right col line three"])
        from sciparse.layout import layout_page
        blocks, info = layout_page(self._page(ws))
        self.assertEqual(len(blocks), 2, [b.text for b in blocks])
        self.assertTrue(blocks[0].text.startswith("left col line one"))
        self.assertTrue(blocks[1].text.startswith("right col line one"))
        self.assertEqual(info["max_columns"], 2)

    def test_full_width_title_then_columns(self):
        ws = [word("A Wide Title Spanning Both Columns Here", 50, 60, 540, 78)]
        ws += col_words(50, [120, 132, 144],
                        ["left one text", "left two text", "left three text"])
        ws += col_words(320, [120, 132, 144],
                        ["right one text", "right two text", "right three text"])
        from sciparse.layout import layout_page
        blocks, _ = layout_page(self._page(ws))
        self.assertEqual(blocks[0].text.split()[0], "A")
        self.assertTrue(blocks[0].meta["spanning"])
        self.assertTrue(blocks[1].text.startswith("left one"))
        self.assertTrue(blocks[2].text.startswith("right one"))

    def test_figure_between_columns_keeps_order(self):
        ws = col_words(50, [100, 112], ["left one text", "left two text"])
        ws += col_words(320, [100, 112], ["right one text", "right two text"])
        ws += [word("Figure caption across the whole measure", 50, 200, 410, 210)]
        ws += col_words(50, [300, 312], ["left three text", "left four text"])
        ws += col_words(320, [300, 312], ["right three text", "right four text"])
        from sciparse.layout import layout_page
        blocks, _ = layout_page(self._page(ws))
        texts = [b.text for b in blocks]
        self.assertEqual(len(texts), 5, texts)
        self.assertTrue(texts[0].startswith("left one"))
        self.assertTrue(texts[1].startswith("right one"))
        self.assertIn("Figure caption", texts[2])
        self.assertTrue(texts[3].startswith("left three"))
        self.assertTrue(texts[4].startswith("right three"))

    def test_equation_number_strip_is_not_a_column(self):
        ws = col_words(200, [100, 140], ["E = mc2", "F = ma"], width=60)
        ws += [word("(1)", 520, 100, 540, 110), word("(2)", 520, 140, 540, 150)]
        from sciparse.layout import layout_page
        blocks, info = layout_page(self._page(ws))
        self.assertEqual(info["max_columns"], 1,
                         "a narrow strip of numbers must not be read as a column")


class TestMarginalBand(unittest.TestCase):
    def test_marginal_detection(self):
        from sciparse.layout import _marginal
        body = [Line(words=col_words(50, [100 + i * 12], ["alpha beta gamma delta"]))
                for i in range(8)]
        nums = [Line(words=[word("(%d)" % i, 520, 100 + i * 12, 540, 110 + i * 12)])
                for i in range(8)]
        self.assertTrue(_marginal(body, nums))
        self.assertFalse(_marginal(body, body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
