import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conformance.classify import classify_package, load_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"
SHIPYARD_SY = Path("/Users/admin/futr-work/shipyard/bin/sy")

POD_SPECS = {
    "voice-receptionist-pod": {
        "vessel_class": "pilot-boat",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["TELEPHONY_API_TOKEN", "CALENDAR_API_TOKEN"],
        "sample_input": {
            "call_id": "trial-call-1",
            "caller_phone": "+15551234567",
            "transcript": "Need to book a consultation this week",
            "available_slots": ["2026-12-20T10:00:00Z"],
        },
    },
    "missed-call-textback-pod": {
        "vessel_class": "reefer",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["SMS_GATEWAY_TOKEN"],
        "sample_input": {
            "event_id": "trial-mc-1",
            "caller_phone": "+15551234567",
            "business_name": "Harbor Dental",
            "call_status": "missed",
        },
    },
    "webchat-to-sms-pod": {
        "vessel_class": "pilot-boat",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["SMS_GATEWAY_TOKEN"],
        "sample_input": {
            "visitor_name": "Sam",
            "phone": "5551234567",
            "message": "Looking for quote availability",
            "sms_consent": True,
        },
    },
    "speed-to-lead-pod": {
        "vessel_class": "reefer",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["SMS_GATEWAY_TOKEN", "CRM_API_TOKEN"],
        "sample_input": {
            "lead_id": "trial-lead-1",
            "name": "Jordan",
            "phone": "+15551234567",
            "service": "Solar installation",
            "notes": "Ready this week",
        },
    },
    "no-show-shield-pod": {
        "vessel_class": "tugboat",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["CALENDAR_API_TOKEN", "SMS_GATEWAY_TOKEN"],
        "sample_input": {
            "appointment_id": "trial-appt-1",
            "client_name": "Taylor",
            "scheduled_at": "2026-12-20 11:00",
            "reply_text": "YES confirmed",
        },
    },
    "database-reactivation-pod": {
        "vessel_class": "reefer",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["SMS_GATEWAY_TOKEN"],
        "sample_input": {
            "service_topic": "annual maintenance",
            "leads": [{"id": "l1", "first_name": "Chris", "phone": "+15551234567"}],
        },
    },
    "review-booster-pod": {
        "vessel_class": "ferry",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["SMS_GATEWAY_TOKEN", "GBP_API_TOKEN"],
        "sample_input": {
            "job_id": "trial-job-1",
            "customer_name": "Morgan",
            "satisfaction_score": 5,
        },
    },
    "text-to-pay-pod": {
        "vessel_class": "reefer",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["PAYMENT_API_TOKEN", "SMS_GATEWAY_TOKEN"],
        "sample_input": {
            "invoice_id": "trial-inv-1",
            "customer_name": "Casey",
            "amount_cents": 15000,
            "memo": "Project deposit",
        },
    },
    "checkout-sentry-pod": {
        "vessel_class": "minesweeper",
        "containment": "standard",
        "rating_code": "A",
        "secrets": ["ALERT_WEBHOOK_TOKEN"],
        "sample_input": {
            "checks": [{"name": "checkout", "http_status": 200, "latency_ms": 210, "webhook_verified": True}],
        },
    },
    "content-creator-pod": {
        "vessel_class": "creative-catamaran",
        "containment": "regulated",
        "rating_code": "B",
        "secrets": ["PUBLISH_QUEUE_TOKEN"],
        "sample_input": {
            "brand_name": "Acme Ops",
            "milestone": "Automated 100 service dispatches",
        },
    },
    "authority-seo-pod": {
        "vessel_class": "survey-vessel",
        "containment": "airgapped",
        "rating_code": "A",
        "secrets": [],
        "sample_input": {
            "domain": "example.com",
            "robots_txt": "User-agent: *\nAllow: /\n",
            "sitemap_xml": "<urlset><url><loc>https://example.com/</loc></url></urlset>",
        },
    },
    "model-governor-pod": {
        "vessel_class": "escort-frigate",
        "containment": "airgapped",
        "rating_code": "A",
        "secrets": [],
        "sample_input": {
            "spend_usd": 10.0,
            "budget_limit_usd": 100.0,
            "providers": [{"name": "fast-a", "family": "fam-a", "http_429_count": 0, "p95_latency_ms": 180}],
        },
    },
}


class HomepagePodShipsTests(unittest.TestCase):
    def test_all_12_pod_ships_conform_and_run_deterministically(self) -> None:
        ship_schema = json.loads((REPO_ROOT / "spec" / "schemas" / "ship.v1.schema.json").read_text(encoding="utf-8"))
        listing_schema = json.loads((REPO_ROOT / "spec" / "schemas" / "listing.v1.schema.json").read_text(encoding="utf-8"))
        req_ship_keys = set(ship_schema["required"])
        req_listing_keys = set(listing_schema["required"])

        for slug, spec in POD_SPECS.items():
            pkg_dir = EXAMPLES / slug
            self.assertTrue(pkg_dir.is_dir(), f"Missing pod package: {pkg_dir}")
            ship = load_manifest(pkg_dir / "ship.yaml")
            listing = load_manifest(pkg_dir / "listing.yaml")

            self.assertTrue(req_ship_keys.issubset(ship.keys()))
            self.assertTrue(req_listing_keys.issubset(listing.keys()))
            self.assertEqual(ship["hull"]["id"], slug)
            self.assertEqual(ship["hull"]["vessel_class"], spec["vessel_class"])
            self.assertEqual(ship["hull"]["containment"], spec["containment"])
            self.assertEqual(listing["package_id"], f"@futr-work/{slug}")
            self.assertEqual(listing["pricing_model"], "free")
            self.assertEqual([s["name"] for s in ship["rigging"]["secret_slots"]], spec["secrets"])
            self.assertTrue(ship["rudder"]["money_airgap"])

            cls_res = classify_package(pkg_dir, execute_trials=True)
            self.assertTrue(cls_res["ok"], f"{slug} failed classify: {cls_res['errors']}")
            self.assertTrue(cls_res["rating"].startswith(f"Class {spec['rating_code']}"), cls_res)

            # Run run.py via CLI with valid input and malformed input
            run_py = pkg_dir / "run.py"
            self.assertTrue(run_py.is_file())
            ok_proc = subprocess.run(
                [sys.executable, str(run_py)],
                input=json.dumps(spec["sample_input"]),
                text=True,
                capture_output=True,
                check=True,
            )
            ok_out = json.loads(ok_proc.stdout)
            self.assertTrue(ok_out["ok"], f"{slug} run.py failed: {ok_out}")

            bad_proc = subprocess.run(
                [sys.executable, str(run_py)],
                input="{}",
                text=True,
                capture_output=True,
            )
            self.assertEqual(bad_proc.returncode, 2)
            bad_out = json.loads(bad_proc.stdout)
            self.assertFalse(bad_out["ok"])
            self.assertEqual(bad_out["status"], "rejected")

    def test_registry_site_and_harbor_commission_deeplinks(self) -> None:
        reg_path = REPO_ROOT / "site" / "registry.json"
        index = json.loads(reg_path.read_text(encoding="utf-8"))
        by_id = {e["package_id"]: e for e in index["entries"]}

        for slug in POD_SPECS:
            pid = f"@futr-work/{slug}"
            self.assertIn(pid, by_id)
            entry = by_id[pid]
            self.assertIn("bridge", entry)
            self.assertIn("rudder", entry)
            self.assertIn("sea_trials", entry)

            payload = {
                "source": "shipbroker_directory",
                "package_id": entry["package_id"],
                "slug": entry["slug"],
                "title": entry["title"],
                "summary": entry["summary"],
                "license": entry["license"],
                "pricing_model": entry["pricing_model"],
                "hull": entry["hull"],
                "engine_room": entry["engine_room"],
                "logbook": entry["logbook"],
                "secret_slots": entry["secret_slots"],
            }
            encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
            self.assertLessEqual(len(encoded), 16000)
            self.assertRegex(encoded, r"^[A-Za-z0-9_-]+$")
            decoded = json.loads(base64.urlsafe_b64decode(encoded + "=" * ((4 - len(encoded) % 4) % 4)).decode("utf-8"))
            self.assertEqual(decoded["package_id"], pid)
            self.assertTrue(decoded["engine_room"]["roles"])

        index_html = (REPO_ROOT / "site" / "index.html").read_text(encoding="utf-8")
        maker_html = (REPO_ROOT / "site" / "maker.html").read_text(encoding="utf-8")
        partners_html = (REPO_ROOT / "site" / "partners.html").read_text(encoding="utf-8")
        for html in (index_html, maker_html, partners_html):
            self.assertIn('<meta name="description"', html)
            self.assertIn("overflow-x: clip", html)
            self.assertIn("prefers-reduced-motion", html)
            self.assertIn("https://futr.work", html)
            self.assertNotIn("#ffffff", html.lower())

        self.assertIn('id="shipDetailDialog"', index_html)
        self.assertIn("Launch in Harbor", index_html)
        self.assertIn("#commission=", index_html)
        self.assertIn("#ship=", index_html)
        self.assertIsNone(re.search(r"<h1[^>]*>.*?<em>", index_html, re.DOTALL))
        self.assertIsNone(re.search(r"<h1[^>]*>.*?<em>", partners_html, re.DOTALL))

    def test_shipyard_sy_commission_and_dry_run_launch_for_all_12_pods(self) -> None:
        sy_bin = str(SHIPYARD_SY) if SHIPYARD_SY.is_file() else shutil.which("sy")
        if not sy_bin:
            self.skipTest("sy binary not available")

        with tempfile.TemporaryDirectory() as tmp:
            for slug in POD_SPECS:
                pkg_dir = EXAMPLES / slug
                dest = Path(tmp) / slug
                c_proc = subprocess.run(
                    [sy_bin, "commission", str(pkg_dir), "--dest", str(dest), "--force", "--json"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                c_data = json.loads(c_proc.stdout)
                self.assertTrue(c_data["ok"], c_data)

                l_proc = subprocess.run(
                    [sy_bin, "launch", str(dest), "--dry-run", "--json"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                l_data = json.loads(l_proc.stdout)
                self.assertTrue(l_data["ok"], l_data)
                self.assertEqual(l_data["mode"], "dry_run")


if __name__ == "__main__":
    unittest.main()
