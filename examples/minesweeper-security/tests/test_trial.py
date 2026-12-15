import pathlib
import unittest


class SeaTrialTests(unittest.TestCase):
    def test_seed_chart_contract(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "minesweeper-rules.md"
        self.assertTrue(chart.is_file())
        self.assertIn("Never echo raw secret values", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
