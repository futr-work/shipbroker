import json
import tempfile
import unittest
from pathlib import Path

from conformance.cli import main as cli_main


class ShipbrokerCliTests(unittest.TestCase):
    def test_commission_dock_and_dry_run_launch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "harbor-tugboat"
            rc = cli_main(["commission", "@futr-work/tugboat-pr-babysitter", "--dest", str(dest)])
            self.assertEqual(rc, 0)
            self.assertTrue((dest / ".env.example").is_file())
            self.assertTrue((dest / "harbor-binding.json").is_file())
            self.assertIn("GITHUB_TOKEN=", (dest / ".env.example").read_text(encoding="utf-8"))

            # Launch without docking fails closed unless --dry-run
            rc_blocked = cli_main(["launch", str(dest)])
            self.assertEqual(rc_blocked, 1)

            # Dock binds user's own models + cross-family auditor + logbook URL
            rc_dock = cli_main([
                "dock",
                str(dest),
                "--provider", "local-provider-a",
                "--model", "fast-model-1",
                "--auditor-provider", "local-provider-b",
                "--auditor-model", "auditor-model-2",
                "--logbook-url", "https://logbook.example.internal/sync",
            ])
            self.assertEqual(rc_dock, 0)
            binding = json.loads((dest / "harbor-binding.json").read_text(encoding="utf-8"))
            self.assertEqual(binding["engine_bindings"]["fixer"]["provider"], "local-provider-a")
            self.assertEqual(binding["engine_bindings"]["auditor"]["provider"], "local-provider-b")
            self.assertEqual(binding["logbook_backend"]["endpoint"], "https://logbook.example.internal/sync")

            # Dry-run launch passes full Sea Trials
            rc_launch = cli_main(["launch", str(dest), "--dry-run"])
            self.assertEqual(rc_launch, 0)


if __name__ == "__main__":
    unittest.main()
