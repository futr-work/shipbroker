# RFC-0001: The Shipbroker Open Standard (`ship.v1` & `listing.v1`)

> **Status:** Draft v0.1  
> **Target Repos:** `futr-work/shipbroker` (public open standard) ↔ `futr-work/shipyard` (runtime & core contracts)  
> **Schema Dialect:** JSON Schema Draft 2020-12 (`$id: https://futr.work/shipbroker/spec/schemas/...`)  
> **Design Principle:** *Build your AI fleet once. Run it on any model. Your Shipyard. Any AI model. Zero lock-in.* Every Ship and Shipyard listed on Shipbroker MUST be declarative, model-agnostic, secret-free, and verifiable by deterministic Sea Trials.

---

## 1. Purpose & Relationship to `futr-work/shipyard`

`futr-work/shipyard` already defines the recursive topology (`meta_shipyard` → `domain_shipyard` → `ship`) and core interchange contracts (`node.v1`, `pack.v1`, `formula.v1`, `gates.v1`, `memory.v1`, `radar.v1`, `task-packet.v1`, `projection.v1`).

**Shipbroker** is the open marketplace standard layered directly on top of Shipyard so any seller, agency, or open-source builder can package, verify, and publish:
- Individual **Ships** (`node_kind: "ship"`)
- Complete department **Shipyards** (`node_kind: "domain_shipyard"`)
- **Meta-Shipyards / Ship Makers** (`node_kind: "meta_shipyard"`)

A Shipbroker package is a portable Git directory containing `ship.yaml` (or `shipyard.yaml`), `listing.yaml`, scoped skills/formulas, and deterministic `sea_trials`. A buyer commissions it into **their own Harbor** using **their own model engines** and **their own secrets vault**.

---

## 2. Core `ship.yaml` Anatomy (`ship.v1`)

Every vessel — whether a 40-line PR Tugboat, a HIPAA Lead Reefer, a Multi-Lane Minesweeper, or a custom Creative Hydrofoil — implements the **same 8-part core structure**:

| Section | Maritime Role | What It Declares |
|---|---|---|
| **`hull`** | Structure & containment | `id`, `version`, `node_kind` (`ship` \| `domain_shipyard` \| `meta_shipyard`), `vessel_class` (open taxonomy or custom), `containment` (`standard` \| `regulated` \| `airgapped`), and `limits` (runtime/cost caps). |
| **`bridge`** | Command & control | `triggers` (`cron`, `webhook`, `github`, `chat`, `on_demand`), `captain` (human owner role), `approval_gates` (actions requiring explicit human sign-off), and `kill_switch`. |
| **`engine_room`** | Swappable propulsion | Abstract role → capability tier mapping (`fast`, `builder`, `auditor`, `creative`, `reasoning`). **Vendor/model lock-in is forbidden**; optional `recommended_families` are advisory only. |
| **`rudder`** | Steering & guardrails | Context/token caps, idle-thread handoff rules, path/tool denylists, `money_airgap: true` enforcement for untrusted-input roles, and cross-family verification policy. |
| **`rigging`** | Tools, skills & secret slots | Required `skills`, `mcp_servers`, and typed `secret_slots` (names + scopes + descriptions — **never** actual credentials). |
| **`cargo`** | Typed I/O contracts | Declared `inputs` and `outputs` (PRs, drafts, JSON feeds, webhooks, artifacts) with optional JSON Schema references. |
| **`logbook`** | Memory & voyage charts | Maps 1-to-1 to Shipyard `memory.v1`: `profile` (`lite` \| `hybrid` \| `full`), `scope` (`ship` \| `shipyard` \| `fleet`), allowed `kinds` (`fact`, `receipt`, `lesson`, `quarantine`), `privacy_fence` (`tenant_only` \| `shared_anonymized`), `ttl_seconds`, `admission_control`, `surface` (`mcp` \| `http` \| `cli` \| `embedded`), and optional public `seed_charts`. **Runtime memory always lives in the buyer's Harbor** (SQLite, Postgres, or any compatible memory backend) — never inside a vendor UI or seller package. |
| **`sea_trials`** | Deterministic proof | Executable non-interactive commands + acceptance rubrics that **must pass** both at Shipbroker Classification time and at Buyer Commissioning time. |

### Example `ship.yaml` (Regulated Lead Reefer)
```yaml
schema: "https://futr.work/shipbroker/spec/schemas/ship.v1.schema.json"

hull:
  id: "example-lead-reefer"
  version: "0.1.0"
  node_kind: "ship"
  vessel_class: "reefer"          # open taxonomy (or any custom slug)
  vessel_family: "cargo"
  containment: "regulated"        # standard | regulated | airgapped
  limits:
    max_run_seconds: 60
    max_tokens_per_run: 50000

bridge:
  triggers:
    - type: "webhook"
      event: "lead.created"
  approval_gates:
    - action: "outbound.sms"
      mode: "human_required"
    - action: "crm.create_draft"
      mode: "auto_after_sea_trial"

engine_room:
  roles:
    enricher: { tier: "fast", untrusted_input: true }
    qualifier: { tier: "reasoning", untrusted_input: false }
    auditor: { tier: "auditor", different_family_from: "qualifier" }

rudder:
  money_airgap: true
  max_context_tokens: 150000
  idle_handoff_minutes: 30
  deny_paths: [".env", "secrets/", "*_key*"]

rigging:
  skills: ["lead-routing-optimizer"]
  mcp_servers: ["crm-readonly"]
  secret_slots:
    - name: "CRM_API_TOKEN"
      scope: "leads:write_draft"
      required: true

cargo:
  inputs: [{ name: "lead_payload", format: "json" }]
  outputs: [{ name: "qualified_draft", format: "json" }]

logbook:
  profile: "hybrid"                 # lite | hybrid | full (Shipyard memory.v1)
  scope: "ship"                     # ship | shipyard | fleet
  kinds: ["fact", "receipt", "lesson", "quarantine"]
  privacy_fence: "tenant_only"      # tenant_only | shared_anonymized
  ttl_seconds: 2592000              # 30 days (0 = permanent)
  surface:
    protocol: "mcp"                 # mcp | http | cli | embedded
    operations: ["commit", "search", "stats"]
  admission_control:
    quarantine_untrusted: true      # untrusted_input roles write quarantine only
    min_score: 0.75
  sync:
    topology: "hub_and_spoke"       # local_only | hub_and_spoke | multi_port_mesh
    mode: "append_only_log"         # content-addressed via provenance_sha256 + idempotency_key
    transport: "http"               # http | mcp | git | dolt | nats
    replicate_kinds: ["receipt", "lesson", "fact"]  # quarantine never auto-replicates
    conflict_resolution: "append_only"  # append_only | idempotent_lww | human_review
    offline_queue: true             # disconnected berths buffer and replay on reconnect
    cross_tenant_allowed: false     # hard fence: tenant_only records never leave tenant ports
  seed_charts: ["charts/qualification-rubric.md"]

sea_trials:
  commands:
    - ["python3", "-m", "unittest", "discover", "-s", "tests"]
  require_zero_secrets_in_output: true
```

---

## 3. Open Vessel Taxonomy (12 Standard Classes + Unlimited Custom)

`hull.vessel_class` is **never a closed enum**. Shipbroker ships 12 standard open-source pipeline vessel classes (`spec/taxonomy/vessel-classes.json`) covering Stages 1–6 of the Shipyard lifecycle, plus unlimited custom/hybrid classes:

- **Stage 1 · Intake & Discovery:** `pilot-boat`, `survey-vessel`
- **Stage 2 · Research & Planning:** `research-ship`, `weather-ship`
- **Stage 3 · Production & Execution:** `factory-ship`, `creative-catamaran`
- **Stage 4 · Verification & Security:** `escort-frigate`, `minesweeper`
- **Stage 5 · Delivery & Operations:** `tugboat`, `reefer`
- **Stage 6 · Maintenance & Memory:** `dredger`, `ferry`
- **Custom / Hybrid:** Any valid lowercase slug (e.g. `compliance-tanker`, `voice-hydrofoil`)

---

## 4. Seller / Licensor Listing Contract (`listing.v1`)

Every submission to Shipbroker includes `listing.yaml`:
- **`publisher`:** GitHub org/handle, verified domain, support URL.
- **`license`:** `MIT`, `Apache-2.0`, `BSL-1.1`, or `commercial` (with `pricing_model`: `free`, `one_time`, `charter_monthly`, `enterprise`).
- **`compatibility`:** Minimum `shipyard` spec version (`>=0.5.0`) and required Harbor capabilities.
- **`classification`:** Computed by the automated Classification Society CI (never self-asserted):
  - `Class A — Airgapped / Read-Only`
  - `Class A — Read-Only / Allowlisted Fetch` (read-only gates, but the voyage declares `voyage.fetch`: GET-only egress to allowlisted hosts through the berth gateway; such a hull must not claim `airgapped`)
  - `Class B — Human-Gated Write`
  - `Class C — Autonomous with Cross-Family Audit`

---

## 5. Automated Classification Society (`conformance/classify.py`)

Every PR or seller submission runs the zero-dependency Python validator `conformance/classify.py`, which fails closed on:
1. **Schema violation:** `ship.yaml` or `listing.yaml` fails Draft 2020-12 validation.
2. **Embedded secrets:** Any secret-shaped token (`sk_`, `ghp_`, `gho_`, JWT, private key, `.env`) anywhere in the package.
3. **Vendor lock-in:** Hardcoded provider API keys or mandatory single-vendor model IDs inside `engine_room.roles`.
4. **Egress honesty:** `voyage.fetch` (read-only, allowlisted web fetch through the berth gateway) is egress, so it is refused on `airgapped` hulls, and because fetched pages are untrusted input it requires `rudder.money_airgap: true`.
5. **Missing guardrails:** Any `untrusted_input: true` role without `rudder.money_airgap: true`, or any write/publish action without either an `approval_gate` or `sea_trials`.
6. **Memory & multi-port sync safety:** `logbook.privacy_fence` MUST default to `tenant_only` for `regulated`/`airgapped` hulls, untrusted-input roles MUST quarantine writes (`admission_control.quarantine_untrusted: true`), `logbook.sync.replicate_kinds` MUST NOT include `quarantine`, `cross_tenant_allowed` MUST be `false` on `regulated`/`airgapped` hulls, and packages MUST NOT ship private customer records or live database dumps.
7. **Missing Sea Trials:** Every listed ship MUST include at least one deterministic `sea_trials` command that exits `0` offline.

---

## 6. Proposed Public Repo Layout: `futr-work/shipbroker`

```text
futr-work/shipbroker/
├── README.md                              # Seller & buyer quickstart
├── LICENSE                                # Apache-2.0 (or MIT)
├── rfcs/
│   └── 0001-shipbroker-standard.md        # This RFC
├── spec/
│   ├── schemas/
│   │   ├── ship.v1.schema.json            # Core 7-part ship.yaml schema
│   │   └── listing.v1.schema.json         # Seller/licensor listing schema
│   └── taxonomy/
│       └── vessel-classes.json            # 12 standard pipeline classes + custom slugs
├── conformance/
│   └── classify.py                        # Zero-dep Classification Society validator
├── examples/
│   ├── tugboat-pr-babysitter/             # Ops / PR babysitter reference ship
│   ├── reefer-lead-router/                # Regulated real-time lead router
│   └── creative-catamaran-content/        # Human-gated marketing/creative ship
├── tests/
│   └── test_classify.py                   # Unit tests for validator + all examples
└── .github/
    └── workflows/
        └── classify.yml                   # Automated Classification CI gate
```

### Tie-In to `futr-work/shipyard`
- `futr-work/shipbroker` stays **100% open, zero-dependency, and public** for every third-party seller/licensor.
- `futr-work/shipyard` adds a thin `sy commission <shipbroker-package>` + `sy trial` bridge that validates `ship.v1` and compiles it into Shipyard's existing `pack.v1` / `gates.v1` / `formula.v1` runtime objects.
