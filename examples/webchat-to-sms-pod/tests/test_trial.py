import json
import pathlib
import sys
import unittest

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT))
from run import process_payload  # noqa: E402


class WebchatToSmsPodTests(unittest.TestCase):
    def test_valid_webchat_drafts_sms(self) -> None:
        chart = PKG_ROOT / "charts" / "webchat-sms-playbook.md"
        self.assertTrue(chart.is_file())
        res = process_payload({
            "visitor_name": "Alex",
            "phone": "(555) 412-9876",
            "message": "Do you service commercial HVAC units?",
            "sms_consent": True,
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "awaiting_human_approval")
        self.assertEqual(res["phone_masked"], "***-***-9876")
        self.assertIn("Alex", res["sms_draft"])

    def test_blocks_no_consent_and_quarantines_xss(self) -> None:
        no_consent = process_payload({
            "phone": "5554129876",
            "message": "Price please",
            "sms_consent": False,
        })
        self.assertEqual(no_consent["status"], "suppressed_no_consent")
        self.assertFalse(no_consent["outbound_allowed"])

        fake_tok = "AIza" + "SyDummyKeyForTestingPurposes1234567"
        xss = process_payload({
            "phone": "5554129876",
            "message": f"<script>alert(1)</script> {fake_tok}",
            "sms_consent": True,
        })
        self.assertEqual(xss["status"], "quarantined")
        self.assertTrue(xss["secrets_redacted"])
        self.assertNotIn(fake_tok, json.dumps(xss))


if __name__ == "__main__":
    unittest.main()
