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
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    for req in ("lead_id", "name", "phone"):
        if not isinstance(clean.get(req), str) or not clean[req].strip():
            return reject("missing or invalid required fields: lead_id, name, phone")
    for opt_str in ("notes", "service", "source", "email"):
        if opt_str in clean and clean[opt_str] is not None and not isinstance(clean[opt_str], str):
            return reject(f"{opt_str} must be a string")
    for opt_bool in ("opt_out", "dnc"):
        if opt_bool in clean and not isinstance(clean[opt_bool], bool):
            return reject(f"{opt_bool} must be a boolean")

    lead_id = clean["lead_id"].strip()
    name = clean["name"].strip()[:80]
    phone = clean["phone"].strip()
    notes = str(clean.get("notes") or "").strip()

    if mask_phone(phone) == "invalid":
        return reject("invalid phone")

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "lead_id": lead_id,
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(notes):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "lead_id": lead_id,
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    score, tier = score_lead(clean, notes)
    service = str(clean.get("service") or "your inquiry").strip()[:60]
    source = str(clean.get("source") or "form").strip()[:40]
    whisper = f"New {tier.upper()} lead (score {score}/100): {name} for {service}. Source: {source}."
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
        "secrets_redacted": redacted,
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
        res = process_payload(data)
    except Exception as exc:
        res = reject(f"invalid input: {exc}")
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
