"""Offline Sea Trials for UX Optimization Ship."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SHIP_DIR = Path(__file__).resolve().parents[1]
if str(SHIP_DIR) not in sys.path:
    sys.path.insert(0, str(SHIP_DIR))

from heuristics import audit_page
from run import render_markdown

BAD_CONSUMER_HTML = """<!doctype html>
<html>
<head><title>Dev-Heavy Product</title></head>
<body>
  <h1>Autonomous Multi-Agent Shipyard Orchestrator with AES-GCM Webhooks and MCP Guardrails for Enterprise Workflows</h1>
  <p>Built on our open-source standard under MIT license. Paste your API key and export the dock sync code to inspect agent runs and raw logs via JSON endpoint.</p>
  <a href="https://github.com/example/scary-repo">View our Shipyard</a>
  <p>Pricing starts at $349/month.</p>
  <table><tr><td>Metric</td><td>Status 200</td></tr></table>
  <input placeholder="Paste your API key here" />
</body>
</html>
"""

GOOD_CONSUMER_HTML = """<!doctype html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Clean Consumer App</title>
  <style>
    @media (max-width: 768px) { .wrap { padding: 12px; } }
    .table-wrap { overflow-x: auto; }
  </style>
</head>
<body>
  <h1>Get verified calls in 2 minutes.</h1>
  <p>Start free ($0/mo, no credit card). Here is what happens in your first 2 minutes: Step 1 connect your phone or existing tracker. Step 2 stay private or unlisted until you approve. Step 3 send a simple invite link—even if they don't have an account yet.</p>
  <p>Live board with 42 verified partners active today.</p>
  <div class="table-wrap"><table><tr><td>Live example</td><td>Verified</td></tr></table></div>
  <details><summary>FAQ 1</summary><p>Plain English answer.</p></details>
  <details><summary>FAQ 2</summary><p>Plain English answer.</p></details>
  <details><summary>FAQ 3</summary><p>Plain English answer.</p></details>
  <footer><a href="https://github.com/example/repo">For Developers: View source</a></footer>
</body>
</html>
"""


class UxOptimizationShipTests(unittest.TestCase):
    def test_bad_page_triggers_core_consumer_complaints(self) -> None:
        report = audit_page(BAD_CONSUMER_HTML, url="https://example.test/bad")
        dims = {f["dimension"]: f for f in report["findings"]}
        self.assertLess(report["overall_score"], 65)
        self.assertIn("jargon_leakage", dims)
        self.assertEqual(dims["jargon_leakage"]["severity"], "P0")
        self.assertIn("scary_dev_links", dims)
        self.assertEqual(dims["scary_dev_links"]["severity"], "P0")
        self.assertIn("pricing_friction_ladder", dims)
        self.assertEqual(dims["pricing_friction_ladder"]["severity"], "P0")
        self.assertIn("mobile_readiness", dims)
        self.assertIn("code_key_copy_friction", dims)
        self.assertIn("receipts_not_telemetry", dims)

    def test_clean_consumer_page_scores_high(self) -> None:
        report = audit_page(GOOD_CONSUMER_HTML, url="https://example.test/good")
        self.assertGreaterEqual(report["overall_score"], 90)
        self.assertEqual(report["findings"], [])

    def test_cli_outputs_valid_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            html_file = Path(tmp) / "sample.html"
            json_out = Path(tmp) / "out.json"
            md_out = Path(tmp) / "out.md"
            html_file.write_text(BAD_CONSUMER_HTML, encoding="utf-8")
            res = subprocess.run(
                [
                    sys.executable,
                    str(SHIP_DIR / "run.py"),
                    "--file",
                    str(html_file),
                    "--out",
                    str(json_out),
                    "--md",
                    str(md_out),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(res.stdout)
            self.assertEqual(data["ship_id"], "ux-optimization-ship")
            self.assertTrue(json_out.is_file())
            self.assertTrue(md_out.is_file())
            md_text = render_markdown(data["pages"])
            self.assertIn("UX Optimization Ship", md_text)


if __name__ == "__main__":
    unittest.main()
