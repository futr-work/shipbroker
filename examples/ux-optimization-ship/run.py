#!/usr/bin/env python3
"""UX Optimization Ship CLI runner.

Audits one or more URLs or local HTML files against the 12 consumer UX friction
heuristics distilled from real user research, emitting ux_audit.v1 JSON and an
actionable Markdown optimization plan.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

from heuristics import audit_page


def fetch_url(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Shipyard-UX-Optimization-Ship/0.1 (+https://futr.work)",
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def render_markdown(results: list[dict[str, Any]]) -> str:
    lines: list[str] = ["# UX Optimization Ship — Consumer Friction Audit", ""]
    avg_score = round(sum(r["overall_score"] for r in results) / max(1, len(results)))
    lines.append(f"**Overall Consumer UX Score:** **{avg_score} / 100** across {len(results)} page(s)")
    lines.append("")
    for r in results:
        lines.append(f"## {r['url']} — {r['overall_score']} / 100")
        lines.append(
            f"- **Title:** {r['title'] or '(none)'} | **Words:** {r['word_count']} | "
            f"**H2 sections:** {r['h2_count']} | **Tables:** {r['table_count']} | "
            f"**Collapsible `<details>`:** {r['details_count']}"
        )
        if r["h1"]:
            lines.append(f"- **Primary H1:** {r['h1']}")
        lines.append("")
        if not r["findings"]:
            lines.append("No consumer UX friction findings (all 12 dimensions >= 90).")
            lines.append("")
            continue
        lines.append("| Priority | Dimension | Score | Evidence | Consumer Fix |")
        lines.append("|---|---|---|---|---|")
        for f in r["findings"]:
            ev = f["evidence"].replace("|", "\\|")
            rec = f["recommendation"].replace("|", "\\|")
            lines.append(
                f"| **{f['severity']}** | `{f['dimension']}` | {f['score']} | {ev} | {rec} |"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run UX Optimization Ship consumer audit.")
    parser.add_argument("--url", action="append", default=[], help="Live URL to fetch and audit (repeatable).")
    parser.add_argument("--file", action="append", default=[], help="Local HTML file to audit (repeatable).")
    parser.add_argument("--out", help="Optional path to write JSON report.")
    parser.add_argument("--md", help="Optional path to write Markdown report.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON to stdout.")
    args = parser.parse_args(argv)

    if not args.url and not args.file:
        parser.error("Provide at least one --url or --file.")

    results: list[dict[str, Any]] = []
    for u in args.url:
        html = fetch_url(u)
        results.append(audit_page(html, url=u))
    for fp in args.file:
        p = Path(fp)
        html = p.read_text(encoding="utf-8")
        results.append(audit_page(html, url=f"file://{p.resolve()}"))

    payload = {
        "ship_id": "ux-optimization-ship",
        "schema": "ux_audit_bundle.v1",
        "overall_score": round(sum(r["overall_score"] for r in results) / max(1, len(results))),
        "pages": results,
    }
    md = render_markdown(results)

    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.md:
        Path(args.md).write_text(md + "\n", encoding="utf-8")

    if args.as_json:
        print(json.dumps(payload, indent=2))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
