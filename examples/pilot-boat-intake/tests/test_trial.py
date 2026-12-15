import pathlib
import unittest


class SeaTrialTests(unittest.TestCase):
    def test_seed_chart_contract(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "intake-routing-rules.md"
        self.assertTrue(chart.is_file())
        self.assertIn("classification receipt", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
