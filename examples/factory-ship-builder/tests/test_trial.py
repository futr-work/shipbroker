import pathlib
import unittest


class SeaTrialTests(unittest.TestCase):
    def test_seed_chart_contract(self) -> None:
        chart = pathlib.Path(__file__).resolve().parent.parent / "charts" / "builder-contract.md"
        self.assertTrue(chart.is_file())
        self.assertIn("isolated git worktree", chart.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
