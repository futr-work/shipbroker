import pathlib
import unittest


class CreativeCatamaranSeaTrialTests(unittest.TestCase):
    def test_brand_chart_requires_human_signoff(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "brand-voice-guardrails.md"
        self.assertTrue(chart.is_file())
        self.assertIn("captain sign-off", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
