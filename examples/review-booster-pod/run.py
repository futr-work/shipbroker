#!/usr/bin/env python3
"""Google Review Booster Pod — deterministic sentiment router & review invite drafter."""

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


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    if not isinstance(clean.get("job_id"), str) or not clean["job_id"].strip():
        return reject("missing or invalid required field: job_id")
    for opt_str in ("customer_name", "google_review_url", "feedback_text"):
        if opt_str in clean and clean[opt_str] is not None and not isinstance(clean[opt_str], str):
            return reject(f"{opt_str} must be a string")
    for opt_bool in ("opt_out", "dnc"):
        if opt_bool in clean and not isinstance(clean[opt_bool], bool):
            return reject(f"{opt_bool} must be a boolean")

    rating = clean.get("satisfaction_score")
    if rating is not None:
        if isinstance(rating, bool) or not isinstance(rating, (int, float)) or math.isnan(float(rating)) or math.isinf(float(rating)):
            return reject("satisfaction_score must be a finite number")

    job_id = clean["job_id"].strip()
    customer_name = str(clean.get("customer_name") or "Customer").strip()[:60]
    review_url = str(clean.get("google_review_url") or "https://g.page/r/example/review").strip()
    feedback_clean = str(clean.get("feedback_text") or "").strip()

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "job_id": job_id,
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if clean.get("opt_out") is True or clean.get("dnc") is True or OPT_OUT_RE.search(feedback_clean):
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "job_id": job_id,
            "suppressed": True,
            "dnc_suppressed": True,
            "outbound_allowed": False,
            "secrets_redacted": redacted,
        }

    is_negative = (rating is not None and float(rating) < 4) or any(
        w in feedback_clean.lower() for w in ("broken", "terrible", "late", "unhappy", "refund", "complaint")
    )
    if is_negative:
        return {
            "ok": True,
            "status": "internal_escalation",
            "job_id": job_id,
            "route": "private_support_queue",
            "public_review_prompt": False,
            "feedback_excerpt": feedback_clean[:200],
            "secrets_redacted": redacted,
            "quarantined": False,
            "approval_gate": {"action": "feedback.triage", "mode": "auto_after_sea_trial", "approved": True},
        }

    sms_draft = (
        f"Hi {customer_name}, thanks for choosing us! "
        f"If you had a great experience, would you share a quick review? {review_url} Reply STOP to opt out."
    )
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "job_id": job_id,
        "route": "google_review_invite",
        "public_review_prompt": True,
        "sms_draft": sms_draft,
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Google Review Booster Pod runner")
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
