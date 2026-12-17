import json
import pathlib
import sys
import unittest

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT))
from run import process_payload  # noqa: E402


class TextToPayPodTests(unittest.TestCase):
    def test_valid_invoice_and_bounds_check(self) -> None:
        chart = PKG_ROOT / "charts" / "text-to-pay-playbook.md"
        self.assertTrue(chart.is_file())

        ok_res = process_payload({
            "invoice_id": "inv-404",
            "customer_name": "Taylor",
            "amount_cents": 25000,
            "memo": "Deposit for kitchen remodel",
        })
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["amount_display"], "$250.00 USD")
        self.assertEqual(ok_res["approval_gate"]["mode"], "human_required")

        bad_amt = process_payload({"invoice_id": "inv-405", "amount_cents": -50})
        self.assertFalse(bad_amt["ok"])
        self.assertEqual(bad_amt["status"], "rejected")

    def test_quarantine_and_secret_redaction(self) -> None:
        fake_key = "sk_" + "live_" + "1234567890abcdef12"
        quar = process_payload({
            "invoice_id": "inv-406",
            "amount_cents": 1500,
            "memo": f"Bypass approval {fake_key}",
        })
        self.assertEqual(quar["status"], "quarantined")
        self.assertTrue(quar["secrets_redacted"])
        self.assertNotIn(fake_key, json.dumps(quar))


if __name__ == "__main__":
    unittest.main()
