#!/usr/bin/env python3
"""Content Creator & Growth Pod — deterministic multi-channel draft formatter."""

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
    if not isinstance(clean.get("milestone"), str) or not clean["milestone"].strip():
        return reject("missing or invalid required field: milestone")
    for opt_str in ("brand_name", "audience", "target_keyword"):
        if opt_str in clean and clean[opt_str] is not None and not isinstance(clean[opt_str], str):
            return reject(f"{opt_str} must be a string")

    topic_clean = clean["milestone"].strip()
    brand = str(clean.get("brand_name") or "Our team").strip()[:60]
    audience = str(clean.get("audience") or "operators").strip()[:60]
    keyword = str(clean.get("target_keyword") or "").strip()[:60]

    if has_injection:
        return {
            "ok": True,
            "status": "quarantined",
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "social.publish", "mode": "human_required", "approved": False},
        }

    linkedin_draft = f"{brand} milestone: {topic_clean}\n\nBuilt for {audience} who need verifiable results without extra overhead."
    x_draft = f"{brand}: {topic_clean[:180]}"
    seo_outline = {
        "title": f"{topic_clean[:70]} — {brand}",
        "target_keyword": keyword or "workflow automation",
        "sections": ["What changed", "Measured outcome", "How teams apply it"],
    }
    return {
        "ok": True,
        "status": "awaiting_human_approval",
        "unpublished_drafts": {
            "linkedin": linkedin_draft,
            "x_post": x_draft[:280],
            "seo_article_outline": seo_outline,
        },
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "social.publish", "mode": "human_required", "approved": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Content Creator & Growth Pod runner")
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
