# Webchat-to-SMS Lead Pod — Operating Playbook

## Mission
Transition website chat inquiries into mobile SMS conversations before visitors bounce, while enforcing consent and human approval.

## Guardrails
1. **Consent Required**: Require `sms_consent: true` and a valid 10+ digit phone number before drafting an outbound SMS.
2. **Quarantine**: Block XSS (`<script>`), SQLi, and prompt-injection text in visitor chat messages.
3. **Human Approval**: `outbound.sms` requires `human_required` sign-off.
4. **Local Regulated Logbook**: PII stays `tenant_only` with `local_only` sync.
