#!/usr/bin/env python3
"""Shipbroker Interactive & CLI Ship Maker (zero external dependencies).

Generates a valid, classify.py-compliant Ship package (ship.yaml, listing.yaml,
seed chart, and deterministic offline sea trials) from a plain-English description.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from conformance.classify import (
    CONTAINMENT_MODES,
    GATE_MODES,
    LISTING_SCHEMA_ID,
    PRICING_MODELS,
    SECRET_PATTERNS,
    SHIP_SCHEMA_ID,
    SYNC_TOPOLOGIES,
    TRIGGER_TYPES,
    classify_package,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

CLASS_PROFILES: dict[str, dict[str, Any]] = {
    "pilot-boat": {
        "family": "support",
        "keywords": ["intake", "triage", "classify", "route", "inbox", "ticket", "request", "helpdesk"],
        "input": {"name": "inbound_request", "format": "json"},
        "output": {"name": "routed_packet", "format": "json"},
        "action": "routing.dispatch_packet",
    },
    "survey-vessel": {
        "family": "intelligence",
        "keywords": ["analytics", "telemetry", "metrics", "health", "monitor", "dashboard", "seo", "search", "crawl"],
        "input": {"name": "telemetry_query", "format": "json"},
        "output": {"name": "telemetry_report", "format": "markdown"},
        "action": "telemetry.read_snapshot",
    },
    "research-ship": {
        "family": "intelligence",
        "keywords": ["research", "brief", "dossier", "investigate", "compare", "competitor", "docs", "literature"],
        "input": {"name": "research_topic", "format": "markdown"},
        "output": {"name": "cited_brief", "format": "markdown"},
        "action": "research.publish_brief",
    },
    "weather-ship": {
        "family": "intelligence",
        "keywords": ["plan", "roadmap", "forecast", "spec", "architecture", "estimate", "prioritize", "schedule"],
        "input": {"name": "planning_context", "format": "markdown"},
        "output": {"name": "work_packet", "format": "json"},
        "action": "plan.emit_packet",
    },
    "factory-ship": {
        "family": "engineering",
        "keywords": ["build", "code", "implement", "feature", "refactor", "fix", "patch", "migrate", "deploy"],
        "input": {"name": "work_packet", "format": "json"},
        "output": {"name": "draft_pull_request", "format": "json"},
        "action": "git.open_draft_pr",
    },
    "creative-catamaran": {
        "family": "custom",
        "keywords": ["content", "copy", "marketing", "campaign", "blog", "newsletter", "social", "ad", "brand", "write"],
        "input": {"name": "campaign_brief", "format": "markdown"},
        "output": {"name": "channel_drafts", "format": "markdown"},
        "action": "cms.publish_content",
    },
    "escort-frigate": {
        "family": "defense",
        "keywords": ["audit", "review", "verify", "qa", "inspect", "adversarial", "compliance", "policy"],
        "input": {"name": "artifact_diff", "format": "json"},
        "output": {"name": "audit_verdict", "format": "json"},
        "action": "audit.emit_verdict",
    },
    "minesweeper": {
        "family": "defense",
        "keywords": ["security", "secret", "cve", "vulnerability", "scan", "injection", "redteam", "leak"],
        "input": {"name": "repository_tree", "format": "json"},
        "output": {"name": "security_findings", "format": "json"},
        "action": "security.emit_report",
    },
    "tugboat": {
        "family": "support",
        "keywords": ["pr", "pull request", "ci", "babysit", "lint", "merge", "pipeline", "github"],
        "input": {"name": "pull_request", "format": "json"},
        "output": {"name": "verification_receipt", "format": "json"},
        "action": "git.push_fix",
    },
    "reefer": {
        "family": "cargo",
        "keywords": ["lead", "crm", "enrich", "qualify", "sales", "outbound", "prospect", "revops", "mortgage"],
        "input": {"name": "inbound_lead", "format": "json"},
        "output": {"name": "qualified_lead_draft", "format": "json"},
        "action": "crm.create_draft",
    },
    "dredger": {
        "family": "engineering",
        "keywords": ["cleanup", "prune", "hygiene", "cache", "worktree", "gc", "stale", "archive"],
        "input": {"name": "harbor_inventory", "format": "json"},
        "output": {"name": "cleanup_receipt", "format": "json"},
        "action": "harbor.prune_stale",
    },
    "ferry": {
        "family": "client",
        "keywords": ["digest", "summary", "stakeholder", "weekly", "report", "recap", "changelog", "status"],
        "input": {"name": "logbook_receipts", "format": "json"},
        "output": {"name": "stakeholder_digest", "format": "markdown"},
        "action": "digest.send_stakeholder_update",
    },
}

STOP_WORDS = {
    "a", "an", "and", "the", "for", "to", "of", "in", "on", "with", "that",
    "this", "build", "make", "create", "ship", "agent", "ai", "want", "my",
    "our", "your", "from", "into", "using", "via", "under", "across", "all",
}


def _has_kw(lower: str, kw: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", lower) is not None


def _slugify(text: str, max_len: int = 48) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    filtered = [w for w in words if w not in STOP_WORDS] or words
    slug = "-".join(filtered[:5])[:max_len].strip("-")
    if len(slug) < 3:
        slug = (slug + "-ship").strip("-")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", slug):
        slug = "custom-ship-01"
    return slug


def _yaml_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _format_yaml_list_inline(items: list[str]) -> str:
    return "[" + ", ".join(_yaml_quote(i) for i in items) + "]"


def _contains_secret(text: str) -> str | None:
    for pattern, label in SECRET_PATTERNS:
        if pattern.search(text):
            return label
    return None


def infer_spec_from_description(
    description: str,
    *,
    ship_id: str | None = None,
    vessel_class: str | None = None,
    containment: str | None = None,
    trigger: str | None = None,
    gate_mode: str | None = None,
    sync_topology: str | None = None,
    org_handle: str = "custom",
    pricing_model: str = "free",
    title: str | None = None,
) -> dict[str, Any]:
    desc = " ".join(description.strip().split())
    if len(desc) < 10:
        raise ValueError("Description must be at least 10 characters.")
    secret_hit = _contains_secret(desc)
    if secret_hit:
        raise ValueError(f"Description contains secret-shaped material ({secret_hit}); remove credentials first.")

    lower = desc.lower()

    # 1. Vessel class inference
    chosen_class = vessel_class.strip().lower() if vessel_class else ""
    if not chosen_class:
        best_score = 0
        chosen_class = "pilot-boat"
        for cls_slug, cfg in CLASS_PROFILES.items():
            score = sum(1 for kw in cfg["keywords"] if _has_kw(lower, kw))
            if score > best_score:
                best_score = score
                chosen_class = cls_slug
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}", chosen_class):
        raise ValueError("vessel_class must be a lowercase slug (2-49 chars)")

    profile = CLASS_PROFILES.get(chosen_class, {
        "family": "custom",
        "input": {"name": "task_payload", "format": "json"},
        "output": {"name": "verified_output", "format": "json"},
        "action": "ship.execute_action",
    })

    # 2. Containment inference
    chosen_containment = containment or ""
    if not chosen_containment:
        if any(k in lower for k in ("airgap", "airgapped", "air-gapped", "offline only", "classified")):
            chosen_containment = "airgapped"
        elif any(k in lower for k in ("hipaa", "soc2", "gdpr", "pii", "phi", "regulated", "medical", "healthcare", "finance", "mortgage", "lead", "customer data")):
            chosen_containment = "regulated"
        else:
            chosen_containment = "standard"
    if chosen_containment not in CONTAINMENT_MODES:
        raise ValueError(f"containment must be one of {sorted(CONTAINMENT_MODES)}")

    # 3. Trigger inference
    chosen_trigger = trigger or ""
    if not chosen_trigger:
        if any(_has_kw(lower, k) for k in ("pull request", "pr", "github", "commit", "ci")):
            chosen_trigger = "github"
        elif any(_has_kw(lower, k) for k in ("webhook", "inbound", "form", "api", "lead")):
            chosen_trigger = "webhook"
        elif any(_has_kw(lower, k) for k in ("daily", "weekly", "hourly", "cron", "schedule", "every")):
            chosen_trigger = "cron"
        elif any(_has_kw(lower, k) for k in ("chat", "slack", "telegram", "discord", "message", "support")):
            chosen_trigger = "chat"
        elif _has_kw(lower, "event"):
            chosen_trigger = "event"
        else:
            chosen_trigger = "on_demand"
    if chosen_trigger not in TRIGGER_TYPES:
        raise ValueError(f"trigger must be one of {sorted(TRIGGER_TYPES)}")

    # 4. Gate mode inference
    chosen_gate = gate_mode or ""
    if not chosen_gate:
        if chosen_containment == "airgapped" or (
            any(k in lower for k in ("read-only", "read only", "readonly", "scan", "audit", "monitor", "telemetry", "research"))
            and not any(k in lower for k in ("send", "publish", "merge", "write", "push", "create", "delete", "prune"))
        ):
            chosen_gate = "read_only"
        elif any(k in lower for k in ("autonomous", "auto-fix", "autofix", "cross-family")) and chosen_containment == "standard":
            chosen_gate = "auto_after_cross_family_audit"
        else:
            chosen_gate = "human_required"
    if chosen_gate not in GATE_MODES:
        raise ValueError(f"gate_mode must be one of {sorted(GATE_MODES)}")

    # 5. Sync topology inference
    chosen_sync = sync_topology or ""
    if not chosen_sync:
        if chosen_containment == "airgapped" or "local only" in lower or "local-only" in lower:
            chosen_sync = "local_only"
        elif any(k in lower for k in ("multi-port", "multiport", "mesh", "fleet", "across harbors", "cross-port")):
            chosen_sync = "multi_port_mesh"
        else:
            chosen_sync = "hub_and_spoke"
    if chosen_sync not in SYNC_TOPOLOGIES:
        raise ValueError(f"sync_topology must be one of {sorted(SYNC_TOPOLOGIES)}")

    # 6. Untrusted input & roles
    untrusted = (
        chosen_trigger in ("webhook", "chat", "github", "event")
        or any(k in lower for k in ("inbound", "external", "untrusted", "email", "ticket", "lead", "scrape", "webhook", "pull request"))
    )

    primary_tier = {
        "creative": "creative",
        "intelligence": "reasoning",
        "defense": "auditor",
        "engineering": "builder",
    }.get(profile["family"], "builder")
    if chosen_gate == "read_only" and primary_tier == "builder":
        primary_tier = "reasoning"

    roles: dict[str, Any] = {}
    if untrusted:
        roles["intake"] = {"tier": "fast", "untrusted_input": True}
    roles["operator"] = {"tier": primary_tier, "untrusted_input": False}
    if chosen_gate == "auto_after_cross_family_audit" or chosen_containment == "regulated" or untrusted:
        roles["auditor"] = {"tier": "auditor", "different_family_from": "operator"}

    # 7. Secret slots
    secret_slots: list[dict[str, Any]] = []
    mcp_servers: list[str] = []
    if chosen_trigger == "github" or _has_kw(lower, "github") or _has_kw(lower, "pr"):
        mcp_servers.append("github-cli")
        secret_slots.append({
            "name": "GITHUB_TOKEN",
            "scope": "contents:read,pull_requests:read" if chosen_gate == "read_only" else "contents:write,pull_requests:write",
            "required": True,
            "description": "Scoped GitHub repository token injected by the Harbor vault.",
        })
    if any(_has_kw(lower, k) for k in ("crm", "lead", "leads", "hubspot", "salesforce")):
        mcp_servers.append("crm-draft-only")
        secret_slots.append({
            "name": "CRM_API_TOKEN",
            "scope": "leads:write_draft",
            "required": True,
            "description": "Scoped CRM API token restricted to draft record updates.",
        })
    if any(_has_kw(lower, k) for k in ("slack", "telegram", "email", "support", "ticket", "tickets")):
        mcp_servers.append("messaging-gateway")
        secret_slots.append({
            "name": "CHANNEL_WEBHOOK_SECRET",
            "scope": "messages:draft",
            "required": False,
            "description": "Optional inbound signature verification and draft-only channel token.",
        })
    if not mcp_servers:
        mcp_servers.append("harbor-filesystem")

    # 8. Slug & package metadata
    resolved_id = ship_id or _slugify(desc)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", resolved_id):
        raise ValueError("ship_id must be a lowercase slug (3-64 chars)")
    clean_org = re.sub(r"[^a-z0-9-]", "-", org_handle.lower().lstrip("@")).strip("-") or "custom"
    if pricing_model not in PRICING_MODELS:
        raise ValueError(f"pricing_model must be one of {sorted(PRICING_MODELS)}")

    resolved_title = title or (" ".join(w.capitalize() for w in resolved_id.split("-"))[:80])
    if len(resolved_title) < 3:
        resolved_title = f"{resolved_title} Ship"

    summary = desc[:275] + ("..." if len(desc) > 275 else "")
    if len(summary) < 10:
        summary = f"Model-agnostic {chosen_class} ship: {summary}"

    trigger_obj: dict[str, Any] = {"type": chosen_trigger}
    if chosen_trigger == "cron":
        trigger_obj["schedule"] = "0 9 * * 1"
    elif chosen_trigger == "github":
        trigger_obj["event"] = "pull_request.synchronize"
    elif chosen_trigger == "webhook":
        trigger_obj["event"] = "inbound.received"
    elif chosen_trigger == "event":
        trigger_obj["event"] = "harbor.task_queued"

    ship: dict[str, Any] = {
        "schema": SHIP_SCHEMA_ID,
        "hull": {
            "id": resolved_id,
            "version": "0.1.0",
            "node_kind": "ship",
            "vessel_class": chosen_class,
            "vessel_family": profile["family"],
            "containment": chosen_containment,
            "description": desc,
            "limits": {
                "max_run_seconds": 120 if chosen_containment == "regulated" else 300,
                "max_tokens_per_run": 60000,
                "max_concurrency": 2,
            },
        },
        "bridge": {
            "captain_role": "harbor-operator",
            "kill_switch": True,
            "triggers": [trigger_obj],
            "approval_gates": [
                {
                    "action": profile["action"],
                    "mode": chosen_gate,
                }
            ],
        },
        "engine_room": {
            "roles": roles,
        },
        "rudder": {
            "money_airgap": True if (untrusted or chosen_containment != "standard") else True,
            "max_context_tokens": 120000,
            "idle_handoff_minutes": 20,
            "require_cross_family_audit": "auditor" in roles,
            "deny_paths": [".env", "secrets/", "auth/", "payments/", "*_key*", "*.sqlite"],
        },
        "rigging": {
            "skills": [chosen_class],
            "mcp_servers": mcp_servers,
            "secret_slots": secret_slots,
        },
        "cargo": {
            "inputs": [profile["input"]],
            "outputs": [profile["output"]],
        },
        "logbook": {
            "profile": "hybrid" if chosen_containment == "regulated" else "lite",
            "scope": "shipyard" if chosen_sync != "local_only" else "ship",
            "kinds": ["fact", "receipt", "lesson", "quarantine"],
            "privacy_fence": "tenant_only",
            "ttl_seconds": 2592000,
            "surface": {
                "protocol": "mcp" if chosen_sync == "multi_port_mesh" else "cli",
                "operations": ["commit", "search", "stats"],
            },
            "admission_control": {
                "quarantine_untrusted": True,
                "min_score": 0.75,
            },
            "sync": {
                "topology": chosen_sync,
                "mode": "append_only_log",
                "transport": "none" if chosen_sync == "local_only" else "http",
                "replicate_kinds": [] if chosen_sync == "local_only" else ["receipt", "lesson"],
                "conflict_resolution": "append_only",
                "offline_queue": True,
                "cross_tenant_allowed": False,
            },
            "seed_charts": ["charts/mission-brief.md"],
        },
        "sea_trials": {
            "commands": [
                ["python3", "-m", "unittest", "discover", "-s", "tests"],
            ],
            "require_zero_secrets_in_output": True,
            "rubric": f"Verify {resolved_id} offline seed charts, zero-secret hygiene, and containment invariants.",
        },
    }

    is_paid = pricing_model != "free"
    listing: dict[str, Any] = {
        "schema": LISTING_SCHEMA_ID,
        "package_id": f"@{clean_org}/{resolved_id}",
        "title": resolved_title,
        "summary": summary,
        "publisher": {
            "name": clean_org,
            "handle": clean_org,
            "domain": "futr.work",
            "support_url": "https://github.com/futr-work/shipbroker/issues",
        },
        "license": "commercial" if is_paid else "Apache-2.0",
        "pricing_model": pricing_model,
        "compatibility": {
            "shipyard_spec_min": "0.5.0",
            "harbor_capabilities": ["shipyard-v0.5"] + (["mcp-logbook"] if chosen_sync == "multi_port_mesh" else []),
        },
        "tags": sorted({chosen_class, chosen_containment, chosen_trigger, "ship-maker"}),
    }
    if is_paid:
        listing["commerce"] = {
            "upstream_royalty_bps": 0,
            "broker_commission_bps": 1500,
            "platform_fee_bps": 1000,
            "monetization_events": ["commission", "charter_renewal"] if pricing_model == "charter_monthly" else ["commission"],
            "checkout_url": f"https://futr.work/checkout/{clean_org}/{resolved_id}",
            "entitlement": {
                "mode": "signed_token",
                "verification_url": f"https://futr.work/api/entitlements/{clean_org}/{resolved_id}",
                "plan_id": pricing_model,
            },
        }

    return {"ship": ship, "listing": listing}


def render_ship_yaml(ship: dict[str, Any]) -> str:
    hull = ship["hull"]
    bridge = ship["bridge"]
    roles = ship["engine_room"]["roles"]
    rudder = ship["rudder"]
    rigging = ship["rigging"]
    cargo = ship["cargo"]
    logbook = ship["logbook"]
    sync = logbook["sync"]
    trials = ship["sea_trials"]

    lines = [
        f'schema: {_yaml_quote(ship["schema"])}',
        "",
        "hull:",
        f'  id: {_yaml_quote(hull["id"])}',
        f'  version: {_yaml_quote(hull["version"])}',
        f'  node_kind: {_yaml_quote(hull["node_kind"])}',
        f'  vessel_class: {_yaml_quote(hull["vessel_class"])}',
        f'  vessel_family: {_yaml_quote(hull["vessel_family"])}',
        f'  containment: {_yaml_quote(hull["containment"])}',
        f'  description: {_yaml_quote(hull["description"])}',
        "  limits:",
        f'    max_run_seconds: {hull["limits"]["max_run_seconds"]}',
        f'    max_tokens_per_run: {hull["limits"]["max_tokens_per_run"]}',
        f'    max_concurrency: {hull["limits"]["max_concurrency"]}',
        "",
        "bridge:",
        f'  captain_role: {_yaml_quote(bridge["captain_role"])}',
        f'  kill_switch: {"true" if bridge["kill_switch"] else "false"}',
        "  triggers:",
    ]
    for trig in bridge["triggers"]:
        lines.append(f'    - type: {_yaml_quote(trig["type"])}')
        if "event" in trig:
            lines.append(f'      event: {_yaml_quote(trig["event"])}')
        if "schedule" in trig:
            lines.append(f'      schedule: {_yaml_quote(trig["schedule"])}')
    lines.append("  approval_gates:")
    for gate in bridge["approval_gates"]:
        lines.append(f'    - action: {_yaml_quote(gate["action"])}')
        lines.append(f'      mode: {_yaml_quote(gate["mode"])}')

    lines.extend(["", "engine_room:", "  roles:"])
    for role_name, cfg in roles.items():
        parts = [f'tier: {_yaml_quote(cfg["tier"])}']
        if "untrusted_input" in cfg:
            parts.append(f'untrusted_input: {"true" if cfg["untrusted_input"] else "false"}')
        if "different_family_from" in cfg:
            parts.append(f'different_family_from: {_yaml_quote(cfg["different_family_from"])}')
        lines.append(f'    {role_name}: {{ {", ".join(parts)} }}')

    lines.extend([
        "",
        "rudder:",
        f'  money_airgap: {"true" if rudder["money_airgap"] else "false"}',
        f'  max_context_tokens: {rudder["max_context_tokens"]}',
        f'  idle_handoff_minutes: {rudder["idle_handoff_minutes"]}',
        f'  require_cross_family_audit: {"true" if rudder["require_cross_family_audit"] else "false"}',
        f'  deny_paths: {_format_yaml_list_inline(rudder["deny_paths"])}',
        "",
        "rigging:",
        f'  skills: {_format_yaml_list_inline(rigging["skills"])}',
        f'  mcp_servers: {_format_yaml_list_inline(rigging["mcp_servers"])}',
    ])
    if rigging["secret_slots"]:
        lines.append("  secret_slots:")
        for slot in rigging["secret_slots"]:
            lines.append(f'    - name: {_yaml_quote(slot["name"])}')
            lines.append(f'      scope: {_yaml_quote(slot["scope"])}')
            lines.append(f'      required: {"true" if slot["required"] else "false"}')
            if slot.get("description"):
                lines.append(f'      description: {_yaml_quote(slot["description"])}')
    else:
        lines.append("  secret_slots: []")

    lines.extend(["", "cargo:", "  inputs:"])
    for item in cargo["inputs"]:
        lines.append(f'    - name: {_yaml_quote(item["name"])}')
        lines.append(f'      format: {_yaml_quote(item["format"])}')
    lines.append("  outputs:")
    for item in cargo["outputs"]:
        lines.append(f'    - name: {_yaml_quote(item["name"])}')
        lines.append(f'      format: {_yaml_quote(item["format"])}')

    lines.extend([
        "",
        "logbook:",
        f'  profile: {_yaml_quote(logbook["profile"])}',
        f'  scope: {_yaml_quote(logbook["scope"])}',
        f'  kinds: {_format_yaml_list_inline(logbook["kinds"])}',
        f'  privacy_fence: {_yaml_quote(logbook["privacy_fence"])}',
        f'  ttl_seconds: {logbook["ttl_seconds"]}',
        "  surface:",
        f'    protocol: {_yaml_quote(logbook["surface"]["protocol"])}',
        f'    operations: {_format_yaml_list_inline(logbook["surface"]["operations"])}',
        "  admission_control:",
        f'    quarantine_untrusted: {"true" if logbook["admission_control"]["quarantine_untrusted"] else "false"}',
        f'    min_score: {logbook["admission_control"]["min_score"]}',
        "  sync:",
        f'    topology: {_yaml_quote(sync["topology"])}',
        f'    mode: {_yaml_quote(sync["mode"])}',
        f'    transport: {_yaml_quote(sync["transport"])}',
        f'    replicate_kinds: {_format_yaml_list_inline(sync["replicate_kinds"])}',
        f'    conflict_resolution: {_yaml_quote(sync["conflict_resolution"])}',
        f'    offline_queue: {"true" if sync["offline_queue"] else "false"}',
        f'    cross_tenant_allowed: {"true" if sync["cross_tenant_allowed"] else "false"}',
        f'  seed_charts: {_format_yaml_list_inline(logbook["seed_charts"])}',
        "",
        "sea_trials:",
        "  commands:",
    ])
    for cmd in trials["commands"]:
        lines.append(f'    - {_format_yaml_list_inline(cmd)}')
    lines.append(f'  require_zero_secrets_in_output: {"true" if trials["require_zero_secrets_in_output"] else "false"}')
    lines.append(f'  rubric: {_yaml_quote(trials["rubric"])}')
    return "\n".join(lines) + "\n"


def render_listing_yaml(listing: dict[str, Any]) -> str:
    pub = listing["publisher"]
    compat = listing["compatibility"]
    lines = [
        f'schema: {_yaml_quote(listing["schema"])}',
        f'package_id: {_yaml_quote(listing["package_id"])}',
        f'title: {_yaml_quote(listing["title"])}',
        f'summary: {_yaml_quote(listing["summary"])}',
        "publisher:",
        f'  name: {_yaml_quote(pub["name"])}',
        f'  handle: {_yaml_quote(pub["handle"])}',
        f'  domain: {_yaml_quote(pub["domain"])}',
        f'  support_url: {_yaml_quote(pub["support_url"])}',
        f'license: {_yaml_quote(listing["license"])}',
        f'pricing_model: {_yaml_quote(listing["pricing_model"])}',
        "compatibility:",
        f'  shipyard_spec_min: {_yaml_quote(compat["shipyard_spec_min"])}',
        f'  harbor_capabilities: {_format_yaml_list_inline(compat["harbor_capabilities"])}',
        f'tags: {_format_yaml_list_inline(listing["tags"])}',
    ]
    if "commerce" in listing:
        c = listing["commerce"]
        lines.extend([
            "commerce:",
            f'  upstream_royalty_bps: {c["upstream_royalty_bps"]}',
            f'  broker_commission_bps: {c["broker_commission_bps"]}',
            f'  platform_fee_bps: {c["platform_fee_bps"]}',
            f'  monetization_events: {_format_yaml_list_inline(c["monetization_events"])}',
            f'  checkout_url: {_yaml_quote(c["checkout_url"])}',
            "  entitlement:",
            f'    mode: {_yaml_quote(c["entitlement"]["mode"])}',
            f'    verification_url: {_yaml_quote(c["entitlement"]["verification_url"])}',
            f'    plan_id: {_yaml_quote(c["entitlement"]["plan_id"])}',
        ])
    return "\n".join(lines) + "\n"


def _render_seed_chart(ship: dict[str, Any]) -> str:
    hull = ship["hull"]
    gates = ", ".join(f"{g['action']}={g['mode']}" for g in ship["bridge"]["approval_gates"])
    return (
        f"# {hull['id']} — Mission Brief\n\n"
        f"- **Vessel Class:** `{hull['vessel_class']}` (`{hull['containment']}`)\n"
        f"- **Purpose:** {hull['description']}\n"
        f"- **Approval Gates:** `{gates}`\n"
        f"- **Privacy Fence:** `{ship['logbook']['privacy_fence']}` (`cross_tenant_allowed={ship['logbook']['sync']['cross_tenant_allowed']}`)\n"
    )


def _render_sea_trial_test(ship: dict[str, Any]) -> str:
    ship_id = ship["hull"]["id"]
    return (
        "import pathlib\n"
        "import unittest\n\n\n"
        "class GeneratedShipSeaTrialTests(unittest.TestCase):\n"
        "    def test_seed_chart_and_manifest_present(self) -> None:\n"
        "        root = pathlib.Path(__file__).resolve().parent.parent\n"
        "        chart = root / 'charts' / 'mission-brief.md'\n"
        "        self.assertTrue(chart.is_file())\n"
        f"        self.assertIn({ship_id!r}, chart.read_text(encoding='utf-8'))\n"
        "        self.assertTrue((root / 'ship.yaml').is_file())\n\n\n"
        "if __name__ == '__main__':\n"
        "    unittest.main()\n"
    )


def generate_ship_blueprint(
    description: str,
    *,
    out_dir: Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate and validate a complete Ship package from plain English."""
    spec = infer_spec_from_description(description, **kwargs)
    ship_yaml = render_ship_yaml(spec["ship"])
    listing_yaml = render_listing_yaml(spec["listing"])
    chart_md = _render_seed_chart(spec["ship"])
    trial_py = _render_sea_trial_test(spec["ship"])

    def _populate(target: Path) -> None:
        (target / "charts").mkdir(parents=True, exist_ok=True)
        (target / "tests").mkdir(parents=True, exist_ok=True)
        (target / "ship.yaml").write_text(ship_yaml, encoding="utf-8")
        (target / "listing.yaml").write_text(listing_yaml, encoding="utf-8")
        (target / "charts" / "mission-brief.md").write_text(chart_md, encoding="utf-8")
        (target / "tests" / "test_sea_trials.py").write_text(trial_py, encoding="utf-8")

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        _populate(out_dir)
        classification = classify_package(out_dir, execute_trials=True)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / spec["ship"]["hull"]["id"]
            pkg.mkdir(parents=True, exist_ok=True)
            _populate(pkg)
            classification = classify_package(pkg, execute_trials=True)

    if not classification["ok"]:
        raise RuntimeError(f"Generated ship failed Classification Society validation: {classification['errors']}")

    return {
        "ship": spec["ship"],
        "listing": spec["listing"],
        "ship_yaml": ship_yaml,
        "listing_yaml": listing_yaml,
        "chart_md": chart_md,
        "trial_py": trial_py,
        "classification": classification,
    }
