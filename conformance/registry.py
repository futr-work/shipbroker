#!/usr/bin/env python3
"""Shipbroker Registry Index & Static Web Directory generator (zero external deps).

Builds a deterministic, integrity-attested JSON registry index from Ship packages,
verifies registry integrity / optional HMAC-SHA256 signatures, and renders the
static web directory (site/index.html) and interactive Ship Maker (site/maker.html).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any

from conformance.classify import classify_package, load_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO_URL = "https://github.com/futr-work/shipbroker"


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _compute_package_sha256(pkg_dir: Path) -> str:
    hasher = hashlib.sha256()
    files: list[Path] = []
    for root, dirs, names in os.walk(pkg_dir):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".pytest_cache"))
        for name in sorted(names):
            if name.endswith(".pyc"):
                continue
            files.append(Path(root) / name)
    for path in sorted(files, key=lambda p: p.relative_to(pkg_dir).as_posix()):
        rel = path.relative_to(pkg_dir).as_posix().encode("utf-8")
        content = path.read_bytes()
        hasher.update(rel + b"\x00" + content + b"\x00")
    return hasher.hexdigest()


def _compute_merkle_root(digests: list[str]) -> str:
    if not digests:
        return _sha256_bytes(b"")
    layer = list(digests)
    while len(layer) > 1:
        nxt: list[str] = []
        for idx in range(0, len(layer), 2):
            left = layer[idx]
            right = layer[idx + 1] if idx + 1 < len(layer) else left
            nxt.append(_sha256_bytes((left + ":" + right).encode("utf-8")))
        layer = nxt
    return layer[0]


def _load_taxonomy_stages(repo_root: Path) -> dict[str, str]:
    tax_path = repo_root / "spec" / "taxonomy" / "vessel-classes.json"
    if not tax_path.is_file():
        return {}
    data = json.loads(tax_path.read_text(encoding="utf-8"))
    return {
        item["slug"]: item["stage"]
        for key in ("standard_pipeline_classes", "standard_infrastructure_classes")
        for item in data.get(key, [])
        if isinstance(item, dict) and "slug" in item and "stage" in item
    }


def _find_manifest(pkg_dir: Path, stem: str) -> Path:
    for ext in (".yaml", ".yml", ".json"):
        p = pkg_dir / f"{stem}{ext}"
        if p.is_file():
            return p
    raise FileNotFoundError(f"Missing {stem}.yaml/json in {pkg_dir}")


def _rating_code(rating: str) -> str:
    if rating.startswith("Class A"):
        return "A"
    if rating.startswith("Class C"):
        return "C"
    return "B"


def listing_status(entry: dict[str, Any]) -> str:
    """Only a Ship that declares a job a berth can run is available. Worked out here, never set by hand."""
    return "available" if entry.get("voyage") or entry.get("offline_workload") else "in_development"


def listed_entries(index_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Entries the public directory shows. The rest stay in registry.json for Ships already commissioned."""
    return [e for e in index_data.get("entries", []) if e.get("status") == "available"]


def build_registry_entry(
    pkg_dir: Path,
    *,
    stages: dict[str, str] | None = None,
    repo_url: str = DEFAULT_REPO_URL,
    execute_trials: bool = True,
) -> dict[str, Any]:
    report = classify_package(pkg_dir, execute_trials=execute_trials)
    if not report["ok"]:
        raise ValueError(f"Package {pkg_dir} failed classification: {report['errors']}")

    ship = load_manifest(_find_manifest(pkg_dir, "ship"))
    listing = load_manifest(_find_manifest(pkg_dir, "listing"))
    hull = ship["hull"]
    logbook = ship["logbook"]
    sync = logbook["sync"]
    stage_map = stages if stages is not None else _load_taxonomy_stages(REPO_ROOT)

    pricing_model = listing["pricing_model"]
    package_id = listing["package_id"]
    if pricing_model == "free":
        distribution: dict[str, Any] = {
            "kind": "open_source",
            "source_url": f"{repo_url}/tree/main/examples/{pkg_dir.name}",
            "commission_command": f"./bin/shipbroker commission {package_id}",
            "platform_fee_bps": 0,
        }
    else:
        commerce = listing.get("commerce", {})
        split_total = (
            int(commerce.get("upstream_royalty_bps", 0))
            + int(commerce.get("broker_commission_bps", 0))
            + int(commerce.get("platform_fee_bps", 0))
        )
        distribution = {
            "kind": "commercial",
            "support_url": listing["publisher"]["support_url"],
            "checkout_url": commerce.get("checkout_url"),
            "entitlement": commerce.get("entitlement"),
            "commerce": commerce,
            "builder_min_share_bps": 10000 - split_total,
        }

    return {
        "package_id": package_id,
        "slug": hull["id"],
        "status": listing_status(ship),
        "title": listing["title"],
        "summary": listing["summary"],
        "publisher": listing["publisher"],
        "license": listing["license"],
        "pricing_model": pricing_model,
        "compatibility": listing["compatibility"],
        "tags": list(listing["tags"]),
        "classification": {
            "ok": True,
            "rating": report["rating"],
            "rating_code": _rating_code(report["rating"]),
        },
        "hull": {
            "id": hull["id"],
            "version": hull["version"],
            "node_kind": hull["node_kind"],
            "vessel_class": hull["vessel_class"],
            "vessel_family": hull.get("vessel_family", "custom"),
            "containment": hull["containment"],
            "pipeline_stage": stage_map.get(hull["vessel_class"], "custom"),
            "limits": hull["limits"],
        },
        "engine_room": ship["engine_room"],
        "logbook": {
            "profile": logbook["profile"],
            "scope": logbook["scope"],
            "privacy_fence": logbook["privacy_fence"],
            "sync_topology": sync["topology"],
            "cross_tenant_allowed": sync["cross_tenant_allowed"],
        },
        "secret_slots": [
            {
                "name": s["name"],
                "scope": s["scope"],
                "required": bool(s["required"]),
            }
            for s in ship["rigging"]["secret_slots"]
        ],
        "bridge": {
            "triggers": ship["bridge"]["triggers"],
            "approval_gates": ship["bridge"]["approval_gates"],
        },
        "rudder": ship["rudder"],
        "sea_trials": {
            "require_zero_secrets_in_output": bool(ship["sea_trials"].get("require_zero_secrets_in_output", True)),
            "rubric": ship["sea_trials"].get("rubric", ""),
        },
        "cargo": {
            side: [{"name": str(i.get("name", "")), "format": str(i.get("format", ""))}
                   for i in ship["cargo"].get(side, []) if isinstance(i, dict)]
            for side in ("inputs", "outputs")
        },
        # Descriptive only: berths run the voyage from their local commissioned manifest, never from the catalog.
        **({"voyage": ship["voyage"]} if "voyage" in ship else {}),
        # Descriptive only. Admission to a runtime requires a separate operator decision.
        **({"offline_workload": ship["offline_workload"]} if "offline_workload" in ship else {}),
        "distribution": distribution,
        "package_sha256": _compute_package_sha256(pkg_dir),
    }


def _load_commercial_catalog(catalog_path: Path) -> list[dict[str, Any]]:
    if not catalog_path.is_file():
        return []
    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    listings = raw.get("listings", [])
    if not isinstance(listings, list):
        return []
    out: list[dict[str, Any]] = []
    for item in listings:
        entry = dict(item)
        entry.pop("package_sha256", None)
        entry["status"] = listing_status(entry)
        entry["package_sha256"] = _sha256_bytes(_canonical_json(entry).encode("utf-8"))
        out.append(entry)
    return out


def build_registry_index(
    package_dirs: list[Path],
    *,
    signing_key: str | None = None,
    key_id: str = "futr-work-registry-v1",
    repo_url: str = DEFAULT_REPO_URL,
    execute_trials: bool = True,
    commercial_catalog: Path | None = None,
) -> dict[str, Any]:
    stages = _load_taxonomy_stages(REPO_ROOT)
    ordered_dirs = sorted((p.resolve() for p in package_dirs), key=lambda p: p.name)
    entries = [
        build_registry_entry(p, stages=stages, repo_url=repo_url, execute_trials=execute_trials)
        for p in ordered_dirs
    ]
    if commercial_catalog is None and ordered_dirs and ordered_dirs[0].parent == (REPO_ROOT / "examples").resolve():
        commercial_catalog = REPO_ROOT / "catalog" / "commercial-listings.json"
    if commercial_catalog is not None:
        entries.extend(_load_commercial_catalog(commercial_catalog))
    entries.sort(key=lambda e: e["package_id"])

    canonical_sha256 = _sha256_bytes(_canonical_json(entries).encode("utf-8"))
    merkle_root = _compute_merkle_root([e["package_sha256"] for e in entries])

    attestation: dict[str, Any] = {
        "algorithm": "sha256-canonical",
        "key_id": "deterministic-tree",
        "entry_count": len(entries),
        "canonical_sha256": canonical_sha256,
        "merkle_root": merkle_root,
    }
    if signing_key:
        sig = hmac.new(
            signing_key.encode("utf-8"),
            f"{canonical_sha256}:{merkle_root}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        attestation["algorithm"] = "hmac-sha256"
        attestation["key_id"] = key_id
        attestation["signature"] = sig

    return {
        "schema": "https://futr.work/shipbroker/spec/schemas/registry.v1.json",
        "registry": {
            "name": "Shipbroker Open Fleet Registry",
            "tagline": "Build your AI fleet once. Run it on any model.",
            "subtitle": "Your Shipyard. Any AI model. Zero lock-in.",
            "source_repo": repo_url,
        },
        "entries": entries,
        "attestation": attestation,
    }


def verify_registry_index(
    index_data: dict[str, Any],
    *,
    packages_dir: Path | None = None,
    signing_key: str | None = None,
) -> tuple[bool, list[str]]:
    errors: list[str] = []
    entries = index_data.get("entries")
    attestation = index_data.get("attestation")
    if not isinstance(entries, list) or not isinstance(attestation, dict):
        return False, ["registry index missing 'entries' list or 'attestation' object"]

    expected_canonical = _sha256_bytes(_canonical_json(entries).encode("utf-8"))
    if attestation.get("canonical_sha256") != expected_canonical:
        errors.append(
            f"canonical_sha256 mismatch: expected {expected_canonical}, got {attestation.get('canonical_sha256')}"
        )

    expected_merkle = _compute_merkle_root([str(e.get("package_sha256", "")) for e in entries])
    if attestation.get("merkle_root") != expected_merkle:
        errors.append(
            f"merkle_root mismatch: expected {expected_merkle}, got {attestation.get('merkle_root')}"
        )

    if attestation.get("entry_count") != len(entries):
        errors.append(f"entry_count mismatch: expected {len(entries)}, got {attestation.get('entry_count')}")

    seen_ids: set[str] = set()
    for entry in entries:
        pid = str(entry.get("package_id", ""))
        if pid in seen_ids:
            errors.append(f"duplicate package_id in registry entries: {pid}")
        seen_ids.add(pid)
        if entry.get("status") != listing_status(entry):
            errors.append(f"status does not match the declared job for {pid}")

    algo = attestation.get("algorithm")
    if algo == "hmac-sha256":
        if not signing_key:
            errors.append("registry index is HMAC-signed but no signing key was provided for verification")
        else:
            expected_sig = hmac.new(
                signing_key.encode("utf-8"),
                f"{expected_canonical}:{expected_merkle}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            actual_sig = str(attestation.get("signature", ""))
            if not hmac.compare_digest(actual_sig, expected_sig):
                errors.append("HMAC-SHA256 signature verification failed")
    elif algo != "sha256-canonical":
        errors.append(f"unsupported attestation algorithm: {algo}")

    if packages_dir is not None:
        pkg_root_resolved = packages_dir.resolve()
        for entry in entries:
            slug = str(entry.get("slug", ""))
            if not slug or "/" in slug or "\\" in slug or slug in (".", ".."):
                errors.append(f"invalid package slug in registry entry: {slug!r}")
                continue
            if (entry.get("distribution") or {}).get("kind") == "commercial_catalog":
                check_copy = dict(entry)
                recorded_sha = check_copy.pop("package_sha256", None)
                expected_sha = _sha256_bytes(_canonical_json(check_copy).encode("utf-8"))
                if recorded_sha != expected_sha:
                    errors.append(
                        f"commercial catalog digest mismatch for {entry.get('package_id')}: expected {expected_sha}, got {recorded_sha}"
                    )
                continue
            if not slug or "/" in slug or "\\" in slug or slug in (".", ".."):
                errors.append(f"invalid package slug in registry entry: {slug!r}")
                continue
            pkg_dir = (pkg_root_resolved / slug).resolve()
            try:
                pkg_dir.relative_to(pkg_root_resolved)
            except ValueError:
                errors.append(f"package slug escapes packages_dir: {slug!r}")
                continue
            if not pkg_dir.is_dir():
                errors.append(f"missing package directory for {entry.get('package_id')}: {pkg_dir}")
                continue
            actual_digest = _compute_package_sha256(pkg_dir)
            if actual_digest != entry.get("package_sha256"):
                errors.append(f"package_sha256 mismatch for {entry.get('package_id')}")

    return len(errors) == 0, errors


def render_directory_html(index_data: dict[str, Any]) -> str:
    listed = listed_entries(index_data)
    free_count = sum(1 for e in listed if e.get("pricing_model") == "free")
    paid_count = len(listed) - free_count
    # Tabs and filters only help once there is something to filter.
    filters_hidden = " hidden" if len(listed) < 6 else ""
    embedded_json = json.dumps(index_data, indent=2, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="description" content="Shipbroker open-source and commercial Ship registry for futr.work. Inspect ship.v1 manifests, safety ratings, and launch in Managed Harbor." />
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%2314161a'/%3E%3Ctext x='16' y='21' font-family='monospace' font-size='13' font-weight='700' fill='%23f6f5f0' text-anchor='middle'%3ESB%3C/text%3E%3C/svg%3E" />
  <title>Shipbroker Directory — Build your AI fleet once. Run it on any model.</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {{
      --bg: #f6f5f0;
      --bg-elevated: #efeee8;
      --surface: rgba(252, 251, 248, 0.92);
      --surface-solid: #fcfbf8;
      --ink: #14161a;
      --muted: #4f5560;
      --dim: #666d7a;
      --line: rgba(20, 22, 26, 0.13);
      --line-strong: rgba(20, 22, 26, 0.36);
      --texture: rgba(20, 22, 26, 0.028);
      --marine: #0b4f6c;
      --marine-soft: rgba(11, 79, 108, 0.09);
      --emerald: #0f6b4f;
      --emerald-soft: rgba(15, 107, 79, 0.09);
      --ochre: #9a5b13;
      --ochre-soft: rgba(154, 91, 19, 0.09);
      --plum: #5b3a82;
      --plum-soft: rgba(91, 58, 130, 0.09);
      --code-bg: #14161a;
      --code-ink: #edece6;
      --corner: 14px;
      --ease: cubic-bezier(0.22, 1, 0.36, 1);
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ overflow-x: clip; }}
    body {{
      margin: 0;
      font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, sans-serif;
      background:
        repeating-linear-gradient(135deg, transparent 0 11px, var(--texture) 11px 12px),
        var(--bg);
      color: var(--ink);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}
    :focus-visible {{
      outline: 2px solid var(--marine);
      outline-offset: 2px;
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-duration: 0.001ms !important;
        transition-duration: 0.001ms !important;
        scroll-behavior: auto !important;
      }}
    }}
    code, pre, .mono {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    [hidden] {{ display: none !important; }}
    .plain {{ margin: 0; font-size: 13.5px; }}
    .plain div {{ display: grid; grid-template-columns: 112px minmax(0, 1fr); gap: 10px; padding: 7px 0; border-top: 1px solid var(--line); }}
    .plain dt {{ color: var(--muted); }}
    .plain dd {{ margin: 0; font-weight: 600; overflow-wrap: anywhere; }}
    .tabular {{ font-variant-numeric: tabular-nums; }}
    a {{ color: var(--marine); text-decoration: none; transition: color 200ms var(--ease); }}
    a:hover {{ color: var(--ink); text-decoration: underline; text-underline-offset: 3px; }}
    .wrap {{ max-width: 1260px; margin: 0 auto; padding: 20px clamp(16px, 3vw, 32px) 72px; }}
    .frame {{
      position: relative;
      border: 1px solid var(--line);
      background: var(--surface);
      padding: clamp(18px, 2.2vw, 28px);
    }}
    .frame-brackets {{
      background:
        linear-gradient(var(--line-strong), var(--line-strong)) left top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / 1px var(--corner) no-repeat,
        var(--surface);
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 14px 18px;
      padding: 14px 20px;
      margin-bottom: 16px;
      border: 1px solid var(--line);
      background: var(--surface);
    }}
    .brand {{ display: flex; align-items: center; gap: 12px; }}
    .brand-mark {{
      width: 34px; height: 34px;
      border: 1px solid var(--ink);
      background: var(--ink);
      color: var(--bg);
      display: grid; place-items: center;
      font-family: "JetBrains Mono", monospace;
      font-size: 12px; font-weight: 600; letter-spacing: 0.08em;
      flex-shrink: 0;
    }}
    .brand-title {{ font-weight: 700; font-size: 15px; letter-spacing: -0.01em; color: var(--ink); }}
    nav {{ display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; font-size: 13px; }}
    nav a {{ color: var(--muted); font-weight: 600; padding-bottom: 2px; border-bottom: 1.5px solid transparent; }}
    nav a.active, nav a:hover {{ color: var(--ink); text-decoration: none; border-bottom-color: var(--ink); }}
    nav a.nav-cta {{
      padding: 6px 12px; border: 1px solid var(--ink); background: var(--ink); color: var(--surface-solid);
      border-bottom: 1px solid var(--ink);
    }}
    nav a.nav-cta:hover {{ background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }}
    .hero {{
      margin: 0 0 16px;
      padding: clamp(24px, 4vw, 48px) clamp(18px, 3vw, 40px);
      display: grid;
      grid-template-columns: 1.55fr 0.85fr;
      gap: 28px;
      align-items: end;
    }}
    @media (max-width: 900px) {{
      .hero {{ grid-template-columns: 1fr; }}
    }}
    .pill {{
      display: inline-flex; align-items: center; gap: 8px;
      padding: 4px 10px;
      font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase;
      border: 1px solid var(--line-strong);
      background: var(--surface-solid); color: var(--ink);
    }}
    .dot {{ width: 6px; height: 6px; border-radius: 50%; background: var(--emerald); }}
    h1 {{
      margin: 16px 0 12px;
      font-family: "Instrument Serif", Georgia, serif;
      font-weight: 400;
      font-size: clamp(36px, 5.2vw, 60px);
      line-height: 1.04;
      letter-spacing: -0.015em;
      text-wrap: balance;
      color: var(--ink);
    }}
    .sub {{ color: var(--muted); max-width: 620px; margin: 0 0 24px; font-size: 15.5px; }}
    .cta-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    .btn {{
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      padding: 10px 18px; font-size: 13px; font-weight: 600; font-family: inherit;
      border: 1px solid var(--line-strong); background: var(--surface-solid); color: var(--ink);
      cursor: pointer; transition: transform 180ms var(--ease), background 180ms var(--ease), color 180ms var(--ease);
    }}
    .btn:hover {{ background: var(--ink); color: var(--surface-solid); text-decoration: none; transform: translateY(-1px); }}
    .btn-primary {{ background: var(--ink); color: var(--surface-solid); border-color: var(--ink); }}
    .btn-primary:hover {{ background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }}
    .btn-sm {{ padding: 6px 12px; font-size: 12px; }}
    .ledger {{
      border: 1px solid var(--line);
      background: var(--surface-solid);
      padding: 18px 20px;
      font-size: 12px;
    }}
    .ledger-title {{
      font-family: "JetBrains Mono", monospace;
      font-size: 10.5px; letter-spacing: 0.1em; text-transform: uppercase;
      color: var(--dim); padding-bottom: 10px; margin-bottom: 10px;
      border-bottom: 1px solid var(--line);
    }}
    .ledger-row {{
      display: flex; justify-content: space-between; gap: 12px;
      padding: 6px 0; border-bottom: 1px dashed var(--line);
    }}
    .ledger-row:last-child {{ border-bottom: none; padding-bottom: 0; }}
    .ledger-row span:first-child {{ color: var(--muted); }}
    .ledger-row strong {{ font-family: "JetBrains Mono", monospace; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }}
    .how-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 0;
      margin-bottom: 18px;
      border: 1px solid var(--line);
      background: var(--surface-solid);
    }}
    @media (max-width: 820px) {{
      .how-grid {{ grid-template-columns: 1fr; }}
    }}
    .how-step {{
      padding: 18px 20px;
      border-right: 1px solid var(--line);
    }}
    .how-step:last-child {{ border-right: none; }}
    @media (max-width: 820px) {{
      .how-step {{ border-right: none; border-bottom: 1px solid var(--line); }}
      .how-step:last-child {{ border-bottom: none; }}
    }}
    .how-num {{
      font-family: "JetBrains Mono", monospace;
      font-size: 10.5px; font-weight: 600; letter-spacing: 0.08em;
      text-transform: uppercase; color: var(--marine); margin-bottom: 6px;
    }}
    .how-step h3 {{
      margin: 0 0 6px; font-size: 15px; font-weight: 700; color: var(--ink);
    }}
    .how-step p {{
      margin: 0; font-size: 13px; color: var(--muted); line-height: 1.5;
    }}
    .seg-bar {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 14px;
    }}
    .seg-tabs {{
      display: inline-flex; flex-wrap: wrap; max-width: 100%;
      border: 1px solid var(--line-strong); background: var(--surface-solid);
    }}
    .seg-tab {{
      border: none; border-right: 1px solid var(--line); background: transparent;
      color: var(--muted); padding: 9px 16px; font-family: inherit;
      font-size: 13px; font-weight: 600; cursor: pointer;
      transition: background 160ms var(--ease), color 160ms var(--ease);
    }}
    .seg-tab:last-child {{ border-right: none; }}
    .seg-tab:hover {{ color: var(--ink); background: var(--bg); }}
    .seg-tab.active {{ background: var(--ink); color: var(--surface-solid); }}
    @media (max-width: 640px) {{
      .seg-tabs {{ display: grid; grid-template-columns: 1fr; width: 100%; }}
      .seg-tab {{ border-right: none; border-bottom: 1px solid var(--line); text-align: left; }}
      .seg-tab:last-child {{ border-bottom: none; }}
    }}
    .price-row {{
      display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap;
      padding: 10px 12px; margin-bottom: 12px;
      border: 1px solid var(--line); background: var(--bg);
    }}
    .price-tag {{ font-family: "Instrument Serif", Georgia, serif; font-size: 24px; color: var(--ink); font-variant-numeric: tabular-nums; }}
    .split-note {{ font-family: "JetBrains Mono", monospace; font-size: 10.5px; color: var(--muted); }}
    .cta-charter {{
      display: inline-flex; align-items: center; gap: 6px;
      padding: 7px 13px; background: var(--ink); color: var(--surface-solid);
      border: 1px solid var(--ink);
      font-size: 12px; font-weight: 600; white-space: nowrap;
      transition: background 160ms var(--ease), border-color 160ms var(--ease);
    }}
    .cta-charter:hover {{ background: var(--marine); border-color: var(--marine); color: var(--surface-solid); text-decoration: none; }}
    .btn-inspect {{
      display: inline-flex; align-items: center; gap: 6px;
      padding: 7px 12px; background: var(--surface-solid); color: var(--ink);
      border: 1px solid var(--line-strong); font-family: inherit;
      font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap;
      transition: background 160ms var(--ease), color 160ms var(--ease);
    }}
    .btn-inspect:hover {{ background: var(--bg-elevated); border-color: var(--ink); }}
    .controls-frame {{
      border: 1px solid var(--line);
      background: var(--surface);
      padding: 14px 16px;
      margin-bottom: 16px;
    }}
    .controls {{
      display: grid;
      grid-template-columns: 2fr repeat(4, minmax(130px, 1fr));
      gap: 10px;
    }}
    @media (max-width: 900px) {{
      .controls {{ grid-template-columns: 1fr 1fr; }}
    }}
    @media (max-width: 520px) {{
      .controls {{ grid-template-columns: 1fr; }}
    }}
    input, select {{
      width: 100%; padding: 9px 12px;
      border: 1px solid var(--line); background: var(--surface-solid); color: var(--ink);
      font-family: inherit; font-size: 13px;
      transition: border-color 180ms var(--ease);
    }}
    input:focus, select:focus {{ outline: none; border-color: var(--ink); }}
    .stats-bar {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 10px; margin-bottom: 14px; color: var(--muted); font-size: 12.5px;
      padding: 0 2px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(min(100%, 350px), 1fr));
      gap: 16px;
    }}
    @media (max-width: 520px) {{
      .grid {{ grid-template-columns: 1fr; }}
    }}
    .hero > *, .grid > *, .how-grid > * {{ min-width: 0; }}
    .card {{
      display: flex; flex-direction: column; justify-content: space-between;
      padding: 20px; min-width: 0; overflow-wrap: anywhere;
      border: 1px solid var(--line);
      background: var(--surface-solid);
      transition: border-color 220ms var(--ease), transform 220ms var(--ease);
    }}
    .card:hover {{ border-color: var(--line-strong); transform: translateY(-2px); }}
    .card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
    .pkg-id {{ font-size: 11.5px; color: var(--marine); font-weight: 500; }}
    .card h2 {{
      margin: 6px 0 8px;
      font-family: "Instrument Serif", Georgia, serif;
      font-weight: 400; font-size: 25px; line-height: 1.15; letter-spacing: -0.01em;
      color: var(--ink);
    }}
    .badge {{
      display: inline-block; padding: 3px 8px;
      font-family: "JetBrains Mono", monospace;
      font-size: 10.5px; font-weight: 600; white-space: nowrap;
      border: 1px solid var(--line); letter-spacing: 0.03em;
    }}
    .badge-A {{ color: var(--emerald); border-color: rgba(15, 107, 79, 0.35); background: var(--emerald-soft); }}
    .badge-B {{ color: var(--ochre); border-color: rgba(154, 91, 19, 0.35); background: var(--ochre-soft); }}
    .badge-C {{ color: var(--plum); border-color: rgba(91, 58, 130, 0.35); background: var(--plum-soft); }}
    .badge-free {{ color: var(--emerald); border-color: rgba(15, 107, 79, 0.3); background: var(--emerald-soft); }}
    .badge-paid {{ color: var(--ochre); border-color: rgba(154, 91, 19, 0.3); background: var(--ochre-soft); }}
    .summary {{ color: var(--muted); font-size: 13.5px; margin: 0 0 14px; line-height: 1.55; }}
    .meta-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }}
    .chip {{
      font-family: "JetBrains Mono", monospace;
      font-size: 10.5px; color: var(--muted); background: var(--bg);
      padding: 3px 7px; border: 1px solid var(--line);
    }}
    .cmd-box {{
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
      padding: 9px 11px; background: var(--code-bg);
      border: 1px solid var(--ink); font-size: 11.5px; color: var(--code-ink);
      margin-bottom: 12px;
    }}
    .cmd-box code {{ overflow-x: auto; white-space: nowrap; }}
    .copy-btn {{
      border: 1px solid rgba(237, 236, 230, 0.28); background: transparent; color: var(--code-ink);
      padding: 4px 9px; font-family: "JetBrains Mono", monospace;
      font-size: 10.5px; cursor: pointer; flex-shrink: 0;
      transition: background 160ms var(--ease), color 160ms var(--ease);
    }}
    .copy-btn:hover {{ background: var(--surface-solid); color: var(--ink); }}
    .card-actions {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;
      font-size: 12px; font-weight: 600;
      padding-top: 10px; border-top: 1px solid var(--line);
    }}
    .card-cta-group {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
    dialog#shipDetailDialog {{
      max-width: 820px; width: calc(100% - 24px); max-height: 90vh;
      margin: auto; padding: clamp(18px, 3vw, 28px);
      border: 1px solid var(--ink); background: var(--surface-solid); color: var(--ink);
      overflow-y: auto;
    }}
    dialog#shipDetailDialog::backdrop {{ background: rgba(20, 22, 26, 0.58); }}
    #shipDetailDialog .cmd-box {{ align-items: flex-start; gap: 12px; padding: 10px 12px; }}
    #shipDetailDialog .cmd-box code {{
      flex: 1; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
      overflow-x: visible; line-height: 1.45; padding-right: 4px;
    }}
    .modal-head {{
      display: flex; justify-content: space-between; align-items: flex-start; gap: 14px;
      padding-bottom: 14px; margin-bottom: 16px; border-bottom: 1px solid var(--line);
    }}
    .modal-head h2 {{
      margin: 4px 0 6px; font-family: "Instrument Serif", Georgia, serif;
      font-weight: 400; font-size: clamp(28px, 3.6vw, 38px); line-height: 1.08;
    }}
    .modal-close {{
      border: 1px solid var(--line-strong); background: var(--bg); color: var(--ink);
      padding: 6px 11px; font-family: "JetBrains Mono", monospace; font-size: 12px; font-weight: 600; cursor: pointer;
      flex-shrink: 0;
    }}
    .modal-close:hover {{ background: var(--ink); color: var(--surface-solid); }}
    .detail-grid {{
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 14px 0;
    }}
    @media (max-width: 640px) {{ .detail-grid {{ grid-template-columns: 1fr; }} }}
    .detail-box {{
      border: 1px solid var(--line); background: var(--bg); padding: 12px 14px; font-size: 12.5px; min-width: 0; overflow-wrap: anywhere;
    }}
    .detail-box h3 {{
      margin: 0 0 8px; font-family: "JetBrains Mono", monospace; font-size: 10.5px;
      text-transform: uppercase; letter-spacing: 0.08em; color: var(--marine);
    }}
    .detail-kv {{ display: flex; justify-content: space-between; gap: 10px; padding: 4px 0; border-bottom: 1px dashed var(--line); }}
    .detail-kv:last-child {{ border-bottom: none; }}
    .detail-kv span:first-child {{ color: var(--muted); }}
    .detail-kv code {{ font-size: 11.5px; color: var(--ink); }}
    .detail-list {{ margin: 0; padding-left: 16px; color: var(--ink); }}
    .detail-list li {{ margin: 4px 0; }}
    footer {{
      margin-top: 32px; padding: 16px 20px;
      border: 1px solid var(--line); background: var(--surface);
      color: var(--muted); font-size: 12px;
      display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px;
    }}
  </style>
  <script>(function(w,d,s,l,i){{w[l]=w[l]||[];w[l].push({{'gtm.start':new Date().getTime(),event:'gtm.js'}});var f=d.getElementsByTagName(s)[0],j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);}})(window,document,'script','dataLayer','GTM-KKFQ4MQP');</script>
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-J18W54VB09"></script>
  <script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','G-J18W54VB09');</script>
  <script>!function(t,e){{var o,n,p,r;e.__SV||(window.posthog=e,e._i=[],e.init=function(i,s,a){{function g(t,e){{var o=e.split(".");2==o.length&&(t=t[o[0]],e=o[1]),t[e]=function(){{t.push([e].concat(Array.prototype.slice.call(arguments,0)))}}}}(p=t.createElement("script")).type="text/javascript",p.crossOrigin="anonymous",p.async=!0,p.src=s.api_host.replace(".i.posthog.com","-assets.i.posthog.com")+"/static/array.js",(r=t.getElementsByTagName("script")[0]).parentNode.insertBefore(p,r);var u=e;for(void 0!==a?u=e[a]=[]:a="posthog",u.people=u.people||[],u.toString=function(t){{var e="posthog";return"posthog"!==a&&(e+="."+a),t||(e+=" (stub)"),e}},u.people.toString=function(){{return u.toString(1)+".people (stub)"}},o="init capture register register_once register_for_session unregister opt_out_capturing has_opted_out_capturing opt_in_capturing reset isFeatureEnabled getFeatureFlag getFeatureFlagPayload reloadFeatureFlags group updateEarlyAccessFeatureEnrollment getEarlyAccessFeatures getActiveMatchingSurveys getSurveys getNextSurveyStep onFeatureFlags".split(" "),n=0;n<o.length;n++)g(u,o[n]);e._i.push([i,s,a])}},e.__SV=1)}}(document,window.posthog||[]);posthog.init('phc_DeZHLuD2hdQrX4cueyxgP2fFrfAJAaZo4HC2xqcKFmuZ',{{api_host:'https://us.i.posthog.com',person_profiles:'identified_only',cross_subdomain_cookie:true}});</script>
</head>
<body>
  <noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-KKFQ4MQP" height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>
  <div class="wrap">
    <header>
      <div class="brand">
        <div class="brand-mark">SB</div>
        <div>
          <div class="brand-title">Shipbroker</div>
          <div class="mono" style="font-size:11px;color:var(--dim)">ship.v1 · listing.v1 · Apache-2.0</div>
        </div>
      </div>
      <nav aria-label="Primary navigation">
        <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio &nearr;</a>
        <a href="index.html" class="active">Directory</a>
        <a href="maker.html">Ship Maker</a>
        <a href="partners.html">Partners &amp; Submit</a>
        <a href="https://vault.futr.work" target="_blank" rel="noopener">Vault &nearr;</a>
        <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard Engine &nearr;</a>
        <a href="https://app.futr.work" target="_blank" rel="noopener" class="nav-cta">Open futr.work Harbor &rarr;</a>
      </nav>
    </header>

    <section class="hero frame frame-brackets">
      <div>
        <div class="pill"><span class="dot"></span><span class="mono">OPEN STANDARD · SHIP.V1</span></div>
        <h1>Build your AI fleet once.<br/>Run it on any model.</h1>
        <p class="sub">
          Every Ship listed here has a real job it can run. More are being built and tested, and join the list when they work. Plug in your own models and keep your data in your own Harbor.
        </p>
        <div class="cta-row">
          <a class="btn btn-primary" href="maker.html">Open Ship Maker &rarr;</a>
          <a class="btn" href="partners.html">Submit a Ship / Partner</a>
          <a class="btn" href="registry.json">Registry JSON</a>
        </div>
      </div>
      <aside class="ledger">
        <div class="ledger-title">Fleet Ledger</div>
        <div class="ledger-row"><span>Open-Source Ships</span><strong>{free_count} Free · 0% Fee</strong></div>
        <div class="ledger-row"><span>Commercial Ships</span><strong>{paid_count} Paid · 10% Platform</strong></div>
        <div class="ledger-row"><span>Builder Share</span><strong>&ge;50% Guaranteed</strong></div>
        <div class="ledger-row"><span>Registry Digest</span><strong>{index_data.get("attestation", dict()).get("canonical_sha256", "")[:16]}&hellip;</strong></div>
      </aside>
    </section>

    <section class="how-grid" aria-label="How Shipbroker works with Shipyard">
      <div class="how-step">
        <div class="how-num">01 · Shipbroker (Packaging &amp; Catalog)</div>
        <h3>Pick or draft a Ship</h3>
        <p>Start with a listed Ship, or draft a custom <code>ship.yaml</code> in the <a href="maker.html">Ship Maker</a>.</p>
      </div>
      <div class="how-step">
        <div class="how-num">02 · <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard</a> (Runtime Engine)</div>
        <h3>Commission into your Harbor</h3>
        <p>Run <code>sy commission</code> in <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard</a>. It checks offline Sea Trials, compiles <code>pack.v1.json</code>, and binds your AI models and secrets vault.</p>
      </div>
      <div class="how-step">
        <div class="how-num">03 · Your Ports (Execution &amp; Logbook)</div>
        <h3>Run anywhere, swap models</h3>
        <p>Launch in local worktrees, containers, or cloud servers. Your memory stays in your own Logbook and syncs across ports with zero vendor lock-in.</p>
      </div>
    </section>

    <div class="seg-bar">
      <div class="seg-tabs" role="tablist" aria-label="Pricing tier"{filters_hidden}>
        <button type="button" class="seg-tab active" data-pricing="">All Ships ({len(listed)})</button>
        <button type="button" class="seg-tab" data-pricing="free">Free Open-Source ({free_count})</button>
        <button type="button" class="seg-tab" data-pricing="paid">Commercial Paid ({paid_count})</button>
      </div>
      <div id="countLabel" style="font-size:13px;color:var(--muted);">Loading fleet...</div>
    </div>

    <section class="controls-frame" aria-label="Filter Ships"{filters_hidden}>
      <div class="controls">
      <input id="searchInput" type="search" aria-label="Search ships" placeholder="Search ships, stages, classes..." />
      <select id="stageFilter" aria-label="Filter by pipeline stage">
        <option value="">All Stages</option>
        <option value="1-intake">Stage 1: Intake</option>
        <option value="2-research">Stage 2: Research</option>
        <option value="3-production">Stage 3: Production</option>
        <option value="4-verification">Stage 4: Verification</option>
        <option value="5-delivery">Stage 5: Delivery</option>
        <option value="6-hygiene">Stage 6: Hygiene</option>
        <option value="custom">Custom Class</option>
      </select>
      <select id="classFilter" aria-label="Filter by classification rating">
        <option value="">All Ratings</option>
        <option value="A">Class A: Airgapped / Read-Only</option>
        <option value="B">Class B: Human-Gated Write</option>
        <option value="C">Class C: Autonomous Audited</option>
      </select>
      <select id="pricingFilter" aria-label="Filter by pricing model">
        <option value="">All Pricing</option>
        <option value="free">Free (Apache-2.0)</option>
        <option value="paid">Commercial Paid</option>
      </select>
      <select id="syncFilter" aria-label="Filter by sync mode">
        <option value="">All Sync Modes</option>
        <option value="local_only">local_only</option>
        <option value="hub_and_spoke">hub_and_spoke</option>
        <option value="multi_port_mesh">multi_port_mesh</option>
      </select>
      </div>
    </section>

    <div class="stats-bar">
      <div>Click <strong>Inspect Ship</strong> on any listing to review attested safety gates, secret slots, and engine roles.</div>
      <div id="attestationLabel" class="mono"></div>
    </div>

    <main id="shipGrid" class="grid"></main>

    <footer>
      <div>Apache-2.0 Open Standard · <code>futr-work/shipbroker</code> · <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio</a></div>
      <div class="mono" id="footerDigest"></div>
    </footer>
  </div>

  <dialog id="shipDetailDialog" aria-labelledby="detailTitle">
    <div class="modal-head">
      <div>
        <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">
          <span id="detailPkgId" class="pkg-id mono"></span>
          <span id="detailRatingBadge" class="badge"></span>
          <span id="detailPricingBadge" class="badge"></span>
        </div>
        <h2 id="detailTitle"></h2>
        <p id="detailSummary" class="summary" style="margin:0;"></p>
      </div>
      <button type="button" id="closeShipDetailBtn" class="modal-close" aria-label="Close ship inspector">Close [Esc]</button>
    </div>

    <div class="cta-row" style="margin-bottom:14px;">
      <a id="detailLaunchHarbor" class="btn btn-primary" href="https://app.futr.work" target="_blank" rel="noopener">Launch in Harbor &rarr;</a>
      <a id="detailSourceLink" class="btn" href="#" target="_blank" rel="noopener">View Source &rarr;</a>
      <button type="button" id="detailCopyLinkBtn" class="btn">Copy Deep Link</button>
    </div>

    <div class="cmd-box" style="margin-bottom:14px;">
      <code id="detailCliCmd"></code>
      <button type="button" id="detailCopyCliBtn" class="copy-btn">Copy CLI</button>
    </div>

    <div id="detailGrid" class="detail-grid"></div>
  </dialog>

  <script id="shipbroker-registry-data" type="application/json">{embedded_json}</script>
  <script>
    (function () {{
      function escapeHtml(str) {{
        return String(str).replace(/[&<>"']/g, function (c) {{
          return ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }})[c];
        }});
      }}

      function safeUrl(url) {{
        const s = String(url || "").trim();
        return /^https?:\\/\\//i.test(s) ? s : "#";
      }}

      function buildHarborLaunchUrl(entry) {{
        const hull = entry.hull || {{}};
        const logbook = entry.logbook || {{}};
        const payload = {{
          source: "shipbroker_directory",
          package_id: entry.package_id,
          slug: entry.slug || hull.id || "",
          title: entry.title,
          summary: entry.summary,
          license: entry.license || "Apache-2.0",
          pricing_model: entry.pricing_model || "free",
          classification: entry.classification || undefined,
          hull: {{
            id: hull.id || entry.slug || "",
            version: hull.version || "1.0.0",
            node_kind: hull.node_kind || "ship",
            vessel_class: hull.vessel_class || "pilot-boat",
            vessel_family: hull.vessel_family || "support",
            containment: hull.containment || "standard",
            limits: hull.limits || {{ max_run_seconds: 60, max_tokens_per_run: 50000, max_concurrency: 4 }}
          }},
          engine_room: entry.engine_room || {{ roles: {{}} }},
          logbook: {{
            profile: logbook.profile || "hybrid",
            scope: logbook.scope || "ship",
            privacy_fence: logbook.privacy_fence || "tenant_only",
            sync_topology: logbook.sync_topology || "hub_and_spoke",
            cross_tenant_allowed: Boolean(logbook.cross_tenant_allowed)
          }},
          secret_slots: (entry.secret_slots || []).map(function (s) {{
            return {{ name: s.name, scope: s.scope, required: Boolean(s.required) }};
          }})
        }};
        if (entry.price_display) payload.price_display = entry.price_display;
        try {{
          const jsonBytes = new TextEncoder().encode(JSON.stringify(payload));
          let bin = "";
          for (let i = 0; i < jsonBytes.length; i++) bin += String.fromCharCode(jsonBytes[i]);
          const b64url = btoa(bin).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
          return "https://app.futr.work/#commission=" + b64url;
        }} catch (_) {{
          return "https://app.futr.work";
        }}
      }}

      function openShipDetail(entry) {{
        if (!entry) return;
        const dialog = document.getElementById("shipDetailDialog");
        const rCode = (entry.classification && entry.classification.rating_code) || "B";
        const isFree = entry.pricing_model === "free";
        const dist = entry.distribution || {{}};
        const hull = entry.hull || {{}};
        const limits = hull.limits || {{}};
        const logbook = entry.logbook || {{}};
        const roles = (entry.engine_room && entry.engine_room.roles) || {{}};
        const slots = entry.secret_slots || [];
        const compat = entry.compatibility || {{}};

        document.getElementById("detailPkgId").textContent = entry.package_id;
        const rBadge = document.getElementById("detailRatingBadge");
        rBadge.className = "badge badge-" + rCode;
        rBadge.textContent = (entry.classification && entry.classification.rating) || ("Class " + rCode);

        const pBadge = document.getElementById("detailPricingBadge");
        pBadge.className = "badge " + (isFree ? "badge-free" : "badge-paid");
        pBadge.textContent = isFree ? "FREE · 0% fee" : ((entry.price_display || entry.pricing_model) + " · 10% platform");

        document.getElementById("detailTitle").textContent = entry.title || entry.package_id;
        document.getElementById("detailSummary").textContent = entry.summary || "";
        document.getElementById("detailLaunchHarbor").href = buildHarborLaunchUrl(entry);

        const srcBtn = document.getElementById("detailSourceLink");
        if (isFree) {{
          srcBtn.textContent = "GitHub Source →";
          srcBtn.href = safeUrl(dist.source_url);
        }} else {{
          srcBtn.textContent = "Charter Ship →";
          srcBtn.href = safeUrl(dist.checkout_url || dist.support_url);
        }}

        const syCmd = isFree
          ? ("sy commission examples/" + (entry.slug || hull.id) + " && sy launch .harbor/" + (entry.slug || hull.id) + " --dry-run")
          : (dist.commission_command || ("./bin/shipbroker commission " + entry.package_id));
        document.getElementById("detailCliCmd").textContent = syCmd;

        const copyBtn = document.getElementById("detailCopyCliBtn");
        copyBtn.onclick = function () {{
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(syCmd);
          copyBtn.textContent = "Copied";
          setTimeout(function () {{ copyBtn.textContent = "Copy CLI"; }}, 1200);
        }};

        const copyLinkBtn = document.getElementById("detailCopyLinkBtn");
        copyLinkBtn.onclick = function () {{
          const deepUrl = window.location.origin + window.location.pathname + "#ship=" + encodeURIComponent(entry.slug || hull.id || entry.package_id);
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(deepUrl);
          copyLinkBtn.textContent = "Copied Link!";
          setTimeout(function () {{ copyLinkBtn.textContent = "Copy Deep Link"; }}, 1200);
        }};

        const roleHtml = Object.keys(roles).length
          ? '<ul class="detail-list">' + Object.keys(roles).map(function (rk) {{
              const rc = roles[rk] || {{}};
              return '<li><code>' + escapeHtml(rk) + '</code> — tier <code>' + escapeHtml(rc.tier || "builder") + '</code>' +
                (rc.untrusted_input ? ' · <code>untrusted_input=true</code>' : '') +
                (rc.different_family_from ? ' · cross-family vs <code>' + escapeHtml(rc.different_family_from) + '</code>' : '') +
                '</li>';
            }}).join("") + '</ul>'
          : '<p style="margin:0;color:var(--muted)">No roles declared.</p>';

        const slotHtml = slots.length
          ? '<ul class="detail-list">' + slots.map(function (s) {{
              return '<li><code>' + escapeHtml(s.name) + '</code> (' + escapeHtml(s.scope || "scoped") + ', ' + (s.required ? "required" : "optional") + ')</li>';
            }}).join("") + '</ul>'
          : '<p style="margin:0;color:var(--emerald)">Zero external secret slots required.</p>';

        const bridgeGates = entry.bridge && Array.isArray(entry.bridge.approval_gates) ? entry.bridge.approval_gates : null;
        const gatesHtml = bridgeGates
          ? '<ul class="detail-list">' + bridgeGates.map(function (g) {{
              return '<li><code>' + escapeHtml(g.action) + '</code> &rarr; <code>' + escapeHtml(g.mode) + '</code></li>';
            }}).join("") + '</ul>'
          : '<p style="margin:0;color:var(--muted)">Commercial listing — details unlocked upon charter (Standard Shipyard guardrails).</p>';

        const rudder = entry.rudder || null;
        const rudderHtml = rudder
          ? '<div class="detail-kv"><span>money_airgap</span><code>' + escapeHtml(String(rudder.money_airgap)) + '</code></div>' +
            '<div class="detail-kv"><span>max_context_tokens</span><code class="tabular">' + escapeHtml(String(rudder.max_context_tokens || "")) + '</code></div>' +
            '<div class="detail-kv"><span>idle_handoff_minutes</span><code class="tabular">' + escapeHtml(String(rudder.idle_handoff_minutes || "")) + '</code></div>' +
            '<div class="detail-kv"><span>deny_paths</span><code>' + escapeHtml((rudder.deny_paths || []).join(", ")) + '</code></div>'
          : '<p style="margin:0;color:var(--muted)">Standard Shipyard guardrails (<code>money_airgap=true</code>, <code>privacy_fence=tenant_only</code>).</p>';

        const seaTrials = entry.sea_trials || null;
        const trialsText = seaTrials && seaTrials.rubric
          ? escapeHtml(seaTrials.rubric) + ' (zero secrets in output: <code>' + escapeHtml(String(seaTrials.require_zero_secrets_in_output)) + '</code>)'
          : 'Commercial listing — details unlocked upon charter. Passes Shipbroker Classification &amp; Attestation checks.';

        document.getElementById("detailGrid").innerHTML =
          '<div class="detail-box">' +
            '<h3>Hull &amp; Limits</h3>' +
            '<div class="detail-kv"><span>hull.id</span><code>' + escapeHtml(hull.id || entry.slug) + '</code></div>' +
            '<div class="detail-kv"><span>vessel_class</span><code>' + escapeHtml(hull.vessel_class || "") + ' (' + escapeHtml(hull.vessel_family || "custom") + ')</code></div>' +
            '<div class="detail-kv"><span>pipeline_stage</span><code>' + escapeHtml(hull.pipeline_stage || "custom") + '</code></div>' +
            '<div class="detail-kv"><span>containment</span><code>' + escapeHtml(hull.containment || "standard") + '</code></div>' +
            '<div class="detail-kv"><span>limits</span><code class="tabular">' + escapeHtml((limits.max_run_seconds || 60) + "s · " + (limits.max_tokens_per_run || 50000) + " tok · x" + (limits.max_concurrency || 1)) + '</code></div>' +
          '</div>' +
          '<div class="detail-box">' +
            '<h3>Logbook &amp; Compatibility</h3>' +
            '<div class="detail-kv"><span>profile / scope</span><code>' + escapeHtml((logbook.profile || "hybrid") + " / " + (logbook.scope || "ship")) + '</code></div>' +
            '<div class="detail-kv"><span>privacy_fence</span><code>' + escapeHtml(logbook.privacy_fence || "tenant_only") + '</code></div>' +
            '<div class="detail-kv"><span>sync_topology</span><code>' + escapeHtml(logbook.sync_topology || "local_only") + '</code></div>' +
            '<div class="detail-kv"><span>cross_tenant_allowed</span><code>' + escapeHtml(String(Boolean(logbook.cross_tenant_allowed))) + '</code></div>' +
            '<div class="detail-kv"><span>shipyard_spec_min</span><code>' + escapeHtml(compat.shipyard_spec_min || "0.5.0") + '</code></div>' +
          '</div>' +
          '<div class="detail-box"><h3>Engine Room Roles</h3>' + roleHtml + '</div>' +
          '<div class="detail-box"><h3>Rigging Secret Slots</h3>' + slotHtml + '</div>' +
          '<div class="detail-box"><h3>Bridge Approval Gates</h3>' + gatesHtml + '</div>' +
          '<div class="detail-box"><h3>Rudder Guardrails</h3>' + rudderHtml + '</div>' +
          '<div class="detail-box" style="grid-column: 1 / -1;">' +
            '<h3>Sea Trials &amp; Attestation</h3>' +
            '<p style="margin:0 0 8px;">' + trialsText + '</p>' +
            '<div class="detail-kv"><span>package_sha256</span><code>' + escapeHtml(entry.package_sha256 || "") + '</code></div>' +
            '<div class="detail-kv"><span>distribution</span><code>' + escapeHtml((dist.kind || "open_source") + " · license=" + (entry.license || "Apache-2.0")) + '</code></div>' +
          '</div>';

        if (typeof dialog.showModal === "function") {{
          if (!dialog.open) dialog.showModal();
        }} else {{
          dialog.setAttribute("open", "open");
        }}
      }}

      function listedShips(data) {{
        return ((data && data.entries) || []).filter(function (e) {{ return e.status === "available"; }});
      }}

      function plainName(name) {{
        const words = String(name || "").replace(/[_-]+/g, " ").trim();
        return words.charAt(0).toUpperCase() + words.slice(1);
      }}

      function plainFacts(entry) {{
        const cargo = entry.cargo || {{}};
        const names = function (list, none) {{
          return (list || []).map(function (i) {{ return plainName(i.name); }}).join(", ") || none;
        }};
        const rows = [
          ["You give it", names(cargo.inputs, "Nothing")],
          ["You get back", names(cargo.outputs, "Not stated")],
          ["Connects to", (entry.secret_slots || []).map(function (s) {{ return s.name; }}).join(", ") || "No accounts of yours"],
          ["Price", entry.pricing_model === "free" ? "Free. You pay for the AI models you use" : (entry.price_display || entry.pricing_model)]
        ];
        return '<dl class="plain">' + rows.map(function (r) {{
          return '<div><dt>' + escapeHtml(r[0]) + '</dt><dd>' + escapeHtml(r[1]) + '</dd></div>';
        }}).join("") + '</dl>';
      }}

      function openShipFromUrl(data) {{
        const entries = listedShips(data);
        let target = "";
        const hash = window.location.hash || "";
        if (hash.startsWith("#ship=")) {{
          const raw = hash.slice("#ship=".length).trim();
          try {{
            target = decodeURIComponent(raw);
          }} catch (_) {{
            return;
          }}
        }} else {{
          try {{
            const qs = new URLSearchParams(window.location.search || "").get("ship");
            if (qs) target = qs.trim();
          }} catch (_) {{
            return;
          }}
        }}
        if (!target) return;
        const match = entries.find(function (e) {{
          return e.slug === target || (e.hull && e.hull.id === target) || e.package_id === target;
        }});
        if (match) openShipDetail(match);
      }}

      function loadRegistry() {{
        const fallback = JSON.parse(document.getElementById("shipbroker-registry-data").textContent);
        if (window.location.protocol === "http:" || window.location.protocol === "https:") {{
          return fetch("./registry.json", {{ cache: "no-store" }})
            .then(function (r) {{ return r.ok ? r.json() : fallback; }})
            .catch(function () {{ return fallback; }});
        }}
        return Promise.resolve(fallback);
      }}

      function render(data) {{
        const entries = listedShips(data);
        const att = data.attestation || {{}};
        const q = document.getElementById("searchInput").value.trim().toLowerCase();
        const stage = document.getElementById("stageFilter").value;
        const rating = document.getElementById("classFilter").value;
        const pricing = document.getElementById("pricingFilter").value;
        const sync = document.getElementById("syncFilter").value;

        const filtered = entries.filter(function (e) {{
          if (stage && e.hull.pipeline_stage !== stage) return false;
          if (rating && e.classification.rating_code !== rating) return false;
          if (pricing === "free" && e.pricing_model !== "free") return false;
          if (pricing === "paid" && e.pricing_model === "free") return false;
          if (sync && e.logbook.sync_topology !== sync) return false;
          if (q) {{
            const hay = [
              e.package_id, e.title, e.summary, e.hull.vessel_class,
              e.hull.containment, (e.tags || []).join(" ")
            ].join(" ").toLowerCase();
            if (!hay.includes(q)) return false;
          }}
          return true;
        }});

        document.getElementById("countLabel").textContent =
          "Showing " + filtered.length + " of " + entries.length + (entries.length === 1 ? " Ship" : " Ships");
        document.getElementById("attestationLabel").textContent =
          "Attestation: " + (att.algorithm || "sha256-canonical") + " · sha256:" + String(att.canonical_sha256 || "").slice(0, 12);
        document.getElementById("footerDigest").textContent =
          "merkle_root=" + String(att.merkle_root || "").slice(0, 16) + " · canonical_sha256=" + String(att.canonical_sha256 || "").slice(0, 16);

        const grid = document.getElementById("shipGrid");
        if (!filtered.length) {{
          grid.innerHTML = '<div class="card"><p class="summary">No Ships match the current filters.</p></div>';
          return;
        }}

        const byPkg = Object.create(null);
        filtered.forEach(function (e) {{ byPkg[e.package_id] = e; }});

        grid.innerHTML = filtered.map(function (e) {{
          const rCode = e.classification.rating_code || "B";
          const dist = e.distribution || {{}};
          const isFree = e.pricing_model === "free";
          const cmd = dist.commission_command || ("./bin/shipbroker commission " + e.package_id);
          const launchUrl = buildHarborLaunchUrl(e);
          const actionBlock = isFree
            ? '<div class="cmd-box"><code>' + escapeHtml(cmd) + '</code><button type="button" class="copy-btn" data-copy="' + escapeHtml(cmd) + '">Copy</button></div>' +
              '<div class="card-actions">' +
                '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
                  '<span class="badge badge-free">FREE · 0% fee</span>' +
                  '<a href="' + escapeHtml(safeUrl(dist.source_url)) + '" target="_blank" rel="noopener">GitHub &rarr;</a>' +
                '</div>' +
                '<div class="card-cta-group">' +
                  '<button type="button" class="btn-inspect" data-inspect="' + escapeHtml(e.package_id) + '">Inspect Ship</button>' +
                  '<a class="cta-charter" href="' + escapeHtml(launchUrl) + '" target="_blank" rel="noopener">Launch in Harbor &rarr;</a>' +
                '</div>' +
              '</div>'
            : '<div class="price-row"><span class="price-tag">' + escapeHtml(e.price_display || e.pricing_model) + '</span><span class="split-note">10% platform · &ge;' + Math.round((dist.builder_min_share_bps || 5000) / 100) + '% builder</span></div>' +
              '<div class="card-actions">' +
                '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
                  '<span class="badge badge-paid">Private Repo</span>' +
                  '<a href="' + escapeHtml(safeUrl(dist.checkout_url || dist.support_url)) + '" target="_blank" rel="noopener">Charter &rarr;</a>' +
                '</div>' +
                '<div class="card-cta-group">' +
                  '<button type="button" class="btn-inspect" data-inspect="' + escapeHtml(e.package_id) + '">Inspect Ship</button>' +
                  '<a class="cta-charter" href="' + escapeHtml(launchUrl) + '" target="_blank" rel="noopener">Launch in Harbor &rarr;</a>' +
                '</div>' +
              '</div>';

          return '<article class="card">' +
            '<div>' +
              '<div class="card-top">' +
                '<span class="pkg-id mono">' + escapeHtml(e.package_id) + '</span>' +
                '<span class="badge badge-' + escapeHtml(rCode) + '">Class ' + escapeHtml(rCode) + '</span>' +
              '</div>' +
              '<h2>' + escapeHtml(e.title) + '</h2>' +
              '<p class="summary">' + escapeHtml(e.summary) + '</p>' +
              plainFacts(e) +
            '</div>' +
            '<div>' + actionBlock + '</div>' +
          '</article>';
        }}).join("");

        grid.querySelectorAll(".copy-btn").forEach(function (btn) {{
          btn.addEventListener("click", function () {{
            const text = btn.getAttribute("data-copy") || "";
            if (navigator.clipboard && navigator.clipboard.writeText) {{
              navigator.clipboard.writeText(text);
            }}
            btn.textContent = "Copied";
            setTimeout(function () {{ btn.textContent = "Copy"; }}, 1200);
          }});
        }});

        grid.querySelectorAll(".btn-inspect").forEach(function (btn) {{
          btn.addEventListener("click", function () {{
            const pid = btn.getAttribute("data-inspect") || "";
            const entry = byPkg[pid];
            if (entry) {{
              if (window.history && window.history.replaceState) {{
                window.history.replaceState(null, "", "#ship=" + encodeURIComponent(entry.slug || (entry.hull && entry.hull.id) || pid));
              }}
              openShipDetail(entry);
            }}
          }});
        }});
      }}

      const detailDialog = document.getElementById("shipDetailDialog");
      document.getElementById("closeShipDetailBtn").addEventListener("click", function () {{
        if (typeof detailDialog.close === "function") detailDialog.close();
        else detailDialog.removeAttribute("open");
        if (window.location.hash.startsWith("#ship=") && window.history && window.history.replaceState) {{
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
        }}
      }});
      detailDialog.addEventListener("click", function (ev) {{
        if (ev.target === detailDialog) {{
          if (typeof detailDialog.close === "function") detailDialog.close();
          else detailDialog.removeAttribute("open");
        }}
      }});

      loadRegistry().then(function (data) {{
        ["searchInput", "stageFilter", "classFilter", "pricingFilter", "syncFilter"].forEach(function (id) {{
          const el = document.getElementById(id);
          el.addEventListener("input", function () {{
            if (id === "pricingFilter") {{
              document.querySelectorAll(".seg-tab").forEach(function (t) {{
                t.classList.toggle("active", t.getAttribute("data-pricing") === el.value);
              }});
            }}
            render(data);
          }});
          el.addEventListener("change", function () {{
            if (id === "pricingFilter") {{
              document.querySelectorAll(".seg-tab").forEach(function (t) {{
                t.classList.toggle("active", t.getAttribute("data-pricing") === el.value);
              }});
            }}
            render(data);
          }});
        }});
        document.querySelectorAll(".seg-tab").forEach(function (tab) {{
          tab.addEventListener("click", function () {{
            const val = tab.getAttribute("data-pricing") || "";
            const pf = document.getElementById("pricingFilter");
            if (pf) pf.value = val;
            document.querySelectorAll(".seg-tab").forEach(function (t) {{
              t.classList.toggle("active", t === tab);
            }});
            render(data);
          }});
        }});
        render(data);
        window.addEventListener("hashchange", function () {{ openShipFromUrl(data); }});
        openShipFromUrl(data);
      }});
    }})();
  </script>
</body>
</html>
"""


def render_maker_html() -> str:
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="description" content="Shipbroker Interactive Ship Maker — turn plain English into a validated ship.v1 and listing.v1 package and launch directly in Managed Harbor." />
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%2314161a'/%3E%3Ctext x='16' y='21' font-family='monospace' font-size='13' font-weight='700' fill='%23f6f5f0' text-anchor='middle'%3ESB%3C/text%3E%3C/svg%3E" />
  <title>Shipbroker Ship Maker — Build your AI fleet once. Run it on any model.</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #f6f5f0;
      --bg-elevated: #efeee8;
      --surface: rgba(252, 251, 248, 0.92);
      --surface-solid: #fcfbf8;
      --ink: #14161a;
      --muted: #4f5560;
      --dim: #666d7a;
      --line: rgba(20, 22, 26, 0.13);
      --line-strong: rgba(20, 22, 26, 0.36);
      --texture: rgba(20, 22, 26, 0.028);
      --marine: #0b4f6c;
      --emerald: #0f6b4f;
      --emerald-soft: rgba(15, 107, 79, 0.09);
      --ochre: #9a5b13;
      --danger: #b42318;
      --danger-soft: rgba(180, 35, 24, 0.08);
      --code-bg: #14161a;
      --code-ink: #edece6;
      --corner: 14px;
      --ease: cubic-bezier(0.22, 1, 0.36, 1);
    }
    * { box-sizing: border-box; }
    html, body { overflow-x: clip; }
    body {
      margin: 0;
      font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, sans-serif;
      background:
        repeating-linear-gradient(135deg, transparent 0 11px, var(--texture) 11px 12px),
        var(--bg);
      color: var(--ink);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }
    :focus-visible { outline: 2px solid var(--marine); outline-offset: 2px; }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: 0.001ms !important;
        transition-duration: 0.001ms !important;
        scroll-behavior: auto !important;
      }
    }
    code, pre, textarea.mono, .mono {
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    a { color: var(--marine); text-decoration: none; }
    a:hover { text-decoration: underline; text-underline-offset: 3px; }
    .wrap { max-width: 1260px; margin: 0 auto; padding: 20px clamp(16px, 3vw, 32px) 72px; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 14px 18px; padding: 14px 20px; margin-bottom: 16px;
      border: 1px solid var(--line); background: var(--surface);
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-mark {
      width: 34px; height: 34px;
      border: 1px solid var(--ink); background: var(--ink); color: var(--bg);
      display: grid; place-items: center;
      font-family: "JetBrains Mono", monospace; font-size: 12px; font-weight: 600; letter-spacing: 0.08em;
      flex-shrink: 0;
    }
    .brand-title { font-weight: 700; font-size: 15px; letter-spacing: -0.01em; color: var(--ink); }
    nav { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; font-size: 13px; }
    nav a { color: var(--muted); font-weight: 600; padding-bottom: 2px; border-bottom: 1.5px solid transparent; }
    nav a.active, nav a:hover { color: var(--ink); text-decoration: none; border-bottom-color: var(--ink); }
    nav a.nav-cta {
      padding: 6px 12px; border: 1px solid var(--ink); background: var(--ink); color: var(--surface-solid);
      border-bottom: 1px solid var(--ink);
    }
    nav a.nav-cta:hover { background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }
    .hero-band {
      padding: clamp(22px, 3vw, 36px);
      margin-bottom: 16px;
      border: 1px solid var(--line);
      background:
        linear-gradient(var(--line-strong), var(--line-strong)) left top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / 1px var(--corner) no-repeat,
        var(--surface);
    }
    .hero-band h1 {
      margin: 0 0 8px;
      font-family: "Instrument Serif", Georgia, serif;
      font-weight: 400; font-size: clamp(32px, 4.4vw, 50px); line-height: 1.06;
      text-wrap: balance;
    }
    .layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 16px; }
    .layout > * { min-width: 0; }
    @media (max-width: 960px) { .layout { grid-template-columns: minmax(0, 1fr); } }
    .panel {
      padding: clamp(16px, 2.2vw, 24px); border: 1px solid var(--line); min-width: 0;
      background: var(--surface-solid);
    }
    label {
      display: block; font-family: "JetBrains Mono", monospace;
      font-size: 11px; font-weight: 600; color: var(--muted);
      margin: 14px 0 6px; text-transform: uppercase; letter-spacing: 0.06em;
    }
    textarea, input, select {
      width: 100%; padding: 10px 12px; border: 1px solid var(--line);
      background: var(--bg); color: var(--ink); font-family: inherit; font-size: 13.5px;
      transition: border-color 180ms var(--ease), background 180ms var(--ease);
    }
    textarea:focus, input:focus, select:focus { outline: none; border-color: var(--ink); background: var(--surface-solid); }
    textarea { min-height: 112px; resize: vertical; }
    .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
    @media (max-width: 640px) { .grid-2 { grid-template-columns: 1fr; } }
    .presets { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
    .preset {
      padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: inherit;
      border: 1px solid var(--line); background: var(--bg); color: var(--muted);
      transition: border-color 160ms var(--ease), color 160ms var(--ease), background 160ms var(--ease);
    }
    .preset:hover { border-color: var(--ink); color: var(--ink); background: var(--surface-solid); }
    .tabs { display: flex; gap: 0; flex-wrap: wrap; margin-bottom: 12px; border-bottom: 1px solid var(--line); }
    .tab {
      padding: 8px 14px; font-family: "JetBrains Mono", monospace;
      font-size: 12px; cursor: pointer;
      border: 1px solid transparent; border-bottom: 2px solid transparent;
      background: transparent; color: var(--muted); font-weight: 600;
    }
    .tab.active { color: var(--ink); border-bottom-color: var(--ink); }
    pre {
      margin: 0; padding: 16px; border: 1px solid var(--ink);
      background: var(--code-bg); color: var(--code-ink);
      font-size: 12px; line-height: 1.55; max-width: 100%;
      white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
      overflow-x: hidden; overflow-y: auto; max-height: 480px;
    }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
    .btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 6px;
      padding: 10px 16px; font-size: 13px; font-weight: 600; font-family: inherit;
      border: 1px solid var(--line-strong); background: var(--surface-solid); color: var(--ink);
      cursor: pointer; transition: transform 180ms var(--ease), background 180ms var(--ease), color 180ms var(--ease);
    }
    .btn:hover:not(:disabled) { background: var(--ink); color: var(--surface-solid); text-decoration: none; transform: translateY(-1px); }
    .btn-primary { background: var(--ink); color: var(--surface-solid); border-color: var(--ink); }
    .btn-primary:hover:not(:disabled) { background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }
    .btn-accent { border-color: var(--marine); color: var(--marine); }
    .checks { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
    .check-pill {
      padding: 3px 9px; font-family: "JetBrains Mono", monospace;
      font-size: 11px; font-weight: 600;
      border: 1px solid rgba(15, 107, 79, 0.35); background: var(--emerald-soft); color: var(--emerald);
    }
    .check-pill-err {
      padding: 3px 9px; font-family: "JetBrains Mono", monospace;
      font-size: 11px; font-weight: 700;
      border: 1px solid rgba(180, 35, 24, 0.4); background: var(--danger-soft); color: var(--danger);
    }
    .btn:disabled { opacity: 0.4; cursor: not-allowed; }
    .rating-pill {
      padding: 3px 9px; font-family: "JetBrains Mono", monospace;
      font-size: 11px; font-weight: 600;
      border: 1px solid rgba(11, 79, 108, 0.35); background: rgba(11, 79, 108, 0.09); color: var(--marine);
    }
    .lock-pill {
      padding: 3px 9px; font-family: "JetBrains Mono", monospace;
      font-size: 11px; font-weight: 600;
      border: 1px solid rgba(154, 91, 19, 0.4); background: rgba(154, 91, 19, 0.09); color: var(--ochre);
    }
    .signoff-card {
      margin-bottom: 14px; padding: 12px 14px;
      border: 1px solid var(--line); background: var(--bg);
      font-size: 12.5px; line-height: 1.5;
    }
    .signoff-card div { margin: 2px 0; }
    .signoff-card strong { font-family: "JetBrains Mono", monospace; font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); margin-right: 6px; }
    details.advanced-box {
      margin-top: 16px; border: 1px solid var(--line); background: var(--bg); padding: 12px 14px;
    }
    details.advanced-box summary {
      cursor: pointer; font-family: "JetBrains Mono", monospace; font-size: 11.5px;
      font-weight: 600; color: var(--ink); text-transform: uppercase; letter-spacing: 0.05em;
    }
    dialog {
      max-width: 620px; width: calc(100% - 24px); border: 1px solid var(--ink);
      background: var(--surface-solid); color: var(--ink); padding: 24px;
    }
    dialog::backdrop { background: rgba(20, 22, 26, 0.55); }
    footer {
      margin-top: 28px; padding: 16px 20px; border: 1px solid var(--line); background: var(--surface);
      color: var(--muted); font-size: 12px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px;
    }
  </style>
  <script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);})(window,document,'script','dataLayer','GTM-KKFQ4MQP');</script>
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-J18W54VB09"></script>
  <script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','G-J18W54VB09');</script>
  <script>!function(t,e){var o,n,p,r;e.__SV||(window.posthog=e,e._i=[],e.init=function(i,s,a){function g(t,e){var o=e.split(".");2==o.length&&(t=t[o[0]],e=o[1]),t[e]=function(){t.push([e].concat(Array.prototype.slice.call(arguments,0)))}}(p=t.createElement("script")).type="text/javascript",p.crossOrigin="anonymous",p.async=!0,p.src=s.api_host.replace(".i.posthog.com","-assets.i.posthog.com")+"/static/array.js",(r=t.getElementsByTagName("script")[0]).parentNode.insertBefore(p,r);var u=e;for(void 0!==a?u=e[a]=[]:a="posthog",u.people=u.people||[],u.toString=function(t){var e="posthog";return"posthog"!==a&&(e+="."+a),t||(e+=" (stub)"),e},u.people.toString=function(){return u.toString(1)+".people (stub)"},o="init capture register register_once register_for_session unregister opt_out_capturing has_opted_out_capturing opt_in_capturing reset isFeatureEnabled getFeatureFlag getFeatureFlagPayload reloadFeatureFlags group updateEarlyAccessFeatureEnrollment getEarlyAccessFeatures getActiveMatchingSurveys getSurveys getNextSurveyStep onFeatureFlags".split(" "),n=0;n<o.length;n++)g(u,o[n]);e._i.push([i,s,a])},e.__SV=1)}(document,window.posthog||[]);posthog.init('phc_DeZHLuD2hdQrX4cueyxgP2fFrfAJAaZo4HC2xqcKFmuZ',{api_host:'https://us.i.posthog.com',person_profiles:'identified_only',cross_subdomain_cookie:true});</script>
</head>
<body>
  <noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-KKFQ4MQP" height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>
  <div class="wrap">
    <header>
      <div class="brand">
        <div class="brand-mark">SB</div>
        <div>
          <div class="brand-title">Shipbroker</div>
          <div class="mono" style="font-size:11px;color:var(--dim)">Interactive Ship Maker · ship.v1</div>
        </div>
      </div>
      <nav aria-label="Primary navigation">
        <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio &nearr;</a>
        <a href="index.html">Directory</a>
        <a href="maker.html" class="active">Ship Maker</a>
        <a href="partners.html">Partners &amp; Submit</a>
        <a href="https://vault.futr.work" target="_blank" rel="noopener">Vault &nearr;</a>
        <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard Engine &nearr;</a>
        <a href="https://app.futr.work" target="_blank" rel="noopener" class="nav-cta">Open futr.work Harbor &rarr;</a>
      </nav>
    </header>

    <section class="hero-band">
      <h1>Describe the job. Let the machine draft the Ship.</h1>
      <p style="margin:0;color:var(--muted);max-width:740px;font-size:15px;">Write 1 to 3 sentences in plain English. Ship Maker infers the vessel class, compliance lock, secret slots, and sea trials automatically (or copies the <a href="https://github.com/futr-work/shipbroker/blob/main/docs/MAGIC-SHIPBUILDER-PROMPT.md" target="_blank" rel="noopener">Magic Shipbuilder Master Prompt</a> for any AI). Runs in your browser at zero API cost.</p>
    </section>

    <div class="layout">
      <section class="panel">
        <label for="descInput">Describe your Ship</label>
        <textarea id="descInput">Qualify inbound leads from a webhook in under 60 seconds, keep tenant data isolated, and require human sign-off before sending SMS.</textarea>

        <div class="presets">
          <button type="button" class="preset" data-desc="Qualify inbound leads from a webhook in under 60 seconds, keep tenant data isolated, and require human sign-off before sending SMS.">Lead Reefer</button>
          <button type="button" class="preset" data-desc="Watch open GitHub pull requests, fix failing lint checks, and run cross-family audit verification.">PR Tugboat</button>
          <button type="button" class="preset" data-desc="Scan repositories read-only for leaked API keys, CVEs, and prompt-injection risks.">Security Minesweeper</button>
          <button type="button" class="preset" data-desc="Compile verified weekly logbook receipts into a stakeholder digest every Monday with human approval.">Weekly Digest Ferry</button>
        </div>

        <div class="grid-2">
          <div>
            <label for="pricingSelect">Distribution</label>
            <select id="pricingSelect">
              <option value="free">Free Open-Source (0% fee)</option>
              <option value="one_time">Commercial One-Time (10% fee)</option>
              <option value="charter_monthly">Commercial Monthly Charter (10% fee)</option>
              <option value="enterprise">Enterprise License (10% fee)</option>
            </select>
          </div>
          <div>
            <label for="orgInput">Publisher Handle</label>
            <input id="orgInput" type="text" value="your-org" />
          </div>
        </div>

        <details class="advanced-box">
          <summary>Advanced Hull, Trigger &amp; Sync Settings</summary>
          <div class="grid-2">
            <div>
              <label for="classSelect">Vessel Class</label>
              <select id="classSelect">
                <option value="auto">Auto-detect from prompt</option>
                <option value="pilot-boat">pilot-boat (Intake)</option>
                <option value="survey-vessel">survey-vessel (Telemetry)</option>
                <option value="research-ship">research-ship (Research)</option>
                <option value="weather-ship">weather-ship (Planning)</option>
                <option value="factory-ship">factory-ship (Builder)</option>
                <option value="creative-catamaran">creative-catamaran (Creative)</option>
                <option value="escort-frigate">escort-frigate (Auditor)</option>
                <option value="minesweeper">minesweeper (Security)</option>
                <option value="tugboat">tugboat (PR / CI)</option>
                <option value="reefer">reefer (Lead Router)</option>
                <option value="dredger">dredger (Hygiene)</option>
                <option value="ferry">ferry (Digest)</option>
              </select>
            </div>
            <div>
              <label for="containmentSelect">Containment</label>
              <select id="containmentSelect">
                <option value="auto">Auto-detect</option>
                <option value="standard">standard</option>
                <option value="regulated">regulated</option>
                <option value="airgapped">airgapped</option>
              </select>
            </div>
            <div>
              <label for="triggerSelect">Primary Trigger</label>
              <select id="triggerSelect">
                <option value="auto">Auto-detect</option>
                <option value="webhook">webhook</option>
                <option value="github">github</option>
                <option value="cron">cron</option>
                <option value="chat">chat</option>
                <option value="on_demand">on_demand</option>
                <option value="event">event</option>
              </select>
            </div>
            <div>
              <label for="gateSelect">Approval Gate</label>
              <select id="gateSelect">
                <option value="auto">Auto-detect</option>
                <option value="human_required">human_required</option>
                <option value="read_only">read_only</option>
                <option value="auto_after_cross_family_audit">auto_after_cross_family_audit</option>
              </select>
            </div>
            <div>
              <label for="syncSelect">Logbook Sync</label>
              <select id="syncSelect">
                <option value="auto">Auto-detect</option>
                <option value="local_only">local_only</option>
                <option value="hub_and_spoke">hub_and_spoke</option>
                <option value="multi_port_mesh">multi_port_mesh</option>
              </select>
            </div>
            <div>
              <label for="slugInput">Custom Ship ID</label>
              <input id="slugInput" type="text" placeholder="auto-generated-slug" />
            </div>
          </div>
        </details>
      </section>

      <section class="panel">
        <div class="checks" id="checksBar"></div>
        <div class="signoff-card" id="signoffCard"></div>
        <div class="tabs">
          <button type="button" class="tab active" data-tab="ship">ship.yaml</button>
          <button type="button" class="tab" data-tab="listing">listing.yaml</button>
          <button type="button" class="tab" data-tab="chart">charts/mission-brief.md</button>
          <button type="button" class="tab" data-tab="trial">tests/test_sea_trials.py</button>
          <button type="button" class="tab" data-tab="magic">Magic Prompt</button>
        </div>
        <pre id="previewCode"></pre>
        <div class="actions">
          <button type="button" class="btn btn-primary" id="downloadZipBtn">Download Complete Blueprint (.zip)</button>
          <button type="button" class="btn btn-accent" id="copyMagicBtn">Copy Magic Prompt (Any AI)</button>
          <button type="button" class="btn" id="downloadShipBtn">Download ship.yaml</button>
          <button type="button" class="btn" id="downloadListingBtn">Download listing.yaml</button>
          <button type="button" class="btn" id="requestInstallBtn">Request Harbor Install</button>
          <a id="launchHarborBtn" href="https://app.futr.work" target="_blank" rel="noopener" class="btn btn-primary">Launch in Harbor &rarr;</a>
        </div>
      </section>
    </div>

    <footer>
      <div>Apache-2.0 Open Standard · <code>futr-work/shipbroker</code> · <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio</a></div>
      <div>Free ships: 0% fee · Commercial ships: 10% platform fee · &ge;50% builder share</div>
    </footer>
  </div>

  <dialog id="installDialog">
    <h2 style="margin-top:0;">Request a Done-For-You Harbor Install</h2>
    <p style="color:var(--muted);font-size:14px;">
      Want a Certified Harbor Partner to deploy this Ship into your private Harbor, bind your preferred AI models, and configure multi-port Logbook sync? Copy the pre-filled brief below or open a Partner Inquiry.
    </p>
    <pre id="installBrief" style="max-height:240px;"></pre>
    <div class="actions">
      <button type="button" class="btn btn-primary" id="copyBriefBtn">Copy Harbor Brief</button>
      <a class="btn" id="githubInquiryLink" href="#" target="_blank" rel="noopener">Open Inquiry on GitHub</a>
      <button type="button" class="btn" id="closeDialogBtn">Close</button>
    </div>
  </dialog>

  <script>
    (function () {
      const CLASS_PROFILES = {
        "pilot-boat": { family: "support", kw: ["intake", "triage", "classify", "route", "inbox", "ticket", "request"], input: ["inbound_request", "json"], output: ["routed_packet", "json"], action: "routing.dispatch_packet" },
        "survey-vessel": { family: "intelligence", kw: ["analytics", "telemetry", "metrics", "health", "monitor", "seo", "search"], input: ["telemetry_query", "json"], output: ["telemetry_report", "markdown"], action: "telemetry.read_snapshot" },
        "research-ship": { family: "intelligence", kw: ["research", "brief", "dossier", "investigate", "compare", "competitor"], input: ["research_topic", "markdown"], output: ["cited_brief", "markdown"], action: "research.publish_brief" },
        "weather-ship": { family: "intelligence", kw: ["plan", "roadmap", "forecast", "spec", "architecture", "prioritize"], input: ["planning_context", "markdown"], output: ["work_packet", "json"], action: "plan.emit_packet" },
        "factory-ship": { family: "engineering", kw: ["build", "code", "implement", "feature", "refactor", "fix", "patch"], input: ["work_packet", "json"], output: ["draft_pull_request", "json"], action: "git.open_draft_pr" },
        "creative-catamaran": { family: "custom", kw: ["content", "copy", "marketing", "campaign", "blog", "newsletter", "social", "ad"], input: ["campaign_brief", "markdown"], output: ["channel_drafts", "markdown"], action: "cms.publish_content" },
        "escort-frigate": { family: "defense", kw: ["audit", "review", "verify", "qa", "inspect", "adversarial", "compliance"], input: ["artifact_diff", "json"], output: ["audit_verdict", "json"], action: "audit.emit_verdict" },
        "minesweeper": { family: "defense", kw: ["security", "secret", "cve", "vulnerability", "scan", "injection", "leak"], input: ["repository_tree", "json"], output: ["security_findings", "json"], action: "security.emit_report" },
        "tugboat": { family: "support", kw: ["pr", "pull request", "ci", "babysit", "lint", "merge", "github"], input: ["pull_request", "json"], output: ["verification_receipt", "json"], action: "git.push_fix" },
        "reefer": { family: "cargo", kw: ["lead", "crm", "enrich", "qualify", "sales", "outbound", "mortgage"], input: ["inbound_lead", "json"], output: ["qualified_lead_draft", "json"], action: "crm.create_draft" },
        "dredger": { family: "engineering", kw: ["cleanup", "prune", "hygiene", "cache", "worktree", "gc", "stale"], input: ["harbor_inventory", "json"], output: ["cleanup_receipt", "json"], action: "harbor.prune_stale" },
        "ferry": { family: "client", kw: ["digest", "summary", "stakeholder", "weekly", "report", "recap"], input: ["logbook_receipts", "json"], output: ["stakeholder_digest", "markdown"], action: "digest.send_stakeholder_update" }
      };
      const STOP = new Set(["a","an","and","the","for","to","of","in","on","with","that","this","build","make","create","ship","agent","ai","want","my","our","your","from","into","using","via","under","across","all"]);
      const SECRET_PATTERNS = [
        [/\bsk-[A-Za-z0-9_-]{20,}\b/, "OpenAI/Anthropic-style API key"],
        [/\bsk_(?:live|test)_[A-Za-z0-9]{16,}\b/, "Stripe-style secret key"],
        [/\bgh[pousr]_[A-Za-z0-9]{20,}\b/, "GitHub token"],
        [/\bAIza[0-9A-Za-z_-]{30,}\b/, "Google API key"],
        [/-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/, "Private key material"],
        [/\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b/, "JWT token"]
      ];
      let activeTab = "ship";
      let latestBundle = null;

      function hasKw(lower, kw) {
        const escaped = kw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        return new RegExp("(?:^|[^a-z0-9])" + escaped + "(?=$|[^a-z0-9])").test(lower);
      }

      function detectSecret(text) {
        for (const [re, label] of SECRET_PATTERNS) {
          if (re.test(text)) return label;
        }
        return null;
      }

      function slugify(text) {
        const words = (text.toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => !STOP.has(w));
        let slug = (words.length ? words : ["custom", "ship"]).slice(0, 5).join("-").slice(0, 48).replace(/^-+|-+$/g, "");
        if (slug.length < 3) slug = (slug + "-ship").replace(/^-+|-+$/g, "");
        if (!/^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/.test(slug)) slug = "custom-ship-01";
        return slug;
      }

      function buildBlueprint() {
        const rawDesc = document.getElementById("descInput").value.trim() || "Process inbound requests safely with zero model lock-in.";
        const desc = rawDesc.replace(/\s+/g, " ");
        const secretHit = detectSecret(desc);
        const actionBtns = ["downloadZipBtn", "copyMagicBtn", "downloadShipBtn", "downloadListingBtn", "requestInstallBtn"];
        if (secretHit) {
          latestBundle = null;
          document.getElementById("checksBar").innerHTML =
            `<span class="check-pill-err">BLOCKED: Detected ${secretHit}. Remove credentials before generating a Ship.</span>`;
          document.getElementById("signoffCard").innerHTML = "";
          document.getElementById("previewCode").textContent =
            `# Blocked by Shipbroker Secret Hygiene Gate\n# Detected: ${secretHit}\n# Never embed credentials in Ship manifests or prompts — use rigging.secret_slots instead.`;
          actionBtns.forEach(id => { document.getElementById(id).disabled = true; });
          const launchEl = document.getElementById("launchHarborBtn");
          if (launchEl) { launchEl.href = "https://app.futr.work"; launchEl.style.pointerEvents = "none"; launchEl.style.opacity = "0.4"; }
          return;
        }
        actionBtns.forEach(id => { document.getElementById(id).disabled = false; });
        const launchElOk = document.getElementById("launchHarborBtn");
        if (launchElOk) { launchElOk.style.pointerEvents = ""; launchElOk.style.opacity = ""; }

        const lower = desc.toLowerCase();
        const isBuildAndDeploy = /\b(build|scaffold|maintain|deploy|funnel|front end|frontend|sveltekit|next\.js|hono|landing page|web app|microservice)\b/.test(lower) && /\b(deploy|funnel|stack|front end|frontend|api|app|site|code|schema|config)\b/.test(lower);
        const isRegulatedPii = /\b(tcpa|consent|trustedform|jornaya|dob|date of birth|phone|dnc|opt-out|do not sell|pii|phi|hipaa|pci|soc2|gdpr|regulated|medical|healthcare|finance|mortgage|sweepstakes|sweeps)\b/.test(lower);

        let vClass = document.getElementById("classSelect").value;
        if (vClass === "auto") {
          if (isBuildAndDeploy) {
            vClass = "factory-ship";
          } else {
            let best = 0; vClass = "pilot-boat";
            for (const [k, cfg] of Object.entries(CLASS_PROFILES)) {
              const score = cfg.kw.reduce((acc, kw) => acc + (hasKw(lower, kw) ? 1 : 0), 0);
              if (score > best) { best = score; vClass = k; }
            }
          }
        }
        const profile = CLASS_PROFILES[vClass];

        let containment = document.getElementById("containmentSelect").value;
        if (containment === "auto") {
          if (/airgap|air-gapped|offline only|classified/.test(lower)) containment = "airgapped";
          else if (isRegulatedPii || hasKw(lower, "lead")) containment = "regulated";
          else containment = "standard";
        }

        let trigger = document.getElementById("triggerSelect").value;
        if (trigger === "auto") {
          if (isBuildAndDeploy && !["pull request", "pr", "ci"].some(k => hasKw(lower, k))) trigger = "on_demand";
          else if (["pull request", "pr", "github", "commit", "ci"].some(k => hasKw(lower, k))) trigger = "github";
          else if (["webhook", "inbound", "form", "api", "lead"].some(k => hasKw(lower, k))) trigger = "webhook";
          else if (["daily", "weekly", "hourly", "cron", "schedule", "every", "monday"].some(k => hasKw(lower, k))) trigger = "cron";
          else if (["chat", "slack", "telegram", "discord", "message", "support"].some(k => hasKw(lower, k))) trigger = "chat";
          else if (hasKw(lower, "event")) trigger = "event";
          else trigger = "on_demand";
        }

        let gate = document.getElementById("gateSelect").value;
        if (gate === "auto") {
          if (isRegulatedPii) {
            gate = "human_required";
          } else if (containment === "airgapped" || (/read-only|read only|scan|audit|monitor|research/.test(lower) && !/send|publish|merge|write|push|create|prune|deploy|build/.test(lower))) {
            gate = "read_only";
          } else if (/autonomous|auto-fix|cross-family/.test(lower) && containment === "standard") {
            gate = "auto_after_cross_family_audit";
          } else {
            gate = "human_required";
          }
        }

        let sync = document.getElementById("syncSelect").value;
        if (sync === "auto") {
          if (containment === "airgapped" || isRegulatedPii || /local only|local-only/.test(lower)) sync = "local_only";
          else if (/multi-port|mesh|fleet|across harbors/.test(lower)) sync = "multi_port_mesh";
          else sync = "hub_and_spoke";
        }

        const pricing = document.getElementById("pricingSelect").value;
        const org = (document.getElementById("orgInput").value || "your-org").toLowerCase().replace(/[^a-z0-9-]/g, "-").replace(/^-+|-+$/g, "") || "your-org";
        const customSlug = (document.getElementById("slugInput").value || "").toLowerCase().replace(/[^a-z0-9-]/g, "-").slice(0, 64).replace(/^-+|-+$/g, "");
        const shipId = /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/.test(customSlug) ? customSlug : slugify(desc);
        const untrusted = ["webhook", "chat", "github", "event"].includes(trigger) || /inbound|external|lead|ticket|email|scrape/.test(lower);
        const needAuditor = gate === "auto_after_cross_family_audit" || containment === "regulated" || untrusted;
        const rating = containment === "airgapped" || gate === "read_only"
          ? "Class A — Airgapped / Read-Only"
          : (gate === "human_required" ? "Class B — Human-Gated Write" : "Class C — Autonomous with Cross-Family Audit");

        const trigLines = [`    - type: ${JSON.stringify(trigger)}`];
        if (trigger === "cron") trigLines.push(`      schedule: "0 9 * * 1"`);
        if (trigger === "github") trigLines.push(`      event: "pull_request.synchronize"`);
        if (trigger === "webhook") trigLines.push(`      event: "inbound.received"`);
        if (trigger === "event") trigLines.push(`      event: "harbor.task_queued"`);

        const primaryTier = ({ creative: "creative", intelligence: "reasoning", defense: "auditor", engineering: "builder" })[profile.family] || "builder";
        const roleLines = [];
        if (untrusted) roleLines.push(`    intake: { tier: "fast", untrusted_input: true }`);
        roleLines.push(`    operator: { tier: ${JSON.stringify(gate === "read_only" && primaryTier === "builder" ? "reasoning" : primaryTier)}, untrusted_input: false }`);
        if (needAuditor) roleLines.push(`    auditor: { tier: "auditor", different_family_from: "operator" }`);

        const slots = [];
        const mcps = [];
        if (trigger === "github" || hasKw(lower, "github") || hasKw(lower, "pr")) {
          mcps.push("github-cli");
          slots.push({ name: "GITHUB_TOKEN", scope: gate === "read_only" ? "contents:read,pull_requests:read" : "contents:write,pull_requests:write", req: true, desc: "Scoped GitHub repository token injected by Harbor vault." });
        }
        if (["crm", "lead", "leads", "mortgage", "sales", "hubspot", "salesforce"].some(k => hasKw(lower, k))) {
          mcps.push("crm-draft-only");
          slots.push({ name: "CRM_API_TOKEN", scope: "leads:write_draft", req: true, desc: "Scoped CRM token restricted to draft updates." });
        }
        if (["slack", "telegram", "email", "support", "ticket", "tickets"].some(k => hasKw(lower, k))) {
          mcps.push("messaging-gateway");
          slots.push({ name: "CHANNEL_WEBHOOK_SECRET", scope: "messages:draft", req: false, desc: "Optional inbound signature verification and draft-only channel token." });
        }
        if (/\bcloudflare\b/.test(lower)) {
          slots.push({ name: "CLOUDFLARE_API_TOKEN", scope: "workers:deploy", req: true, desc: "Scoped Cloudflare deploy token for staging and production Workers." });
        }
        if (/\b(supabase|postgres)\b/.test(lower)) {
          slots.push({ name: "DATABASE_URL", scope: "db:read_write", req: true, desc: "Tenant-scoped Postgres connection string injected by Harbor vault." });
        }
        if (/\binngest\b/.test(lower)) {
          slots.push({ name: "INNGEST_EVENT_KEY", scope: "jobs:dispatch", req: true, desc: "Scoped Inngest event key for retry queues and scheduled reporting." });
        }
        if (/\b(trustedform|jornaya|consent certificate)\b/.test(lower)) {
          slots.push({ name: "CONSENT_CERT_API_KEY", scope: "consent:verify", req: true, desc: "Consent certificate verification key for TCPA compliance." });
        }
        if (/\bbuyer api\b/.test(lower)) {
          slots.push({ name: "BUYER_API_KEY", scope: "leads:deliver", req: true, desc: "Scoped buyer destination auth credential injected at runtime." });
        }
        if (!mcps.length) mcps.push("harbor-filesystem");

        const slotBlock = slots.length
          ? "  secret_slots:\n" + slots.map(s => `    - name: ${JSON.stringify(s.name)}\n      scope: ${JSON.stringify(s.scope)}\n      required: ${s.req}\n      description: ${JSON.stringify(s.desc)}`).join("\n")
          : "  secret_slots: []";

        const shipYaml = [
          `schema: "https://futr.work/shipbroker/spec/schemas/ship.v1.schema.json"`,
          ``,
          `hull:`,
          `  id: ${JSON.stringify(shipId)}`,
          `  version: "0.1.0"`,
          `  node_kind: "ship"`,
          `  vessel_class: ${JSON.stringify(vClass)}`,
          `  vessel_family: ${JSON.stringify(profile.family)}`,
          `  containment: ${JSON.stringify(containment)}`,
          `  description: ${JSON.stringify(desc)}`,
          `  limits:`,
          `    max_run_seconds: ${containment === "regulated" ? 120 : 300}`,
          `    max_tokens_per_run: 60000`,
          `    max_concurrency: 2`,
          ``,
          `bridge:`,
          `  captain_role: "harbor-operator"`,
          `  kill_switch: true`,
          `  triggers:`,
          ...trigLines,
          `  approval_gates:`,
          `    - action: ${JSON.stringify(profile.action)}`,
          `      mode: ${JSON.stringify(gate)}`,
          ``,
          `engine_room:`,
          `  roles:`,
          ...roleLines,
          ``,
          `rudder:`,
          `  money_airgap: true`,
          `  max_context_tokens: 120000`,
          `  idle_handoff_minutes: 20`,
          `  require_cross_family_audit: ${needAuditor}`,
          `  deny_paths: [".env", "secrets/", "auth/", "payments/", "*_key*", "*.sqlite"]`,
          ``,
          `rigging:`,
          `  skills: [${JSON.stringify(vClass)}]`,
          `  mcp_servers: ${JSON.stringify(mcps)}`,
          slotBlock,
          ``,
          `cargo:`,
          `  inputs:`,
          `    - name: ${JSON.stringify(profile.input[0])}`,
          `      format: ${JSON.stringify(profile.input[1])}`,
          `  outputs:`,
          `    - name: ${JSON.stringify(profile.output[0])}`,
          `      format: ${JSON.stringify(profile.output[1])}`,
          ``,
          `logbook:`,
          `  profile: ${JSON.stringify(containment === "regulated" ? "hybrid" : "lite")}`,
          `  scope: ${JSON.stringify(sync === "local_only" ? "ship" : "shipyard")}`,
          `  kinds: ["fact", "receipt", "lesson", "quarantine"]`,
          `  privacy_fence: "tenant_only"`,
          `  ttl_seconds: 2592000`,
          `  surface:`,
          `    protocol: ${JSON.stringify(sync === "multi_port_mesh" ? "mcp" : "cli")}`,
          `    operations: ["commit", "search", "stats"]`,
          `  admission_control:`,
          `    quarantine_untrusted: true`,
          `    min_score: 0.75`,
          `  sync:`,
          `    topology: ${JSON.stringify(sync)}`,
          `    mode: "append_only_log"`,
          `    transport: ${JSON.stringify(sync === "local_only" ? "none" : "http")}`,
          `    replicate_kinds: ${JSON.stringify(sync === "local_only" ? [] : ["receipt", "lesson"])}`,
          `    conflict_resolution: "append_only"`,
          `    offline_queue: true`,
          `    cross_tenant_allowed: false`,
          `  seed_charts: ["charts/mission-brief.md"]`,
          ``,
          `sea_trials:`,
          `  commands:`,
          `    - ["python3", "-m", "unittest", "discover", "-s", "tests"]`,
          `  require_zero_secrets_in_output: true`,
          `  rubric: ${JSON.stringify("Verify " + shipId + " offline seed charts, zero-secret hygiene, and containment invariants.")}`
        ].join("\n") + "\n";

        const title = shipId.split("-").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(" ").slice(0, 80);
        let summary = desc.length > 275 ? desc.slice(0, 272) + "..." : desc;
        if (summary.length < 10) summary = (`Model-agnostic ${vClass} ship: ${summary}`).slice(0, 280);
        const isPaid = pricing !== "free";
        const listingLines = [
          `schema: "https://futr.work/shipbroker/spec/schemas/listing.v1.schema.json"`,
          `package_id: ${JSON.stringify("@" + org + "/" + shipId)}`,
          `title: ${JSON.stringify(title)}`,
          `summary: ${JSON.stringify(summary)}`,
          `publisher:`,
          `  name: ${JSON.stringify(org)}`,
          `  handle: ${JSON.stringify(org)}`,
          `  domain: "futr.work"`,
          `  support_url: "https://github.com/futr-work/shipbroker/issues"`,
          `license: ${JSON.stringify(isPaid ? "commercial" : "Apache-2.0")}`,
          `pricing_model: ${JSON.stringify(pricing)}`,
          `compatibility:`,
          `  shipyard_spec_min: "0.5.0"`,
          `  harbor_capabilities: ${JSON.stringify(sync === "multi_port_mesh" ? ["shipyard-v0.5", "mcp-logbook"] : ["shipyard-v0.5"])}`,
          `tags: ${JSON.stringify([vClass, containment, trigger, "ship-maker"])}`
        ];
        if (isPaid) {
          listingLines.push(
            `commerce:`,
            `  upstream_royalty_bps: 0`,
            `  broker_commission_bps: 1500`,
            `  platform_fee_bps: 1000`,
            `  monetization_events: ${JSON.stringify(pricing === "charter_monthly" ? ["commission", "charter_renewal"] : ["commission"])}`,
            `  checkout_url: ${JSON.stringify("https://futr.work/checkout/" + org + "/" + shipId)}`,
            `  entitlement:`,
            `    mode: "signed_token"`,
            `    verification_url: ${JSON.stringify("https://futr.work/api/entitlements/" + org + "/" + shipId)}`,
            `    plan_id: ${JSON.stringify(pricing)}`
          );
        }
        const listingYaml = listingLines.join("\n") + "\n";

        const chartMd = `# ${shipId} — Mission Brief\n\n- **Vessel Class:** \`${vClass}\` (\`${containment}\`)\n- **Purpose:** ${desc}\n- **Approval Gate:** \`${profile.action}=${gate}\`\n- **Privacy Fence:** \`tenant_only\` (\`cross_tenant_allowed=false\`)\n`;
        const trialPy = `import pathlib\nimport unittest\n\n\nclass GeneratedShipSeaTrialTests(unittest.TestCase):\n    def test_seed_chart_and_manifest_present(self) -> None:\n        root = pathlib.Path(__file__).resolve().parent.parent\n        chart = root / 'charts' / 'mission-brief.md'\n        self.assertTrue(chart.is_file())\n        self.assertIn(${JSON.stringify(shipId)}, chart.read_text(encoding='utf-8'))\n        self.assertTrue((root / 'ship.yaml').is_file())\n\n\nif __name__ == '__main__':\n    unittest.main()\n`;
        const magicPrompt = [
          `You are a Shipbroker Naval Architect. Turn the goal below into a complete, schema-valid Shipbroker ship.v1 + listing.v1 package (zero vendor lock-in, no embedded secrets).`,
          ``,
          `Rules:`,
          `1. Precedence: If the Ship builds/maintains/deploys software or funnels (even if it also routes leads), choose vessel_class: "factory-ship", not "reefer".`,
          `2. Auto-Compliance Lock: If the goal touches PII, TCPA, consent certs, phone/DOB, HIPAA, PCI, or payments, lock containment: "regulated", logbook.sync.topology: "local_only", approval_gates: "human_required", and fail closed if any required compliance field is empty (never invent legal/consent/buyer terms).`,
          `3. Engine Room: Use capability tiers only (fast, reasoning, builder, creative, auditor) — never vendor model IDs.`,
          `4. Ask at most 3 clarifying questions only if genuinely ambiguous.`,
          `5. Output: (a) 4-line Plain-English Sign-Off Card, (b) ship.yaml, (c) listing.yaml, (d) charts/mission-brief.md, (e) offline tests/test_sea_trials.py.`,
          ``,
          `Pre-inferred Settings:`,
          `- Package: @${org}/${shipId} (${pricing})`,
          `- Vessel Class: ${vClass} | Containment: ${containment} | Trigger: ${trigger} | Gate: ${gate} | Logbook Sync: ${sync}`,
          ``,
          `User Goal:`,
          desc
        ].join("\n") + "\n";

        latestBundle = { shipId, org, rating, vClass, containment, trigger, sync, ship: shipYaml, listing: listingYaml, chart: chartMd, trial: trialPy, magic: magicPrompt };

        const rolesObj = {};
        if (untrusted) rolesObj.intake = { tier: "fast", untrusted_input: true };
        rolesObj.operator = { tier: gate === "read_only" && primaryTier === "builder" ? "reasoning" : primaryTier, untrusted_input: false };
        if (needAuditor) rolesObj.auditor = { tier: "auditor", different_family_from: "operator" };
        const ratingCode = rating.startsWith("Class A") ? "A" : (rating.startsWith("Class C") ? "C" : "B");
        const harborPayload = {
          source: "ship_maker",
          package_id: "@" + org + "/" + shipId,
          slug: shipId,
          title,
          summary,
          license: "Apache-2.0",
          pricing_model: "free",
          classification: { ok: true, rating, rating_code: ratingCode },
          hull: {
            id: shipId,
            version: "0.1.0",
            node_kind: "ship",
            vessel_class: vClass,
            vessel_family: profile.family,
            containment,
            limits: { max_run_seconds: containment === "regulated" ? 120 : 300, max_tokens_per_run: 60000, max_concurrency: 2 }
          },
          engine_room: { roles: rolesObj },
          logbook: {
            profile: containment === "regulated" ? "hybrid" : "lite",
            scope: sync === "local_only" ? "ship" : "shipyard",
            privacy_fence: "tenant_only",
            sync_topology: sync,
            cross_tenant_allowed: false
          },
          secret_slots: slots.map(s => ({ name: s.name, scope: s.scope, required: Boolean(s.req), description: s.desc }))
        };
        try {
          const jsonBytes = new TextEncoder().encode(JSON.stringify(harborPayload));
          let bin = "";
          for (let i = 0; i < jsonBytes.length; i++) bin += String.fromCharCode(jsonBytes[i]);
          const b64url = btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
          const launchBtn = document.getElementById("launchHarborBtn");
          if (launchBtn) launchBtn.href = "https://app.futr.work/#commission=" + b64url;
        } catch (_) {}

        document.getElementById("checksBar").innerHTML =
          `<span class="rating-pill">${rating}</span>` +
          (isRegulatedPii ? `<span class="lock-pill">Auto-Compliance Lock: regulated + local_only</span>` : "") +
          `<span class="check-pill">Zero Vendor Lock-In</span>` +
          `<span class="check-pill">money_airgap=true</span>` +
          `<span class="check-pill">privacy_fence=tenant_only</span>`;
        const slotNames = slots.length ? slots.map(s => s.name).join(", ") : "None (filesystem / local only)";
        const shortDesc = desc.length > 140 ? desc.slice(0, 137) + "..." : desc;
        document.getElementById("signoffCard").innerHTML =
          `<div><strong>1. What it does:</strong> ${shortDesc.replace(/</g, "&lt;")}</div>` +
          `<div><strong>2. Vessel &amp; Lock:</strong> <code>${vClass}</code> &middot; <code>${containment}</code> &middot; <code>${sync}</code> &middot; trigger <code>${trigger}</code></div>` +
          `<div><strong>3. Keys to connect:</strong> <code>${slotNames}</code></div>` +
          `<div><strong>4. Safety gate:</strong> <code>${profile.action}</code> &rarr; <code>${gate}</code></div>`;
        document.getElementById("previewCode").textContent = latestBundle[activeTab];
      }

      // Minimal zero-dependency STORE ZIP builder (CRC32 + local/central headers)
      function crc32(bytes) {
        let crc = 0xFFFFFFFF;
        for (let i = 0; i < bytes.length; i++) {
          crc ^= bytes[i];
          for (let j = 0; j < 8; j++) crc = (crc >>> 1) ^ (crc & 1 ? 0xEDB88320 : 0);
        }
        return (crc ^ 0xFFFFFFFF) >>> 0;
      }

      function buildZip(files) {
        const enc = new TextEncoder();
        const locals = [];
        const centrals = [];
        let offset = 0;
        for (const f of files) {
          const nameBytes = enc.encode(f.path);
          const dataBytes = enc.encode(f.content);
          const crc = crc32(dataBytes);
          const lhdr = new Uint8Array(30 + nameBytes.length);
          const lv = new DataView(lhdr.buffer);
          lv.setUint32(0, 0x04034B50, true);
          lv.setUint16(4, 20, true);
          lv.setUint16(6, 0x0800, true);
          lv.setUint32(14, crc, true);
          lv.setUint32(18, dataBytes.length, true);
          lv.setUint32(22, dataBytes.length, true);
          lv.setUint16(26, nameBytes.length, true);
          lhdr.set(nameBytes, 30);
          locals.push(lhdr, dataBytes);

          const chdr = new Uint8Array(46 + nameBytes.length);
          const cv = new DataView(chdr.buffer);
          cv.setUint32(0, 0x02014B50, true);
          cv.setUint16(4, 20, true);
          cv.setUint16(6, 20, true);
          cv.setUint16(8, 0x0800, true);
          cv.setUint32(16, crc, true);
          cv.setUint32(20, dataBytes.length, true);
          cv.setUint32(24, dataBytes.length, true);
          cv.setUint16(28, nameBytes.length, true);
          cv.setUint32(42, offset, true);
          chdr.set(nameBytes, 46);
          centrals.push(chdr);
          offset += lhdr.length + dataBytes.length;
        }
        const centralSize = centrals.reduce((s, a) => s + a.length, 0);
        const eocd = new Uint8Array(22);
        const ev = new DataView(eocd.buffer);
        ev.setUint32(0, 0x06054B50, true);
        ev.setUint16(8, files.length, true);
        ev.setUint16(10, files.length, true);
        ev.setUint32(12, centralSize, true);
        ev.setUint32(16, offset, true);
        return new Blob([...locals, ...centrals, eocd], { type: "application/zip" });
      }

      function triggerDownload(filename, blobOrText) {
        const blob = blobOrText instanceof Blob ? blobOrText : new Blob([blobOrText], { type: "text/plain;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = filename;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }

      document.querySelectorAll(".preset").forEach(btn => {
        btn.addEventListener("click", () => {
          document.getElementById("descInput").value = btn.getAttribute("data-desc");
          buildBlueprint();
        });
      });
      document.querySelectorAll(".tab").forEach(tab => {
        tab.addEventListener("click", () => {
          document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
          tab.classList.add("active");
          activeTab = tab.getAttribute("data-tab");
          if (latestBundle) document.getElementById("previewCode").textContent = latestBundle[activeTab];
        });
      });
      ["descInput", "classSelect", "containmentSelect", "triggerSelect", "gateSelect", "syncSelect", "pricingSelect", "orgInput", "slugInput"].forEach(id => {
        document.getElementById(id).addEventListener("input", buildBlueprint);
        document.getElementById(id).addEventListener("change", buildBlueprint);
      });

      document.getElementById("downloadShipBtn").addEventListener("click", () => latestBundle && triggerDownload("ship.yaml", latestBundle.ship));
      document.getElementById("downloadListingBtn").addEventListener("click", () => latestBundle && triggerDownload("listing.yaml", latestBundle.listing));
      document.getElementById("copyMagicBtn").addEventListener("click", () => {
        if (!latestBundle) return;
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(latestBundle.magic);
        const btn = document.getElementById("copyMagicBtn");
        btn.textContent = "Copied Magic Prompt!";
        setTimeout(() => { btn.textContent = "Copy Magic Prompt (Any AI)"; }, 1400);
      });
      document.getElementById("downloadZipBtn").addEventListener("click", () => {
        if (!latestBundle) return;
        const root = latestBundle.shipId;
        const zip = buildZip([
          { path: root + "/ship.yaml", content: latestBundle.ship },
          { path: root + "/listing.yaml", content: latestBundle.listing },
          { path: root + "/charts/mission-brief.md", content: latestBundle.chart },
          { path: root + "/tests/test_sea_trials.py", content: latestBundle.trial }
        ]);
        triggerDownload(root + "-ship-blueprint.zip", zip);
      });

      const dialog = document.getElementById("installDialog");
      document.getElementById("requestInstallBtn").addEventListener("click", () => {
        if (!latestBundle) return;
        const brief =
          "Harbor Install Request (Shipbroker ship.v1)\n" +
          "==========================================\n" +
          "Package ID:   @" + latestBundle.org + "/" + latestBundle.shipId + "\n" +
          "Class Rating: " + latestBundle.rating + "\n" +
          "Vessel Class: " + latestBundle.vClass + " (" + latestBundle.containment + ")\n" +
          "Trigger:      " + latestBundle.trigger + "\n" +
          "Sync Mode:    " + latestBundle.sync + "\n\n" +
          "ship.yaml:\n" + latestBundle.ship;
        document.getElementById("installBrief").textContent = brief;
        const ghTitle = encodeURIComponent("Harbor Install Request: @" + latestBundle.org + "/" + latestBundle.shipId);
        const ghBody = encodeURIComponent("```text\n" + brief + "\n```");
        document.getElementById("githubInquiryLink").href =
          "https://github.com/futr-work/shipbroker/issues/new?title=" + ghTitle + "&body=" + ghBody;
        dialog.showModal();
      });
      document.getElementById("copyBriefBtn").addEventListener("click", () => {
        const text = document.getElementById("installBrief").textContent;
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text);
        document.getElementById("copyBriefBtn").textContent = "Copied!";
        setTimeout(() => { document.getElementById("copyBriefBtn").textContent = "Copy Harbor Brief"; }, 1200);
      });
      document.getElementById("closeDialogBtn").addEventListener("click", () => dialog.close());

      buildBlueprint();
    })();
  </script>
</body>
</html>
"""


def render_partners_html() -> str:
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="description" content="Submit open-source or commercial Ships to the Shipbroker registry, or apply as a Certified Harbor Partner." />
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%2314161a'/%3E%3Ctext x='16' y='21' font-family='monospace' font-size='13' font-weight='700' fill='%23f6f5f0' text-anchor='middle'%3ESB%3C/text%3E%3C/svg%3E" />
  <title>Partners &amp; Submission Portal | Shipbroker</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #f6f5f0;
      --bg-elevated: #efeee8;
      --surface: rgba(252, 251, 248, 0.92);
      --surface-solid: #fcfbf8;
      --ink: #14161a;
      --muted: #4f5560;
      --dim: #666d7a;
      --line: rgba(20, 22, 26, 0.13);
      --line-strong: rgba(20, 22, 26, 0.36);
      --texture: rgba(20, 22, 26, 0.028);
      --marine: #0b4f6c;
      --emerald: #0f6b4f;
      --emerald-soft: rgba(15, 107, 79, 0.09);
      --danger: #b42318;
      --danger-soft: rgba(180, 35, 24, 0.08);
      --code-bg: #14161a;
      --code-ink: #edece6;
      --corner: 14px;
      --ease: cubic-bezier(0.22, 1, 0.36, 1);
    }
    * { box-sizing: border-box; }
    html, body { overflow-x: clip; }
    body {
      margin: 0;
      font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, sans-serif;
      background:
        repeating-linear-gradient(135deg, transparent 0 11px, var(--texture) 11px 12px),
        var(--bg);
      color: var(--ink);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }
    :focus-visible { outline: 2px solid var(--marine); outline-offset: 2px; }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: 0.001ms !important;
        transition-duration: 0.001ms !important;
        scroll-behavior: auto !important;
      }
    }
    code, pre, .mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; }
    a { color: var(--marine); text-decoration: none; }
    a:hover { text-decoration: underline; text-underline-offset: 3px; }
    .wrap { max-width: 1260px; margin: 0 auto; padding: 20px clamp(16px, 3vw, 32px) 72px; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 14px 18px; padding: 14px 20px; margin-bottom: 16px;
      border: 1px solid var(--line); background: var(--surface);
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-mark {
      width: 34px; height: 34px; border: 1px solid var(--ink); background: var(--ink); color: var(--bg);
      display: grid; place-items: center; font-family: "JetBrains Mono", monospace; font-size: 12px; font-weight: 600; flex-shrink: 0;
    }
    .brand-title { font-weight: 700; font-size: 15px; color: var(--ink); }
    nav { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; font-size: 13px; }
    nav a { color: var(--muted); font-weight: 600; padding-bottom: 2px; border-bottom: 1.5px solid transparent; }
    nav a.active, nav a:hover { color: var(--ink); text-decoration: none; border-bottom-color: var(--ink); }
    nav a.nav-cta {
      padding: 6px 12px; border: 1px solid var(--ink); background: var(--ink); color: var(--surface-solid);
      border-bottom: 1px solid var(--ink);
    }
    nav a.nav-cta:hover { background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }
    .hero {
      padding: clamp(24px, 4vw, 44px) clamp(18px, 3vw, 38px);
      margin-bottom: 16px; border: 1px solid var(--line);
      display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(0, 0.9fr); gap: 24px; align-items: end;
      background:
        linear-gradient(var(--line-strong), var(--line-strong)) left top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right top / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) left bottom / 1px var(--corner) no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / var(--corner) 1px no-repeat,
        linear-gradient(var(--line-strong), var(--line-strong)) right bottom / 1px var(--corner) no-repeat,
        var(--surface);
    }
    @media (max-width: 880px) { .hero { grid-template-columns: minmax(0, 1fr); } }
    h1 {
      margin: 10px 0 10px; font-family: "Instrument Serif", Georgia, serif;
      font-weight: 400; font-size: clamp(34px, 4.8vw, 56px); line-height: 1.05;
      text-wrap: balance;
    }
    .sub { color: var(--muted); font-size: 15px; max-width: 620px; margin: 0; }
    .ledger { border: 1px solid var(--line); background: var(--surface-solid); padding: 18px 20px; font-size: 12px; }
    .ledger-title {
      font-family: "JetBrains Mono", monospace; font-size: 10.5px; letter-spacing: 0.1em;
      text-transform: uppercase; color: var(--dim); padding-bottom: 10px; margin-bottom: 10px;
      border-bottom: 1px solid var(--line);
    }
    .ledger-row { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-bottom: 1px dashed var(--line); }
    .ledger-row:last-child { border-bottom: none; padding-bottom: 0; }
    .ledger-row span:first-child { color: var(--muted); }
    .ledger-row strong { font-family: "JetBrains Mono", monospace; color: var(--ink); font-variant-numeric: tabular-nums; }
    .tracks {
      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
      border: 1px solid var(--line); background: var(--surface-solid); margin-bottom: 18px;
    }
    @media (max-width: 820px) { .tracks { grid-template-columns: minmax(0, 1fr); } }
    .track { padding: 20px 22px; border-right: 1px solid var(--line); }
    .track:last-child { border-right: none; }
    @media (max-width: 820px) { .track { border-right: none; border-bottom: 1px solid var(--line); } .track:last-child { border-bottom: none; } }
    .track-num { font-family: "JetBrains Mono", monospace; font-size: 10.5px; color: var(--marine); text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 6px; }
    .track h2 { margin: 0 0 6px; font-size: 16px; font-weight: 700; }
    .track p { margin: 0; font-size: 13.5px; color: var(--muted); }
    .portal-tabs { display: inline-flex; flex-wrap: wrap; max-width: 100%; border: 1px solid var(--line-strong); background: var(--surface-solid); margin-bottom: 14px; }
    .portal-tab {
      border: none; border-right: 1px solid var(--line); background: transparent; color: var(--muted);
      padding: 10px 18px; font-family: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
    }
    .portal-tab:last-child { border-right: none; }
    .portal-tab.active { background: var(--ink); color: var(--surface-solid); }
    @media (max-width: 640px) {
      .portal-tabs { display: grid; grid-template-columns: 1fr; width: 100%; }
      .portal-tab { border-right: none; border-bottom: 1px solid var(--line); text-align: left; }
      .portal-tab:last-child { border-bottom: none; }
    }
    .layout { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr); gap: 16px; }
    .layout > * { min-width: 0; }
    @media (max-width: 920px) { .layout { grid-template-columns: minmax(0, 1fr); } }
    .panel { padding: clamp(16px, 2.2vw, 24px); border: 1px solid var(--line); background: var(--surface-solid); min-width: 0; }
    label {
      display: block; font-family: "JetBrains Mono", monospace; font-size: 11px; font-weight: 600;
      color: var(--muted); margin: 14px 0 6px; text-transform: uppercase; letter-spacing: 0.06em;
    }
    label:first-child { margin-top: 0; }
    input, select, textarea {
      width: 100%; padding: 10px 12px; border: 1px solid var(--line); background: var(--bg);
      color: var(--ink); font-family: inherit; font-size: 13.5px;
    }
    input:focus, select:focus, textarea:focus { outline: none; border-color: var(--ink); background: var(--surface-solid); }
    textarea { min-height: 92px; resize: vertical; }
    .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
    @media (max-width: 640px) { .grid-2 { grid-template-columns: 1fr; } }
    pre {
      margin: 0; padding: 16px; border: 1px solid var(--ink); background: var(--code-bg); color: var(--code-ink);
      font-size: 12px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
      max-height: 420px; overflow-y: auto;
    }
    .pill-ok {
      display: inline-block; padding: 3px 9px; font-family: "JetBrains Mono", monospace; font-size: 11px; font-weight: 600;
      border: 1px solid rgba(15, 107, 79, 0.35); background: var(--emerald-soft); color: var(--emerald); margin-bottom: 12px;
    }
    .pill-err {
      display: inline-block; padding: 3px 9px; font-family: "JetBrains Mono", monospace; font-size: 11px; font-weight: 700;
      border: 1px solid rgba(180, 35, 24, 0.4); background: var(--danger-soft); color: var(--danger); margin-bottom: 12px;
    }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
    .btn {
      display: inline-flex; align-items: center; gap: 6px; padding: 10px 16px; font-size: 13px; font-weight: 600; font-family: inherit;
      border: 1px solid var(--line-strong); background: var(--surface-solid); color: var(--ink); cursor: pointer;
    }
    .btn:hover:not(:disabled) { background: var(--ink); color: var(--surface-solid); text-decoration: none; }
    .btn-primary { background: var(--ink); color: var(--surface-solid); border-color: var(--ink); }
    .btn-primary:hover:not(:disabled) { background: var(--marine); border-color: var(--marine); color: var(--surface-solid); }
    .btn:disabled { opacity: 0.4; cursor: not-allowed; }
    footer {
      margin-top: 28px; padding: 16px 20px; border: 1px solid var(--line); background: var(--surface);
      color: var(--muted); font-size: 12px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px;
    }
  </style>
  <script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);})(window,document,'script','dataLayer','GTM-KKFQ4MQP');</script>
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-J18W54VB09"></script>
  <script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','G-J18W54VB09');</script>
  <script>!function(t,e){var o,n,p,r;e.__SV||(window.posthog=e,e._i=[],e.init=function(i,s,a){function g(t,e){var o=e.split(".");2==o.length&&(t=t[o[0]],e=o[1]),t[e]=function(){t.push([e].concat(Array.prototype.slice.call(arguments,0)))}}(p=t.createElement("script")).type="text/javascript",p.crossOrigin="anonymous",p.async=!0,p.src=s.api_host.replace(".i.posthog.com","-assets.i.posthog.com")+"/static/array.js",(r=t.getElementsByTagName("script")[0]).parentNode.insertBefore(p,r);var u=e;for(void 0!==a?u=e[a]=[]:a="posthog",u.people=u.people||[],u.toString=function(t){var e="posthog";return"posthog"!==a&&(e+="."+a),t||(e+=" (stub)"),e},u.people.toString=function(){return u.toString(1)+".people (stub)"},o="init capture register register_once register_for_session unregister opt_out_capturing has_opted_out_capturing opt_in_capturing reset isFeatureEnabled getFeatureFlag getFeatureFlagPayload reloadFeatureFlags group updateEarlyAccessFeatureEnrollment getEarlyAccessFeatures getActiveMatchingSurveys getSurveys getNextSurveyStep onFeatureFlags".split(" "),n=0;n<o.length;n++)g(u,o[n]);e._i.push([i,s,a])},e.__SV=1)}(document,window.posthog||[]);posthog.init('phc_DeZHLuD2hdQrX4cueyxgP2fFrfAJAaZo4HC2xqcKFmuZ',{api_host:'https://us.i.posthog.com',person_profiles:'identified_only',cross_subdomain_cookie:true});</script>
</head>
<body>
  <noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-KKFQ4MQP" height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>
  <div class="wrap">
    <header>
      <div class="brand">
        <div class="brand-mark">SB</div>
        <div>
          <div class="brand-title">Shipbroker</div>
          <div class="mono" style="font-size:11px;color:var(--dim)">Partners &amp; Registry Submission Portal</div>
        </div>
      </div>
      <nav aria-label="Primary navigation">
        <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio &nearr;</a>
        <a href="index.html">Directory</a>
        <a href="maker.html">Ship Maker</a>
        <a href="partners.html" class="active">Partners &amp; Submit</a>
        <a href="https://vault.futr.work" target="_blank" rel="noopener">Vault &nearr;</a>
        <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard Engine &nearr;</a>
        <a href="https://app.futr.work" target="_blank" rel="noopener" class="nav-cta">Open futr.work Harbor &rarr;</a>
      </nav>
    </header>

    <section class="hero">
      <div>
        <h1>Publish Ships. Install Harbors.</h1>
        <p class="sub">Submit an open-source or commercial Ship to the Shipbroker Registry, or apply to become a Certified Harbor Partner. Keep 100% of your setup fees and at least 50% of every commercial Ship sale.</p>
      </div>
      <aside class="ledger">
        <div class="ledger-title">Partner Economics</div>
        <div class="ledger-row"><span>Free Open-Source Ships</span><strong>0% Platform Fee</strong></div>
        <div class="ledger-row"><span>Commercial Ship Sales</span><strong>10% Platform · &ge;50% Builder</strong></div>
        <div class="ledger-row"><span>Agency Harbor Installs</span><strong>100% Partner Setup Fee</strong></div>
        <div class="ledger-row"><span>Introducing Broker</span><strong>10-20% Recurring Split</strong></div>
      </aside>
    </section>

    <section class="tracks" aria-label="Partner tracks">
      <div class="track">
        <div class="track-num">Track 01 · Ship Builders</div>
        <h2>List Free or Paid Ships</h2>
        <p>Package your automation with <code>ship.yaml</code> and offline Sea Trials. Pass <code>classify.py</code> and list free (0% fee) or commercial (10% fee).</p>
      </div>
      <div class="track">
        <div class="track-num">Track 02 · Agencies &amp; Operators</div>
        <h2>Install Client Harbors</h2>
        <p>Migrate clients out of single-vendor AI tools into their own <a href="https://github.com/futr-work/shipyard" target="_blank" rel="noopener">Shipyard</a> Harbor. Keep 100% of your implementation retainer.</p>
      </div>
      <div class="track">
        <div class="track-num">Track 03 · Brokers &amp; Refitters</div>
        <h2>Earn Ongoing Royalties</h2>
        <p>Fork a free hull into a vertical paid Ship, or refer enterprise charters and earn automatic basis-point splits on renewals.</p>
      </div>
    </section>

    <div class="portal-tabs" role="tablist">
      <button type="button" class="portal-tab active" data-mode="ship">Submit a Ship</button>
      <button type="button" class="portal-tab" data-mode="partner">Apply as Certified Partner</button>
    </div>

    <div class="layout">
      <section class="panel" id="shipForm">
        <div class="grid-2">
          <div>
            <label for="pkgId">Package ID</label>
            <input id="pkgId" type="text" value="@your-org/lead-qualifier-reefer" />
          </div>
          <div>
            <label for="pricing">Pricing Model</label>
            <select id="pricing">
              <option value="free">Free Open-Source (Apache-2.0, 0% fee)</option>
              <option value="charter_monthly" selected>Commercial Monthly Charter (10% fee)</option>
              <option value="one_time">Commercial One-Time License (10% fee)</option>
              <option value="enterprise">Enterprise License (10% fee)</option>
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div>
            <label for="priceDisplay">Display Price (Paid only)</label>
            <input id="priceDisplay" type="text" value="$199/mo" />
          </div>
          <div>
            <label for="rating">Classification Rating</label>
            <select id="rating">
              <option value="A">Class A: Airgapped / Read-Only</option>
              <option value="B" selected>Class B: Human-Gated Write</option>
              <option value="C">Class C: Autonomous Audited</option>
            </select>
          </div>
        </div>
        <label for="repoUrl">Repository URL (public for Free, private repo slug for Paid)</label>
        <input id="repoUrl" type="text" value="https://github.com/your-org/lead-qualifier-reefer" />
        <label for="shipSummary">What does this Ship do?</label>
        <textarea id="shipSummary">Qualifies inbound leads in under 60 seconds, creates CRM drafts, and requires human approval before outreach.</textarea>
      </section>

      <section class="panel" id="partnerForm" style="display:none;">
        <div class="grid-2">
          <div>
            <label for="orgName">Name / Agency</label>
            <input id="orgName" type="text" value="Acme RevOps Studio" />
          </div>
          <div>
            <label for="partnerTrack">Primary Track</label>
            <select id="partnerTrack">
              <option value="harbor-installs">Agency Harbor Installs</option>
              <option value="commercial-builder">Commercial Ship Builder</option>
              <option value="introducing-broker">Introducing Broker / Channel</option>
            </select>
          </div>
        </div>
        <label for="orgWebsite">Website or GitHub Profile</label>
        <input id="orgWebsite" type="text" value="https://github.com/acme-revops" />
        <label for="partnerNotes">Target Vertical &amp; Client Stack</label>
        <textarea id="partnerNotes">We build RevOps and lead-routing workflows for B2B service teams and want to deploy multi-model Shipyard Harbors.</textarea>
      </section>

      <section class="panel">
        <div id="statusBadge" class="pill-ok">READY · PRE-FLIGHT PASSED</div>
        <pre id="packetPreview"></pre>
        <div class="actions">
          <a id="submitLink" class="btn btn-primary" href="#" target="_blank" rel="noopener">Open Pre-Filled Submission &rarr;</a>
          <button type="button" id="copyPacketBtn" class="btn">Copy Packet</button>
          <a class="btn" href="https://github.com/futr-work/shipbroker/blob/main/docs/PARTNER-PROGRAM.md" target="_blank" rel="noopener">Full Partner Terms</a>
        </div>
      </section>
    </div>

    <footer>
      <div>Shipbroker Submission Portal · <code>ships.futr.work</code> · <a href="https://futr.work" target="_blank" rel="noopener">futr.work Studio</a></div>
      <div>Free ships: 0% fee · Commercial ships: 10% platform fee · &ge;50% builder share</div>
    </footer>
  </div>

  <script>
    (function () {
      const SECRET_RE = /(\bsk-[A-Za-z0-9_-]{20,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b|BEGIN [A-Z0-9 ]*PRIVATE KEY)/;
      let mode = "ship";

      function update() {
        const badge = document.getElementById("statusBadge");
        const pre = document.getElementById("packetPreview");
        const link = document.getElementById("submitLink");

        let title = "";
        let payload = {};
        if (mode === "ship") {
          const pkgId = document.getElementById("pkgId").value.trim();
          const pricing = document.getElementById("pricing").value;
          const priceDisplay = pricing === "free" ? "Free" : document.getElementById("priceDisplay").value.trim();
          const rating = document.getElementById("rating").value;
          const repoUrl = document.getElementById("repoUrl").value.trim();
          const summary = document.getElementById("shipSummary").value.trim();
          title = "Ship Submission: " + (pkgId || "@org/ship");
          payload = {
            submission_type: "ship_listing",
            package_id: pkgId,
            pricing_model: pricing,
            price_display: priceDisplay,
            classification_rating: "Class " + rating,
            repository: repoUrl,
            summary: summary,
            checklist: [
              "python3 conformance/classify.py <package> --run-sea-trials passes",
              "Zero embedded secrets or hardcoded vendor model IDs"
            ]
          };
        } else {
          const orgName = document.getElementById("orgName").value.trim();
          const track = document.getElementById("partnerTrack").value;
          const website = document.getElementById("orgWebsite").value.trim();
          const notes = document.getElementById("partnerNotes").value.trim();
          title = "Certified Partner Application: " + (orgName || "Agency");
          payload = {
            submission_type: "certified_partner_application",
            organization: orgName,
            track: track,
            website: website,
            notes: notes
          };
        }

        const text = JSON.stringify(payload, null, 2);
        pre.textContent = text;
        const hasSecret = SECRET_RE.test(text);
        if (hasSecret) {
          badge.className = "pill-err";
          badge.textContent = "BLOCKED · SECRET DETECTED IN INPUT";
          link.setAttribute("aria-disabled", "true");
          link.style.pointerEvents = "none";
          link.style.opacity = "0.45";
          link.href = "#";
        } else {
          badge.className = "pill-ok";
          badge.textContent = "READY · PRE-FLIGHT PASSED";
          link.removeAttribute("aria-disabled");
          link.style.pointerEvents = "auto";
          link.style.opacity = "1";
          link.href = "https://github.com/futr-work/shipbroker/issues/new?title=" +
            encodeURIComponent(title) + "&body=" + encodeURIComponent("```json\n" + text + "\n```");
        }
      }

      document.querySelectorAll(".portal-tab").forEach(function (tab) {
        tab.addEventListener("click", function () {
          mode = tab.getAttribute("data-mode");
          document.querySelectorAll(".portal-tab").forEach(function (t) { t.classList.toggle("active", t === tab); });
          document.getElementById("shipForm").style.display = mode === "ship" ? "block" : "none";
          document.getElementById("partnerForm").style.display = mode === "partner" ? "block" : "none";
          update();
        });
      });

      ["pkgId", "pricing", "priceDisplay", "rating", "repoUrl", "shipSummary", "orgName", "partnerTrack", "orgWebsite", "partnerNotes"].forEach(function (id) {
        const el = document.getElementById(id);
        el.addEventListener("input", update);
        el.addEventListener("change", update);
      });

      document.getElementById("copyPacketBtn").addEventListener("click", function () {
        const txt = document.getElementById("packetPreview").textContent;
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt);
        const btn = document.getElementById("copyPacketBtn");
        btn.textContent = "Copied";
        setTimeout(function () { btn.textContent = "Copy Packet"; }, 1200);
      });

      update();
    })();
  </script>
</body>
</html>
"""


def write_static_directory(
    package_dirs: list[Path],
    output_dir: Path,
    *,
    signing_key: str | None = None,
    execute_trials: bool = True,
) -> dict[str, Any]:
    index_data = build_registry_index(
        package_dirs,
        signing_key=signing_key,
        execute_trials=execute_trials,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "registry.json").write_text(
        json.dumps(index_data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_dir / "index.html").write_text(
        render_directory_html(index_data),
        encoding="utf-8",
    )
    (output_dir / "maker.html").write_text(
        render_maker_html(),
        encoding="utf-8",
    )
    (output_dir / "partners.html").write_text(
        render_partners_html(),
        encoding="utf-8",
    )
    return index_data
