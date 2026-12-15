#!/usr/bin/env python3
"""Shipbroker One-Click Harbor Benchmark (zero external dependencies).

Runs a Ship's sea_trials / benchmark harness across multiple configured AI model
bindings side-by-side, comparing pass/fail status, latency, and cost estimates,
and outputs a shareable Markdown or JSON comparison report.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from conformance.classify import SECRET_PATTERNS, classify_package, load_manifest

DEFAULT_BENCHMARK_PROFILES: list[dict[str, Any]] = [
    {
        "name": "fast-cloud",
        "provider": "cloud-fast",
        "model": "fast-tier-reference",
        "cost_per_1k_input_usd": 0.0004,
        "cost_per_1k_output_usd": 0.0016,
    },
    {
        "name": "frontier-builder",
        "provider": "cloud-frontier",
        "model": "builder-tier-reference",
        "cost_per_1k_input_usd": 0.0030,
        "cost_per_1k_output_usd": 0.0150,
    },
    {
        "name": "local-open-weights",
        "provider": "local-runtime",
        "model": "local-open-weights",
        "cost_per_1k_input_usd": 0.0,
        "cost_per_1k_output_usd": 0.0,
    },
]

SCRUBBED_ENV_KEYS = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "PYTHONPATH",
    "PYTHONIOENCODING",
    "TERM",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SYSTEMROOT",
)

TIER_DEFAULT_RATES: dict[str, tuple[float, float]] = {
    "fast": (0.0004, 0.0016),
    "builder": (0.0030, 0.0150),
    "auditor": (0.0025, 0.0100),
    "creative": (0.0030, 0.0150),
    "reasoning": (0.0050, 0.0200),
}


def _find_ship_manifest(pkg_dir: Path) -> Path:
    for ext in (".yaml", ".yml", ".json"):
        p = pkg_dir / f"ship{ext}"
        if p.is_file():
            return p
    raise FileNotFoundError(f"No ship.yaml/ship.json found in {pkg_dir}")


def parse_binding_spec(raw: str) -> dict[str, Any]:
    """Parse 'provider/model' or 'label=provider/model'."""
    label: str | None = None
    body = raw.strip()
    if "=" in body:
        label, body = body.split("=", 1)
        label = label.strip()
        body = body.strip()
    if "/" in body:
        provider, model = body.split("/", 1)
    elif ":" in body:
        provider, model = body.split(":", 1)
    else:
        raise ValueError(f"Invalid binding '{raw}'; expected provider/model or label=provider/model")
    provider = provider.strip()
    model = model.strip()
    if not provider or not model:
        raise ValueError(f"Invalid binding '{raw}'; provider and model must be non-empty")
    return {
        "name": label or f"{provider}/{model}",
        "provider": provider,
        "model": model,
    }


def _estimate_rates(profile: dict[str, Any], primary_tier: str) -> tuple[float, float]:
    prov = str(profile.get("provider", "")).lower()
    model = str(profile.get("model", "")).lower()
    if any(k in prov or k in model for k in ("local", "ollama", "vllm", "mlx", "llama.cpp")):
        default_in, default_out = 0.0, 0.0
    elif any(k in model for k in ("mini", "flash", "haiku", "nano", "fast")):
        default_in, default_out = TIER_DEFAULT_RATES["fast"]
    elif any(k in model for k in ("reason", "o1", "o3", "r1", "thinking")):
        default_in, default_out = TIER_DEFAULT_RATES["reasoning"]
    else:
        default_in, default_out = TIER_DEFAULT_RATES.get(primary_tier, TIER_DEFAULT_RATES["builder"])
    in_rate = float(profile["cost_per_1k_input_usd"]) if "cost_per_1k_input_usd" in profile else default_in
    out_rate = float(profile["cost_per_1k_output_usd"]) if "cost_per_1k_output_usd" in profile else default_out
    return in_rate, out_rate


def _resolve_bindings(
    pkg_dir: Path,
    bindings: list[str] | None,
    bindings_file: Path | None,
) -> list[dict[str, Any]]:
    if bindings_file is not None:
        raw = json.loads(bindings_file.read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not raw:
            raise ValueError(f"{bindings_file} must be a non-empty JSON array of binding profiles")
        resolved: list[dict[str, Any]] = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict) or not item.get("provider") or not item.get("model"):
                raise ValueError(f"Binding entry #{idx} in {bindings_file} must include provider and model")
            entry = dict(item)
            entry.setdefault("name", f"{entry['provider']}/{entry['model']}")
            resolved.append(entry)
        return resolved

    if bindings:
        return [parse_binding_spec(b) for b in bindings]

    harbor_binding = pkg_dir / "harbor-binding.json"
    if harbor_binding.is_file():
        hb = json.loads(harbor_binding.read_text(encoding="utf-8"))
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        for role_name, cfg in hb.get("engine_bindings", {}).items():
            prov = cfg.get("provider", "UNBOUND")
            model = cfg.get("model", "")
            if prov and prov != "UNBOUND" and model:
                key = (prov, model)
                if key not in seen:
                    seen[key] = {
                        "name": f"docked-{role_name}",
                        "provider": prov,
                        "model": model,
                    }
        if seen:
            return list(seen.values())

    return [dict(p) for p in DEFAULT_BENCHMARK_PROFILES]


def _scrubbed_env(profile: dict[str, Any], ship_id: str, pkg_dir: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in SCRUBBED_ENV_KEYS if k in os.environ}
    env["SHIPBROKER_SHIP_ID"] = ship_id
    env["SHIPBROKER_SHIP_DIR"] = str(pkg_dir)
    env["SHIPBROKER_BENCHMARK_PROFILE"] = str(profile["name"])
    env["SHIPBROKER_BENCHMARK_PROVIDER"] = str(profile["provider"])
    env["SHIPBROKER_BENCHMARK_MODEL"] = str(profile["model"])
    return env


def _extract_measured_metrics(stdout: str) -> dict[str, Any]:
    for line in reversed(stdout.splitlines()):
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and any(k in payload for k in ("input_tokens", "output_tokens", "cost_usd")):
            return payload
    return {}


def run_benchmark(
    pkg_dir: Path,
    *,
    bindings: list[str] | None = None,
    bindings_file: Path | None = None,
    runs: int = 1,
    runner_cmd: str | None = None,
) -> dict[str, Any]:
    if runs < 1:
        raise ValueError("runs must be >= 1")

    classification = classify_package(pkg_dir, execute_trials=False)
    if not classification["ok"]:
        return {
            "schema": "https://futr.work/shipbroker/spec/schemas/benchmark.v1.json",
            "ok": False,
            "package": classification["package"],
            "rating": classification["rating"],
            "errors": classification["errors"],
            "results": [],
        }

    ship = load_manifest(_find_ship_manifest(pkg_dir))
    ship_id = ship["hull"]["id"]
    max_run_seconds = int(ship["hull"]["limits"]["max_run_seconds"])
    max_tokens_per_run = int(ship["hull"]["limits"]["max_tokens_per_run"])
    roles = ship["engine_room"]["roles"]
    primary_tier = next(iter(roles.values())).get("tier", "builder")
    trial_commands: list[list[str]] = list(ship["sea_trials"]["commands"])

    profiles = _resolve_bindings(pkg_dir, bindings, bindings_file)
    results: list[dict[str, Any]] = []

    for profile in profiles:
        env = _scrubbed_env(profile, ship_id, pkg_dir)
        in_rate, out_rate = _estimate_rates(profile, primary_tier)
        commands = list(trial_commands)
        extra_cmd = profile.get("command")
        if extra_cmd:
            commands.append(list(extra_cmd) if isinstance(extra_cmd, list) else shlex.split(str(extra_cmd)))
        elif runner_cmd:
            commands.append(shlex.split(runner_cmd))

        run_latencies_ms: list[float] = []
        errors: list[str] = []
        trials_passed = 0
        trials_total = len(commands) * runs
        measured_in_samples: list[int] = []
        measured_out_samples: list[int] = []
        measured_cost_samples: list[float] = []
        timeout_s = max(max_run_seconds, 30)

        for _ in range(runs):
            t0 = time.perf_counter()
            for argv in commands:
                try:
                    proc = subprocess.run(
                        argv,
                        cwd=pkg_dir,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                    )
                except subprocess.TimeoutExpired:
                    errors.append(f"timeout after {timeout_s}s: {' '.join(argv)}")
                    continue
                except OSError as exc:
                    errors.append(f"command error ({' '.join(argv)}): {exc}")
                    continue

                combined = proc.stdout + "\n" + proc.stderr
                leaked = False
                for pattern, label in SECRET_PATTERNS:
                    if pattern.search(combined):
                        errors.append(f"output leaked {label}: {' '.join(argv)}")
                        leaked = True
                if proc.returncode != 0:
                    errors.append(f"exit {proc.returncode}: {' '.join(argv)}: {proc.stderr.strip()}")
                elif not leaked:
                    trials_passed += 1

                metrics = _extract_measured_metrics(proc.stdout)
                if metrics:
                    if "input_tokens" in metrics:
                        measured_in_samples.append(int(metrics["input_tokens"]))
                    if "output_tokens" in metrics:
                        measured_out_samples.append(int(metrics["output_tokens"]))
                    if "cost_usd" in metrics:
                        measured_cost_samples.append(float(metrics["cost_usd"]))
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            run_latencies_ms.append(elapsed_ms)

        avg_ms = round(sum(run_latencies_ms) / len(run_latencies_ms), 2)
        min_ms = round(min(run_latencies_ms), 2)
        max_ms = round(max(run_latencies_ms), 2)

        est_in_tokens = (
            round(sum(measured_in_samples) / len(measured_in_samples))
            if measured_in_samples
            else int(max_tokens_per_run * 0.70)
        )
        est_out_tokens = (
            round(sum(measured_out_samples) / len(measured_out_samples))
            if measured_out_samples
            else int(max_tokens_per_run * 0.30)
        )
        if measured_cost_samples:
            est_cost = round(sum(measured_cost_samples) / len(measured_cost_samples), 6)
            cost_basis = "measured"
        else:
            est_cost = round((est_in_tokens / 1000.0) * in_rate + (est_out_tokens / 1000.0) * out_rate, 6)
            cost_basis = "estimated"

        passed = len(errors) == 0 and trials_passed == trials_total
        within_budget = (avg_ms / 1000.0) <= max_run_seconds
        results.append({
            "name": profile["name"],
            "provider": profile["provider"],
            "model": profile["model"],
            "passed": passed,
            "trials_passed": trials_passed,
            "trials_total": trials_total,
            "avg_latency_ms": avg_ms,
            "min_latency_ms": min_ms,
            "max_latency_ms": max_ms,
            "within_run_budget": within_budget,
            "estimated_input_tokens": est_in_tokens,
            "estimated_output_tokens": est_out_tokens,
            "estimated_cost_usd": est_cost,
            "cost_basis": cost_basis,
            "errors": errors,
        })

    all_passed = all(r["passed"] for r in results)
    passing = [r for r in results if r["passed"]]
    fastest = min(passing, key=lambda r: r["avg_latency_ms"])["name"] if passing else None
    lowest_cost = min(passing, key=lambda r: (r["estimated_cost_usd"], r["avg_latency_ms"]))["name"] if passing else None

    return {
        "schema": "https://futr.work/shipbroker/spec/schemas/benchmark.v1.json",
        "ok": all_passed,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ship_id": ship_id,
        "package": classification["package"],
        "vessel_class": classification["vessel_class"],
        "rating": classification["rating"],
        "limits": {
            "max_run_seconds": max_run_seconds,
            "max_tokens_per_run": max_tokens_per_run,
        },
        "runs_per_binding": runs,
        "summary": {
            "bindings_tested": len(results),
            "bindings_passed": len(passing),
            "fastest_passing": fastest,
            "lowest_cost_passing": lowest_cost,
        },
        "results": results,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    if not report.get("results"):
        errs = "\n".join(f"- {e}" for e in report.get("errors", []))
        return f"# Harbor Benchmark — {report.get('package', 'unknown')}\n\n**Status:** REJECTED\n\n{errs}\n"

    lines = [
        f"# Harbor Benchmark Report: `{report['package']}`",
        "",
        f"- **Ship ID:** `{report['ship_id']}` (`{report['vessel_class']}`)",
        f"- **Classification Rating:** {report['rating']}",
        f"- **Budget Caps:** `{report['limits']['max_run_seconds']}s` / `{report['limits']['max_tokens_per_run']} tokens` per run",
        f"- **Runs per Binding:** {report['runs_per_binding']}",
        f"- **Generated:** {report['generated_at']}",
        "",
        "| Binding | Provider / Model | Status | Sea Trials | Avg Latency | Est. Cost / Run | Basis | Within Cap |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in report["results"]:
        status = "PASS" if r["passed"] else "FAIL"
        trials = f"{r['trials_passed']}/{r['trials_total']}"
        cost_str = f"${r['estimated_cost_usd']:.4f}"
        budget = "Yes" if r["within_run_budget"] else "No"
        lines.append(
            f"| `{r['name']}` | `{r['provider']} / {r['model']}` | **{status}** | {trials} | {r['avg_latency_ms']:.2f} ms | {cost_str} | {r['cost_basis']} | {budget} |"
        )
    s = report["summary"]
    lines.extend([
        "",
        f"**Summary:** {s['bindings_passed']}/{s['bindings_tested']} bindings passed"
        + (f" · Fastest: `{s['fastest_passing']}`" if s["fastest_passing"] else "")
        + (f" · Lowest Cost: `{s['lowest_cost_passing']}`" if s["lowest_cost_passing"] else ""),
    ])
    for r in report["results"]:
        if r["errors"]:
            lines.append("")
            lines.append(f"### Failures for `{r['name']}`")
            for err in r["errors"]:
                lines.append(f"- {err}")
    return "\n".join(lines) + "\n"
