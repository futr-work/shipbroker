# Checkout & Form Sentry Pod — Operating Playbook

## Mission
Continuously inspect synthetic checkout, form submission, and webhook health snapshots in strict read-only mode so silent breaks are flagged immediately.

## Guardrails
1. **Read-Only Rating (Class A)**: `sentry.report` uses `read_only` approval mode with `money_airgap: true` — never mutates payment configs or submits live charges.
2. **Quarantine**: Malicious HTML/script or prompt-injection payloads returned in probe error bodies are quarantined and never rendered unsanitized.
3. **Secret Scrubbing**: Any leaked API keys in probe debug logs are redacted prior to alerting.
