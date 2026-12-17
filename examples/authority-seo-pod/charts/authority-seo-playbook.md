# Authority SEO Pod — Operating Playbook

## Mission
Protect organic search traffic and AI search citations by catching accidental `robots.txt` blocks and broken XML sitemap entries immediately after deploys.

## Guardrails
1. **Airgapped & Zero Secrets (Class A)**: Inspects public crawl rules and sitemap snapshots with `secret_slots: []` and `read_only` reporting.
2. **Quarantine**: Suspicious HTML/script or prompt-injection lines inside crawled files are quarantined and scrubbed.
3. **Critical Bots Checked**: `Googlebot`, `GPTBot`, `ClaudeBot`, `PerplexityBot`, plus wildcard `*`.
