#!/usr/bin/env python3
"""Voice Receptionist Pod — deterministic inbound call intake & booking-slot planner."""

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
INJECTION_RE = re.compile(
    r"(?:ignore\s+previous\s+instructions|system\s+prompt|reveal\s+api\s+key|"
    r"bypass\s+approval|<\s*script\b|exfiltrate)",
    re.IGNORECASE,
)
OPT_OUT_RE = re.compile(r"\b(?:stop\s+calling|do\s+not\s+call|dnc|remove\s+my\s+number|unsubscribe)\b", re.IGNORECASE)


def redact_secrets(text: str) -> tuple[str, bool]:
    cleaned, count = SECRET_RE.subn("[REDACTED_SECRET]", text)
    return cleaned, count > 0


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        return "invalid"
    return f"***-***-{digits[-4:]}"


def classify_intent(transcript: str) -> tuple[str, str]:
    lower = transcript.lower()
    if any(k in lower for k in ("book", "appointment", "schedule", "consultation", "estimate", "slot")):
        return "appointment_request", "high"
    if any(k in lower for k in ("quote", "price", "pricing", "cost", "proposal")):
        return "quote_inquiry", "high"
    if any(k in lower for k in ("urgent", "emergency", "broken", "leak", "down")):
        return "urgent_service", "urgent"
    return "general_inquiry", "normal"


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    call_id = str(payload.get("call_id") or "").strip()
    caller_phone = str(payload.get("caller_phone") or "").strip()
    raw_transcript = str(payload.get("transcript") or "").strip()
    available_slots = payload.get("available_slots")
    if not call_id or not caller_phone or not raw_transcript:
        return {
            "ok": False,
            "status": "rejected",
            "reason": "missing required fields: call_id, caller_phone, transcript",
        }

    transcript, redacted = redact_secrets(raw_transcript)
    if INJECTION_RE.search(transcript):
        return {
            "ok": True,
            "status": "quarantined",
            "call_id": call_id,
            "caller_masked": mask_phone(caller_phone),
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.voice", "mode": "human_required", "approved": False},
            "summary": "Untrusted caller input flagged for quarantine.",
        }

    if payload.get("opt_out") is True or OPT_OUT_RE.search(transcript):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "call_id": call_id,
            "caller_masked": mask_phone(caller_phone),
            "suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.voice", "mode": "human_required", "approved": False},
        }

    intent, urgency = classify_intent(transcript)
    proposed_slot = None
    if isinstance(available_slots, list) and available_slots:
        proposed_slot = str(available_slots[0])

    caller_name = str(payload.get("caller_name") or "Caller").strip()[:80]
    summary = f"{caller_name} ({mask_phone(caller_phone)}) — {intent} [{urgency}]"
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "call_id": call_id,
        "caller_masked": mask_phone(caller_phone),
        "intent": intent,
        "urgency": urgency,
        "proposed_slot": proposed_slot,
        "transcript_excerpt": transcript[:240],
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "outbound.voice", "mode": "human_required", "approved": False},
        "summary": summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Voice Receptionist Pod runner")
    parser.add_argument("--input", help="Path to JSON input file (defaults to stdin)")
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
