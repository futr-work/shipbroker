#!/usr/bin/env python3
"""Shipbroker zero-dependency CLI: classify, commission, dock, and launch ships.

Works standalone with Python 3.10+ (zero pip dependencies) to scaffold a runnable
local Harbor workspace from any Shipbroker package, and delegates full managed
execution to `sy` (futr-work/shipyard) when installed on PATH.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from conformance.classify import classify_package, load_manifest

DEFAULT_MODELS = {
    "fast": "your-fast-model (e.g. flash / mini / local)",
    "builder": "your-builder-model (e.g. frontier coding model)",
    "auditor": "your-auditor-model (different provider family from builder)",
    "creative": "your-creative-model (strong writing / design model)",
    "reasoning": "your-reasoning-model (high-reasoning model)",
}


def _resolve_package_dir(target: str, repo_root: Path) -> Path:
    p = Path(target)
    if p.is_dir():
        return p.resolve()
    slug = target.split("/")[-1]
    candidate = repo_root / "examples" / slug
    if candidate.is_dir():
        return candidate.resolve()
    raise FileNotFoundError(f"Ship package not found: {target} (checked {p} and {candidate})")


def _find_ship_file(pkg_dir: Path) -> Path:
    for ext in (".yaml", ".yml", ".json"):
        candidate = pkg_dir / f"ship{ext}"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"No ship.yaml or ship.json found in {pkg_dir}")


def cmd_commission(args: argparse.Namespace, repo_root: Path) -> int:
    pkg_dir = _resolve_package_dir(args.package, repo_root)
    report = classify_package(pkg_dir, execute_trials=not args.skip_trials)
    if not report["ok"]:
        print(f"[REJECTED] {report['package']}")
        for err in report["errors"]:
            print(f"  - {err}")
        return 1

    ship = load_manifest(_find_ship_file(pkg_dir))
    ship_id = ship["hull"]["id"]
    dest = Path(args.dest).resolve() if args.dest else (Path.cwd() / ".harbor" / ship_id)
    if dest.exists() and not args.force:
        print(f"[ERROR] Harbor directory already exists: {dest} (use --force to overwrite)")
        return 1
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(pkg_dir, dest)

    # Generate .env.example from rigging.secret_slots (never real secrets)
    env_lines = [
        f"# Secret slots required by {ship_id} (never commit a real .env file)",
    ]
    for slot in ship.get("rigging", {}).get("secret_slots", []):
        req = "required" if slot.get("required") else "optional"
        desc = slot.get("description", "")
        env_lines.append(f"# [{req}] scope={slot.get('scope', '')} — {desc}".rstrip(" —"))
        env_lines.append(f"{slot['name']}=")
    if len(env_lines) == 1:
        env_lines.append("# This ship requires zero external secrets.")
    (dest / ".env.example").write_text("\n".join(env_lines) + "\n", encoding="utf-8")

    # Generate harbor-binding.json from engine_room + logbook
    role_bindings: dict[str, Any] = {}
    for role_name, cfg in ship["engine_room"]["roles"].items():
        tier = cfg["tier"]
        role_bindings[role_name] = {
            "tier": tier,
            "provider": "UNBOUND",
            "model": DEFAULT_MODELS.get(tier, "your-model"),
            "different_family_from": cfg.get("different_family_from"),
        }
    binding = {
        "ship_id": ship_id,
        "vessel_class": ship["hull"]["vessel_class"],
        "classification_rating": report["rating"],
        "harbor_berth": "local",
        "engine_bindings": role_bindings,
        "logbook_backend": {
            "protocol": ship["logbook"]["surface"]["protocol"],
            "sync_topology": ship["logbook"]["sync"]["topology"],
            "sync_transport": ship["logbook"]["sync"]["transport"],
            "endpoint": "local://.harbor/logbook.sqlite"
            if ship["logbook"]["sync"]["topology"] == "local_only"
            else "UNBOUND (set your Harbor Logbook sync URL)",
        },
    }
    (dest / "harbor-binding.json").write_text(json.dumps(binding, indent=2) + "\n", encoding="utf-8")

    print(f"[COMMISSIONED] {report['package']} ({report['rating']})")
    print(f"  Harbor dir:  {dest}")
    print(f"  Secrets:     {dest / '.env.example'}")
    print(f"  Model map:   {dest / 'harbor-binding.json'}")
    print(f"Next: shipbroker dock {dest} --provider <your-provider> --model <your-model>")
    return 0


def cmd_dock(args: argparse.Namespace) -> int:
    harbor_dir = Path(args.harbor_dir).resolve()
    binding_path = harbor_dir / "harbor-binding.json"
    if not binding_path.is_file():
        print(f"[ERROR] Not a commissioned Harbor directory: {harbor_dir}")
        return 1
    binding = json.loads(binding_path.read_text(encoding="utf-8"))
    for role_name, cfg in binding["engine_bindings"].items():
        if args.provider:
            cfg["provider"] = args.provider
        if args.model:
            cfg["model"] = args.model
        if args.auditor_provider and cfg["tier"] == "auditor":
            cfg["provider"] = args.auditor_provider
        if args.auditor_model and cfg["tier"] == "auditor":
            cfg["model"] = args.auditor_model
    if args.logbook_url:
        binding["logbook_backend"]["endpoint"] = args.logbook_url
    binding_path.write_text(json.dumps(binding, indent=2) + "\n", encoding="utf-8")
    print(f"[DOCKED] {binding['ship_id']} -> {binding_path}")
    for role_name, cfg in binding["engine_bindings"].items():
        print(f"  - {role_name} ({cfg['tier']}): {cfg['provider']} / {cfg['model']}")
    print(f"  - logbook: {binding['logbook_backend']['endpoint']}")
    return 0


def cmd_launch(args: argparse.Namespace) -> int:
    harbor_dir = Path(args.harbor_dir).resolve()
    binding_path = harbor_dir / "harbor-binding.json"
    if not binding_path.is_file():
        print(f"[ERROR] Not a commissioned Harbor directory: {harbor_dir}")
        return 1
    binding = json.loads(binding_path.read_text(encoding="utf-8"))
    report = classify_package(harbor_dir, execute_trials=True)
    if not report["ok"]:
        print("[BLOCKED] Pre-launch Sea Trials failed:")
        for err in report["errors"]:
            print(f"  - {err}")
        return 1

    unbound = [r for r, c in binding["engine_bindings"].items() if c.get("provider") == "UNBOUND"]
    if unbound and not args.dry_run:
        print(f"[BLOCKED] Unbound engine_room roles: {', '.join(unbound)}. Run `shipbroker dock` first.")
        return 1

    sy_bin = shutil.which("sy")
    if args.dry_run or not sy_bin:
        mode = "DRY-RUN" if args.dry_run else "PREFLIGHT-READY"
        print(f"[{mode}] {binding['ship_id']} ({report['rating']}) passed Sea Trials.")
        if not sy_bin:
            print("  Note: `sy` (futr-work/shipyard runtime) is not on PATH; Harbor bundle is verified and ready.")
        return 0

    proc = subprocess.run([sy_bin, "launch", str(harbor_dir)], check=False)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(prog="shipbroker", description="Shipbroker Open Standard CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cls = sub.add_parser("classify", help="Validate a ship package against the Classification Society")
    p_cls.add_argument("packages", nargs="+", type=Path)
    p_cls.add_argument("--run-sea-trials", action="store_true")
    p_cls.add_argument("--json", action="store_true")

    p_com = sub.add_parser("commission", help="Verify and commission a ship into a local Harbor directory")
    p_com.add_argument("package", help="Path or @futr-work/<slug> example name")
    p_com.add_argument("--dest", help="Target Harbor directory (default: ./.harbor/<ship-id>)")
    p_com.add_argument("--force", action="store_true", help="Overwrite existing Harbor directory")
    p_com.add_argument("--skip-trials", action="store_true", help="Skip offline sea trials during commission")

    p_dock = sub.add_parser("dock", help="Bind your own AI models and Logbook endpoint to a commissioned ship")
    p_dock.add_argument("harbor_dir", help="Commissioned Harbor directory")
    p_dock.add_argument("--provider", help="Primary AI provider name (e.g. openai, anthropic, gemini, ollama)")
    p_dock.add_argument("--model", help="Primary model identifier")
    p_dock.add_argument("--auditor-provider", help="Cross-family auditor provider name")
    p_dock.add_argument("--auditor-model", help="Cross-family auditor model identifier")
    p_dock.add_argument("--logbook-url", help="Multi-port Logbook sync endpoint")

    p_launch = sub.add_parser("launch", help="Run pre-flight Sea Trials and launch a docked ship")
    p_launch.add_argument("harbor_dir", help="Commissioned Harbor directory")
    p_launch.add_argument("--dry-run", action="store_true", help="Verify Sea Trials and bindings without starting runtime")

    args = parser.parse_args(argv)
    if args.command == "classify":
        results = [classify_package(p, execute_trials=args.run_sea_trials) for p in args.packages]
        all_ok = all(r["ok"] for r in results)
        if args.json:
            print(json.dumps({"ok": all_ok, "results": results}, indent=2))
        else:
            for r in results:
                status = "PASS" if r["ok"] else "FAIL"
                print(f"[{status}] {r['package']} ({r.get('vessel_class', '?')}) -> {r['rating']}")
                for err in r["errors"]:
                    print(f"  - {err}")
        return 0 if all_ok else 1
    if args.command == "commission":
        return cmd_commission(args, repo_root)
    if args.command == "dock":
        return cmd_dock(args)
    if args.command == "launch":
        return cmd_launch(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
