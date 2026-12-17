#!/usr/bin/env python3
"""Missed-Call Text-Back Pod — deterministic SMS recovery drafter."""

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
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b|bypass)", re.IGNORECASE)
OPT_OUT_RE = re.compile(r"\b(?:stop|unsubscribe|opt\s*out|do\s+not\s+text|dnc)\b", re.IGNORECASE)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return f"***-***-{digits[-4:]}" if len(digits) >= 7 else "invalid"


def redact(text: str) -> tuple[str, bool]:
    cleaned, n = SECRET_RE.subn("[REDACTED_SECRET]", text)
    return cleaned, n > 0


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    event_id = str(payload.get("event_id") or "").strip()
    caller_phone = str(payload.get("caller_phone") or "").strip()
    business_name = str(payload.get("business_name") or "Our Team").strip()[:60]
    call_status = str(payload.get("call_status") or "missed").strip().lower()
    voicemail = str(payload.get("voicemail_transcript") or "").strip()

    if not event_id or not caller_phone:
        return {"ok": False, "status": "rejected", "reason": "missing required fields: event_id, caller_phone"}
    if mask_phone(caller_phone) == "invalid":
        return {"ok": False, "status": "rejected", "reason": "invalid caller_phone"}
    if call_status not in {"missed", "busy", "no_answer", "voicemail"}:
        return {"ok": True, "status": "ignored_answered_call", "event_id": event_id, "sms_draft": None}

    voicemail_clean, redacted = redact(voicemail)
    if INJECTION_RE.search(voicemail_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "event_id": event_id,
            "caller_masked": mask_phone(caller_phone),
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True or payload.get("dnc") is True or OPT_OUT_RE.search(voicemail_clean):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "event_id": event_id,
            "caller_masked": mask_phone(caller_phone),
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    sms_draft = (
        f"Hi! Sorry we missed your call at {business_name}. "
        "How can we help today? Reply with what you need and we'll get right back to you. Reply STOP to opt out."
    )
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "event_id": event_id,
        "caller_masked": mask_phone(caller_phone),
        "call_status": call_status,
        "sms_draft": sms_draft,
        "voicemail_excerpt": voicemail_clean[:160],
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Missed-Call Text-Back Pod runner")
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
