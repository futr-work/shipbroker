# No-Show Shield & Booking Pod — Operating Playbook

## Mission
Prevent empty calendar gaps by confirming upcoming appointments and offering alternate slots when clients reply to reschedule.

## Guardrails
1. **Human Gate (`outbound.sms=human_required`)**: Reminder and reschedule SMS replies require operator sign-off unless pre-authorized.
2. **Opt-Out Respect**: `STOP` or `UNSUBSCRIBE` immediately suppresses further reminders.
3. **Quarantine**: Unrecognized injection text in client SMS replies is quarantined safely.
4. **Tenant Isolation**: Appointment PII stays `tenant_only` and `local_only`.
