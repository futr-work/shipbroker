#!/usr/bin/env python3
"""Authority SEO Pod — deterministic robots.txt & XML sitemap governance auditor."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

CRITICAL_AGENTS = ("*", "googlebot", "gptbot", "claudebot", "perplexitybot")
SECRET_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)"
)
INJECTION_RE = re.compile(r"(?:ignore\s+previous|system\s+prompt|reveal\s+api\s+key|<\s*script\b)", re.IGNORECASE)


def audit_robots(robots_txt: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    current_agents: list[str] = []
    for raw_line in robots_txt.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, _, val = line.partition(":")
        key = field.strip().lower()
        value = val.strip()
        if key == "user-agent":
            current_agents.append(value.lower())
        elif key == "disallow" and value == "/":
            for agent in current_agents:
                if agent in CRITICAL_AGENTS:
                    findings.append({
                        "severity": "critical",
                        "code": "robots_root_disallow",
                        "detail": f"User-agent '{agent}' is blocked from '/'",
                    })
        elif key not in ("user-agent", "disallow", "allow", "sitemap", "crawl-delay"):
            current_agents = []
    return findings


def audit_sitemap(sitemap_xml: str) -> tuple[list[dict[str, str]], int]:
    if not sitemap_xml.strip():
        return [], 0
    findings: list[dict[str, str]] = []
    try:
        root = ET.fromstring(sitemap_xml)
    except ET.ParseError as exc:
        return [{"severity": "critical", "code": "sitemap_invalid_xml", "detail": str(exc)}], 0

    urls: list[str] = []
    for elem in root.iter():
        if elem.tag.endswith("loc") and elem.text:
            urls.append(elem.text.strip())
    for u in urls:
        if not u.startswith("https://"):
            findings.append({"severity": "warning", "code": "non_https_sitemap_url", "detail": u[:120]})
    return findings, len(urls)


def process_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "status": "rejected", "reason": "payload must be a JSON object"}

    domain = str(payload.get("domain") or "").strip()
    robots_raw = str(payload.get("robots_txt") or "")
    sitemap_raw = str(payload.get("sitemap_xml") or "")
    if not domain:
        return {"ok": False, "status": "rejected", "reason": "missing required field: domain"}

    robots_clean, n1 = SECRET_RE.subn("[REDACTED_SECRET]", robots_raw)
    sitemap_clean, n2 = SECRET_RE.subn("[REDACTED_SECRET]", sitemap_raw)
    redacted = (n1 + n2) > 0
    if INJECTION_RE.search(robots_clean) or INJECTION_RE.search(sitemap_clean):
        return {
            "ok": True,
            "status": "quarantined",
            "domain": domain,
            "quarantined": True,
            "secrets_redacted": redacted,
            "approval_gate": {"action": "seo.audit_report", "mode": "read_only", "read_only": True},
        }

    findings = audit_robots(robots_clean)
    sm_findings, url_count = audit_sitemap(sitemap_clean)
    findings.extend(sm_findings)
    return {
        "ok": True,
        "status": "regressions_detected" if findings else "healthy",
        "domain": domain,
        "sitemap_urls": url_count,
        "finding_count": len(findings),
        "findings": findings,
        "secrets_redacted": redacted,
        "quarantined": False,
        "approval_gate": {"action": "seo.audit_report", "mode": "read_only", "read_only": True},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Authority SEO Pod runner")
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
