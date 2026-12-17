#!/usr/bin/env python3
"""Database Reactivation Pod — deterministic batch filter & 9-word SMS drafter."""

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


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return f"***-***-{digits[-4:]}" if len(digits) >= 7 else "invalid"


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    leads = payload.get("leads")
    service = str(payload.get("service_topic") or "your project").strip()[:40]
    max_batch = min(max(int(payload.get("max_batch_size") or 25), 1), 100)
    if not isinstance(leads, list) or not leads:
        return {"ok": False, "status": "rejected", "reason": "missing non-empty leads list"}

    drafts: list[dict[str, Any]] = []
    suppressed = 0
    quarantined = 0
    deferred_by_cap = 0
    redacted_any = False

    for idx, item in enumerate(leads):
        if not isinstance(item, dict):
            quarantined += 1
            continue
        first_name = str(item.get("first_name") or "there").strip()[:40]
        phone = str(item.get("phone") or "").strip()
        notes, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", str(item.get("notes") or ""))
        if n_sec > 0:
            redacted_any = True

        if INJECTION_RE.search(notes) or INJECTION_RE.search(first_name):
            quarantined += 1
            continue
        if item.get("opt_out") is True or item.get("dnc") is True or mask_phone(phone) == "invalid":
            suppressed += 1
            continue
        if len(drafts) >= max_batch:
            deferred_by_cap += 1
            continue

        drafts.append({
            "lead_ref": str(item.get("id") or f"row-{idx + 1}"),
            "phone_masked": mask_phone(phone),
            "sms_draft": f"Hi {first_name}, are you still looking for {service}?",
        })

    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "queued_count": len(drafts),
        "suppressed_count": suppressed,
        "quarantined_count": quarantined,
        "deferred_by_velocity_cap": deferred_by_cap,
        "secrets_redacted": redacted_any,
        "drafts": drafts,
        "approval_gate": {"action": "outbound.sms", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Database Reactivation Pod runner")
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
