#!/usr/bin/env python3
"""No-Show Shield & Booking Pod — deterministic confirmation & reschedule handler."""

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


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    for req in ("appointment_id", "scheduled_at"):
        if not isinstance(clean.get(req), str) or not clean[req].strip():
            return reject("missing or invalid required fields: appointment_id, scheduled_at")
    for opt_str in ("client_name", "reply_text"):
        if opt_str in clean and clean[opt_str] is not None and not isinstance(clean[opt_str], str):
            return reject(f"{opt_str} must be a string")
    for opt_bool in ("opt_out", "dnc"):
        if opt_bool in clean and not isinstance(clean[opt_bool], bool):
            return reject(f"{opt_bool} must be a boolean")

    alternate_slots = clean.get("alternate_slots")
    if alternate_slots is not None:
        if not isinstance(alternate_slots, list) or any(not isinstance(s, str) for s in alternate_slots):
            return reject("alternate_slots must be a list of strings")
    else:
        alternate_slots = []

    appt_id = clean["appointment_id"].strip()
    scheduled_at = clean["scheduled_at"].strip()
    client_name = str(clean.get("client_name") or "Client").strip()[:60]
    reply_clean = str(clean.get("reply_text") or "").strip()

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "appointment_id": appt_id,
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(reply_clean):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "appointment_id": appt_id,
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    lower = reply_clean.lower()
    if any(w in lower for w in ("confirm", "yes", "see you", "be there", "ok")):
        booking_state = "confirmed"
        release_slot = False
        sms_draft = f"Thanks {client_name}! Your appointment at {scheduled_at} is confirmed. See you then."
    elif any(w in lower for w in ("reschedule", "move", "change", "later", "conflict")):
        booking_state = "reschedule_requested"
        release_slot = True
        slot_hint = f" Available times: {', '.join(s.strip() for s in alternate_slots[:2])}." if alternate_slots else ""
        sms_draft = f"No problem {client_name} — we freed your {scheduled_at} slot.{slot_hint} Reply with what works best."
    else:
        booking_state = "reminder_pending"
        release_slot = False
        sms_draft = f"Hi {client_name}, reminder for your upcoming appointment at {scheduled_at}. Reply YES to confirm or RESCHEDULE to move."

    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "appointment_id": appt_id,
        "booking_state": booking_state,
        "release_original_slot": release_slot,
        "proposed_alternates": [s.strip() for s in alternate_slots[:2]],
        "sms_draft": sms_draft,
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="No-Show Shield Pod runner")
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
