#!/usr/bin/env python3
"""Shipbroker Classification Society Validator (zero external dependencies).

Validates a Ship or Shipyard package directory against the Shipbroker v1 standard:
- Structural schema conformance (ship.yaml|json and listing.yaml|json)
- Zero embedded credentials / secrets across the entire package tree
- Model-agnostic engine_room enforcement (no hardcoded vendor lock-in)
- Money-airgap & untrusted-input quarantine enforcement
- Multi-port logbook.sync safety & tenant-boundary enforcement
- Seed-chart path containment & existence checks
- Optional offline Sea Trials execution (--run-sea-trials)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SHIP_SCHEMA_ID = "https://futr.work/shipbroker/spec/schemas/ship.v1.schema.json"
LISTING_SCHEMA_ID = "https://futr.work/shipbroker/spec/schemas/listing.v1.schema.json"

NODE_KINDS = {"meta_shipyard", "domain_shipyard", "ship"}
CONTAINMENT_MODES = {"standard", "regulated", "airgapped"}
TRIGGER_TYPES = {"cron", "webhook", "github", "chat", "on_demand", "event"}
GATE_MODES = {"human_required", "auto_after_sea_trial", "auto_after_cross_family_audit", "read_only"}
ENGINE_TIERS = {"fast", "builder", "auditor", "creative", "reasoning"}
LOGBOOK_PROFILES = {"lite", "hybrid", "full"}
LOGBOOK_SCOPES = {"ship", "shipyard", "fleet"}
LOGBOOK_KINDS = {"fact", "receipt", "lesson", "quarantine"}
PRIVACY_FENCES = {"tenant_only", "shared_anonymized"}
SURFACE_PROTOCOLS = {"mcp", "http", "cli", "embedded"}
SURFACE_OPS = {"commit", "search", "proactive", "stats"}
SYNC_TOPOLOGIES = {"local_only", "hub_and_spoke", "multi_port_mesh"}
SYNC_MODES = {"append_only_log", "snapshot_delta"}
SYNC_TRANSPORTS = {"http", "mcp", "git", "dolt", "nats", "none"}
SYNC_CONFLICTS = {"append_only", "idempotent_lww", "human_review"}
LICENSES = {"Apache-2.0", "MIT", "BSL-1.1", "commercial"}
PRICING_MODELS = {"free", "one_time", "charter_monthly", "enterprise"}
MONETIZATION_EVENTS = {"commission", "charter_renewal", "voyage_run", "refit_royalty", "enterprise_harbor"}
ENTITLEMENT_MODES = {"signed_token", "stripe_license", "github_sponsor", "enterprise_seat", "webhook"}

SECRET_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "OpenAI/Anthropic-style API key"),
    (re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b"), "Stripe-style secret key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "GitHub token"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "Google API key"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "Private key material"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "JWT token"),
]

FORBIDDEN_FILENAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
FORBIDDEN_EXTENSIONS = {".pem", ".key", ".p12", ".sqlite", ".db", ".session"}


def _split_flow_items(inner: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in inner:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append("".join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if val == "":
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        if val.startswith('"'):
            return json.loads(val)
        return val[1:-1]
    if val in ("true", "True"):
        return True
    if val in ("false", "False"):
        return False
    if val in ("null", "None", "~"):
        return None
    if val.startswith("[") and val.endswith("]"):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            inner = val[1:-1].strip()
            return [_parse_scalar(item) for item in _split_flow_items(inner)] if inner else []
    if val.startswith("{") and val.endswith("}"):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            inner = val[1:-1].strip()
            result: dict[str, Any] = {}
            if inner:
                for pair in _split_flow_items(inner):
                    k, sep, v = pair.partition(":")
                    if not sep:
                        raise ValueError(f"Invalid flow mapping entry: {pair}")
                    result[str(_parse_scalar(k))] = _parse_scalar(v)
            return result
    if re.fullmatch(r"-?[0-9]+", val):
        return int(val)
    if re.fullmatch(r"-?[0-9]+\.[0-9]+", val):
        return float(val)
    return val


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_yaml_block(lines: list[tuple[int, str]], start: int, base_indent: int) -> tuple[Any, int]:
    if start >= len(lines):
        return {}, start
    first_indent, first_text = lines[start]
    if first_text.startswith("- ") or first_text == "-":
        items: list[Any] = []
        idx = start
        while idx < len(lines):
            indent, text = lines[idx]
            if indent < base_indent:
                break
            if indent > base_indent or not (text.startswith("- ") or text == "-"):
                break
            rest = text[2:].strip() if text.startswith("- ") else ""
            idx += 1
            if not rest:
                child, idx = _parse_yaml_block(lines, idx, lines[idx][0]) if idx < len(lines) else (None, idx)
                items.append(child)
            elif ":" in rest and not rest.startswith(("[", "{", '"', "'")):
                k, _, v = rest.partition(":")
                item: dict[str, Any] = {}
                v = v.strip()
                if v:
                    item[k.strip()] = _parse_scalar(v)
                else:
                    child, idx = _parse_yaml_block(lines, idx, lines[idx][0]) if idx < len(lines) else ({}, idx)
                    item[k.strip()] = child
                if idx < len(lines) and lines[idx][0] > indent:
                    more, idx = _parse_yaml_block(lines, idx, lines[idx][0])
                    if isinstance(more, dict):
                        item.update(more)
                items.append(item)
            else:
                items.append(_parse_scalar(rest))
        return items, idx

    mapping: dict[str, Any] = {}
    idx = start
    while idx < len(lines):
        indent, text = lines[idx]
        if indent < base_indent:
            break
        if indent > base_indent:
            raise ValueError(f"Unexpected indentation at line: {text}")
        if ":" not in text:
            raise ValueError(f"Expected mapping entry at line: {text}")
        key, _, rest = text.partition(":")
        key = key.strip()
        rest = rest.strip()
        idx += 1
        if rest:
            mapping[key] = _parse_scalar(rest)
        else:
            if idx < len(lines) and lines[idx][0] > indent:
                child, idx = _parse_yaml_block(lines, idx, lines[idx][0])
                mapping[key] = child
            else:
                mapping[key] = {}
    return mapping, idx


def load_manifest(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(raw)
    else:
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(raw)
        except ImportError:
            parsed_lines: list[tuple[int, str]] = []
            for line in raw.splitlines():
                cleaned = _strip_comment(line)
                if not cleaned.strip():
                    continue
                indent = len(cleaned) - len(cleaned.lstrip(" "))
                parsed_lines.append((indent, cleaned.lstrip(" ")))
            data, _ = _parse_yaml_block(parsed_lines, 0, parsed_lines[0][0] if parsed_lines else 0)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must parse to an object")
    return data


def _find_manifest(pkg_dir: Path, stem: str) -> Path | None:
    for ext in (".yaml", ".yml", ".json"):
        candidate = pkg_dir / f"{stem}{ext}"
        if candidate.is_file():
            return candidate
    return None


def scan_secrets(pkg_dir: Path) -> list[str]:
    errors: list[str] = []
    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for name in files:
            p = Path(root) / name
            rel = p.relative_to(pkg_dir).as_posix()
            if name in FORBIDDEN_FILENAMES or p.suffix.lower() in FORBIDDEN_EXTENSIONS:
                errors.append(f"forbidden credential/database file in package: {rel}")
                continue
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for pattern, label in SECRET_PATTERNS:
                if pattern.search(content):
                    errors.append(f"secret-shaped value ({label}) found in {rel}")
    return errors


def validate_offline_workload(value: Any) -> None:
    """Validate a local image ID and an offline argv, never a shell string."""
    if not isinstance(value, dict) or set(value) != {"image", "command", "network"}:
        raise ValueError("offline_workload requires only image, command and network")
    image, command = value["image"], value["command"]
    if not isinstance(image, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("offline_workload requires a full local image digest")
    if value["network"] != "none":
        raise ValueError("offline_workload requires network none")
    if not isinstance(command, list) or not 1 <= len(command) <= 32 or any(
        not isinstance(arg, str) or not re.fullmatch(r"[ -~]{1,256}", arg) for arg in command
    ):
        raise ValueError("offline_workload requires a bounded printable argv")


FETCH_DOMAIN_RE = re.compile(r"(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
FETCH_MAX_FETCHES = 50
FETCH_MAX_BYTES = 8 * 1024 * 1024


def validate_voyage_fetch(value: Any, ship: dict[str, Any]) -> None:
    """Validate `voyage.fetch`: read-only, allowlisted egress through the berth gateway.

    Fetch is egress, so an `airgapped` hull may not declare it; fetched pages are
    untrusted input, so `rudder.money_airgap` must be true. The berth enforces https,
    GET, public-IP-only (after DNS and on every redirect), and the per-run budgets.
    """
    if not isinstance(value, dict) or set(value) != {"allow_domains", "max_fetches", "max_bytes"}:
        raise ValueError("voyage.fetch requires exactly allow_domains, max_fetches and max_bytes")
    domains = value["allow_domains"]
    if not isinstance(domains, list) or not 1 <= len(domains) <= 32 or any(
        not isinstance(d, str) or not FETCH_DOMAIN_RE.fullmatch(d) for d in domains
    ):
        raise ValueError("voyage.fetch.allow_domains must be 1-32 lowercase hostnames (optional leading '*.')")
    for key, cap in (("max_fetches", FETCH_MAX_FETCHES), ("max_bytes", FETCH_MAX_BYTES)):
        n = value[key]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= cap:
            raise ValueError(f"voyage.fetch.{key} must be an integer between 1 and {cap}")
    hull = ship.get("hull") if isinstance(ship.get("hull"), dict) else {}
    if hull.get("containment") == "airgapped":
        raise ValueError("voyage.fetch is egress: an airgapped hull cannot declare it (use regulated or standard)")
    rudder = ship.get("rudder") if isinstance(ship.get("rudder"), dict) else {}
    if rudder.get("money_airgap") is not True:
        raise ValueError("voyage.fetch ingests untrusted web content: rudder.money_airgap must be true")


def validate_voyage(value: Any, ship: dict[str, Any]) -> None:
    """Validate the optional voyage (job step) a berth runs after sea trials pass.

    The entrypoint is a bounded argv relative to the package, never a shell string.
    Model access is mediated by the berth's model gateway; the voyage never receives
    provider keys and never declares models, so the engine room stays model-agnostic.
    """
    if not isinstance(value, dict) or not set(value) <= {"entrypoint", "timeout_seconds", "fetch"} or "entrypoint" not in value:
        raise ValueError("voyage allows only entrypoint, timeout_seconds and fetch")
    argv = value["entrypoint"]
    if not isinstance(argv, list) or not 1 <= len(argv) <= 32 or any(
        not isinstance(arg, str) or not re.fullmatch(r"[ -~]{1,256}", arg) for arg in argv
    ):
        raise ValueError("voyage.entrypoint must be a bounded printable argv")
    for arg in argv[1:]:
        if arg.startswith("/") or ".." in arg.split("/"):
            raise ValueError("voyage.entrypoint arguments must stay inside the package")
    timeout = value.get("timeout_seconds")
    limits = ship.get("hull", {}).get("limits", {}) if isinstance(ship.get("hull"), dict) else {}
    max_run = limits.get("max_run_seconds") if isinstance(limits, dict) else None
    if timeout is not None and (
        isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1
        or (isinstance(max_run, int) and timeout > max_run)
    ):
        raise ValueError("voyage.timeout_seconds must be an integer between 1 and hull.limits.max_run_seconds")
    if "offline_workload" in ship:
        raise ValueError("voyage and offline_workload are mutually exclusive")
    if "fetch" in value:
        validate_voyage_fetch(value["fetch"], ship)


def validate_ship(ship: dict[str, Any], pkg_dir: Path) -> tuple[list[str], str]:
    errors: list[str] = []
    if ship.get("schema") != SHIP_SCHEMA_ID:
        errors.append(f"ship.schema must equal {SHIP_SCHEMA_ID}")

    required_top = ["hull", "bridge", "engine_room", "rudder", "rigging", "cargo", "logbook", "sea_trials"]
    for key in required_top:
        if not isinstance(ship.get(key), dict):
            errors.append(f"missing or invalid object section: {key}")
    if errors:
        return errors, "Unclassified"

    if "offline_workload" in ship:
        try:
            validate_offline_workload(ship["offline_workload"])
        except ValueError as exc:
            errors.append(str(exc))

    if "voyage" in ship:
        try:
            validate_voyage(ship["voyage"], ship)
        except ValueError as exc:
            errors.append(str(exc))

    # 1. Hull
    hull = ship["hull"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", str(hull.get("id", ""))):
        errors.append("hull.id must be a lowercase slug (3-64 chars)")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(-[a-zA-Z0-9.-]+)?", str(hull.get("version", ""))):
        errors.append("hull.version must be semver")
    if hull.get("node_kind") not in NODE_KINDS:
        errors.append(f"hull.node_kind must be one of {sorted(NODE_KINDS)}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}", str(hull.get("vessel_class", ""))):
        errors.append("hull.vessel_class must be a lowercase slug")
    containment = hull.get("containment")
    if containment not in CONTAINMENT_MODES:
        errors.append(f"hull.containment must be one of {sorted(CONTAINMENT_MODES)}")
    limits = hull.get("limits")
    if not isinstance(limits, dict) or not isinstance(limits.get("max_run_seconds"), int) or limits["max_run_seconds"] < 1:
        errors.append("hull.limits.max_run_seconds must be integer >= 1")
    if not isinstance(limits, dict) or not isinstance(limits.get("max_tokens_per_run"), int) or limits["max_tokens_per_run"] < 1000:
        errors.append("hull.limits.max_tokens_per_run must be integer >= 1000")

    # 2. Bridge
    bridge = ship["bridge"]
    triggers = bridge.get("triggers")
    if not isinstance(triggers, list) or not triggers:
        errors.append("bridge.triggers must be a non-empty list")
    else:
        for t in triggers:
            if not isinstance(t, dict) or t.get("type") not in TRIGGER_TYPES:
                errors.append(f"invalid bridge trigger: {t}")
    gates = bridge.get("approval_gates")
    if not isinstance(gates, list):
        errors.append("bridge.approval_gates must be a list")
    else:
        for g in gates:
            if not isinstance(g, dict) or not g.get("action") or g.get("mode") not in GATE_MODES:
                errors.append(f"invalid bridge approval_gate: {g}")

    # 3. Engine room (strict model-agnosticism)
    roles = ship["engine_room"].get("roles")
    has_untrusted_role = False
    has_cross_family_auditor = False
    if not isinstance(roles, dict) or not roles:
        errors.append("engine_room.roles must be a non-empty map")
    else:
        allowed_role_keys = {"tier", "untrusted_input", "different_family_from", "recommended_families"}
        for role_name, cfg in roles.items():
            if not isinstance(cfg, dict):
                errors.append(f"engine_room.roles.{role_name} must be an object")
                continue
            extra = set(cfg.keys()) - allowed_role_keys
            if extra:
                errors.append(
                    f"engine_room.roles.{role_name} contains forbidden vendor/lock-in keys: {sorted(extra)}"
                )
            if cfg.get("tier") not in ENGINE_TIERS:
                errors.append(f"engine_room.roles.{role_name}.tier must be one of {sorted(ENGINE_TIERS)}")
            if cfg.get("untrusted_input") is True:
                has_untrusted_role = True
            if cfg.get("tier") == "auditor" and cfg.get("different_family_from"):
                has_cross_family_auditor = True

    # 4. Rudder
    rudder = ship["rudder"]
    if not isinstance(rudder.get("money_airgap"), bool):
        errors.append("rudder.money_airgap must be boolean")
    if has_untrusted_role and rudder.get("money_airgap") is not True:
        errors.append("rudder.money_airgap must be true when any role ingests untrusted_input")
    if not isinstance(rudder.get("max_context_tokens"), int) or rudder["max_context_tokens"] < 4000:
        errors.append("rudder.max_context_tokens must be integer >= 4000")
    if not isinstance(rudder.get("idle_handoff_minutes"), int) or rudder["idle_handoff_minutes"] < 1:
        errors.append("rudder.idle_handoff_minutes must be integer >= 1")
    if not isinstance(rudder.get("deny_paths"), list):
        errors.append("rudder.deny_paths must be a list")

    # 5. Rigging
    rigging = ship["rigging"]
    for key in ("skills", "mcp_servers", "secret_slots"):
        if not isinstance(rigging.get(key), list):
            errors.append(f"rigging.{key} must be a list")
    for slot in rigging.get("secret_slots", []):
        if not isinstance(slot, dict) or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", str(slot.get("name", ""))):
            errors.append(f"invalid rigging.secret_slots entry: {slot}")
        elif "value" in slot or "token" in slot or "secret" in slot:
            errors.append(f"rigging.secret_slots.{slot.get('name')} must declare a slot only, never a value")

    # 6. Cargo
    cargo = ship["cargo"]
    for side in ("inputs", "outputs"):
        items = cargo.get(side)
        if not isinstance(items, list) or not items:
            errors.append(f"cargo.{side} must be a non-empty list")

    # 7. Logbook + multi-port sync
    logbook = ship["logbook"]
    if logbook.get("profile") not in LOGBOOK_PROFILES:
        errors.append(f"logbook.profile must be one of {sorted(LOGBOOK_PROFILES)}")
    if logbook.get("scope") not in LOGBOOK_SCOPES:
        errors.append(f"logbook.scope must be one of {sorted(LOGBOOK_SCOPES)}")
    kinds = logbook.get("kinds")
    if not isinstance(kinds, list) or not kinds or not set(kinds).issubset(LOGBOOK_KINDS):
        errors.append(f"logbook.kinds must be a non-empty subset of {sorted(LOGBOOK_KINDS)}")
    fence = logbook.get("privacy_fence")
    if fence not in PRIVACY_FENCES:
        errors.append(f"logbook.privacy_fence must be one of {sorted(PRIVACY_FENCES)}")
    if containment in ("regulated", "airgapped") and fence != "tenant_only":
        errors.append("logbook.privacy_fence must be 'tenant_only' for regulated or airgapped hulls")
    if not isinstance(logbook.get("ttl_seconds"), int) or logbook["ttl_seconds"] < 0:
        errors.append("logbook.ttl_seconds must be integer >= 0")

    surface = logbook.get("surface")
    if not isinstance(surface, dict) or surface.get("protocol") not in SURFACE_PROTOCOLS:
        errors.append(f"logbook.surface.protocol must be one of {sorted(SURFACE_PROTOCOLS)}")
    elif not isinstance(surface.get("operations"), list) or not surface["operations"] or not set(surface["operations"]).issubset(SURFACE_OPS):
        errors.append(f"logbook.surface.operations must be a non-empty subset of {sorted(SURFACE_OPS)}")

    admission = logbook.get("admission_control")
    if not isinstance(admission, dict) or not isinstance(admission.get("quarantine_untrusted"), bool):
        errors.append("logbook.admission_control.quarantine_untrusted must be boolean")
    elif has_untrusted_role and admission["quarantine_untrusted"] is not True:
        errors.append("logbook.admission_control.quarantine_untrusted must be true when any role ingests untrusted_input")

    sync = logbook.get("sync")
    if not isinstance(sync, dict):
        errors.append("logbook.sync must be an object")
    else:
        topo = sync.get("topology")
        if topo not in SYNC_TOPOLOGIES:
            errors.append(f"logbook.sync.topology must be one of {sorted(SYNC_TOPOLOGIES)}")
        if sync.get("mode") not in SYNC_MODES:
            errors.append(f"logbook.sync.mode must be one of {sorted(SYNC_MODES)}")
        transport = sync.get("transport")
        if transport not in SYNC_TRANSPORTS:
            errors.append(f"logbook.sync.transport must be one of {sorted(SYNC_TRANSPORTS)}")
        if topo in ("hub_and_spoke", "multi_port_mesh") and transport == "none":
            errors.append("logbook.sync.transport cannot be 'none' when topology syncs across ports")
        rep_kinds = sync.get("replicate_kinds")
        if not isinstance(rep_kinds, list) or not set(rep_kinds).issubset(LOGBOOK_KINDS):
            errors.append("logbook.sync.replicate_kinds must be a list of valid memory kinds")
        elif "quarantine" in rep_kinds:
            errors.append("logbook.sync.replicate_kinds must never auto-replicate 'quarantine' records")
        if sync.get("conflict_resolution") not in SYNC_CONFLICTS:
            errors.append(f"logbook.sync.conflict_resolution must be one of {sorted(SYNC_CONFLICTS)}")
        if not isinstance(sync.get("offline_queue"), bool):
            errors.append("logbook.sync.offline_queue must be boolean")
        if not isinstance(sync.get("cross_tenant_allowed"), bool):
            errors.append("logbook.sync.cross_tenant_allowed must be boolean")
        elif containment in ("regulated", "airgapped") and sync["cross_tenant_allowed"] is True:
            errors.append("logbook.sync.cross_tenant_allowed must be false for regulated or airgapped hulls")

    pkg_resolved = pkg_dir.resolve()
    for chart in logbook.get("seed_charts", []):
        chart_path = (pkg_dir / chart).resolve()
        try:
            chart_path.relative_to(pkg_resolved)
        except ValueError:
            errors.append(f"logbook.seed_charts escapes package root: {chart}")
            continue
        if not chart_path.is_file():
            errors.append(f"logbook.seed_charts file missing: {chart}")

    # 8. Sea trials
    sea_trials = ship["sea_trials"]
    cmds = sea_trials.get("commands")
    if not isinstance(cmds, list) or not cmds or not all(isinstance(c, list) and c and all(isinstance(x, str) for x in c) for c in cmds):
        errors.append("sea_trials.commands must be a non-empty list of argv string arrays")
    if sea_trials.get("require_zero_secrets_in_output") is not True:
        errors.append("sea_trials.require_zero_secrets_in_output must be true")

    # Compute Classification Rating
    gate_modes = {g.get("mode") for g in gates if isinstance(g, dict)}
    voyage = ship.get("voyage") if isinstance(ship.get("voyage"), dict) else {}
    if "fetch" in voyage and containment != "airgapped" and gate_modes and gate_modes == {"read_only"}:
        # Honest label: read-only, but not airgapped — it reaches allowlisted hosts over GET.
        rating = "Class A — Read-Only / Allowlisted Fetch"
    elif containment == "airgapped" or (gate_modes and gate_modes == {"read_only"}):
        rating = "Class A — Airgapped / Read-Only"
    elif "human_required" in gate_modes:
        rating = "Class B — Human-Gated Write"
    elif has_cross_family_auditor and rudder.get("require_cross_family_audit") is True:
        rating = "Class C — Autonomous with Cross-Family Audit"
    else:
        rating = "Class B — Human-Gated Write"

    return errors, rating


def validate_listing(listing: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if listing.get("schema") != LISTING_SCHEMA_ID:
        errors.append(f"listing.schema must equal {LISTING_SCHEMA_ID}")
    if not re.fullmatch(r"@[a-z0-9-]+/[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", str(listing.get("package_id", ""))):
        errors.append("listing.package_id must match @org/slug")
    if not isinstance(listing.get("title"), str) or not (3 <= len(listing["title"]) <= 100):
        errors.append("listing.title must be 3-100 chars")
    if not isinstance(listing.get("summary"), str) or not (10 <= len(listing["summary"]) <= 280):
        errors.append("listing.summary must be 10-280 chars")
    pub = listing.get("publisher")
    if not isinstance(pub, dict) or not pub.get("name") or not pub.get("handle") or not str(pub.get("support_url", "")).startswith("https://"):
        errors.append("listing.publisher requires name, handle, and https:// support_url")
    if listing.get("license") not in LICENSES:
        errors.append(f"listing.license must be one of {sorted(LICENSES)}")
    if listing.get("pricing_model") not in PRICING_MODELS:
        errors.append(f"listing.pricing_model must be one of {sorted(PRICING_MODELS)}")
    compat = listing.get("compatibility")
    if not isinstance(compat, dict) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(compat.get("shipyard_spec_min", ""))):
        errors.append("listing.compatibility.shipyard_spec_min must be semver")
    tags = listing.get("tags")
    if not isinstance(tags, list) or not tags:
        errors.append("listing.tags must be a non-empty list")

    commerce = listing.get("commerce")
    if commerce is not None:
        if not isinstance(commerce, dict):
            errors.append("listing.commerce must be an object")
        else:
            derived = commerce.get("derived_from", [])
            if not isinstance(derived, list) or len(derived) > 2:
                errors.append("listing.commerce.derived_from must be a list of at most 2 upstream package IDs")
            else:
                for ref in derived:
                    if not re.fullmatch(r"@[a-z0-9-]+/[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", str(ref)):
                        errors.append(f"invalid listing.commerce.derived_from package ID: {ref}")
            u_bps = commerce.get("upstream_royalty_bps", 0)
            b_bps = commerce.get("broker_commission_bps", 0)
            p_bps = commerce.get("platform_fee_bps", 0)
            for label, val, cap in (
                ("upstream_royalty_bps", u_bps, 2500),
                ("broker_commission_bps", b_bps, 2500),
                ("platform_fee_bps", p_bps, 1500),
            ):
                if not isinstance(val, int) or isinstance(val, bool) or not (0 <= val <= cap):
                    errors.append(f"listing.commerce.{label} must be integer 0..{cap}")
            if all(isinstance(v, int) and not isinstance(v, bool) for v in (u_bps, b_bps, p_bps)):
                if u_bps + b_bps + p_bps > 5000:
                    errors.append("listing.commerce combined splits cannot exceed 5000 bps (50%); builder must keep >= 50%")
            events = commerce.get("monetization_events", [])
            if not isinstance(events, list) or not set(events).issubset(MONETIZATION_EVENTS):
                errors.append(f"listing.commerce.monetization_events must be a subset of {sorted(MONETIZATION_EVENTS)}")
            elif listing.get("pricing_model") == "free" and events:
                errors.append("listing.commerce.monetization_events must be empty when pricing_model is 'free'")
            checkout_url = commerce.get("checkout_url")
            if checkout_url is not None:
                if not isinstance(checkout_url, str) or not checkout_url.startswith("https://"):
                    errors.append("listing.commerce.checkout_url must be an https:// URL")
                elif listing.get("pricing_model") == "free":
                    errors.append("listing.commerce.checkout_url is not allowed when pricing_model is 'free'")
            entitlement = commerce.get("entitlement")
            if entitlement is not None:
                if not isinstance(entitlement, dict) or entitlement.get("mode") not in ENTITLEMENT_MODES:
                    errors.append(f"listing.commerce.entitlement.mode must be one of {sorted(ENTITLEMENT_MODES)}")
                else:
                    if listing.get("pricing_model") == "free":
                        errors.append("listing.commerce.entitlement is not allowed when pricing_model is 'free'")
                    v_url = entitlement.get("verification_url")
                    if v_url is not None and (not isinstance(v_url, str) or not v_url.startswith("https://")):
                        errors.append("listing.commerce.entitlement.verification_url must be an https:// URL")
                    plan_id = entitlement.get("plan_id")
                    if plan_id is not None and (not isinstance(plan_id, str) or not plan_id.strip()):
                        errors.append("listing.commerce.entitlement.plan_id must be a non-empty string")
                    extra_ent = set(entitlement.keys()) - {"mode", "verification_url", "plan_id"}
                    if extra_ent:
                        errors.append(f"listing.commerce.entitlement contains unsupported keys: {sorted(extra_ent)}")
    return errors


def run_sea_trials(ship: dict[str, Any], pkg_dir: Path) -> list[str]:
    errors: list[str] = []
    for argv in ship["sea_trials"]["commands"]:
        proc = subprocess.run(argv, cwd=pkg_dir, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            errors.append(f"sea trial failed (exit {proc.returncode}): {' '.join(argv)}: {proc.stderr.strip()}")
            continue
        combined = proc.stdout + "\n" + proc.stderr
        for pattern, label in SECRET_PATTERNS:
            if pattern.search(combined):
                errors.append(f"sea trial output leaked {label}: {' '.join(argv)}")
    return errors


def classify_package(pkg_dir: Path, execute_trials: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    ship_path = _find_manifest(pkg_dir, "ship")
    listing_path = _find_manifest(pkg_dir, "listing")
    if ship_path is None:
        errors.append("missing ship.yaml (or ship.json)")
    if listing_path is None:
        errors.append("missing listing.yaml (or listing.json)")
    errors.extend(scan_secrets(pkg_dir))
    if errors:
        return {"ok": False, "package": str(pkg_dir), "rating": "Rejected", "errors": errors}

    assert ship_path is not None and listing_path is not None
    try:
        ship = load_manifest(ship_path)
    except Exception as exc:
        return {"ok": False, "package": str(pkg_dir), "rating": "Rejected", "errors": [f"failed to parse {ship_path.name}: {exc}"]}
    try:
        listing = load_manifest(listing_path)
    except Exception as exc:
        return {"ok": False, "package": str(pkg_dir), "rating": "Rejected", "errors": [f"failed to parse {listing_path.name}: {exc}"]}

    ship_errors, rating = validate_ship(ship, pkg_dir)
    errors.extend(ship_errors)
    errors.extend(validate_listing(listing))
    if "offline_workload" in ship:
        if ship_path.name != "ship.json":
            errors.append("offline workloads require ship.json")
        if listing_path.name != "listing.json":
            errors.append("offline workloads require listing.json")
        if not str(listing.get("package_id", "")).endswith("/" + str(ship.get("hull", {}).get("id"))):
            errors.append("offline workload package slug mismatch")
        if ship.get("rigging", {}).get("secret_slots"):
            errors.append("offline workloads cannot request secrets")
    if not errors and execute_trials:
        errors.extend(run_sea_trials(ship, pkg_dir))

    return {
        "ok": len(errors) == 0,
        "package": listing.get("package_id", pkg_dir.name),
        "vessel_class": ship.get("hull", {}).get("vessel_class"),
        "node_kind": ship.get("hull", {}).get("node_kind"),
        "sync_topology": ship.get("logbook", {}).get("sync", {}).get("topology"),
        "rating": rating if not errors else "Rejected",
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shipbroker Classification Society Validator")
    parser.add_argument("packages", nargs="+", type=Path, help="One or more ship package directories")
    parser.add_argument("--run-sea-trials", action="store_true", help="Execute offline sea_trials commands")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    results = [classify_package(p, execute_trials=args.run_sea_trials) for p in args.packages]
    all_ok = all(r["ok"] for r in results)
    if args.json:
        print(json.dumps({"ok": all_ok, "results": results}, indent=2))
    else:
        for r in results:
            status = "PASS" if r["ok"] else "FAIL"
            print(f"[{status}] {r['package']} ({r.get('vessel_class', '?')}) -> {r['rating']}")
            for err in r["errors"]:
                print(f"  - {err}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
