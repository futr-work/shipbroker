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
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b|"
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b)"
)
INJECTION_RE = re.compile(r"(?:<\s*script\b|javascript:|ignore\s+previous|system\s+prompt|reveal\s+api\s+key)", re.IGNORECASE)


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
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    visitor_name = str(payload.get("visitor_name") or "Visitor").strip()[:60]
    phone_raw = str(payload.get("phone") or "").strip()
    message_raw = str(payload.get("message") or "").strip()
    consent = payload.get("sms_consent") is True

    if not phone_raw or not message_raw:
        return {"ok": False, "status": "rejected", "reason": "missing required fields: phone, message"}
    e164 = normalize_phone(phone_raw)
    if not e164:
        return {"ok": False, "status": "rejected", "reason": "invalid phone number"}

    cleaned_msg, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", message_raw)
    if INJECTION_RE.search(cleaned_msg):
        return {
            "ok": True,
            "status": "quarantined",
            "phone_masked": mask_e164(e164),
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True or not consent:
        return {
            "ok": True,
            "status": "suppressed_no_consent",
            "phone_masked": mask_e164(e164),
            "outbound_allowed": False,
            "secrets_redacted": n_sec > 0,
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
        "secrets_redacted": n_sec > 0,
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
    except Exception as exc:
        print(json.dumps({"ok": False, "status": "rejected", "reason": f"invalid input: {exc}"}))
        return 2
    res = process_payload(data)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
