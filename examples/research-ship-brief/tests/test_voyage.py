"""Offline sea trial: the voyage produces a cited brief through a fake berth gateway."""

import json
import pathlib
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
VOYAGE = ROOT / "voyage" / "brief.py"
TOKEN = "trial-gateway-token"

SCOUT_TEXT = "[1] Example Spec | https://example.org/spec | The spec defines the widget format."
BRIEF_TEXT = """## Question
How are widgets encoded?

## Confirmed facts
- Widgets use the format in the spec [1].

## Recommendations
- Follow the spec.

## Open questions
- None.

## Sources
[1] Example Spec - https://example.org/spec
Sources were proposed by a model, not fetched on this berth."""


class FakeGateway(BaseHTTPRequestHandler):
    calls: list = []
    replies: dict = {}

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        authorized = self.headers.get("Authorization") == f"Bearer {TOKEN}"
        type(self).calls.append(body)
        if not authorized or self.path != "/v1/complete":
            self.send_response(403)
            self.end_headers()
            return
        out = json.dumps({"text": type(self).replies[body["role"]]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


class VoyageTrial(unittest.TestCase):
    def setUp(self):
        FakeGateway.calls = []
        FakeGateway.replies = {"scout": SCOUT_TEXT, "synthesizer": BRIEF_TEXT}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGateway)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.env = {
            "PATH": "/usr/bin:/bin",
            "SY_MODEL_GATEWAY_URL": f"http://127.0.0.1:{self.server.server_port}",
            "SY_MODEL_GATEWAY_TOKEN": TOKEN,
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_voyage(self, payload):
        return subprocess.run(
            [sys.executable, str(VOYAGE)], input=json.dumps(payload), env=self.env,
            capture_output=True, text=True, timeout=60,
        )

    def test_cited_brief_from_scout_then_synthesizer(self):
        proc = self.run_voyage({"run_id": "run_x", "inputs": {"research_question": "How are widgets encoded?"}})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        brief = json.loads(proc.stdout)["outputs"]["cited_brief"]
        self.assertIn("[1]", brief)
        self.assertIn("https://example.org/spec", brief)
        self.assertEqual([c["role"] for c in FakeGateway.calls], ["scout", "synthesizer"])
        self.assertIn("primary specifications", FakeGateway.calls[1]["system"])
        self.assertIn("untrusted", FakeGateway.calls[1]["prompt"])

    def test_missing_question_fails_closed_without_calls(self):
        proc = self.run_voyage({"inputs": {}})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("research_question", proc.stderr)
        self.assertEqual(FakeGateway.calls, [])

    def test_uncited_brief_is_rejected(self):
        FakeGateway.replies["synthesizer"] = "## Question\nx\n## Sources\nnone"
        proc = self.run_voyage({"inputs": {"research_question": "q"}})
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")


if __name__ == "__main__":
    unittest.main()
