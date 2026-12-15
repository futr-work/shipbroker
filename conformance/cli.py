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

from conformance.benchmark import render_markdown_report, run_benchmark
from conformance.classify import classify_package, load_manifest
from conformance.maker import generate_ship_blueprint
from conformance.registry import verify_registry_index, write_static_directory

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


def cmd_make(args: argparse.Namespace) -> int:
    description = args.description
    if not description:
        if not sys.stdin.isatty() and not args.interactive:
            print("[ERROR] Provide a plain-English description or run with --interactive.")
            return 1
        print("Shipbroker Interactive Ship Maker", file=sys.stderr)
        print("---------------------------------", file=sys.stderr)
        description = input("What should your Ship do (plain English)? ").strip()
        if not description:
            print("[ERROR] Description is required.")
            return 1
        if not args.vessel_class:
            vc = input("Vessel class [Enter to auto-detect]: ").strip()
            if vc:
                args.vessel_class = vc
        if not args.containment:
            ct = input("Containment (standard|regulated|airgapped) [Enter to auto-detect]: ").strip()
            if ct:
                args.containment = ct

    out_dir = Path(args.out).resolve() if args.out else None
    try:
        result = generate_ship_blueprint(
            description,
            out_dir=out_dir,
            ship_id=args.ship_id,
            vessel_class=args.vessel_class,
            containment=args.containment,
            trigger=args.trigger,
            gate_mode=args.gate_mode,
            sync_topology=args.sync,
            org_handle=args.org,
            pricing_model=args.pricing,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1

    if args.json:
        print(json.dumps({
            "ok": True,
            "classification": result["classification"],
            "ship_yaml": result["ship_yaml"],
            "listing_yaml": result["listing_yaml"],
        }, indent=2))
        return 0

    cls = result["classification"]
    print(f"[CREATED] {cls['package']} ({cls['rating']})")
    if out_dir is not None:
        print(f"  Package dir: {out_dir}")
        print(f"  Verified:    python3 conformance/classify.py {out_dir} --run-sea-trials")
    else:
        print("--- ship.yaml ---")
        print(result["ship_yaml"], end="")
        print("--- listing.yaml ---")
        print(result["listing_yaml"], end="")
    return 0


def cmd_benchmark(args: argparse.Namespace, repo_root: Path) -> int:
    try:
        pkg_dir = _resolve_package_dir(args.ship, repo_root)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}")
        return 1

    bindings_file = Path(args.bindings_file).resolve() if args.bindings_file else None
    try:
        report = run_benchmark(
            pkg_dir,
            bindings=args.binding,
            bindings_file=bindings_file,
            runs=args.runs,
            runner_cmd=args.runner_cmd,
        )
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"[ERROR] {exc}")
        return 1
    md = render_markdown_report(report)
    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if args.format == "json" or (args.format == "auto" and out_path.suffix == ".json"):
            out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        else:
            out_path.write_text(md, encoding="utf-8")
    if args.json or args.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(md, end="")
    return 0 if report.get("ok") else 1


def cmd_registry(args: argparse.Namespace, repo_root: Path) -> int:
    examples_dir = repo_root / "examples"
    if args.registry_cmd == "build":
        pkg_dirs = sorted(p for p in examples_dir.iterdir() if p.is_dir())
        out_dir = Path(args.out).resolve() if args.out else (repo_root / "site")
        signing_key = os.environ.get(args.signing_key_env) if args.signing_key_env else None
        index_data = write_static_directory(
            pkg_dirs,
            out_dir,
            signing_key=signing_key,
            execute_trials=not args.skip_trials,
        )
        att = index_data["attestation"]
        print(
            f"[BUILT] {att['entry_count']} ships -> {out_dir} "
            f"(algorithm={att['algorithm']}, canonical_sha256={att['canonical_sha256'][:12]}...)"
        )
        return 0

    if args.registry_cmd == "verify":
        index_path = Path(args.index).resolve() if args.index else (repo_root / "site" / "registry.json")
        if not index_path.is_file():
            print(f"[ERROR] Registry index not found: {index_path}")
            return 1
        data = json.loads(index_path.read_text(encoding="utf-8"))
        signing_key = os.environ.get(args.signing_key_env) if args.signing_key_env else None
        pkg_root = Path(args.packages_dir).resolve() if args.packages_dir else examples_dir
        ok, errors = verify_registry_index(data, packages_dir=pkg_root, signing_key=signing_key)
        if not ok:
            print(f"[INVALID] {index_path}")
            for err in errors:
                print(f"  - {err}")
            return 1
        att = data["attestation"]
        print(f"[VERIFIED] {index_path} ({att['entry_count']} ships, {att['algorithm']})")
        return 0
    return 1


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

    p_make = sub.add_parser("make", help="Interactive Ship Maker: plain English -> valid ship.yaml + listing.yaml")
    p_make.add_argument("description", nargs="?", help="Plain-English description of what the Ship should do")
    p_make.add_argument("--interactive", action="store_true", help="Prompt interactively for Ship parameters")
    p_make.add_argument("--id", dest="ship_id", help="Override ship slug id")
    p_make.add_argument("--vessel-class", help="Override vessel class slug")
    p_make.add_argument("--containment", choices=["standard", "regulated", "airgapped"], help="Override containment mode")
    p_make.add_argument("--trigger", choices=["cron", "webhook", "github", "chat", "on_demand", "event"], help="Override primary trigger")
    p_make.add_argument("--gate-mode", choices=["human_required", "auto_after_sea_trial", "auto_after_cross_family_audit", "read_only"], help="Override approval gate mode")
    p_make.add_argument("--sync", choices=["local_only", "hub_and_spoke", "multi_port_mesh"], help="Override logbook sync topology")
    p_make.add_argument("--org", default="custom", help="Publisher handle (default: custom)")
    p_make.add_argument("--pricing", default="free", choices=["free", "one_time", "charter_monthly", "enterprise"], help="Listing pricing model")
    p_make.add_argument("--out", help="Write full runnable Ship package directory here")
    p_make.add_argument("--json", action="store_true", help="Emit JSON output")

    p_bench = sub.add_parser("benchmark", help="Run a Ship's sea_trials across multiple model bindings side-by-side")
    p_bench.add_argument("ship", help="Ship package path, @futr-work/<slug>, or Harbor directory")
    p_bench.add_argument("--binding", action="append", help="Model binding spec: provider/model or label=provider/model (repeatable)")
    p_bench.add_argument("--bindings-file", help="JSON array of binding profiles")
    p_bench.add_argument("--runs", type=int, default=1, help="Number of benchmark iterations per binding (default: 1)")
    p_bench.add_argument("--runner-cmd", help="Optional custom runner command executed per binding")
    p_bench.add_argument("--format", default="auto", choices=["auto", "markdown", "json"], help="Report output format")
    p_bench.add_argument("--json", action="store_true", help="Emit JSON output to stdout")
    p_bench.add_argument("--out", help="Write comparison report to file")

    p_reg = sub.add_parser("registry", help="Build or verify the Shipbroker static web directory & signed registry index")
    reg_sub = p_reg.add_subparsers(dest="registry_cmd", required=True)
    p_reg_build = reg_sub.add_parser("build", help="Generate site/registry.json, site/index.html, and site/maker.html")
    p_reg_build.add_argument("--out", help="Output directory (default: ./site)")
    p_reg_build.add_argument("--signing-key-env", default="SHIPBROKER_REGISTRY_SIGNING_KEY", help="Env var holding optional HMAC signing key")
    p_reg_build.add_argument("--skip-trials", action="store_true", help="Skip sea_trials during build (not recommended)")

    p_reg_verify = reg_sub.add_parser("verify", help="Verify registry index digests and optional HMAC signature")
    p_reg_verify.add_argument("--index", help="Path to registry.json (default: ./site/registry.json)")
    p_reg_verify.add_argument("--packages-dir", help="Packages directory to verify SHA-256 digests against (default: ./examples)")
    p_reg_verify.add_argument("--signing-key-env", default="SHIPBROKER_REGISTRY_SIGNING_KEY", help="Env var holding optional HMAC signing key")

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
    if args.command == "make":
        return cmd_make(args)
    if args.command == "benchmark":
        return cmd_benchmark(args, repo_root)
    if args.command == "registry":
        return cmd_registry(args, repo_root)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
