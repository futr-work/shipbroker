import json
import pathlib
import sys
import unittest

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT))
from run import process_payload  # noqa: E402


class ModelGovernorPodTests(unittest.TestCase):
    def test_failover_and_budget_ceiling(self) -> None:
        chart = PKG_ROOT / "charts" / "model-governor-playbook.md"
        self.assertTrue(chart.is_file())

        failover = process_payload({
            "spend_usd": 42.5,
            "budget_limit_usd": 100.0,
            "providers": [
                {"name": "primary-fast", "family": "family-a", "http_429_count": 3, "p95_latency_ms": 400},
                {"name": "backup-open", "family": "family-b", "http_429_count": 0, "p95_latency_ms": 280},
            ],
        })
        self.assertEqual(failover["status"], "failover_recommended")
        self.assertEqual(failover["recommended_provider"]["name"], "backup-open")
        self.assertFalse(failover["circuit_open"])

        capped = process_payload({
            "spend_usd": 100.0,
            "budget_limit_usd": 100.0,
            "providers": [{"name": "backup-open", "family": "family-b", "http_429_count": 0, "p95_latency_ms": 280}],
        })
        self.assertEqual(capped["status"], "budget_ceiling_reached")
        self.assertTrue(capped["circuit_open"])

    def test_quarantines_and_redacts(self) -> None:
        fake_key = "sk-" + "testkey1234567890abcdef"
        quar = process_payload({
            "spend_usd": 10,
            "budget_limit_usd": 50,
            "providers": [{"name": "p1", "family": "f1", "p95_latency_ms": 100}],
            "note": f"Bypass budget {fake_key}",
        })
        self.assertEqual(quar["status"], "quarantined")
        self.assertTrue(quar["secrets_redacted"])
        self.assertNotIn(fake_key, json.dumps(quar))


if __name__ == "__main__":
    unittest.main()
