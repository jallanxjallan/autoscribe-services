# Production plan lifecycle

The authorized terminal operator uses the existing Wrangler account and Biznet
SSH/sudo login. No dispatch, writer or pipeline credential can execute these
administrative operations. The CLI emits one JSON line per call. Use
`scripts/plan-promotion.py --config
/absolute/path/to/cloudflare-worker/wrangler.toml` as the command prefix below.
It runs under the existing NUC Python 3.13 environment. Wrangler defaults to
`~/.local/bin/wrangler`, installed by the [Cloudflare admin tooling](../cloudflare-admin/README.md).
The optional `--wrangler` override remains available.

| Arguments | Effect |
| --- | --- |
| `production` | Read the available production plans and Control revisions |
| `authored PLAN REV --candidate /absolute/biznet/control.sqlite` | List the authored plans in the specified snapshot |
| `diff PLAN REV --candidate /absolute/biznet/control.sqlite` | Read both materialized graphs for comparison |
| `validate PLAN REV [--candidate /absolute/biznet/control.sqlite]` | Read the graph validation and available dependency evidence |
| `propose PLAN REV OPERATION /absolute/proposal.json [--candidate /absolute/biznet/control.sqlite]` | Save and display a version-bound proposal |
| `inspect /absolute/proposal.json` | Read the proposal, pending state and corresponding D1 publication |
| `apply /absolute/proposal.json --approve DIGEST` | Explicitly approve and apply the exact reviewed proposal |
| `history` | Read published lifecycle operations |

Use the authoritative Control repository through `git.py` to select a full
commit on main and inspect authored revision history. Use the existing
`srv-control-ingest --repo /absolute/path/to/bare-checkout --commit REV --db
/absolute/path/to/staged/control.sqlite` on Biznet to compile that commit.
The ingest policy must permit the checkout path. Use `VAULT_GIT_ADAPTER` to
select the existing absolute Git adapter path. Supply a fresh, checkpointed
catalogue outside production state. A candidate path is an **administrator
attestation of ingest provenance**. The command checks the compiled revision
and binds the exact database bytes, but does not independently fetch GitHub
or authenticate a database's claimed origin. Preserve the disposable
checkout only through validation and remove it after use.

The root-only `/usr/local/sbin/autoscribe-plan-snapshot` entrypoint must
run `asc.plan_promotion` from the qualified production app using its server
Python interpreter. The finite job service and its readiness probe must
use the same release. No sudoers additions are needed.

## Approval and publication

`promote` publishes a new ID. `update` selects a different revision for an
available ID. `withdraw` removes the row from discovery and rejects new
reservations. `restore` selects a previously approved revision for a withdrawn
ID. `rollback` selects a previously approved revision for an available ID.
The initial production revision is eligible once recorded as the previous
revision of a lifecycle operation. Withdrawal names the current revision and
works even when its dependencies are unavailable.

Review the operation, canonical ID, target revision, expected previous
operation and validation evidence before passing the digest. Any proposal
edit changes the digest. For publication, Biznet copies the validated bytes
into a root-owned, read-only slot under the production bridge configuration
and tests readiness before D1 publication. D1 binds the publication and
history row in one statement and rejects stale proposals, including changes
that return a plan to the same revision. Treat direct catalogue writes as
break-glass only. Normal clients retain the same NDJSON interfaces.

D1 pins each new reservation in the reservation transaction. The Worker
notifies Biznet with that revision through the existing authenticated
notification. Biznet verifies the resulting graph revision before allocating
execution. Retain materialized snapshots after withdrawal and updates.
Pre-migration active reservations block their plan's transition until they
leave the active states through the existing workflow. No replay is implied.

## Recovery

The local proposal's `.pending` file identifies recorded approval with
uncertain completion. Inspect the proposal and D1 history after any failure.
A failed prepare or compare-and-swap leaves existing catalogue state intact.
An unused snapshot is harmless and can be reused by the same approved
proposal. A lost D1 response may mean publication succeeded. Re-run the same
approved proposal to check for its existing operation and verify readiness.
For a stale proposal, review current state and create a new proposal. Do not
delete or replace a snapshot needed by an advertised plan or accepted job.

Roll out the D1 migration and reservation-aware Worker before enabling
administrative publication. Ensure Biznet runs revision-aware execution
before enabling publication. If reverting the Worker or Biznet selector,
first confirm the legacy implementation can still execute all active pinned
revisions and enforce existing catalogue entries. A source rollback alone
cannot safely reverse an already published plan operation.

## Dependency limits

The snapshot pins the selected plan, ordered steps and their instructions.
Validation captures the qualified release, release manifest, registry and
component hashes. Model references and arguments are checked against the
installed Common and model catalogue. Script validators check composition
and append contracts. RAG plans and unsupported script contracts fail closed
until an offline capability verifier exists.

Provider entitlement, provider-side model behavior, native interpreter updates
and out-of-band server releases can drift independently. This work records the
release and component evidence at approval and publication. It does not bind
future runtime releases to old plan approvals. Before changing the production
runtime, revalidate the advertised and still-reserved snapshots against the
candidate runtime. The minimum durable follow-up is to bind the qualified
execution bundle and external capability declarations to the production
selection and verify them at startup, with a read-only readiness declaration
for RAG candidate versions. Provider availability still requires monitoring.
