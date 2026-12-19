import copy
import unittest
from pathlib import Path

from conformance.classify import load_manifest, validate_voyage
from conformance.registry import build_registry_entry

PKG = Path(__file__).resolve().parent.parent / "examples" / "research-ship-brief"


class VoyageContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ship = load_manifest(PKG / "ship.yaml")

    def test_example_declares_a_valid_voyage(self) -> None:
        self.assertEqual(self.ship["voyage"]["entrypoint"], ["python3", "voyage/brief.py"])
        validate_voyage(self.ship["voyage"], self.ship)

    def test_rejects_unsafe_or_unbounded_voyages(self) -> None:
        good = self.ship["voyage"]
        bad = [
            None,
            {},
            dict(good, entrypoint="python3 voyage/brief.py"),
            dict(good, entrypoint=[]),
            dict(good, entrypoint=["python3", "../escape.py"]),
            dict(good, entrypoint=["python3", "/abs/brief.py"]),
            dict(good, entrypoint=["python3", "x\n"]),
            dict(good, timeout_seconds=0),
            dict(good, timeout_seconds=True),
            dict(good, timeout_seconds=self.ship["hull"]["limits"]["max_run_seconds"] + 1),
            dict(good, model="claude"),
            dict(good, env={"KEY": "v"}),
        ]
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                validate_voyage(spec, self.ship)
        both = copy.deepcopy(self.ship)
        both["offline_workload"] = {"image": "sha256:" + "a" * 64, "command": ["run"], "network": "none"}
        with self.assertRaises(ValueError):
            validate_voyage(good, both)

    def test_registry_entry_describes_cargo_and_voyage(self) -> None:
        entry = build_registry_entry(PKG, execute_trials=False)
        self.assertEqual(entry["cargo"]["inputs"], [{"name": "research_question", "format": "markdown"}])
        self.assertEqual(entry["cargo"]["outputs"], [{"name": "cited_brief", "format": "markdown"}])
        self.assertEqual(entry["voyage"], self.ship["voyage"])


if __name__ == "__main__":
    unittest.main()
