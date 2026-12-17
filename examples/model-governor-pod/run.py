#!/usr/bin/env python3
"""Model Governor Pod — deterministic AI provider failover & spend-ceiling evaluator."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SECRET_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|bypass\s+budget)", re.IGNORECASE)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    providers = payload.get("providers")
    spend_usd = float(payload.get("spend_usd") or 0.0)
    budget_limit_usd = float(payload.get("budget_limit_usd") or 0.0)
    note_raw = str(payload.get("note") or "")
    if not isinstance(providers, list) or not providers or budget_limit_usd <= 0:
        return {
            "ok": False,
            "status": "rejected",
            "reason": "missing non-empty providers list or positive budget_limit_usd",
        }

    note_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", note_raw)
    if INJECTION_RE.search(note_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "governor.routing_verdict", "mode": "read_only", "read_only": True},
        }

    if spend_usd >= budget_limit_usd:
        return {
            "ok": True,
            "status": "budget_ceiling_reached",
            "circuit_open": True,
            "recommended_provider": None,
            "spend_usd": round(spend_usd, 4),
            "budget_limit_usd": round(budget_limit_usd, 4),
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "governor.routing_verdict", "mode": "read_only", "read_only": True},
        }

    healthy = []
    degraded = []
    for p in providers:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "unknown")
        family = str(p.get("family") or "unknown")
        http_429 = int(p.get("http_429_count") or 0)
        http_5xx = int(p.get("http_5xx_count") or 0)
        p95_ms = int(p.get("p95_latency_ms") or 0)
        if http_429 > 0 or http_5xx > 0:
            degraded.append({"name": name, "family": family, "http_429_count": http_429, "http_5xx_count": http_5xx})
        else:
            healthy.append({"name": name, "family": family, "p95_latency_ms": p95_ms})

    healthy.sort(key=lambda item: item["p95_latency_ms"])
    chosen = healthy[0] if healthy else None
    return {
        "ok": True,
        "status": "failover_recommended" if (degraded and chosen) else ("healthy" if chosen else "all_providers_degraded"),
        "circuit_open": chosen is None,
        "recommended_provider": chosen,
        "degraded_providers": degraded,
        "budget_remaining_usd": round(max(budget_limit_usd - spend_usd, 0.0), 4),
        "secrets_redacted": n_sec > 0,
        "approval_gate": {"action": "governor.routing_verdict", "mode": "read_only", "read_only": True},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Model Governor Pod runner")
    parser.add_argument("--input", help="Path to JSON input file")
    args = parser.parse_args(argv)
    try:
        raw = Path(args.input).read_text(encoding="utf-8") if args.input else sys.stdin.read()
        data = json.loads(raw)
    except Exception as exc:
        print(json.dumps({"ok": False, "status": "rejected", "reason": f"invalid input: {exc}"}))
        return 2
    res = process_payload(data)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
