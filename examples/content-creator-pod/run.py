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
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b)", re.IGNORECASE)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    topic = str(payload.get("milestone") or "").strip()
    brand = str(payload.get("brand_name") or "Our team").strip()[:60]
    audience = str(payload.get("audience") or "operators").strip()[:60]
    keyword = str(payload.get("target_keyword") or "").strip()[:60]
    if not topic:
        return {"ok": False, "status": "rejected", "reason": "missing required field: milestone"}

    topic_clean, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", topic)
    if INJECTION_RE.search(topic_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "quarantined": True,
            "secrets_redacted": n_sec > 0,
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
        "secrets_redacted": n_sec > 0,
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
    except Exception as exc:
        print(json.dumps({"ok": False, "status": "rejected", "reason": f"invalid input: {exc}"}))
        return 2
    res = process_payload(data)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
