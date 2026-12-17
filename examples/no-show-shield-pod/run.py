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
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b)", re.IGNORECASE)
OPT_OUT_RE = re.compile(r"\b(?:stop|unsubscribe|opt\s*out|cancel\s+all\s+texts)\b", re.IGNORECASE)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    appt_id = str(payload.get("appointment_id") or "").strip()
    client_name = str(payload.get("client_name") or "Client").strip()[:60]
    reply_raw = str(payload.get("reply_text") or "").strip()
    scheduled_at = str(payload.get("scheduled_at") or "").strip()
    alternate_slots = payload.get("alternate_slots") or []

    if not appt_id or not scheduled_at:
        return {"ok": False, "status": "rejected", "reason": "missing required fields: appointment_id, scheduled_at"}

    reply_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", reply_raw)
    if INJECTION_RE.search(reply_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "appointment_id": appt_id,
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True or OPT_OUT_RE.search(reply_clean):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "appointment_id": appt_id,
            "outbound_allowed": False,
            "secrets_redacted": n_sec > 0,
        }

    lower = reply_clean.lower()
    if any(w in lower for w in ("confirm", "yes", "see you", "be there", "ok")):
        booking_state = "confirmed"
        release_slot = False
        sms_draft = f"Thanks {client_name}! Your appointment at {scheduled_at} is confirmed. See you then."
    elif any(w in lower for w in ("reschedule", "move", "change", "later", "conflict")):
        booking_state = "reschedule_requested"
        release_slot = True
        slot_hint = f" Available times: {', '.join(str(s) for s in alternate_slots[:2])}." if alternate_slots else ""
        sms_draft = f"No problem {client_name} — we freed your {scheduled_at} slot.{slot_hint} Reply with what works best."
    elif "cancel" in lower:
        booking_state = "cancelled"
        release_slot = True
        sms_draft = f"Got it {client_name}, your {scheduled_at} appointment is cancelled. Let us know anytime you'd like to rebook."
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
        "proposed_alternates": [str(s) for s in alternate_slots[:2]],
        "sms_draft": sms_draft,
        "secrets_redacted": n_sec > 0,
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
    except Exception as exc:
        print(json.dumps({"ok": False, "status": "rejected", "reason": f"invalid input: {exc}"}))
        return 2
    res = process_payload(data)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
