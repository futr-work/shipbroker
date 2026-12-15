import pathlib
import unittest

CHART = pathlib.Path(__file__).resolve().parent.parent / "charts" / "provisioning-gates.md"


class SeaTrialTests(unittest.TestCase):
    def test_seed_chart_encodes_every_gate(self) -> None:
        text = CHART.read_text(encoding="utf-8")
        for gate in ("Plan first", "One identity per host", "Least privilege", "Restricted transport",
                     "Secrets on stdin only", "Readback before success", "Idempotent and reversible"):
            with self.subTest(gate=gate):
                self.assertIn(gate, text)

    def test_chart_names_no_concrete_infrastructure(self) -> None:
        import re
        text = CHART.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text), "chart must not carry IP addresses")


if __name__ == "__main__":
    unittest.main()
