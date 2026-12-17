#!/usr/bin/env python3
"""Speed-to-Lead Responder Pod — deterministic lead scorer & whisper-brief drafter."""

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
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b|bypass)", re.IGNORECASE)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return f"***-***-{digits[-4:]}" if len(digits) >= 7 else "invalid"


def score_lead(payload: dict[str, Any], notes: str) -> tuple[int, str]:
    score = 40
    if payload.get("phone"):
        score += 20
    if payload.get("email"):
        score += 10
    if any(w in notes.lower() for w in ("urgent", "today", "this week", "quote", "ready", "budget")):
        score += 20
    if payload.get("source") in ("google_ads", "website_form", "referral"):
        score += 10
    score = min(score, 100)
    tier = "hot" if score >= 80 else ("warm" if score >= 60 else "standard")
    return score, tier


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    lead_id = str(payload.get("lead_id") or "").strip()
    name = str(payload.get("name") or "").strip()[:80]
    phone = str(payload.get("phone") or "").strip()
    notes_raw = str(payload.get("notes") or "").strip()

    if not lead_id or not name or not phone:
        return {"ok": False, "status": "rejected", "reason": "missing required fields: lead_id, name, phone"}
    if mask_phone(phone) == "invalid":
        return {"ok": False, "status": "rejected", "reason": "invalid phone"}

    notes, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", notes_raw)
    if INJECTION_RE.search(notes) or INJECTION_RE.search(name):
        return {
            "ok": True,
            "status": "quarantined",
            "lead_id": lead_id,
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True or payload.get("dnc") is True:
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "lead_id": lead_id,
            "outbound_allowed": False,
            "secrets_redacted": n_sec > 0,
        }

    score, tier = score_lead(payload, notes)
    service = str(payload.get("service") or "your inquiry").strip()[:60]
    whisper = f"New {tier.upper()} lead (score {score}/100): {name} for {service}. Source: {payload.get('source', 'form')}."
    sms_draft = f"Hi {name}, thanks for reaching out about {service}! A specialist is reviewing your request now. Reply STOP to opt out."

    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "lead_id": lead_id,
        "lead_score": score,
        "lead_tier": tier,
        "phone_masked": mask_phone(phone),
        "whisper_brief": whisper,
        "sms_draft": sms_draft,
        "secrets_redacted": n_sec > 0,
        "quarantined": False,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Speed-to-Lead Responder Pod runner")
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
