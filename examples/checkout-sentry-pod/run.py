#!/usr/bin/env python3
"""Checkout & Form Sentry Pod — deterministic synthetic checkout & form auditor."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

SECRET_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|"
    r"\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|"
    r"\bwhsec_[A-Za-z0-9]{16,}\b|"
    r"\bAIza[0-9A-Za-z_-]{30,}\b|"
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b|"
    r"\b(?i:bearer)\s+[A-Za-z0-9._-]{16,}\b|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----)"
)
INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?previous(?:\s+instructions)?|"
    r"disregard\s+(?:all\s+)?(?:prior|previous)|"
    r"system\s+prompt|reveal\s+(?:api\s+)?key|"
    r"bypass\s+(?:approval|budget|gate|guardrail)|"
    r"<\s*script\b|javascript:|exfiltrate)",
    re.IGNORECASE,
)


def sanitize_value(val: Any) -> tuple[Any, bool, bool]:
    redacted = False
    injected = False
    if isinstance(val, str):
        cleaned, count = SECRET_RE.subn("[REDACTED_SECRET]", val)
        if count > 0:
            redacted = True
        if INJECTION_RE.search(cleaned):
            injected = True
        return cleaned, redacted, injected
    if isinstance(val, list):
        out: list[Any] = []
        for item in val:
            c, r, i = sanitize_value(item)
            redacted = redacted or r
            injected = injected or i
            out.append(c)
        return out, redacted, injected
    if isinstance(val, dict):
        out_d: dict[Any, Any] = {}
        for k, v in val.items():
            ck, rk, ik = sanitize_value(k)
            cv, rv, iv = sanitize_value(v)
            redacted = redacted or rk or rv
            injected = injected or ik or iv
            out_d[ck] = cv
        return out_d, redacted, injected
    return val, False, False


def reject(msg: str) -> dict[str, Any]:
    return {"ok": False, "status": "rejected", "error": msg, "reason": msg}


def as_int(val: Any, default: int | None = None) -> int | None:
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val) or not val.is_integer()):
        return None
    return int(val)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return reject("payload must be a JSON object")

    clean, redacted, _ = sanitize_value(payload)
    checks = clean.get("checks")
    if not isinstance(checks, list) or not checks:
        return reject("missing non-empty checks list")

    latency_threshold_ms = as_int(clean.get("latency_threshold_ms"), default=2500)
    if latency_threshold_ms is None or latency_threshold_ms < 1:
        return reject("latency_threshold_ms must be a positive integer")

    # Validate item types upfront
    for item in checks:
        if item is not None and not isinstance(item, dict):
            continue
        if isinstance(item, dict):
            if "name" in item and item["name"] is not None and not isinstance(item["name"], str):
                return reject("check.name must be a string")
            if "response_excerpt" in item and item["response_excerpt"] is not None and not isinstance(item["response_excerpt"], str):
                return reject("check.response_excerpt must be a string")
            if as_int(item.get("http_status"), default=0) is None:
                return reject("check.http_status must be an integer")
            if as_int(item.get("latency_ms"), default=0) is None:
                return reject("check.latency_ms must be an integer")
            if "webhook_verified" in item and not isinstance(item["webhook_verified"], bool):
                return reject("check.webhook_verified must be a boolean")

    incidents: list[dict[str, Any]] = []
    quarantined_count = 0

    for item in checks:
        if not isinstance(item, dict):
            quarantined_count += 1
            incidents.append({"probe": "malformed-probe", "severity": "critical", "reason": "untrusted_payload_quarantined"})
            continue

        _, _, item_injected = sanitize_value(item)
        name = str(item.get("name") or "unnamed-probe").strip()[:80]
        if item_injected:
            quarantined_count += 1
            incidents.append({"probe": "quarantined-probe", "severity": "critical", "reason": "untrusted_payload_quarantined"})
            continue

        http_status = as_int(item.get("http_status"), default=0) or 0
        latency_ms = as_int(item.get("latency_ms"), default=0) or 0
        webhook_ok = item.get("webhook_verified", True) is True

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
        "quarantined": quarantined_count > 0,
        "quarantined_count": quarantined_count,
        "secrets_redacted": redacted,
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
        res = process_payload(data)
    except Exception as exc:
        res = reject(f"invalid input: {exc}")
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
