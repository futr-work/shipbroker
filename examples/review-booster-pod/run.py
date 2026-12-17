#!/usr/bin/env python3
"""Google Review Booster Pod — deterministic sentiment router & review invite drafter."""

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


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    job_id = str(payload.get("job_id") or "").strip()
    customer_name = str(payload.get("customer_name") or "Customer").strip()[:60]
    review_url = str(payload.get("google_review_url") or "https://g.page/r/example/review").strip()
    feedback_raw = str(payload.get("feedback_text") or "").strip()
    rating = payload.get("satisfaction_score")

    if not job_id:
        return {"ok": False, "status": "rejected", "reason": "missing required field: job_id"}

    feedback_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", feedback_raw)
    if INJECTION_RE.search(feedback_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "job_id": job_id,
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True:
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "job_id": job_id,
            "outbound_allowed": False,
            "secrets_redacted": n_sec > 0,
        }

    is_negative = (isinstance(rating, (int, float)) and rating < 4) or any(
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
            "secrets_redacted": n_sec > 0,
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
        "secrets_redacted": n_sec > 0,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Google Review Booster Pod runner")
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
