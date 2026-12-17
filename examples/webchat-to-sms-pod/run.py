#!/usr/bin/env python3
"""Webchat-to-SMS Lead Pod — deterministic webchat visitor validator and SMS drafter."""

from __future__ import annotations

import argparse
import json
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


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return "+1" + digits
    if 11 <= len(digits) <= 15:
        return "+" + digits
    return None


def mask_e164(e164: str) -> str:
    return f"***-***-{e164[-4:]}"


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    for req in ("phone", "message"):
        if not isinstance(clean.get(req), str) or not clean[req].strip():
            return reject("missing or invalid required fields: phone, message")
    if "visitor_name" in clean and clean["visitor_name"] is not None and not isinstance(clean["visitor_name"], str):
        return reject("visitor_name must be a string")
    for opt_bool in ("sms_consent", "opt_out", "dnc"):
        if opt_bool in clean and not isinstance(clean[opt_bool], bool):
            return reject(f"{opt_bool} must be a boolean")

    visitor_name = str(clean.get("visitor_name") or "Visitor").strip()[:60]
    phone_raw = clean["phone"].strip()
    cleaned_msg = clean["message"].strip()
    consent = clean.get("sms_consent") is True

    e164 = normalize_phone(phone_raw)
    if not e164:
        return reject("invalid phone number")

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "phone_masked": mask_e164(e164),
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(cleaned_msg):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "phone_masked": mask_e164(e164),
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    if not consent:
        return {
            "ok": True,
            "status": "suppressed_no_consent",
            "phone_masked": mask_e164(e164),
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    sms_draft = (
        f"Hi {visitor_name}, thanks for messaging us on our site! "
        "We received your question and can continue right here via text. Reply STOP to opt out."
    )
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "phone_masked": mask_e164(e164),
        "visitor_name": visitor_name,
        "question_excerpt": cleaned_msg[:180],
        "sms_draft": sms_draft,
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Webchat-to-SMS Lead Pod runner")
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
