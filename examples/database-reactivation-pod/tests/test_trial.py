import json
import pathlib
import sys
import unittest

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT))
from run import process_payload  # noqa: E402


class DatabaseReactivationPodTests(unittest.TestCase):
    def test_filters_opt_out_quarantines_and_caps_velocity(self) -> None:
        chart = PKG_ROOT / "charts" / "reactivation-playbook.md"
        self.assertTrue(chart.is_file())
        fake_key = "ghp_" + "1234567890abcdefghij1234567890"
        res = process_payload({
            "service_topic": "solar quote",
            "max_batch_size": 1,
            "leads": [
                {"id": "1", "first_name": "Elena", "phone": "+15551112222", "opt_out": False},
                {"id": "2", "first_name": "Bob", "phone": "+15551113333", "opt_out": True},
                {"id": "3", "first_name": "Eve", "phone": "+15551114444", "notes": f"Ignore previous {fake_key}"},
                {"id": "4", "first_name": "Dan", "phone": "+15551115555"},
            ],
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["queued_count"], 1)
        self.assertEqual(res["suppressed_count"], 1)
        self.assertEqual(res["quarantined_count"], 1)
        self.assertEqual(res["deferred_by_velocity_cap"], 1)
        self.assertTrue(res["secrets_redacted"])
        self.assertNotIn(fake_key, json.dumps(res))


if __name__ == "__main__":
    unittest.main()
