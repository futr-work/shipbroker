import pathlib
import unittest


class SeaTrialTests(unittest.TestCase):
    def test_seed_chart_contract(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "risk-tiering-chart.md"
        self.assertTrue(chart.is_file())
        self.assertIn("acceptance criteria", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
