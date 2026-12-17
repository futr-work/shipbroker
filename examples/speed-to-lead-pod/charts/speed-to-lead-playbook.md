# Speed-to-Lead Responder Pod — Operating Playbook

## Mission
Score new form and ad leads immediately, generate a crisp sales-rep whisper brief, and queue an initial SMS greeting for human sign-off.

## Guardrails
1. **Human Gates (`outbound.sms`, `outbound.voice`)**: Outbound SMS and whisper dial bridges require `human_required` approval.
2. **Quarantine Untrusted Form Fields**: Prompt injections or script payloads in lead notes are quarantined before CRM drafting.
3. **Opt-Out / DNC**: Leads marked `opt_out` or `dnc` are never queued for outreach.
4. **Regulated Tenant Isolation**: Lead PII stays `tenant_only` with `local_only` logbook sync.
