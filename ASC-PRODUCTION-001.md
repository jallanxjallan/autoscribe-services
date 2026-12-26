# AutoScribe production operator interface

The operator logs in as ascoperator with the bizasc SSH alias. The asc entrypoint
uses a sudo rule for one fixed query invocation as autoscribe-pipeline. It
accepts bounded JSON arguments, opens the production Worker ledger read-only,
and projects only job metadata. The operator has no direct database or Redis
access through this interface.

- asc status prints ledger state counts.
- asc list pending, asc list failed and asc list completed list Worker ledger metadata.
- asc inspect JOB_ID returns one job's metadata for a canonical UUID.
- Export is unsupported. This interface does not read response bodies or alter jobs.

Production ingress admits only the authenticated production Dispatch project and
origin. Existing finite execution checks the commit, manifest, slug-named
Markdown body members and digests. The current NDJSON wire omits vault paths and
repository identity, so the server relies on the Dispatch binding for vault
origin. No Git, vault or transport contract changes are required.

The staging retirement script checks for active workers and nonterminal ledger
rows, masks local units and retains configuration and unit definitions for
rollback. The explicit purge variant omits the state archive. The separate
administrative purge script permanently empties the dedicated local production
and staging Worker job stores and identified historical staging job backup.
It preserves schemas, catalogue databases, source and configuration. It does
not contact Cloudflare or clear shared Redis. Run only with explicit authorization
for both environments.

Install the source release with biznet-deploy, then run
scripts/install-asc-operator.sh as root from that release. The installer saves
the former ingress shim and prints its rollback directory. Restart only the
production ingress listener after applying the shim when no finite job or
handoff is active. To roll back the CLI, withdraw the exact sudo rule and
launcher. Restore the saved ingress shim and restart ingress to roll back the
dispatch allowlist. Rollback cannot recover job data explicitly purged.

The SSH alias template is config/biznet/ssh/operator-roles.conf.in. Render it
with the Biznet SSH endpoint and verify it against the already trusted host
key. Enroll the ascoperator public key with restrict,pty and keep the private
key on the operator client. Existing writer and administrator aliases retain
their dedicated identities.
