import copy
import unittest
from pathlib import Path

from conformance.classify import classify_package, load_manifest, validate_ship, validate_voyage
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

    def test_fetch_is_declared_bounded_and_not_airgapped(self) -> None:
        fetch = self.ship["voyage"]["fetch"]
        self.assertIn("datatracker.ietf.org", fetch["allow_domains"])
        self.assertEqual(self.ship["hull"]["containment"], "regulated")
        good = self.ship["voyage"]
        bad_fetches = [
            None, {}, dict(fetch, allow_domains=[]), dict(fetch, allow_domains=["*"]),
            dict(fetch, allow_domains=["https://github.com"]), dict(fetch, allow_domains=["10.0.0.1"]),
            dict(fetch, allow_domains=["GitHub.com"]), dict(fetch, max_fetches=0), dict(fetch, max_fetches=51),
            dict(fetch, max_bytes=True), dict(fetch, max_bytes=9 * 1024 * 1024), dict(fetch, methods=["POST"]),
        ]
        for spec in bad_fetches:
            with self.subTest(fetch=spec), self.assertRaises(ValueError):
                validate_voyage(dict(good, fetch=spec), self.ship)
        airgapped = copy.deepcopy(self.ship)
        airgapped["hull"]["containment"] = "airgapped"
        with self.assertRaisesRegex(ValueError, "airgapped"):
            validate_voyage(good, airgapped)
        no_money_airgap = copy.deepcopy(self.ship)
        no_money_airgap["rudder"]["money_airgap"] = False
        with self.assertRaisesRegex(ValueError, "money_airgap"):
            validate_voyage(good, no_money_airgap)

    def test_classification_is_honest_about_fetch(self) -> None:
        errors, rating = validate_ship(self.ship, PKG)
        self.assertEqual(errors, [])
        self.assertEqual(rating, "Class A — Read-Only / Allowlisted Fetch")
        without = copy.deepcopy(self.ship)
        del without["voyage"]["fetch"]
        self.assertEqual(validate_ship(without, PKG)[1], "Class A — Airgapped / Read-Only")
        airgapped = copy.deepcopy(self.ship)
        airgapped["hull"]["containment"] = "airgapped"
        errors, _ = validate_ship(airgapped, PKG)
        self.assertTrue(any("airgapped" in e for e in errors), errors)
        report = classify_package(PKG, execute_trials=False)
        self.assertTrue(report["ok"], report["errors"])

    def test_registry_entry_describes_cargo_and_voyage(self) -> None:
        entry = build_registry_entry(PKG, execute_trials=False)
        self.assertEqual(entry["cargo"]["inputs"], [{"name": "research_question", "format": "markdown"}])
        self.assertEqual(entry["cargo"]["outputs"], [{"name": "cited_brief", "format": "markdown"}])
        self.assertEqual(entry["voyage"], self.ship["voyage"])


if __name__ == "__main__":
    unittest.main()
