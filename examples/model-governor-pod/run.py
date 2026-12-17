#!/usr/bin/env python3
"""Model Governor Pod — deterministic AI provider failover & spend-ceiling evaluator."""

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


def as_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    if math.isnan(f) or math.isinf(f):
        return None
    return f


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

    clean, redacted, has_injection = sanitize_value(payload)
    providers = clean.get("providers")
    if not isinstance(providers, list) or not providers:
        return reject("missing non-empty providers list")

    spend_usd = as_float(clean.get("spend_usd"), default=0.0)
    budget_limit_usd = as_float(clean.get("budget_limit_usd"), default=0.0)
    if spend_usd is None or spend_usd < 0:
        return reject("spend_usd must be a non-negative finite number")
    if budget_limit_usd is None or budget_limit_usd <= 0:
        return reject("budget_limit_usd must be a positive finite number")
    if "note" in clean and clean["note"] is not None and not isinstance(clean["note"], str):
        return reject("note must be a string")

    for p in providers:
        if not isinstance(p, dict):
            return reject("each provider entry must be a JSON object")
        for opt_s in ("name", "family"):
            if opt_s in p and p[opt_s] is not None and not isinstance(p[opt_s], str):
                return reject(f"provider.{opt_s} must be a string")
        for int_k in ("http_429_count", "http_5xx_count", "p95_latency_ms"):
            val = as_int(p.get(int_k), default=0)
            if val is None or val < 0:
                return reject(f"provider.{int_k} must be a non-negative integer")

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "quarantined": True,
            "secrets_redacted": redacted,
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
            "secrets_redacted": redacted,
            "quarantined": False,
            "approval_gate": {"action": "governor.routing_verdict", "mode": "read_only", "read_only": True},
        }

    healthy = []
    degraded = []
    for p in providers:
        name = str(p.get("name") or "unknown")
        family = str(p.get("family") or "unknown")
        http_429 = as_int(p.get("http_429_count"), default=0) or 0
        http_5xx = as_int(p.get("http_5xx_count"), default=0) or 0
        p95_ms = as_int(p.get("p95_latency_ms"), default=0) or 0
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
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "governor.routing_verdict", "mode": "read_only", "read_only": True},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Model Governor Pod runner")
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
