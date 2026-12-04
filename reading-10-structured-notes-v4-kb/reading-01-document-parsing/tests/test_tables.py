"""Unit tests for table reconstruction: clustering, grid cells, spans, parts."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sciparse.pdfio import Word  # noqa: E402
from sciparse.tables import (Table, _cells_from_grid, _cluster_1d, _covers,  # noqa: E402
                             _text_columns, _text_row_bounds, block_text_for, table_regions)


def w(text, x0, y0, x1, y1, h=9.0):
    return Word(text=text, x0=x0, y0=y0, x1=x1, y1=y0 + h)


class TestCluster(unittest.TestCase):
    def test_merges_nearby_values(self):
        self.assertEqual(_cluster_1d([10.0, 10.4, 50.0], tol=1.5), [10.2, 50.0])

    def test_empty(self):
        self.assertEqual(_cluster_1d([]), [])


class TestCovers(unittest.TestCase):
    def test_rule_covering_most_of_the_span(self):
        lines = [(y, 50.0, 200.0, 1.0) for y in (100.0,)]
        self.assertTrue(_covers(lines, 100.0, 60.0, 190.0, "h"))

    def test_short_rule_does_not_cover(self):
        lines = [(100.0, 50.0, 90.0, 1.0)]
        self.assertFalse(_covers(lines, 100.0, 60.0, 190.0, "h"))


class TestCells(unittest.TestCase):
    def test_plain_grid(self):
        xs = [50.0, 150.0, 250.0]
        ys = [100.0, 120.0, 140.0]
        words = [w("a", 55, 102, 65, 111), w("b", 155, 102, 165, 111),
                 w("c", 55, 122, 65, 131), w("d", 155, 122, 165, 131)]
        cells = _cells_from_grid(words, xs, ys, [], [], allow_merge=False)
        self.assertEqual(len(cells), 4)
        self.assertEqual({(c["r"], c["c"]): c["text"] for c in cells},
                         {(0, 0): "a", (0, 1): "b", (1, 0): "c", (1, 1): "d"})

    def test_missing_vertical_border_merges_header(self):
        xs = [50.0, 150.0, 250.0]
        ys = [100.0, 120.0, 140.0]
        words = [w("Header", 55, 102, 95, 111),
                 w("a", 55, 122, 65, 131), w("b", 155, 122, 165, 131),
                 w("c", 55, 142, 65, 151), w("d", 155, 142, 165, 151)]
        # vertical rules exist only for the lower two rows, so the header cell
        # spans both columns
        v = [(150.0, 120.0, 140.0, 1.0), (50.0, 100.0, 140.0, 1.0), (250.0, 100.0, 140.0, 1.0)]
        h = [(y, 50.0, 250.0, 1.0) for y in (100.0, 120.0, 140.0)]
        cells = _cells_from_grid(words, xs, ys, h, v, allow_merge=True)
        header = [c for c in cells if c["r"] == 0]
        self.assertEqual(len(header), 1)
        self.assertEqual(header[0]["colspan"], 2)
        self.assertEqual(header[0]["text"], "Header")

    def test_multiline_cell_joins_with_space(self):
        xs = [50.0, 150.0]
        ys = [100.0, 120.0]
        words = [w("alpha", 55, 102, 80, 111), w("beta", 82, 102, 105, 111)]
        cells = _cells_from_grid(words, xs, ys, [], [], allow_merge=False)
        self.assertEqual(len(cells), 1)
        self.assertEqual(cells[0]["text"], "alpha beta")


class TestTextRows(unittest.TestCase):
    def test_rows_from_baselines_with_rule_snap(self):
        lines = [[w("Header", 55, 100, 100, 109)], [w("r1", 55, 130, 70, 139)],
                 [w("r2", 55, 150, 70, 159)]]
        bounds = _text_row_bounds(lines, [50, 95, 250, 170], rules=[124.0])
        self.assertEqual(len(bounds), 4)
        self.assertAlmostEqual(bounds[1], 124.0)  # a rule between rows pins the boundary


class TestTextColumns(unittest.TestCase):
    def test_cell_groups_not_word_edges(self):
        lines = [[w("Model", 55, 100, 90, 109), w("Precision", 200, 100, 250, 109)],
                 [w("Baseline", 55, 120, 100, 129), w("0.81", 210, 120, 235, 129)]]
        cols = _text_columns(lines, [50, 60, 260, 140])
        self.assertEqual(len(cols), 2, cols)


class TestParts(unittest.TestCase):
    def test_regions_and_text(self):
        t = Table(id="T1", page=1, bbox=[50, 100, 250, 140],
                  cells=[{"r": 0, "c": 0, "rowspan": 1, "colspan": 1, "text": "a"},
                         {"r": 0, "c": 1, "rowspan": 1, "colspan": 1, "text": "b"},
                         {"r": 1, "c": 0, "rowspan": 1, "colspan": 1, "text": "c"},
                         {"r": 1, "c": 1, "rowspan": 1, "colspan": 1, "text": "d"}])
        self.assertEqual(table_regions(t), [(1, [50, 100, 250, 140], 0, 1)])
        self.assertEqual(block_text_for(t, 0, 0), "a b")
        self.assertEqual(block_text_for(t, 0, 1), "a b c d")

    def test_continued_table_parts(self):
        t = Table(id="T1", page=1, bbox=[50, 100, 250, 140], continued=True,
                  cells=[{"r": 0, "c": 0, "rowspan": 1, "colspan": 1, "text": "a"},
                         {"r": 4, "c": 0, "rowspan": 1, "colspan": 1, "text": "e"}],
                  parts=[{"page": 1, "bbox": [50, 100, 250, 140], "rows": 4, "row_offset": 0},
                         {"page": 2, "bbox": [50, 80, 250, 120], "rows": 1, "row_offset": 4}])
        regions = table_regions(t)
        self.assertEqual(len(regions), 2)
        self.assertEqual(regions[1][0], 2)
        self.assertEqual(regions[1][2], 4)
        self.assertEqual(block_text_for(t, 4, 4), "e")


if __name__ == "__main__":
    unittest.main(verbosity=2)
