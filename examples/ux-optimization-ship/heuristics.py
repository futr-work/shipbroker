"""Consumer-first UX Optimization heuristics engine (stdlib-only)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any


@dataclass
class ExtractedPage:
    url: str
    title: str = ""
    has_viewport: bool = False
    h1_texts: list[str] = field(default_factory=list)
    h2_texts: list[str] = field(default_factory=list)
    links: list[dict[str, str]] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)
    details_count: int = 0
    table_count: int = 0
    form_count: int = 0
    input_placeholders: list[str] = field(default_factory=list)
    visible_text: str = ""
    raw_css: str = ""
    raw_html: str = ""


class _PageParser(HTMLParser):
    def __init__(self, url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ExtractedPage(url=url)
        self._skip_stack: list[str] = []
        self._in_title = False
        self._in_style = False
        self._in_h1 = False
        self._in_h2 = False
        self._in_button = False
        self._in_a = False
        self._in_footer = 0
        self._cur_href = ""
        self._cur_buf: list[str] = []
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "meta" and attr_map.get("name", "").lower() == "viewport":
            self.page.has_viewport = True
        if t == "script":
            self._skip_stack.append("script")
            return
        if t == "style":
            self._in_style = True
            return
        if t == "footer":
            self._in_footer += 1
        if t == "details":
            self.page.details_count += 1
        if t == "table":
            self.page.table_count += 1
        if t == "form":
            self.page.form_count += 1
        if t in ("input", "textarea") and attr_map.get("placeholder"):
            self.page.input_placeholders.append(attr_map["placeholder"])
        if t == "title":
            self._in_title = True
            self._cur_buf = []
        elif t == "h1":
            self._in_h1 = True
            self._cur_buf = []
        elif t == "h2":
            self._in_h2 = True
            self._cur_buf = []
        elif t == "button":
            self._in_button = True
            self._cur_buf = []
        elif t == "a":
            self._in_a = True
            self._cur_href = attr_map.get("href", "")
            self._cur_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._skip_stack and self._skip_stack[-1] == "script":
            self._skip_stack.pop()
            return
        if t == "style":
            self._in_style = False
            return
        if t == "footer" and self._in_footer > 0:
            self._in_footer -= 1
        if t == "title" and self._in_title:
            self.page.title = " ".join("".join(self._cur_buf).split())
            self._in_title = False
        elif t == "h1" and self._in_h1:
            txt = " ".join("".join(self._cur_buf).split())
            if txt:
                self.page.h1_texts.append(txt)
            self._in_h1 = False
        elif t == "h2" and self._in_h2:
            txt = " ".join("".join(self._cur_buf).split())
            if txt:
                self.page.h2_texts.append(txt)
            self._in_h2 = False
        elif t == "button" and self._in_button:
            txt = " ".join("".join(self._cur_buf).split())
            if txt:
                self.page.buttons.append(txt)
            self._in_button = False
        elif t == "a" and self._in_a:
            txt = " ".join("".join(self._cur_buf).split())
            self.page.links.append(
                {
                    "href": self._cur_href,
                    "text": txt,
                    "in_footer": "true" if self._in_footer > 0 else "false",
                }
            )
            self._in_a = False
            self._cur_href = ""

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_style:
            self.page.raw_css += data + "\n"
            return
        if self._in_title or self._in_h1 or self._in_h2 or self._in_button or self._in_a:
            self._cur_buf.append(data)
        cleaned = data.strip()
        if cleaned:
            self._text_parts.append(cleaned)

    def finalize(self, raw_html: str) -> ExtractedPage:
        self.page.visible_text = " ".join(self._text_parts)
        self.page.raw_html = raw_html
        return self.page


def parse_html(html: str, url: str = "inline://page") -> ExtractedPage:
    parser = _PageParser(url)
    parser.feed(html)
    parser.close()
    return parser.finalize(html)


# Jargon patterns that frequently leak from developer mental models into buyer-facing copy.
JARGON_PATTERNS: list[tuple[str, str]] = [
    (r"\bapi\s*keys?\b", "API key"),
    (r"\bwebhooks?\b", "webhook"),
    (r"\baes[-\s]?gcm\b", "AES-GCM"),
    (r"\bhmac\b", "HMAC"),
    (r"\bsha[-\s]?256\b", "SHA-256"),
    (r"\bmcp\b", "MCP"),
    (r"\bmit\s+license\b", "MIT license"),
    (r"\bopen[-\s]?source\s+standard\b", "open-source standard"),
    (r"\bcloudflare\s+workers?\b", "Cloudflare Worker"),
    (r"\bjson\b", "JSON"),
    (r"\bcurl\b", "curl"),
    (r"\bsdk\b", "SDK"),
    (r"\bcli\b", "CLI"),
    (r"\bendpoint\b", "endpoint"),
    (r"\bpayloads?\b", "payload"),
    (r"\bcanister\b", "canister"),
    (r"\bcorpus\b", "corpus"),
    (r"\bguardrails?\b", "guardrail"),
    (r"\bshipyard\b", "Shipyard"),
    (r"\btin\s+can\b", "Tin Can"),
    (r"\breal[-\s]?time\s+polling\b", "real-time polling"),
    (r"\bsync\s+code\b", "sync code"),
    (r"\bschema\b", "schema"),
    (r"\bhash(?:ed|es)?\b", "hash"),
]

TELEMETRY_PATTERNS: list[tuple[str, str]] = [
    (r"\b(?:agent|job)\s+runs?\b", "runs"),
    (r"\boutputs?\b", "outputs"),
    (r"\bdebug\s+logs?\b", "debug logs"),
    (r"\braw\s+logs?\b", "raw logs"),
    (r"\bstatus\s+200\b", "status 200"),
    (r"\btelemetry\b", "telemetry"),
]

SETUP_NEXT_PATTERNS = [
    r"first\s+\d+\s*(?:min|minute|sec|second)",
    r"what\s+happens\s+(?:next|when|after)",
    r"how\s+it\s+works",
    r"step\s*1",
    r"in\s+\d+\s*(?:minutes?|seconds?)",
    r"takes\s+\d+\s*(?:minutes?|seconds?)",
]

VISUAL_PROOF_PATTERNS = [
    r"live\s+(?:board|feed|preview|demo|example|market)",
    r"watch\s+.*demo",
    r"example\s+(?:card|receipt|listing|preview)",
    r"try\s+it",
    r"sample",
]

TRUST_DIAL_PATTERNS = [
    r"private\s+mode|unlisted|invite[-\s]?only",
    r"approve\s+(?:first|before|to\s+send)|you\s+approve|you\s+control",
    r"draft\s+(?:&|and)\s+export|stay\s+hidden|hidden\s+by\s+default",
    r"reveal\s+(?:level|only|after)",
]

SOLO_BRIDGE_PATTERNS = [
    r"even\s+if\s+they|don'?t\s+have\s+(?:an\s+account|the\s+app)",
    r"invite\s+link|share\s+link|send\s+(?:a\s+)?link|works?\s+with\s+your\s+existing",
    r"export\s+(?:pdf|csv|email)|keep\s+your\s+existing",
]

CODE_FRICTION_PATTERNS = [
    r"paste\s+(?:your\s+)?(?:api|secret|sync)\s*(?:key|token|code)",
    r"export\s+(?:the\s+)?(?:dock\s+)?sync\s+code",
    r"copy\s+this\s+(?:snippet|command|token|key)",
    r"bearer\s+",
]


def _find_matches(text: str, patterns: list[tuple[str, str]]) -> list[str]:
    found: list[str] = []
    for pat, label in patterns:
        if re.search(pat, text, flags=re.IGNORECASE):
            found.append(label)
    return found


def _has_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def audit_page(html: str, url: str = "inline://page") -> dict[str, Any]:
    """Audit a single HTML page against the 12 consumer UX friction signals."""
    page = parse_html(html, url=url)
    text = page.visible_text
    text_lower = text.lower()
    words = text.split()
    word_count = len(words)

    findings: list[dict[str, Any]] = []
    dimension_scores: dict[str, int] = {}

    def record(
        dim: str,
        score: int,
        severity: str,
        title: str,
        evidence: str,
        recommendation: str,
        consumer_quote: str,
    ) -> None:
        clamped = max(0, min(100, score))
        dimension_scores[dim] = clamped
        if clamped < 90:
            findings.append(
                {
                    "dimension": dim,
                    "score": clamped,
                    "severity": severity,
                    "title": title,
                    "evidence": evidence,
                    "recommendation": recommendation,
                    "consumer_quote": consumer_quote,
                }
            )

    # 1. Jargon & Architecture Leakage
    jargon_hits = _find_matches(text, JARGON_PATTERNS)
    jargon_score = max(15, 100 - len(jargon_hits) * 14)
    record(
        "jargon_leakage",
        jargon_score,
        "P0" if len(jargon_hits) >= 4 else ("P1" if len(jargon_hits) >= 2 else "P2"),
        "Internal/developer jargon exposed in buyer-facing copy",
        f"Detected {len(jargon_hits)} technical terms: {', '.join(jargon_hits)}" if jargon_hits else "Clean copy",
        "Translate technical nouns into plain-English buyer outcomes (e.g., 'Connect Ringba in 30 seconds' instead of 'API key / webhook / AES-GCM').",
        "Am I already supposed to know what this is by this point? This all just goes over my head.",
    )

    # 2. Scary Dev Links (unwarned GitHub/code links in body)
    scary_links = [
        lnk
        for lnk in page.links
        if any(dom in lnk["href"].lower() for dom in ("github.com", "gitlab.com", "npmjs.com", "docs.rs"))
        and lnk["in_footer"] != "true"
        and "developer" not in lnk["text"].lower()
    ]
    scary_score = 100 if not scary_links else max(20, 100 - len(scary_links) * 35)
    record(
        "scary_dev_links",
        scary_score,
        "P0" if scary_links else "P2",
        "Unwarned developer/GitHub link in main consumer body",
        f"Found {len(scary_links)} body dev links: {[l['href'] for l in scary_links]}" if scary_links else "None",
        "Move code/GitHub links to a quiet, clearly labeled footer link ('For Developers: View source ->').",
        "I would never want to use something like that — it's scary looking.",
    )

    # 3. Setup Fear / What Happens Next
    has_setup_guide = _has_any(text, SETUP_NEXT_PATTERNS)
    setup_score = 95 if has_setup_guide else 45
    record(
        "setup_fear_what_happens_next",
        setup_score,
        "P1" if not has_setup_guide else "P2",
        "Missing 'What happens in your first 2 minutes' onboarding clarity",
        "Found step-by-step onboarding cue" if has_setup_guide else "No concrete 'what happens next / takes N minutes' copy found",
        "Add a crisp 3-step 'What happens in your first 2 minutes' strip directly under the hero CTA so buyers know there is zero heavy setup.",
        "If I buy/join right now, what is going to happen? Am I going to be putting in a lot of work?",
    )

    # 4. Show, Don't Tell (Visual / Live Proof)
    has_visual_proof = _has_any(text, VISUAL_PROOF_PATTERNS) or page.table_count > 0 or page.form_count > 0
    visual_score = 95 if has_visual_proof else 45
    record(
        "show_dont_tell_proof",
        visual_score,
        "P1" if not has_visual_proof else "P2",
        "Limited visual/interactive proof of what the product actually looks like",
        f"tables={page.table_count}, forms={page.form_count}, proof_cues={_has_any(text, VISUAL_PROOF_PATTERNS)}",
        "Surface a live interactive preview or concrete sample card/receipt above the fold.",
        "I'd like to see it when it's done — I would like to see what it looks like.",
    )

    # 5. Pricing Friction & Free Wedge
    has_free = bool(re.search(r"\bfree\b|\$0\b|no\s+credit\s+card|start\s+free", text_lower))
    high_prices = [int(m) for m in re.findall(r"\$([0-9]{3,4})\b", text)]
    has_high_shock = any(p >= 250 for p in high_prices) and not has_free
    pricing_score = 95 if (has_free and not has_high_shock) else (65 if has_free else 40)
    record(
        "pricing_friction_ladder",
        pricing_score,
        "P0" if has_high_shock else ("P1" if not has_free else "P2"),
        "Pricing entry friction or missing zero-risk free wedge",
        f"has_free={has_free}, high_prices={high_prices}",
        "Lead with a zero-risk Free ($0/mo, no credit card) entry wedge and explain pay-only-on-value math in plain English.",
        "Just even seeing $349 on the homepage would almost make me exit. The free is always what I'll pick.",
    )

    # 6. Trust & Control Dial
    has_trust_dial = _has_any(text, TRUST_DIAL_PATTERNS)
    trust_score = 95 if has_trust_dial else 55
    record(
        "trust_control_dial",
        trust_score,
        "P1" if not has_trust_dial else "P2",
        "No visible Control/Privacy Dial for cautious Day-1 users",
        "Found graduated control/privacy cues" if has_trust_dial else "No explicit private/draft/approve-first control cues found",
        "Give users a clear, low-stakes starting mode (e.g. Private/Hidden or Approve-Before-Sending) before full automation or public listing.",
        "I would never let AI do that automatically at first — I want to review and control the last step myself.",
    )

    # 7. Solo Day-1 Value vs Network-Effect Trap
    has_solo_bridge = _has_any(text, SOLO_BRIDGE_PATTERNS)
    solo_score = 92 if has_solo_bridge else 60
    record(
        "solo_day1_vs_network_effect",
        solo_score,
        "P1" if not has_solo_bridge else "P2",
        "Unclear how the product works before counterparties join",
        "Found existing-tool/link-sharing bridge copy" if has_solo_bridge else "No explicit explanation of working with existing tools or non-user counterparties",
        "Explicitly show how users get value on Day 1 with their existing tools and can invite partners with a simple link.",
        "So now, in this scenario, everyone has to have this app?",
    )

    # 8. Code / API-Key Copy Friction
    code_friction_hits = [p for p in CODE_FRICTION_PATTERNS if re.search(p, text_lower)]
    # Also check input placeholders asking for API keys without friendly guidance
    key_placeholders = [ph for ph in page.input_placeholders if re.search(r"api\s*key|secret|token|bearer", ph, re.I)]
    friction_count = len(code_friction_hits) + len(key_placeholders)
    code_score = max(35, 100 - friction_count * 25)
    record(
        "code_key_copy_friction",
        code_score,
        "P1" if friction_count >= 1 else "P2",
        "Raw API key / sync code friction presented to end users",
        f"code_phrases={len(code_friction_hits)}, key_placeholders={key_placeholders}",
        "Wrap any key/connector step with a 1-click guided option or plain-English 'Where do I find this? (30 sec)' helper instead of raw key jargon.",
        "You export the dock sync code — see, now you are talking back-end with code.",
    )

    # 9. Plain-English Receipts vs Developer Telemetry
    telemetry_hits = _find_matches(text, TELEMETRY_PATTERNS)
    receipt_score = max(40, 100 - len(telemetry_hits) * 20)
    record(
        "receipts_not_telemetry",
        receipt_score,
        "P1" if telemetry_hits else "P2",
        "Developer telemetry language instead of plain-English receipts",
        f"Found telemetry terms: {', '.join(telemetry_hits)}" if telemetry_hits else "No raw telemetry terms",
        "Replace 'runs / outputs / logs' with plain-English confirmation receipts (e.g., 'Sent ✓', 'Verified ✓', 'Protected ✓').",
        "Why would I need runs and outputs? I just need to know it got sent and was accurate.",
    )

    # 10. Mobile / Phone-First Readiness
    has_media_query = "@media" in page.raw_css
    has_overflow_guard = bool(re.search(r"overflow-x\s*:\s*(?:auto|hidden)", page.raw_css))
    mobile_score = 100
    mobile_issues: list[str] = []
    if not page.has_viewport:
        mobile_score -= 40
        mobile_issues.append("missing <meta name='viewport'>")
    if not has_media_query:
        mobile_score -= 25
        mobile_issues.append("no @media responsive breakpoints in CSS")
    if page.table_count > 0 and not has_overflow_guard:
        mobile_score -= 20
        mobile_issues.append(f"{page.table_count} table(s) without horizontal scroll/overflow guard")
    record(
        "mobile_readiness",
        mobile_score,
        "P0" if not page.has_viewport else ("P1" if mobile_issues else "P2"),
        "Mobile / phone-browser ergonomics issues",
        ", ".join(mobile_issues) if mobile_issues else "Viewport, media queries, and table overflow look healthy",
        "Ensure viewport meta, responsive breakpoints, >=44px tap targets, and horizontally scrollable or stacked mobile tables.",
        "So it's an app on my phone? I think most people like the phone.",
    )

    # 11. Cognitive Load & Progressive Disclosure
    h1_words = len(page.h1_texts[0].split()) if page.h1_texts else 0
    h2_count = len(page.h2_texts)
    cog_score = 100
    cog_notes: list[str] = []
    if word_count > 1600 and page.details_count < 3:
        cog_score -= 25
        cog_notes.append(f"high word count ({word_count} words) with low progressive disclosure (details={page.details_count})")
    elif word_count > 2200:
        cog_score -= 18
        cog_notes.append(f"very long single page ({word_count} words, {h2_count} H2 sections)")
    if h1_words > 14:
        cog_score -= 15
        cog_notes.append(f"long H1 headline ({h1_words} words)")
    if h2_count > 10:
        cog_score -= 15
        cog_notes.append(f"many top-level sections ({h2_count} H2s) — risk of scroll fatigue")
    record(
        "cognitive_load_density",
        cog_score,
        "P1" if cog_score < 75 else "P2",
        "High cognitive load / dense scroll fatigue",
        "; ".join(cog_notes) if cog_notes else f"{word_count} words, {h2_count} H2s, {page.details_count} collapsible details",
        "Tighten above-the-fold copy, keep H1 punchy (<=12 words), add plain-English jump pills or concise summaries, and tuck deep specs into collapsible panels.",
        "It's like not my world — I'm just trying to break it down.",
    )

    # 12. Live Credibility ("Is This Real Right Now?")
    has_live_proof = bool(
        re.search(r"\blive\b|\bverified\b|\bescrow\b|\b\d+\+?\s*(?:buyers|publishers|partners|calls|active)", text_lower)
    )
    cred_score = 95 if has_live_proof else 55
    record(
        "live_credibility_status",
        cred_score,
        "P1" if not has_live_proof else "P2",
        "Missing concrete proof of live activity / trust cues",
        "Found live/verified proof cues" if has_live_proof else "No live activity or verification cues found",
        "Show honest live counts, verified badges, or clear human-backed trust assurances.",
        "So this is up and running right now? Has anyone bought it?",
    )

    overall_score = round(sum(dimension_scores.values()) / len(dimension_scores))
    sev_order = {"P0": 0, "P1": 1, "P2": 2}
    findings.sort(key=lambda f: (sev_order.get(f["severity"], 9), f["score"]))

    return {
        "schema": "ux_audit.v1",
        "url": url,
        "title": page.title,
        "word_count": word_count,
        "h1": page.h1_texts[0] if page.h1_texts else "",
        "h2_count": h2_count,
        "details_count": page.details_count,
        "table_count": page.table_count,
        "overall_score": overall_score,
        "dimension_scores": dimension_scores,
        "findings": findings,
    }
