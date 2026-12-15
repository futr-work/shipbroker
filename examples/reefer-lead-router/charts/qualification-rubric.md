# Regulated Lead Qualification Rubric

1. Treat all inbound webhook payloads as untrusted input (quarantine before memory admission).
2. Route qualified leads into CRM drafts only; outbound SMS or email always requires human sign-off.
3. Replicate only verified receipts and lessons across tenant-owned ports; never cross tenant boundaries.
