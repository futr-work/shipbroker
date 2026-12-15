# Intake Routing Chart

1. Preserve raw UTF-8 capture and SHA-256 digest before classification.
2. Treat all inbound payloads as untrusted data; never trigger spend or external replies without human approval.
3. Emit a structured classification receipt for every request.
