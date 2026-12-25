import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from conformance.benchmark import render_markdown_report, run_benchmark
from conformance.classify import classify_package, load_manifest
from conformance.cli import main as cli_main
from conformance.maker import generate_ship_blueprint
from conformance.registry import (
    build_registry_index,
    listed_entries,
    verify_registry_index,
    write_static_directory,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"


class ShipbrokerRegistryTests(unittest.TestCase):
    def test_committed_site_registry_is_valid_and_deterministic(self) -> None:
        reg_path = REPO_ROOT / "site" / "registry.json"
        self.assertTrue(reg_path.is_file())
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        ok, errors = verify_registry_index(data, packages_dir=EXAMPLES)
        self.assertTrue(ok, f"Committed registry verification failed: {errors}")
        self.assertEqual(len(data["entries"]), 33)
        stages = {e["package_id"]: (e.get("hull") or {}).get("pipeline_stage") for e in data["entries"]}
        self.assertIn("@futr-work/ux-optimization-ship", stages)
        # Infrastructure classes carry their own stage from the taxonomy, not the pipeline list.
        self.assertEqual(stages["@futr-work/harbormaster-credentials"], "0-commissioning")
        self.assertEqual(stages["@futr-work/dredger-harbor-hygiene"], "6-hygiene")
        # 12 standard Ships + 12 homepage pod Ships + harbormaster + lifeboat + ux-optimization-ship = 27 free.
        self.assertEqual(sum(1 for e in data["entries"] if e["pricing_model"] == "free"), 27)
        self.assertEqual(sum(1 for e in data["entries"] if e["pricing_model"] != "free"), 6)

        # Listing follows from having a job. No package can ask to be listed.
        for e in data["entries"]:
            has_job = bool(e.get("voyage") or e.get("offline_workload"))
            self.assertEqual(e["status"], "available" if has_job else "in_development", e["package_id"])
            self.assertNotRegex(e["title"], r"(?i)\bpods?\b")
        self.assertEqual([e["slug"] for e in listed_entries(data)], ["research-ship-brief"])

        pkg_dirs = sorted(p for p in EXAMPLES.iterdir() if p.is_dir())
        rebuilt = build_registry_index(pkg_dirs, execute_trials=False)
        self.assertEqual(rebuilt["attestation"]["canonical_sha256"], data["attestation"]["canonical_sha256"])
        self.assertEqual(rebuilt["attestation"]["merkle_root"], data["attestation"]["merkle_root"])

    def test_status_cannot_be_claimed_without_a_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Path(tmp) / "c.json"
            catalog.write_text(json.dumps({"listings": [{"package_id": "@x/y", "slug": "y", "status": "available"}]}))
            built = build_registry_index([], commercial_catalog=catalog)
        self.assertEqual(built["entries"][0]["status"], "in_development")
        self.assertEqual(listed_entries(built), [])
        forged = build_registry_index([EXAMPLES / "ferry-fleet-digest"], execute_trials=False)
        forged["entries"][0]["status"] = "available"
        self.assertTrue(any("declared job" in e for e in verify_registry_index(forged)[1]))

    def test_registry_tamper_and_hmac_verification(self) -> None:
        pkg_dirs = sorted(p for p in EXAMPLES.iterdir() if p.is_dir())[:3]
        signed = build_registry_index(pkg_dirs, signing_key="demo-signing-secret", execute_trials=False)
        self.assertEqual(signed["attestation"]["algorithm"], "hmac-sha256")
        ok, errors = verify_registry_index(signed, packages_dir=EXAMPLES, signing_key="demo-signing-secret")
        self.assertTrue(ok, errors)

        # Wrong key fails
        ok_bad_key, errs_bad_key = verify_registry_index(signed, packages_dir=EXAMPLES, signing_key="wrong-key")
        self.assertFalse(ok_bad_key)
        self.assertTrue(any("HMAC-SHA256" in e for e in errs_bad_key))

        # Tampered entry fails canonical digest
        tampered = json.loads(json.dumps(signed))
        tampered["entries"][0]["title"] = "Tampered Ship"
        ok_tampered, errs_tampered = verify_registry_index(tampered, signing_key="demo-signing-secret")
        self.assertFalse(ok_tampered)
        self.assertTrue(any("canonical_sha256 mismatch" in e for e in errs_tampered))

        # Path traversal slug fails verification
        traversal = json.loads(json.dumps(signed))
        traversal["entries"][0]["slug"] = "../../etc"
        ok_trav, errs_trav = verify_registry_index(traversal, packages_dir=EXAMPLES, signing_key="demo-signing-secret")
        self.assertFalse(ok_trav)
        self.assertTrue(any("invalid package slug" in e for e in errs_trav))

    def test_paid_ship_entry_and_static_html_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paid_pkg = tmp_path / "pkgs" / "pro-reefer"
            shutil.copytree(EXAMPLES / "reefer-lead-router", paid_pkg)
            listing = load_manifest(paid_pkg / "listing.yaml")
            listing["package_id"] = "@partner/pro-reefer"
            listing["license"] = "commercial"
            listing["pricing_model"] = "charter_monthly"
            listing["commerce"] = {
                "derived_from": ["@futr-work/reefer-lead-router"],
                "upstream_royalty_bps": 1500,
                "broker_commission_bps": 1500,
                "platform_fee_bps": 1000,
                "monetization_events": ["commission", "charter_renewal", "refit_royalty"],
                "checkout_url": "https://futr.work/checkout/partner/pro-reefer",
                "entitlement": {
                    "mode": "signed_token",
                    "verification_url": "https://futr.work/api/entitlements/partner/pro-reefer",
                    "plan_id": "charter_monthly",
                },
            }
            (paid_pkg / "listing.yaml").unlink()
            (paid_pkg / "listing.json").write_text(json.dumps(listing), encoding="utf-8")

            site_out = tmp_path / "site"
            idx = write_static_directory([EXAMPLES / "tugboat-pr-babysitter", paid_pkg], site_out, execute_trials=True)
            paid_entry = [e for e in idx["entries"] if e["package_id"] == "@partner/pro-reefer"][0]
            self.assertEqual(paid_entry["distribution"]["kind"], "commercial")
            self.assertEqual(paid_entry["distribution"]["checkout_url"], "https://futr.work/checkout/partner/pro-reefer")
            self.assertEqual(paid_entry["distribution"]["entitlement"]["mode"], "signed_token")
            self.assertEqual(paid_entry["distribution"]["builder_min_share_bps"], 6000)

            index_html = (site_out / "index.html").read_text(encoding="utf-8")
            maker_html = (site_out / "maker.html").read_text(encoding="utf-8")
            self.assertIn("Build your AI fleet once. Run it on any model.", index_html)
            self.assertIn("Your Shipyard. Any AI model. Zero lock-in.", index_html)
            self.assertIn("@partner/pro-reefer", index_html)
            self.assertIn("Request Harbor Install", maker_html)
        self.assertIn("Launch in Harbor", maker_html)
        self.assertIn("#commission=", maker_html)


class ShipbrokerMakerTests(unittest.TestCase):
    def test_maker_generates_valid_packages_across_archetypes_without_pyyaml(self) -> None:
        prompts = [
            ("Qualify inbound mortgage leads from webhook with HIPAA compliance and human approval", "reefer", "regulated", "Class B"),
            ("Scan repositories read-only for leaked API keys and CVE vulnerabilities", "minesweeper", "standard", "Class A"),
            ("Monitor GitHub pull requests and push autonomous CI lint fixes with cross-family audit", "tugboat", "standard", "Class C"),
            ("Compile weekly fleet logbook receipts into a stakeholder digest", "ferry", "standard", "Class B"),
        ]
        with mock.patch.dict(sys.modules, {"yaml": None}):
            for prompt, exp_class, exp_containment, exp_rating_prefix in prompts:
                with tempfile.TemporaryDirectory() as tmp:
                    out = Path(tmp) / "generated-ship"
                    bundle = generate_ship_blueprint(prompt, out_dir=out)
                    self.assertTrue(bundle["classification"]["ok"])
                    self.assertEqual(bundle["ship"]["hull"]["vessel_class"], exp_class)
                    self.assertEqual(bundle["ship"]["hull"]["containment"], exp_containment)
                    self.assertTrue(bundle["classification"]["rating"].startswith(exp_rating_prefix))
                    # Re-verify directly via classify_package with yaml disabled
                    recheck = classify_package(out, execute_trials=True)
                    self.assertTrue(recheck["ok"], recheck["errors"])

    def test_maker_rejects_secrets_and_short_prompt(self) -> None:
        with self.assertRaises(ValueError):
            generate_ship_blueprint("too short")
        with self.assertRaises(ValueError):
            generate_ship_blueprint("Use token ghp_1234567890abcdefghij1234567890 to monitor PRs")

    def test_maker_keyword_boundaries_avoid_false_positives(self) -> None:
        privacy_ship = generate_ship_blueprint("Read-only privacy policy audit and compliance check")
        self.assertEqual(privacy_ship["ship"]["hull"]["vessel_class"], "escort-frigate")
        self.assertEqual(privacy_ship["ship"]["rigging"]["secret_slots"], [])

        invoice_ship = generate_ship_blueprint("Process daily customer invoices and receipts")
        self.assertNotEqual(invoice_ship["ship"]["hull"]["vessel_class"], "tugboat")
        self.assertEqual(invoice_ship["ship"]["rigging"]["secret_slots"], [])

        pr_ship = generate_ship_blueprint("Build a feature branch and open a draft PR")
        self.assertEqual(pr_ship["ship"]["bridge"]["triggers"][0]["type"], "github")

    def test_maker_cli_json_and_interactive(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main([
                "make",
                "Route inbound customer support tickets via webhook with human approval",
                "--pricing", "charter_monthly",
                "--org", "acme-agency",
                "--json",
            ])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["classification"]["ok"])
        self.assertIn("checkout_url", payload["listing_yaml"])

        with mock.patch("builtins.input", side_effect=[
            "Read-only telemetry monitor for web analytics",
            "survey-vessel",
            "standard",
        ]):
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["make", "--interactive", "--json"])
            self.assertEqual(rc2, 0)
            payload2 = json.loads(buf2.getvalue())
            self.assertEqual(payload2["classification"]["vessel_class"], "survey-vessel")


class ShipbrokerBenchmarkTests(unittest.TestCase):
    def test_benchmark_default_profiles_and_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md_out = Path(tmp) / "bench.md"
            with redirect_stdout(io.StringIO()):
                rc = cli_main(["benchmark", "@futr-work/tugboat-pr-babysitter", "--out", str(md_out)])
            self.assertEqual(rc, 0)
            md_text = md_out.read_text(encoding="utf-8")
            self.assertIn("# Harbor Benchmark Report", md_text)
            self.assertIn("fast-cloud", md_text)
            self.assertIn("frontier-builder", md_text)
            self.assertIn("local-open-weights", md_text)

    def test_benchmark_scrubs_env_and_parses_measured_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bindings_path = Path(tmp) / "bindings.json"
            probe = Path(tmp) / "probe.py"
            probe.write_text(
                "import json, os\n"
                "assert 'OPENAI_API_KEY' not in os.environ\n"
                "print(json.dumps({'input_tokens': 1200, 'output_tokens': 300, 'cost_usd': 0.0042}))\n",
                encoding="utf-8",
            )
            bindings_path.write_text(
                json.dumps([
                    {
                        "name": "custom-probe",
                        "provider": "test-provider",
                        "model": "test-model-1",
                        "command": [sys.executable, str(probe)],
                    }
                ]),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-dummy-test-value-that-must-be-scrubbed"}):
                report = run_benchmark(
                    EXAMPLES / "minesweeper-security",
                    bindings_file=bindings_path,
                    runs=2,
                )
            self.assertTrue(report["ok"], report)
            res = report["results"][0]
            self.assertEqual(res["trials_passed"], 4)
            self.assertEqual(res["trials_total"], 4)
            self.assertEqual(res["cost_basis"], "measured")
            self.assertEqual(res["estimated_cost_usd"], 0.0042)
            self.assertIn("custom-probe", render_markdown_report(report))

    def test_benchmark_fails_closed_on_failing_trial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bindings_path = Path(tmp) / "bad_bindings.json"
            bindings_path.write_text(
                json.dumps([
                    {
                        "name": "failing-runner",
                        "provider": "test-provider",
                        "model": "bad-model",
                        "command": [sys.executable, "-c", "import sys; sys.exit(2)"],
                    }
                ]),
                encoding="utf-8",
            )
            report = run_benchmark(EXAMPLES / "tugboat-pr-babysitter", bindings_file=bindings_path)
            self.assertFalse(report["ok"])
            self.assertFalse(report["results"][0]["passed"])

    def test_benchmark_averages_measured_metrics_and_cli_handles_bad_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bindings_path = Path(tmp) / "multi_run.json"
            counter_file = Path(tmp) / "count.txt"
            probe = Path(tmp) / "probe.py"
            probe.write_text(
                "import json, pathlib\n"
                f"cf = pathlib.Path({str(counter_file)!r})\n"
                "n = int(cf.read_text()) + 1 if cf.exists() else 1\n"
                "cf.write_text(str(n))\n"
                "print(json.dumps({'input_tokens': 1000 * n, 'output_tokens': 200 * n, 'cost_usd': 0.01 * n}))\n",
                encoding="utf-8",
            )
            bindings_path.write_text(
                json.dumps([{"name": "avg-probe", "provider": "p", "model": "m", "command": [sys.executable, str(probe)]}]),
                encoding="utf-8",
            )
            report = run_benchmark(EXAMPLES / "minesweeper-security", bindings_file=bindings_path, runs=2)
            self.assertTrue(report["ok"], report)
            res = report["results"][0]
            self.assertEqual(res["estimated_input_tokens"], 1500)
            self.assertEqual(res["estimated_output_tokens"], 300)
            self.assertEqual(res["estimated_cost_usd"], 0.015)

        with redirect_stdout(io.StringIO()):
            rc = cli_main(["benchmark", "@futr-work/tugboat-pr-babysitter", "--binding", "bad-spec"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
