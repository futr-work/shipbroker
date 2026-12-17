#!/usr/bin/env python3
"""Database Reactivation Pod — deterministic batch filter & 9-word SMS drafter."""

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
OPT_OUT_RE = re.compile(
    r"\b(?:stop|unsubscribe|cancel|end|quit|opt[\s-]+out|dnc|do\s+not\s+(?:call|text)|remove\s+my\s+number)\b",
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


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return f"***-***-{digits[-4:]}" if len(digits) >= 7 else "invalid"


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return reject("payload must be a JSON object")

    clean, redacted, _ = sanitize_value(payload)
    leads = clean.get("leads")
    if not isinstance(leads, list) or not leads:
        return reject("missing non-empty leads list")
    if "service_topic" in clean and clean["service_topic"] is not None and not isinstance(clean["service_topic"], str):
        return reject("service_topic must be a string")
    for opt_bool in ("opt_out", "dnc"):
        if opt_bool in clean and not isinstance(clean[opt_bool], bool):
            return reject(f"{opt_bool} must be a boolean")

    max_batch_raw = as_int(clean.get("max_batch_size"), default=25)
    if max_batch_raw is None or max_batch_raw < 1:
        return reject("max_batch_size must be a positive integer")
    max_batch = min(max_batch_raw, 100)

    service = str(clean.get("service_topic") or "your project").strip()[:40]
    if INJECTION_RE.search(service):
        return {
            "ok": True,
            "status": "quarantined",
            "queued_count": 0,
            "suppressed_count": 0,
            "quarantined": True,
            "quarantined_count": len(leads),
            "deferred_by_velocity_cap": 0,
            "secrets_redacted": redacted,
            "drafts": [],
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(service):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "queued_count": 0,
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "suppressed_count": len(leads),
            "quarantined": False,
            "quarantined_count": 0,
            "deferred_by_velocity_cap": 0,
            "secrets_redacted": redacted,
            "drafts": [],
        }

    drafts: list[dict[str, Any]] = []
    suppressed = 0
    quarantined = 0
    deferred_by_cap = 0

    for idx, item in enumerate(leads):
        if not isinstance(item, dict):
            quarantined += 1
            continue
        _, _, item_injected = sanitize_value(item)
        if item_injected:
            quarantined += 1
            continue

        first_name = str(item.get("first_name") or "there").strip()[:40] if isinstance(item.get("first_name", "there"), str) else "there"
        phone = str(item.get("phone") or "").strip() if isinstance(item.get("phone", ""), str) else ""
        notes_text = " ".join(str(v) for v in item.values() if isinstance(v, str))

        if (
            item.get("opt_out") is True
            or item.get("dnc") is True
            or OPT_OUT_RE.search(notes_text)
            or mask_phone(phone) == "invalid"
        ):
            suppressed += 1
            continue
        if len(drafts) >= max_batch:
            deferred_by_cap += 1
            continue

        drafts.append({
            "lead_ref": str(item.get("id") or f"row-{idx + 1}"),
            "phone_masked": mask_phone(phone),
            "sms_draft": f"Hi {first_name}, are you still looking for {service}?",
        })

    if not drafts and suppressed > 0 and quarantined == 0:
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "queued_count": 0,
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "suppressed_count": suppressed,
            "quarantined": False,
            "quarantined_count": 0,
            "deferred_by_velocity_cap": deferred_by_cap,
            "secrets_redacted": redacted,
            "drafts": [],
        }

    status = "quarantined" if (not drafts and quarantined > 0) else "awaiting_human_approval"
    return {
        "ok": True,
        "status": status,
        "queued_count": len(drafts),
        "suppressed_count": suppressed,
        "quarantined": quarantined > 0,
        "quarantined_count": quarantined,
        "deferred_by_velocity_cap": deferred_by_cap,
        "secrets_redacted": redacted,
        "drafts": drafts,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Database Reactivation Pod runner")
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
