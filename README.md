# AutoScribe Services

Job submission, response delivery and acknowledgement use SSH/SCP exclusively.
The server `asc job` interface owns verified request packages and response
receipts; this workspace has no polling submission or response transport.

## Retained tools

| Tool | Purpose |
| --- | --- |
| `srv-output` | Verify a signed return route and emit one authenticated repository effect |
| `srv-writeback` | Verify and atomically apply the repository effect, retaining an idempotent receipt |
| `srv-control-ingest` | Ingest canonical control records |
| `srv-plan-select` | Select existing control plans |
| vault tools | Existing independent vault management; see [its documentation](bins/vault-tools/README.md) |

Signed server output effects are independent of client local update/create and
cannot select an unsigned destination. Only a completed, failure-free response
can create an effect. The permitted route is `repo`; its path/root/branch are
checked against the trusted route and configured policy. The HMAC return envelope
remains `autoscribe.return.v1`.

`autoscribe.effect.v2` carries `submission_id`, `call_id`, complete opaque
`baggage`, the authorized effect and content checksum. Its signature binds those
fields. `autoscribe.receipt.v2` returns the same execution IDs and baggage without
reinterpretation, together with effect key, kind, target and result. The existing
effects database stores those IDs and `baggage_json` with the receipt. The system
is preproduction; canonical schemas are updated directly, without migrations or
retired-contract adapters.

The separate repository effect path is:

```sh
asc response CALL_ID | srv-output --policy /absolute/services.toml | srv-writeback --policy /absolute/services.toml
```

`asc effects pending` and `asc effects notify` serve the signed repository-output
coordinator. They are not response delivery to clients. SSH response delivery
uses `asc job status` / verified SCP retrieval / checksum-bound `asc job cleanup`.

The service policy example authorizes repository roots, signing key, effects and
control databases, limits and Git identity. No transport roots are configurable.
Manuscript asset retrieval remains owned by the existing Extensions adapter;
external asset links and their resolution semantics are unchanged. Independent
publishing and vault backup tooling are unchanged.

## Verification and installation boundaries

Use `cargo test --offline --locked --workspace` for components and the coordinated
AutoScribe `app/tests/qualification_smoke.py` for isolated client/server/local-file
and signed-repository integration. `scripts/server-test.sh` never fetches, resets,
installs or activates a checkout. The separate install script's binary inventory
matches this workspace. Do not run installation or activation without a separate
approved release instruction.

## Publication timestamp ledger

`scripts/publication-ledger.py` is a finite JSON-over-SSH command shared by the
Post and Publish clients. Its SQLite database is
`/var/lib/autoscribe/publication-ledger.sqlite` on Biznet. It stores only identities,
per-input nanosecond modification times, attempt tokens and existing receipt
bindings. No manuscript, output, permanent source checkout or daemon is added.

The clients claim an item/destination before transport; atomic claims prevent
concurrent duplicate submissions. `check` reconciles known Post Redis receipts
and Publish job receipts without running jobs. Only publicly verified Post
completion or successfully delivered Publish completion marks work current.
Manual exports require explicit preparation followed by confirmation or an uploaded clipboard handoff. Failures may retry;
uncertain claims remain pending. Explicit `reset` is rejected while an accepted
job remains active. `--check` reports SQLite integrity and state counts.

Freshness compares each input timestamp and membership, including local linked
sources/assets/configuration and selected server release symlink timestamps.
It does not compare source hashes or timestamps from different machine clocks.
Review/final and destination identities are independent. Moving an output out
of Dropbox does not invalidate successful completion. Historical receipts are
not assigned invented source timestamps; enabled sources are eligible once when
first using this ledger. Existing transport integrity checks remain unchanged.

Install only this utility (no native build or current-runtime switch) with the
existing server interpreter:

```
/opt/autoscribe/.venv/bin/python -B scripts/install-publication-ledger.py /absolute/publication-ledger.py EXACT_SOURCE_COMMIT
```

The installer uses the existing supporting-service release directory, records
source provenance, initializes the SQLite ledger without deleting records and
atomically selects `/home/jeremy/.local/bin/publication-ledger`. Existing commands,
credentials, recovery timers and execution ledger are preserved.

Manual clipboard handoffs use the additive `uploaded` operation/state. It requires
an existing prepared manual receipt and its exact attempt token and input timestamps.
The stored original timestamps remain unchanged, so handing off an older export
never consumes newer source edits or a changed server rendering release. Repeating
the operation with the same token is idempotent for interrupted file cleanup.
Updates are scoped to the selected application/source/destination even when a
batch shares a token. No artifact content or clipboard data enters the server ledger.

## Production baseline and retention

`biznet-server-baseline.yaml` is a version-controlled inventory, never a runtime configuration source. `scripts/biznet_baseline.py` compares the host with it and only reports discrepancies. The installed `biznet-baseline` command runs the same verifier.

Successful deployment invokes `biznet-release-prune` under the owning deployment guard, keeping the selected release, its verified predecessor and the live dependency closure. Interpreter-provider releases and capability-pinned roots remain explicit dependencies. Unknown release directory names are reported for review, never inferred obsolete.

The old native-only `scripts/install-server.sh` has been retired: it could replace the shared current selection without a qualified processing release. Use the existing `autoscribe-server/install-release.py` or `biznet-agent/manual_deploy.py` lifecycle. All Git operations use `git.py`.

`config/autoscribe-logrotate.conf` uses the existing logrotate timer; `config/biznet-journald.conf` supplies bounded limits for the existing journal. There is no housekeeping daemon. No backup/indexing consumer scans transient workspaces on the inspected host. Future manual backup/index tasks must explicitly exclude incoming, rendering, staging and deployment scratch roots; a cache tag alone is not an exclusion guarantee.
