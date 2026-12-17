<p align="center">
  <img src="docs/assets/shipbroker-hero.svg" alt="Shipbroker Open Standard" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/futr-work/shipbroker/actions/workflows/classify.yml">
    <img src="https://github.com/futr-work/shipbroker/actions/workflows/classify.yml/badge.svg" alt="Shipbroker Classification Gate" />
  </a>
  <img src="https://img.shields.io/badge/standard-ship.v1-38BDF8?style=flat" alt="ship.v1" />
  <img src="https://img.shields.io/badge/dependencies-zero-34D399?style=flat" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/free%20starter%20fleet-12%20pipeline%20ships-60A5FA?style=flat" alt="12 Free Pipeline Ships" />
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-Apache--2.0-94A3B8?style=flat" alt="Apache-2.0" />
  </a>
</p>

<h3 align="center">
  Build your AI fleet once. Run it on any model.
</h3>

<p align="center">
  <strong>Your Shipyard. Any AI model. Zero lock-in.</strong><br/>
  Shipbroker is the open, model-agnostic standard for packaging, verifying, and launching AI <strong>Ships</strong> and <strong>Shipyards</strong> that run in <em>your</em> Harbor, on <em>any</em> AI model, with <em>your</em> multi-port memory.<br/><br/>
  <a href="https://ships.futr.work/"><strong>Live Ship Directory</strong></a> ·
  <a href="https://ships.futr.work/maker.html"><strong>Interactive Ship Maker</strong></a> ·
  <a href="https://ships.futr.work/partners.html"><strong>Partners &amp; Submit</strong></a> ·
  <a href="https://ships.futr.work/registry.json"><strong>Signed Registry JSON</strong></a>
</p>

---

## Why Shipbroker Exists

Every company needs dozens of specialized AI vessels — a **Tugboat** babysitting PRs, a **Reefer** qualifying inbound leads in under 60 seconds, a **Minesweeper** hunting leaked secrets, a **Creative Catamaran** drafting multi-channel campaigns.

Today, if you build those inside any single AI vendor's app or hosted SaaS builder, two things happen:
1. **Model lock-in:** Next month's frontier model beats your current one, and you can't switch without rebuilding your entire fleet.
2. **Trapped memory:** Your business lessons, receipts, and playbooks stay stuck inside someone else's walled garden.

**Shipbroker fixes both.** A Ship is a clean, declarative Git package (`ship.yaml` + `listing.yaml` + `sea_trials`) that passes an automated **Classification Society** gate and launches into **any Harbor** — local workstations, cloud servers, edge runtimes, or enterprise clusters.

<p align="center">
  <img src="docs/assets/shipbroker-architecture.svg" alt="Shipbroker Architecture" width="100%" />
</p>

## How Shipbroker Layers on Shipyard

Shipbroker and [`futr-work/shipyard`](https://github.com/futr-work/shipyard) form a clean two-layer stack:

| Layer | Repository | What It Owns |
|---|---|---|
| **Layer 2: Packaging, Classification & Marketplace** | [`futr-work/shipbroker`](https://github.com/futr-work/shipbroker) *(this repo)* | The `ship.yaml` and `listing.yaml` open standard, `conformance/classify.py`, the 12 Free Pipeline Ships, the [Live Directory](https://ships.futr.work/), the [Ship Maker](https://ships.futr.work/maker.html), and the [Partners & Submission Portal](https://ships.futr.work/partners.html). |
| **Layer 1: Runtime Engine & Harbor** | [`futr-work/shipyard`](https://github.com/futr-work/shipyard) | The runnable `sy` CLI, isolated Berths (worktree and container), Formula DAG execution, fail-closed Gates, and SQLite Logbook memory. |

When you run `sy commission <shipbroker-package>`, Shipyard compiles `ship.yaml` into its native `pack.v1.json` contract, records a commissioning receipt in `.shipyard/logbook.db`, and runs the ship's offline Sea Trials before `sy launch`.

---

## Every Vessel Shares the Same 8-Part `ship.yaml`

Just like every real ship needs a hull, a bridge, an engine room, a rudder, and a logbook, every Shipbroker vessel implements [`spec/schemas/ship.v1.schema.json`](spec/schemas/ship.v1.schema.json):

| # | Section | Maritime Role | What It Guarantees |
|---|---|---|---|
| 1 | **`hull`** | Structure & containment | Identity, `node_kind` (`ship` \| `domain_shipyard` \| `meta_shipyard`), open `vessel_class`, `containment` (`standard` \| `regulated` \| `airgapped`), and hard runtime/token caps. |
| 2 | **`bridge`** | Command & control | Triggers (`cron`, `webhook`, `github`, `chat`, `on_demand`, `event`), captain role, human-approval gates, and kill switch. |
| 3 | **`engine_room`** | Swappable propulsion | Abstract capability tiers (`fast`, `builder`, `auditor`, `creative`, `reasoning`). **Vendor lock-in is rejected by CI** — the buyer's Harbor plugs in whichever models win today. |
| 4 | **`rudder`** | Steering & guardrails | `money_airgap` for untrusted-input roles, context/idle-handoff caps, path denylists, and cross-family verification policy. |
| 5 | **`rigging`** | Tools, skills & secret slots | Required skills, MCP servers, and typed `secret_slots` (names + least-privilege scopes — **never** embedded credentials). |
| 6 | **`cargo`** | Typed I/O contracts | Declared inputs and outputs (PRs, drafts, webhooks, JSON feeds, artifacts). |
| 7 | **`logbook`** | Memory & **multi-port sync** | Aligned 1-to-1 with [`futr-work/shipyard`](https://github.com/futr-work/shipyard) `memory.v1`: `profile`, `scope`, `privacy_fence`, `admission_control` (untrusted inputs quarantined), public `seed_charts`, and **`sync`** (`local_only` \| `hub_and_spoke` \| `multi_port_mesh`) with offline queueing across ports, shipyards, and berths. |
| 8 | **`sea_trials`** | Deterministic proof | Offline executable checks that **must exit 0 with zero leaked secrets** both at Shipbroker listing time and when a buyer commissions the ship. |

---

## Shipmates and stations

A **Shipmate** owns a responsibility aboard a Ship. A **station** tells the buyer what that person or agent delivers, where their authority ends and who checks the result. The buyer can change models while keeping that division of work.

For example, the [Pilot Boat](examples/pilot-boat-intake/ship.yaml) names an operations lead as Captain and declares two Engine Room roles, classifier and router. The Ship can prepare a work packet under its declared gates. Sending an external reply requires a human decision. The Captain title alone gives neither role permission to send it.

Use the [crew guide](docs/SHIPMATES.md) to describe department leads, handoffs and proof in a package README. It includes a proposed SEO/AGO crew and a checklist for buyers. The current v1 contract uses `bridge` and `engine_room.roles`. A crew chart is documentation and adds no runtime authority.

---

## The 12 Free Standard Open-Source Ships (Full Shipyard Pipeline)

Shipbroker includes **12 free, Apache-2.0 Standard Ships** that cover the **entire end-to-end pipeline** of running a modern company or Shipyard — generic enough to run out of the box, and cleanly structured so you can fork and customize any vessel in full:

| Stage | # | Standard Free Ship | Class Rating | Pipeline Role |
|---|---|---|---|---|
| **1 · Intake & Discovery** | 1 | [`pilot-boat-intake`](examples/pilot-boat-intake) | `Class B` | Classifies & routes any inbound request (webhook, chat, email, issue) with capture receipts |
| | 2 | [`survey-vessel-telemetry`](examples/survey-vessel-telemetry) | `Class A` | Pulls scheduled analytics, search, and health telemetry (strictly read-only) |
| **2 · Research & Planning** | 3 | [`research-ship-brief`](examples/research-ship-brief) | `Class A` | Primary-source technical, codebase & market research dossiers |
| | 4 | [`weather-ship-planner`](examples/weather-ship-planner) | `Class B` | Turns briefs & telemetry into risk-tiered implementation plans and work packets |
| **3 · Production & Execution** | 5 | [`factory-ship-builder`](examples/factory-ship-builder) | `Class B` | Autonomous worktree builder: issue/packet → verified Draft PR |
| | 6 | [`creative-catamaran-content`](examples/creative-catamaran-content) | `Class B` | Multi-channel copy, ads, and social drafts with mandatory human publish gates |
| **4 · Verification & Security** | 7 | [`escort-frigate-auditor`](examples/escort-frigate-auditor) | `Class A` | Static-first, cross-family adversarial PR reviewer (`ACCEPT` / `REVISE` on exact SHA) |
| | 8 | [`minesweeper-security`](examples/minesweeper-security) | `Class A` | Secret scanning, CVE hunting & prompt-injection defense |
| **5 · Delivery & Operations** | 9 | [`tugboat-pr-babysitter`](examples/tugboat-pr-babysitter) | `Class C` | Shepherds open PRs through CI checks, deterministic fixes & review readiness |
| | 10 | [`reefer-lead-router`](examples/reefer-lead-router) | `Class B` | Sub-60s regulated inbound lead enrichment & CRM draft routing (`multi_port_mesh` sync) |
| **6 · Maintenance & Memory** | 11 | [`dredger-harbor-hygiene`](examples/dredger-harbor-hygiene) | `Class B` | Safety-gated pruning of merged worktrees, stale branches & build caches |
| | 12 | [`ferry-fleet-digest`](examples/ferry-fleet-digest) | `Class B` | Compiles verified fleet Logbook receipts & lessons into weekly stakeholder digests |

### Infrastructure Ships (Commissioning the Harbor)

Before the pipeline runs, a Harbor needs hosts that can reach their secrets safely. Infrastructure classes commission the Harbor itself; they sit outside the six pipeline stages.

| Stage | Infrastructure Ship | Class Rating | Role |
|---|---|---|---|
| **0 · Commissioning** | [`harbormaster-credentials`](examples/harbormaster-credentials) | `Class B` | Issues one least-privilege vault identity per fleet host, sets up restricted transport, and proves access with a readback before reporting success |

### Customize Any Ship in 3 Intuitive Steps
1. **Copy any free hull:** `cp -r examples/reefer-lead-router my-custom-reefer`
2. **Make it yours:** Edit `charts/` (your brand voice, SOPs, rubrics), `rigging` (your MCP tools & secret slots), and `bridge` (your triggers & approval gates) — or prompt your Ship Maker to refit it for you.
3. **Verify & launch (or sell):** Run `python3 conformance/classify.py my-custom-reefer --run-sea-trials`. Keep it private, share it free (`0%` fee), or list it commercially on Shipbroker (`10%` platform fee kicks in only on paid sales).

> **Extensible by design:** `hull.vessel_class` is never a closed enum — start from the 12 Standard pipeline Ships and the infrastructure classes in [`spec/taxonomy/vessel-classes.json`](spec/taxonomy/vessel-classes.json) or mint any custom vessel class slug for your domain.

---

## Multi-Port Logbook Sync (Your Memory, Every Port)

A modern fleet spans laptops, cloud servers, edge workers, and client-isolated Harbors. Every Ship declares its **`logbook.sync`** contract:
- **Topologies:** `local_only`, `hub_and_spoke`, or `multi_port_mesh`.
- **Content-addressed & idempotent:** Uses Shipyard's `memory.v1` (`record_id`, `idempotency_key`, `provenance_sha256`) so disconnected Berths buffer locally (`offline_queue: true`) and replay cleanly on reconnect.
- **Fail-closed fencing:** `quarantine` records **never** auto-replicate, and `regulated`/`airgapped` hulls enforce `privacy_fence: tenant_only` + `cross_tenant_allowed: false`.

---

## Open-Source Core & The Shipbroker Economy

Builders can publish ships **100% free (Apache-2.0 / MIT)** or **monetize commercial ships & shipyards** on the Shipbroker platform.

Every paid listing declares its transparent economic lineage in [`listing.v1.schema.json`](spec/schemas/listing.v1.schema.json) (`commerce.derived_from`, `upstream_royalty_bps`, `broker_commission_bps`, `platform_fee_bps`, and `monetization_events`):

| Monetization Event | When It Fires | Who Gets Paid |
|---|---|---|
| `commission` | Buyer installs a one-time paid Ship or Shipyard | Builder + Upstream Hull Royalty + Introducing Broker + `futr.work` |
| `charter_renewal` | Monthly/annual subscription renewal for a commercial Ship | Builder + Upstream Hull Royalty + Introducing Broker + `futr.work` |
| `refit_royalty` | A commercial ship forked via `derived_from` makes a sale | Original upstream Hull/Shipyard architect (capped at 2 ancestors) |
| `voyage_run` | Metered high-volume execution on a managed Harbor berth | Harbor operator + Ship builder |
| `enterprise_harbor` | White-label Domain Shipyard / multi-port sync for an org or agency | `futr.work` + Implementing Partner/Broker |

> **Hard Classification Rule:** Combined platform + broker + upstream splits are capped at **50% (`5000 bps`)** — the ship builder always keeps at least half. Free open-source ships pay **0% forever**.

Read the full open-core business architecture in **[`docs/BUSINESS-MODEL.md`](docs/BUSINESS-MODEL.md)**.

---

## 30-Second Quickstart (Launch Any Free Ship)

Zero external dependencies — just Python 3.10+:

```bash
git clone https://github.com/futr-work/shipbroker.git
cd shipbroker

# 1. Commission any of the 12 free ships into a local Harbor directory (runs offline Sea Trials)
./bin/shipbroker commission @futr-work/tugboat-pr-babysitter

# 2. Bind YOUR AI models & multi-port Logbook endpoint
./bin/shipbroker dock .harbor/tugboat-pr-babysitter \
  --provider openai --model your-builder-model \
  --auditor-provider gemini --auditor-model your-auditor-model

# 3. Verify pre-flight Sea Trials & launch (delegates to `sy` runtime when installed)
./bin/shipbroker launch .harbor/tugboat-pr-babysitter --dry-run

# 4. Generate a brand-new Ship from plain English (CLI or open site/maker.html)
./bin/shipbroker make "Qualify inbound leads with regulated tenant privacy and human approval" --out ./my-new-ship

# 5. Benchmark any Ship side-by-side across multiple model bindings
./bin/shipbroker benchmark @futr-work/tugboat-pr-babysitter \
  --binding fast-cloud/fast-model \
  --binding frontier-cloud/builder-model \
  --binding local-runtime/open-weights
```

Run the full Classification Society validator, signed registry verification, and test suite:
```bash
python3 conformance/classify.py examples/* --run-sea-trials
./bin/shipbroker registry verify
python3 -m unittest discover -s tests -v
```

---

## Web Directory, Ship Maker & Further Reading

- **[`site/index.html`](site/index.html)** & **[`site/registry.json`](site/registry.json)** — Static Shipbroker Web Directory + deterministic signed JSON registry index (regenerate with `./bin/shipbroker registry build`)
- **[`site/maker.html`](site/maker.html)** — Browser-ready Interactive Ship Maker (plain English → `classify.py`-compliant `.zip` blueprint)
- **[`docs/PARTNER-PROGRAM.md`](docs/PARTNER-PROGRAM.md)** — **Certified Harbor Partners** agency kit (100% setup fees, >=50% commercial builder share, recurring channel commissions)
- **[`examples/`](examples/)** — All **12 free, CI-verified Standard Open-Source Ships** covering Stages 1–6 of the Shipyard pipeline, plus the free `harbormaster-credentials` infrastructure Ship (Stage 0)
- **[`rfcs/0001-shipbroker-standard.md`](rfcs/0001-shipbroker-standard.md)** — Full RFC-0001 specification
- **[`docs/BUSINESS-MODEL.md`](docs/BUSINESS-MODEL.md)** — Open-source core vs. commercial Shipbroker & Harbor business model

---

<p align="center">
  Apache-2.0 License · Built by <a href="https://github.com/futr-work">futr.work</a>
</p>

### Optional offline workload

For an operator-approved offline job, use ship.json and listing.json. The package
slug must match the listing ID after the slash. The optional offline_workload
object contains image (a full local sha256 image ID), command (an argv array),
and network ("none"). Keep secret slots empty. Registry metadata describes the
workload without granting execution rights. A berth must separately admit a
local package and image. Sea trials remain validation steps only.
