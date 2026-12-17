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
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    for req in ("call_id", "caller_phone", "transcript"):
        if not isinstance(clean.get(req), str) or not clean[req].strip():
            return reject("missing or invalid required fields: call_id, caller_phone, transcript")

    call_id = clean["call_id"].strip()
    caller_phone = clean["caller_phone"].strip()
    transcript = clean["transcript"].strip()
    if mask_phone(caller_phone) == "invalid":
        return reject("invalid caller_phone")

    if "caller_name" in clean and clean["caller_name"] is not None and not isinstance(clean["caller_name"], str):
        return reject("caller_name must be a string")

    available_slots = clean.get("available_slots")
    if available_slots is not None:
        if not isinstance(available_slots, list) or any(not isinstance(s, str) for s in available_slots):
            return reject("available_slots must be a list of strings")

    if "opt_out" in clean and not isinstance(clean["opt_out"], bool):
        return reject("opt_out must be a boolean")
    if "dnc" in clean and not isinstance(clean["dnc"], bool):
        return reject("dnc must be a boolean")

    if has_injection:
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

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(transcript):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "call_id": call_id,
            "caller_masked": mask_phone(caller_phone),
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.voice", "mode": "human_required", "approved": False},
        }

    intent, urgency = classify_intent(transcript)
    proposed_slot = available_slots[0].strip() if available_slots else None
    caller_name = str(clean.get("caller_name") or "Caller").strip()[:80]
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
        res = process_payload(data)
    except Exception as exc:
        res = reject(f"invalid input: {exc}")
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
