import pathlib
import unittest


class TugboatSeaTrialTests(unittest.TestCase):
    def test_seed_chart_present(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "ci-triage-checklist.md"
        self.assertTrue(chart.is_file())
        self.assertIn("cross-family audit", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
