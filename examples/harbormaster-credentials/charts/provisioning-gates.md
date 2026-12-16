# Harbormaster Provisioning Gates Chart

1. Plan first. Every run computes and shows the full change set; nothing changes without an explicit apply and the approval gate for identity creation and access grants.
2. One identity per host. Never share a credential between hosts; the audit log must name the host that acted.
3. Least privilege. Grant read access only to the secrets a host declares. Scope by project when the vault has no finer roles, and never put billing or admin keys in a host's scope.
4. Restricted transport. Reach the vault through a forward limited to the vault port, with no shell and a pinned host key; never open the vault to the network.
5. Secrets on stdin only. Secret values never appear in argv, logs, output or receipts; compare them by digest.
6. Readback before success. The host itself must log in and read each granted secret; report lengths, not values.
7. Idempotent and reversible. A second apply is a no-op; back up anything replaced, and keep old credentials active until the new ones are verified.
