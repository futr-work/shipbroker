#!/usr/bin/env python3
"""Checkout & Form Sentry Pod — deterministic synthetic checkout & form auditor."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SECRET_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b)", re.IGNORECASE)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    checks = payload.get("checks")
    latency_threshold_ms = int(payload.get("latency_threshold_ms") or 2500)
    if not isinstance(checks, list) or not checks:
        return {"ok": False, "status": "rejected", "reason": "missing non-empty checks list"}

    incidents: list[dict[str, Any]] = []
    quarantined_count = 0
    redacted_any = False

    for item in checks:
        if not isinstance(item, dict):
            quarantined_count += 1
            continue
        name = str(item.get("name") or "unnamed-probe").strip()[:80]
        http_status = int(item.get("http_status") or 0)
        latency_ms = int(item.get("latency_ms") or 0)
        webhook_ok = item.get("webhook_verified", True) is True
        body_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", str(item.get("response_excerpt") or ""))
        if n_sec > 0:
            redacted_any = True

        if INJECTION_RE.search(body_clean):
            quarantined_count += 1
            incidents.append({"probe": name, "severity": "critical", "reason": "untrusted_payload_quarantined"})
            continue
        if http_status >= 400 or http_status == 0:
            incidents.append({"probe": name, "severity": "critical", "reason": f"http_failure:{http_status}"})
        elif not webhook_ok:
            incidents.append({"probe": name, "severity": "critical", "reason": "webhook_verification_failed"})
        elif latency_ms > latency_threshold_ms:
            incidents.append({"probe": name, "severity": "warning", "reason": f"high_latency:{latency_ms}ms"})

    health = "degraded" if incidents else "healthy"
    return {
        "ok": True,
        "status": "alert_required" if incidents else "all_checks_passed",
        "health": health,
        "checks_evaluated": len(checks),
        "incident_count": len(incidents),
        "quarantined_count": quarantined_count,
        "secrets_redacted": redacted_any,
        "incidents": incidents,
        "approval_gate": {"action": "sentry.report", "mode": "read_only", "read_only": True},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checkout & Form Sentry Pod runner")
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
