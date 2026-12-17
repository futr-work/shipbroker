import json
import pathlib
import sys
import unittest

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT))
from run import process_payload  # noqa: E402


class CheckoutSentryPodTests(unittest.TestCase):
    def test_detects_checkout_failure_and_healthy_state(self) -> None:
        chart = PKG_ROOT / "charts" / "checkout-sentry-playbook.md"
        self.assertTrue(chart.is_file())

        healthy = process_payload({
            "checks": [
                {"name": "stripe-checkout", "http_status": 200, "latency_ms": 420, "webhook_verified": True},
                {"name": "quote-form", "http_status": 200, "latency_ms": 310, "webhook_verified": True},
            ]
        })
        self.assertEqual(healthy["health"], "healthy")
        self.assertEqual(healthy["approval_gate"]["mode"], "read_only")

        broken = process_payload({
            "checks": [
                {"name": "stripe-checkout", "http_status": 500, "latency_ms": 800, "webhook_verified": False},
            ]
        })
        self.assertEqual(broken["health"], "degraded")
        self.assertEqual(broken["incident_count"], 1)

    def test_quarantines_and_redacts(self) -> None:
        fake_key = "sk_" + "live_" + "abcdef1234567890ab"
        res = process_payload({
            "checks": [
                {"name": "lead-form", "http_status": 200, "response_excerpt": f"<script>bad()</script> {fake_key}"}
            ]
        })
        self.assertEqual(res["quarantined_count"], 1)
        self.assertTrue(res["secrets_redacted"])
        self.assertNotIn(fake_key, json.dumps(res))


if __name__ == "__main__":
    unittest.main()
