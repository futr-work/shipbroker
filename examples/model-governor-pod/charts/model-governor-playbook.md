# Model Governor Pod — Operating Playbook

## Mission
Keep AI-powered applications online during upstream HTTP 429 rate limits or outages while blocking runaway token spend with hard budget ceilings.

## Guardrails
1. **Airgapped Read-Only Advisory (Class A)**: Evaluates provider health & spend telemetry with `secret_slots: []` and `read_only` verdicts.
2. **No Single-Vendor Lock-In**: Failover recommendations prefer healthy providers from independent model families.
3. **Hard Budget Ceiling**: When `spend_usd >= budget_limit_usd`, emits `circuit_open: true` (`throttle_or_halt`).
