# Text-to-Pay & Deposit Collector Pod — Operating Playbook

## Mission
Prepare mobile-friendly invoice and deposit payment link requests over SMS with strict amount validation and human approval.

## Guardrails
1. **Money Airgap + Human Gate**: `payment.link` and `outbound.sms` both require `human_required` approval. Never initiate payouts or modify bank accounts.
2. **Bounds Validation**: Reject non-positive, NaN, or excessive invoice amounts (`amount_cents` must be `100..2500000`).
3. **Zero Card/Secret Retention**: Redact any secret tokens or card numbers in customer memos.
4. **Local Regulated Fence**: Financial receipts remain `tenant_only` and `local_only`.
