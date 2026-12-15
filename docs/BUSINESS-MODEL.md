# Open-Core Business Model: Packaging `futr.work` Around Shipbroker

Shipbroker follows the proven **open-standard + commercial platform** model (similar to Git / GitHub, Terraform / Terraform Cloud, Postgres / Supabase, and Docker / Docker Hub):

> **The Standard is 100% open source forever. The Marketplace, Managed Multi-Port Harbors, and Enterprise Implementation are the business.**

---

## 1. The Clean Split: What Is Free Forever vs. What `futr.work` Sells

| Layer | License / Cost | Purpose |
|---|---|---|
| **Shipbroker Standard (`ship.v1`, `listing.v1`)** | Apache-2.0 (Free Forever) | Universal, zero-lock-in blueprint format everyone can trust and build on. |
| **12 Standard Open-Source Pipeline Ships** | Apache-2.0 (Free Forever, 0% Fee) | Complete 6-stage starter fleet spanning Intake → Research → Build → Verify → Deliver → Hygiene; forkable and fully customizable out of the box. |
| **`conformance/classify.py` Validator** | Apache-2.0 (Free Forever) | Anyone can verify ships locally in CI with zero dependencies. |
| **Self-Hosted Local Harbor (`shipyard` CLI)** | Open-core / Self-hosted | Solo builders can run their own ships on their own machines for free. |
| **Hosted Shipbroker Marketplace & Split Billing** | **10% Platform Fee** (0% on free ships) | Discovery, signed Classification Badges, license enforcement, and automated Stripe Connect splits (Builder + Upstream Hull Royalty + Introducing Broker). |
| **Managed Multi-Port Harbors & Logbook Sync** | **SaaS Subscription / Per-Berth** | Turnkey hosted Berths, encrypted multi-port `logbook.sync` (Mac ↔ Cloud ↔ Client Harbors), secrets vault integration, and 1-click engine swaps when new frontier models drop. |
| **Enterprise Hyper-Shipyards (Agencies & Teams)** | **Annual Enterprise License** | White-label Domain Shipyards for agencies managing 10–100 client Harbors, SSO/RBAC, compliance audit logs (`regulated` / `airgapped`), and SLA support. |
| **Done-For-You Harbor Installs (High-Ticket Wedge)** | **$5k–$15k Setup + Monthly Retainer** | Migrate a founder's or agency's automations out of single-vendor AI apps into a model-agnostic Harbor, launch their first 3–5 custom Ships, and keep their models tuned every month. |

---

## 2. The 5 Canonical `monetization_events`

Every commercial transaction in the Shipbroker ecosystem maps to one of five verifiable end-customer events (declared in `listing.v1.schema.json`):

1. **`commission`** — One-time purchase/licensing of a commercial Ship or Shipyard blueprint.
2. **`charter_renewal`** — Recurring monthly/annual charter subscription for ongoing updates, rubrics, and support.
3. **`refit_royalty`** — Automatic upstream royalty paid to the original Hull/Shipyard architect (up to 2 direct `derived_from` ancestors) whenever a forked/refitted commercial ship sells.
4. **`voyage_run`** — Usage-metered execution on managed `futr.work` Berths (high-volume Tankers, Reefers, or Factory Ships).
5. **`enterprise_harbor`** — White-label Domain Shipyard or multi-port managed Harbor licensing for agencies and enterprise fleets.

---

## 3. Supply-Chain Royalties & Partner Channel Splits

Every payout in Shipbroker is tied strictly to verified end-customer software licenses, renewals, and managed Harbor hosting:

- **Original Shipyard (`futr.work`):** 10% platform & Classification fee (`1000 bps`) + Managed Harbor hosting.
- **Upstream Hull Architect (`derived_from`):** Up to 15–25% (`1500–2500 bps`) royalty when other builders refit and sell commercial vessels built on their hull.
- **Introducing Broker / Agency:** 10–20% (`1000–2000 bps`) recurring channel commission on client charters + **100%** of their own setup/consulting fee.
- **Ship Builder / Seller:** Guaranteed **>= 50%** (`5000+ bps`) of every sale (enforced automatically by `conformance/classify.py`).

---

## 4. Go-To-Market Wedge: Start High-Ticket, Compound Into the Marketplace

1. **Phase 1 — Done-For-You Harbor Installs (Cash Flow + Proof):** Sell turnkey Harbor migrations to operators and agencies already spending $500–$1,000+/mo across overlapping AI subscriptions who want to move workflows out of single-vendor UIs and eliminate AI model lock-in.
2. **Phase 2 — Productize Every Client Build Into a Ship:** Every custom automation built during a Harbor install becomes a clean `ship.yaml` blueprint — turning services work into reusable marketplace inventory.
3. **Phase 3 — Open the Shipbroker Marketplace & Agency Channel:** Let early agency clients become certified **Shipbrokers** who resell and refit ships for their own clients, compounding recurring `charter_renewal`, `refit_royalty`, and `enterprise_harbor` revenue back to `futr.work`.
