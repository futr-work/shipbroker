import json
import shutil
import tempfile
import unittest
from pathlib import Path

from conformance.classify import classify_package, load_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"


class ShipbrokerClassificationTests(unittest.TestCase):
    def test_all_12_standard_ships_pass_with_sea_trials(self) -> None:
        expected = {
            "pilot-boat-intake": "Class B — Human-Gated Write",
            "survey-vessel-telemetry": "Class A — Airgapped / Read-Only",
            "research-ship-brief": "Class A — Read-Only / Allowlisted Fetch",
            "weather-ship-planner": "Class B — Human-Gated Write",
            "factory-ship-builder": "Class B — Human-Gated Write",
            "creative-catamaran-content": "Class B — Human-Gated Write",
            "escort-frigate-auditor": "Class A — Airgapped / Read-Only",
            "minesweeper-security": "Class A — Airgapped / Read-Only",
            "tugboat-pr-babysitter": "Class C — Autonomous with Cross-Family Audit",
            "reefer-lead-router": "Class B — Human-Gated Write",
            "dredger-harbor-hygiene": "Class B — Human-Gated Write",
            "ferry-fleet-digest": "Class B — Human-Gated Write",
            # Infrastructure class (stage 0), outside the 12 pipeline Ships.
            "harbormaster-credentials": "Class B — Human-Gated Write",
            # Support class: non-destructive wip snapshots, the counterpart to the Dredger.
            "lifeboat-wip-snapshot": "Class B — Human-Gated Write",
            # 12 futr.work homepage modular business pod Ships.
            "authority-seo-pod": "Class A — Airgapped / Read-Only",
            "checkout-sentry-pod": "Class A — Airgapped / Read-Only",
            "content-creator-pod": "Class B — Human-Gated Write",
            "database-reactivation-pod": "Class B — Human-Gated Write",
            "missed-call-textback-pod": "Class B — Human-Gated Write",
            "model-governor-pod": "Class A — Airgapped / Read-Only",
            "no-show-shield-pod": "Class B — Human-Gated Write",
            "review-booster-pod": "Class B — Human-Gated Write",
            "speed-to-lead-pod": "Class B — Human-Gated Write",
            "text-to-pay-pod": "Class B — Human-Gated Write",
            "voice-receptionist-pod": "Class B — Human-Gated Write",
            "webchat-to-sms-pod": "Class B — Human-Gated Write",
            # Consumer-first UX Optimization Ship.
            "ux-optimization-ship": "Class A — Airgapped / Read-Only",
        }
        discovered = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir())
        self.assertEqual(discovered, sorted(expected.keys()))
        for name, expected_rating in expected.items():
            result = classify_package(EXAMPLES / name, execute_trials=True)
            self.assertTrue(result["ok"], f"{name} failed: {result['errors']}")
            self.assertEqual(result["rating"], expected_rating)

    def test_rejects_embedded_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "leaky-ship"
            shutil.copytree(EXAMPLES / "tugboat-pr-babysitter", pkg)
            (pkg / "charts" / "leak.txt").write_text("token = ghp_1234567890abcdefghij1234567890\n", encoding="utf-8")
            result = classify_package(pkg)
            self.assertFalse(result["ok"])
            self.assertTrue(any("GitHub token" in e for e in result["errors"]))

    def test_rejects_vendor_lockin_in_engine_room(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "locked-ship"
            shutil.copytree(EXAMPLES / "tugboat-pr-babysitter", pkg)
            ship = load_manifest(pkg / "ship.yaml")
            ship["engine_room"]["roles"]["fixer"]["model"] = "example-proprietary-model-v1"
            (pkg / "ship.yaml").unlink()
            (pkg / "ship.json").write_text(json.dumps(ship), encoding="utf-8")
            result = classify_package(pkg)
            self.assertFalse(result["ok"])
            self.assertTrue(any("forbidden vendor/lock-in keys" in e for e in result["errors"]))

    def test_rejects_untrusted_role_without_money_airgap_or_quarantine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "unsafe-ship"
            shutil.copytree(EXAMPLES / "reefer-lead-router", pkg)
            ship = load_manifest(pkg / "ship.yaml")
            ship["rudder"]["money_airgap"] = False
            ship["logbook"]["admission_control"]["quarantine_untrusted"] = False
            (pkg / "ship.yaml").unlink()
            (pkg / "ship.json").write_text(json.dumps(ship), encoding="utf-8")
            result = classify_package(pkg)
            self.assertFalse(result["ok"])
            self.assertTrue(any("money_airgap" in e for e in result["errors"]))
            self.assertTrue(any("quarantine_untrusted" in e for e in result["errors"]))

    def test_rejects_quarantine_replication_and_cross_tenant_regulated_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "bad-sync-ship"
            shutil.copytree(EXAMPLES / "reefer-lead-router", pkg)
            ship = load_manifest(pkg / "ship.yaml")
            ship["logbook"]["sync"]["replicate_kinds"].append("quarantine")
            ship["logbook"]["sync"]["cross_tenant_allowed"] = True
            ship["logbook"]["privacy_fence"] = "shared_anonymized"
            (pkg / "ship.yaml").unlink()
            (pkg / "ship.json").write_text(json.dumps(ship), encoding="utf-8")
            result = classify_package(pkg)
            self.assertFalse(result["ok"])
            self.assertTrue(any("never auto-replicate 'quarantine'" in e for e in result["errors"]))
            self.assertTrue(any("cross_tenant_allowed" in e for e in result["errors"]))
            self.assertTrue(any("privacy_fence" in e for e in result["errors"]))

    def test_rejects_seed_chart_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "escape-ship"
            shutil.copytree(EXAMPLES / "tugboat-pr-babysitter", pkg)
            ship = load_manifest(pkg / "ship.yaml")
            ship["logbook"]["seed_charts"] = ["../outside.md"]
            (pkg / "ship.yaml").unlink()
            (pkg / "ship.json").write_text(json.dumps(ship), encoding="utf-8")
            result = classify_package(pkg)
            self.assertFalse(result["ok"])
            self.assertTrue(any("escapes package root" in e for e in result["errors"]))

    def test_validates_commerce_splits_and_monetization_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "commercial-ship"
            shutil.copytree(EXAMPLES / "reefer-lead-router", pkg)
            listing = load_manifest(pkg / "listing.yaml")
            listing["license"] = "commercial"
            listing["pricing_model"] = "charter_monthly"
            listing["commerce"] = {
                "derived_from": ["@futr-work/reefer-lead-router"],
                "upstream_royalty_bps": 1500,
                "broker_commission_bps": 1500,
                "platform_fee_bps": 1000,
                "monetization_events": ["commission", "charter_renewal", "refit_royalty"],
            }
            (pkg / "listing.yaml").unlink()
            (pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
            ok_res = classify_package(pkg)
            self.assertTrue(ok_res["ok"], ok_res["errors"])

            # Combined splits > 5000 bps must fail closed
            listing["commerce"]["upstream_royalty_bps"] = 2500
            listing["commerce"]["broker_commission_bps"] = 2000
            listing["commerce"]["platform_fee_bps"] = 1000
            (pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
            bad_res = classify_package(pkg)
            self.assertFalse(bad_res["ok"])
            self.assertTrue(any("5000 bps" in e for e in bad_res["errors"]))

    def test_validates_commerce_checkout_and_entitlement_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "paid-hook-ship"
            shutil.copytree(EXAMPLES / "reefer-lead-router", pkg)
            listing = load_manifest(pkg / "listing.yaml")
            listing["license"] = "commercial"
            listing["pricing_model"] = "one_time"
            listing["commerce"] = {
                "platform_fee_bps": 1000,
                "monetization_events": ["commission"],
                "checkout_url": "https://futr.work/checkout/example/paid-hook-ship",
                "entitlement": {
                    "mode": "signed_token",
                    "verification_url": "https://futr.work/api/entitlements/example/paid-hook-ship",
                    "plan_id": "one_time",
                },
            }
            (pkg / "listing.yaml").unlink()
            (pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
            ok_res = classify_package(pkg)
            self.assertTrue(ok_res["ok"], ok_res["errors"])

            # Non-HTTPS checkout_url must be rejected
            listing["commerce"]["checkout_url"] = "http://insecure.example/pay"
            (pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
            bad_res = classify_package(pkg)
            self.assertFalse(bad_res["ok"])
            self.assertTrue(any("https://" in e for e in bad_res["errors"]))

            # Checkout/entitlement hooks are disallowed on free listings
            listing["pricing_model"] = "free"
            listing["license"] = "Apache-2.0"
            listing["commerce"]["monetization_events"] = []
            listing["commerce"]["checkout_url"] = "https://futr.work/checkout/free"
            (pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
            free_bad = classify_package(pkg)
            self.assertFalse(free_bad["ok"])
            self.assertTrue(any("checkout_url is not allowed" in e for e in free_bad["errors"]))


if __name__ == "__main__":
    unittest.main()
