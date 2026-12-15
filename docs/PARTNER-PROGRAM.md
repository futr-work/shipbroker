# Certified Harbor Partners (Agency & Operator Program)

> **Build your AI fleet once. Run it on any model.**  
> **Your Shipyard. Any AI model. Zero lock-in.**

The **Certified Harbor Partners** program equips AI agencies, systems integrators, and fractional automation operators to deploy model-agnostic **Harbors** (`futr-work/shipyard`) and verified **Ships** (`futr-work/shipbroker`) for clients — without tying client workflows to any single AI vendor or proprietary hosted UI.

---

## 1. Partner Economics (Transparent & Verified by `listing.v1`)

Every partner payout is tied strictly to verified end-customer deliveries, commercial software licenses, and managed Harbor usage. **Free open-source Ships pay 0% platform fee forever.**

| Revenue Stream | Partner Economics | How It Works |
|---|---|---|
| **Done-For-You Harbor Installs** | **100% of setup & migration fees** | You scope, deploy, and customize a client's local or cloud Harbor, migrate existing workflows into `ship.v1` packages, bind their chosen AI models, and keep 100% of your services/retainer revenue. |
| **Commercial Ship & Domain Shipyard Publishing** | **&ge; 50% Builder Share** (`5000+ bps` minimum) | Package repeatable client workflows into commercial Ships or Domain Shipyards. Platform fee is **10% (`1000 bps`)** on paid sales and **0%** on free Apache-2.0 / MIT ships. `conformance/classify.py` enforces the &ge; 50% builder floor automatically. |
| **Upstream Refit Royalties (`derived_from`)** | **Up to 25% (`2500 bps`)** | When another builder forks and commercializes a paid Ship derived from your upstream hull (capped at 2 direct `derived_from` ancestors), `refit_royalty` routes upstream automatically. |
| **Recurring Channel Commissions (`broker_commission_bps`)** | **10–20% (`1000–2000 bps`) recurring** | When you introduce a client to a commercial Ship charter (`charter_renewal`) or managed `enterprise_harbor` subscription, you earn a recurring channel commission on active client renewals. |

---

## 2. Commercial Split Rules (Machine-Enforced)

All commercial listings declare their splits explicitly in `listing.yaml` (`commerce`), and the automated Classification Society (`conformance/classify.py`) fails closed on any non-compliant split:

```yaml
license: "commercial"
pricing_model: "charter_monthly"
commerce:
  derived_from: ["@futr-work/reefer-lead-router"]
  upstream_royalty_bps: 1500   # max 2500 bps (25%)
  broker_commission_bps: 1500  # max 2500 bps (25%)
  platform_fee_bps: 1000       # max 1500 bps (15%); standard futr.work fee is 1000 bps (10%)
  monetization_events: ["commission", "charter_renewal", "refit_royalty"]
  checkout_url: "https://futr.work/checkout/your-agency/regulated-lead-reefer"
  entitlement:
    mode: "signed_token"
    verification_url: "https://futr.work/api/entitlements/your-agency/regulated-lead-reefer"
```

- **Hard Builder Protection:** `upstream_royalty_bps + broker_commission_bps + platform_fee_bps <= 5000` (`50%`) — the ship builder always keeps at least **50% (`5000+ bps`)**.
- **Zero Lock-In Guarantee:** Even commercial Ships **cannot** hardcode a single model provider in `engine_room.roles`. Clients always control their own model bindings (`shipbroker dock`) and secrets (`rigging.secret_slots`).

---

## 3. Certification Standards (What Every Partner Must Deliver)

To carry the **Certified Harbor Partner** designation, partner-delivered Harbors and Ships must meet five verifiable standards:

1. **Classification Gate Pass:** Every Ship passes `python3 conformance/classify.py <package> --run-sea-trials` with zero errors and zero leaked credentials.
2. **Model Portability Proof (`shipbroker benchmark`):** Partners run `./bin/shipbroker benchmark <ship>` across at least two distinct model provider/tier bindings and include the Markdown/JSON comparison report in the client handoff.
3. **Money-Airgap & Untrusted Input Quarantine:** Any Ship ingesting external or untrusted input (`webhook`, `chat`, `github`, inbound email/leads) enforces `rudder.money_airgap: true` and `logbook.admission_control.quarantine_untrusted: true`.
4. **Tenant Memory Fencing:** Regulated and client-isolated hulls enforce `logbook.privacy_fence: tenant_only`, `logbook.sync.cross_tenant_allowed: false`, and never auto-replicate `quarantine` records across ports.
5. **Clean Secret Separation:** Credentials live exclusively in the client's vault or local `.env` generated from `.env.example` — never inside Ship manifests, seed charts, or logs.

---

## 4. Standard 5-Step Client Harbor Install Playbook

Partners can take a client from fragmented vendor AI subscriptions to a sovereign Harbor in five repeatable steps:

1. **Discovery & Ship Selection:** Start from the 12 free Standard Pipeline Ships in `examples/` (or generate custom hulls with `./bin/shipbroker make` / `site/maker.html`).
2. **Commission Into the Client Harbor:**
   ```bash
   ./bin/shipbroker commission @futr-work/pilot-boat-intake --dest ./client-harbor/pilot-boat
   ./bin/shipbroker commission @futr-work/reefer-lead-router --dest ./client-harbor/reefer
   ```
3. **Bind Client-Owned AI Models & Logbook Sync:**
   ```bash
   ./bin/shipbroker dock ./client-harbor/reefer \
     --provider provider-a --model your-fast-or-reasoning-model \
     --auditor-provider provider-b --auditor-model your-cross-family-auditor \
     --logbook-url https://logbook.client-domain.example/sync
   ```
4. **Benchmark Side-by-Side Before Go-Live:**
   ```bash
   ./bin/shipbroker benchmark ./client-harbor/reefer \
     --binding cloud-fast/fast-model \
     --binding cloud-frontier/frontier-model \
     --binding local-runtime/open-weights \
     --out ./client-harbor/benchmark-report.md
   ```
5. **Pre-Flight Launch & Handoff:**
   ```bash
   ./bin/shipbroker launch ./client-harbor/reefer --dry-run
   ```
   Hand over the verified Harbor bundle, `.env.example` vault checklist, and benchmark report. If your team built reusable custom Ships during the engagement, strip any client-specific data, verify with `classify.py --run-sea-trials`, and publish them as free or commercial Ships in the Shipbroker Directory.

---

## 5. Program Guardrails

- **Verified customer delivery only:** Compensation comes strictly from verified client Harbor deployments, commercial Ship purchases, and active client renewals/hosting.
- **No customer data leakage:** Never bundle client records, `.env` files, or `.sqlite` databases into published Ships (`classify.py` blocks these automatically).
- **Vendor-neutral recommendations:** Recommend model bindings using empirical `shipbroker benchmark` pass/fail, latency, and cost metrics — never vendor lock-in.

---

## 6. Getting Started as a Partner

1. Fork or clone [`futr-work/shipbroker`](https://github.com/futr-work/shipbroker) and run the full test & classification suite:
   ```bash
   python3 -m unittest discover -s tests -v
   python3 conformance/classify.py examples/* --run-sea-trials
   ```
2. Build your first custom Ship with `./bin/shipbroker make` or the browser-ready [Ship Maker](../site/maker.html).
3. Open a partner inquiry or submit your first verified Ship PR via [GitHub Issues](https://github.com/futr-work/shipbroker/issues).
