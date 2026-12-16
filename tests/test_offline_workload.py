import json
import shutil
import tempfile
import unittest
from pathlib import Path

from conformance.classify import load_manifest
from conformance.registry import build_registry_entry


class OfflineWorkloadTest(unittest.TestCase):
    def test_roundtrip_and_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pilot-boat-intake"
            shutil.copytree(Path(__file__).resolve().parents[1] / "examples" / root.name, root)
            self.assertNotIn("offline_workload", build_registry_entry(root, execute_trials=False))
            path = root / "ship.yaml"
            ship = load_manifest(path)
            listing = root / "listing.yaml"
            (root / "listing.json").write_text(json.dumps(load_manifest(listing)))
            listing.unlink()
            ship["rigging"]["secret_slots"] = []
            workload = {"image": "sha256:" + "a" * 64, "command": ["run"], "network": "none"}
            ship["offline_workload"] = workload
            with path.open("a", encoding="utf-8") as stream:
                stream.write("\noffline_workload:\n")
                stream.write(f"  image: \"{workload['image']}\"\n")
                stream.write('  command: ["run"]\n  network: "none"\n')
            with self.assertRaisesRegex(ValueError, "require ship.json"):
                build_registry_entry(root, execute_trials=False)
            path.unlink()
            for spec in [workload, None, dict(workload, network="bridge"), dict(workload, command=[]),
                         dict(workload, image="latest"), dict(workload, mounts=[]), dict(workload, command=[1])]:
                ship["offline_workload"] = spec
                (root / "ship.json").write_text(json.dumps(ship), encoding="utf-8")
                if spec == workload:
                    self.assertEqual(build_registry_entry(root, execute_trials=False)["offline_workload"], spec)
                else:
                    with self.assertRaises(ValueError):
                        build_registry_entry(root, execute_trials=False)
