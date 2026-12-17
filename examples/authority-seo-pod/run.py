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
        return reject("payload must be a JSON object")

    clean, redacted, has_injection = sanitize_value(payload)
    if not isinstance(clean.get("domain"), str) or not clean["domain"].strip():
        return reject("missing or invalid required field: domain")
    for opt_str in ("robots_txt", "sitemap_xml"):
        if opt_str in clean and clean[opt_str] is not None and not isinstance(clean[opt_str], str):
            return reject(f"{opt_str} must be a string")

    domain = clean["domain"].strip()
    robots_clean = str(clean.get("robots_txt") or "")
    sitemap_clean = str(clean.get("sitemap_xml") or "")

    if has_injection:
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
        res = process_payload(data)
    except Exception as exc:
        res = reject(f"invalid input: {exc}")
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
