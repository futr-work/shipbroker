import pathlib
import unittest


class ReeferSeaTrialTests(unittest.TestCase):
    def test_rubric_enforces_quarantine(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "qualification-rubric.md"
        self.assertTrue(chart.is_file())
        self.assertIn("quarantine", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
