# AutoScribe production Worker

The active owner and ULID contract is documented in OWNER-JOBS.md. Production
uses the sole wrangler.toml configuration with the existing D1, R2, secrets
and forensic lifecycle. The Worker notifies the Biznet production tunnel at
asc.jeremyallan.com on the existing input-available path. The server retains
the matching ledger and finite execution identity.

The previous ASC-PRODUCTION-002 deployment is recorded in the Git history and
its recovered implementation remains on recovery/biznet-bridge-583145f in
autoscribe-server and recovery/cloudflare-worker-004 here. Historical
development source and configuration remain branch archives.
