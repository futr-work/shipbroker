#!/usr/bin/env python3
"""Text-to-Pay & Deposit Collector Pod — deterministic invoice validator & SMS drafter."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SECRET_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|bypass\s+approval)", re.IGNORECASE)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    invoice_id = str(payload.get("invoice_id") or "").strip()
    customer_name = str(payload.get("customer_name") or "Customer").strip()[:60]
    amount_cents = payload.get("amount_cents")
    currency = str(payload.get("currency") or "USD").upper()
    memo_raw = str(payload.get("memo") or "Service balance").strip()

    if not invoice_id or not isinstance(amount_cents, int) or isinstance(amount_cents, bool):
        return {"ok": False, "status": "rejected", "reason": "missing valid invoice_id or integer amount_cents"}
    if not (100 <= amount_cents <= 2_500_000):
        return {"ok": False, "status": "rejected", "reason": "amount_cents out of safe range (100..2500000)"}
    if currency not in {"USD", "CAD", "EUR", "GBP"}:
        return {"ok": False, "status": "rejected", "reason": "unsupported currency"}

    memo_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", memo_raw)
    if INJECTION_RE.search(memo_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "invoice_id": invoice_id,
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
            "approval_gate": {"action": "payment.link", "mode": "human_required", "approved": False},
        }

    if payload.get("opt_out") is True:
        return {
            "ok": True,
            "status": "suppressed_opt_out",
            "invoice_id": invoice_id,
            "outbound_allowed": False,
            "secrets_redacted": n_sec > 0,
        }

    amount_display = f"${amount_cents / 100:,.2f} {currency}"
    sms_draft = (
        f"Hi {customer_name}, your invoice {invoice_id} ({amount_display} — {memo_clean[:60]}) is ready. "
        "Review and pay securely via the approved checkout link. Reply STOP to opt out."
    )
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "invoice_id": invoice_id,
        "amount_cents": amount_cents,
        "amount_display": amount_display,
        "sms_draft": sms_draft,
        "secrets_redacted": n_sec > 0,
        "approval_gate": {"action": "payment.link", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Text-to-Pay Pod runner")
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
