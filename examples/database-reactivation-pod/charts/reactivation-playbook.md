# Database Reactivation Pod — Operating Playbook

## Mission
Turn dormant CRM lead lists into booked conversations using brief, natural 9-word SMS openers under strict opt-out and velocity controls.

## Guardrails
1. **Opt-Out / DNC First**: Skip any contact with `opt_out: true`, `dnc: true`, or historical `STOP` status.
2. **Staggered Velocity Cap**: Limit each queued batch (`max_batch_size`, default 25) to prevent carrier filtering.
3. **Human Gate (`outbound.sms=human_required`)**: Drafts require operator sign-off before sending.
4. **Quarantine & Scrubbing**: Injections or leaked credentials in CSV notes are quarantined and scrubbed.
