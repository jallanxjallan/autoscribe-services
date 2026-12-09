# BIZNET-SERVER-BASELINE-001 implementation report

Executed 9 December 2026 (Asia/Jakarta), including Addendum A. Status: **complete with the explicit exceptions below**. The installed read-only baseline verifier reports **zero findings**. Execution queues are empty, services are healthy, and the production interfaces remain available. No synthetic production job, paid model call, publication render, website publish, Dropbox write, client package installation, OS upgrade or new daemon was used for acceptance.

## Storage and historical state reset

Root filesystem used space fell from **14,952,075,264** to **12,546,953,216 bytes**, reclaiming **2,405,122,048 bytes (2.41 GB; 2.24 GiB)**. Usage changed from 25% to 21%. These are measured `df -B1 /` values after removing server task staging. The action log contains 987 records, including 175 release removals. Known apparent removed bytes are 1,889,322,832; this is not a physical-space sum. Hardlinks, SQLite VACUUM, journal rotation, replacement releases and ordinary logs explain differences. The Publish deployer's full prune stdout was not retained; its exact 41 removed paths were reconstructed from independent before/final inventories, with byte totals explicitly unknown.

Normal entry points were gated, existing timers/services stopped and relevant locks held while resetting historical state. Each prior mode/service/timer was restored in a finally path. This was a one-time reset, not a new automatic wipe mechanism.

- AutoScribe ledger: 29 calls, 46 call keys, 29 responses, 29 exports, 29 SSH jobs, 29 enqueue inputs and 7 client acknowledgments removed. All seven tables now contain zero rows.
- Publication timestamp ledger: 11 deliveries removed; zero remain. Effects ledger remains empty. Schemas, indexes and required operational databases remain intact; SQLite integrity and foreign-key checks pass.
- Redis: 23 pipeline keys removed individually. All **35 protected keys** remain: 34 Agent conversation/session records and the website public-URL inventory. Value fingerprints were checked across cleanup. RDB was saved and AOF rewritten; both files pass their read-only Redis checkers. No database flush occurred.
- Incoming now contains only `.handoff.lock`. Historical payloads, outputs, queued work, recovery receipts, logs/status artifacts, proof workspaces and separable job backups were removed across processing, Publish, Post, model construction and documentation research.
- One abandoned model candidate with zero chunks and one historical research operation were removed. Durable training inputs, ready models, document progress and corpus artifacts were protected separately.

## Protected data

Control still contains **16 plans, 21 steps, 32 instructions, 28 plan-step links and 57 step-instruction links**. Its logical database SHA-256 and Context's logical SHA-256 match their pre-reset values. The Control bare repository remains because processing uses its exact Git provenance; its valid ingest hook remains. Agent state and website URL inventory were fingerprint-protected.

Model Management retains **20 training inputs, 2 ready retrieval candidates, 66 chunks and 1 voice profile**. Documentation retains **2,251 document checkpoint records**, source/unpacked/extracted content, embedding/model artifacts and corpus checkpoints; zero segments existed before and after. Run diagnostics are distinct from this maintained corpus. Credentials and encryption material remain present with mode 0600. No credential values or corpus payloads are included in these reports.

## Source authority and reconciliation

Eight relevant main branches were changed and their remote heads verified through the existing `git.py` adapter. The repository register in autoscribe-client names server source ownership and this baseline authority. Server checkouts are no longer deployment prerequisites.

| Repository | Source main verified before report commit |
| --- | --- |
| autoscribe-server | [b8535fb539ef](https://github.com/jallanxjallan/autoscribe-server/commit/b8535fb539eff1ecafbaf56c73445bb638da33fc) |
| autoscribe-services | [3c502add3182](https://github.com/jallanxjallan/autoscribe-services/commit/3c502add31822a31a221b3bf645b218796fa9c7b) |
| publish | [d4f89314635c](https://github.com/jallanxjallan/publish/commit/d4f89314635cf5eb62cea19f953ae234ae558e27) |
| publish-client | [7abae2425b38](https://github.com/jallanxjallan/publish-client/commit/7abae2425b38eeae6090fcdcd778abfb3b4e7415) |
| biznet-client-common | [a6c58ad8b775](https://github.com/jallanxjallan/biznet-client-common/commit/a6c58ad8b775c2bb4fc95dd2d550b256f79dc0bc) |
| post | [98dda65b50ed](https://github.com/jallanxjallan/post/commit/98dda65b50edc9236454fee2d219511dfa635a15) |
| biznet-agent | [e9905b49f843](https://github.com/jallanxjallan/biznet-agent/commit/e9905b49f8437eb2ee594f525963393cfbd5da3a) |
| autoscribe-client | [c03cb38d7c37](https://github.com/jallanxjallan/autoscribe-client/commit/c03cb38d7c373b46d30eedf739d9c183159bc4a8) |

Unique changes and relevant Git history from legacy working trees were preserved on explicit `archive/biznet-baseline-001-*` branches before deletion. The action log records repositories, branches and commits. This includes old server/services/common/Agent/Publish/Templates trees, archived Publish changes, clean deployment snapshots, legacy installers, the old server Git helper and an obsolete Rust client prototype. Those archive branches are provenance, not deployment sources.

Model backend source was absent from the relevant current main branches after repository/register/provenance inspection and GitHub searches. Its installed source was recovered exactly into autoscribe-services, with a provenance document and historical source snapshots. This is recorded as recovered installed source, not a fabricated reconstruction of the old commit. The client repository remains client-only.

The server Git adapter is now the canonical thin shared adapter, preserving Git CLI behavior and removing obsolete provisioning/dispatch-hook setup. The existing Control synchronization helper is versioned in Services, uses `git.py`, and its broken `/usr/local/bin/control-sync` alias now points at the maintained user command. Shell syntax and alias resolution were verified without synchronizing or changing Control.

## Installed behavior and consolidation

- **Processing:** current E03 qualified runtime and verified 7E predecessor retained. Both checksum-verifying outer launchers return an empty inflight index and list the registered catalogue. Four pre-existing corrupted/missing pinned Template resources were restored byte-for-byte from their exact GitHub revision so both launchers verify.
- **Workbench and Plan Manager:** Workbench uses qualified Agent FB4777 bound to current E03. Plan Manager now uses that same qualified package through the existing boundary pointer and existing service. Its socket discovers all 10 components and lists all 16 plans. The old standalone Plan Manager builder/package is retired. Agent 0177 was requalified against E03 without activation; discovery passes for both packages. The matching existing rollback receipt and unit were reconciled. One older release remains solely as the existing Python environment provider.
- **Publish:** deployed D4F893 with direct immutable entry points; predecessor 71C489 retained and verified. Legacy checkout/bootstrap wrappers are removed. Active Publish accepts resolved client packages and does not resolve server publication defaults. Nine infrastructure font files match the client `Print/fonts.yaml` SHA-256 values. Recovery remains the existing active timer.
- **Post:** deployed 98DDA6; predecessor 559480 and the manifest-pinned native runtime provider 185EBE retained. All three manifests, dependencies and presentation fingerprints verify. Existing runner lock/empty-queue activation is used; no website was published.
- **Templates/Extensions:** generic Templates current is 5D3FCE, with publication/production defaults excluded. Processing's older pinned Template dependency remains intact. Three Extensions roots remain because live consumers bind different versions; no authorial publishing authority is assigned to them.
- **Model/research:** existing isolated runtimes and durable stores remain. Normalized model manifests establish source fingerprints. Documentation indexing remains explicitly invoked; no automatic corpus schedule was introduced.

Future deployments prune only after successful verification/activation, retaining active releases, a verified predecessor and transitive live dependencies. The helper checks accepted/recoverable jobs, running processes, active/queued transient units, installed entry points, manifest/descriptor bindings, relative release identities and executable source pins. Matching qualified rollback receipts override stale timestamp choices. Unknown/missing job bindings defer pruning. Unknown directories are reported rather than guessed disposable.

Publication cleaned terminal receipts expire after 30 days through its existing recovery timer and job locks; recent/running work and uncertain recovery ownership are preserved. Post terminal receipts use a 30-day TTL, preserving rollback-uncertain paused work and the website inventory. Processing's existing acknowledgment/deduplication semantics remain; see its finite-retention exception below.

Application file logs now rotate daily, retain at most 30 days and have a 10 MiB size trigger. Journals use the existing 30-day / 256 MiB persistent / 64 MiB runtime limits and were rotated/vacuumed. `logrotate --debug` passes. No installed general backup or filesystem index consumer was found in inspected executables, system/user timers or cron. Future consumers must explicitly exclude pipeline workspaces, temporary trees, reproducible caches and superseded releases; a cache marker alone is insufficient.

## Final release inventory

| Release root | Initial count | Final count |
| --- | ---: | ---: |
| `/opt/autoscribe/services/releases` | 40 | 6 |
| `/opt/autoscribe/publish/releases` | 42 | 2 |
| `/opt/autoscribe/post/releases` | 8 | 3 |
| `/opt/autoscribe/templates/releases` | 50 | 2 |
| `/opt/autoscribe/extensions/releases` | 14 | 3 |
| `/opt/autoscribe/model-management/releases` | 4 | 2 |
| `/opt/agents/releases` | not captured in initial shallow inventory | 3 |
| `/home/jeremy/.local/share/documentation-index/releases` | not captured in initial shallow inventory | 1 |

Old source trees, obsolete test bare repositories, redundant caches, generated tool/output trees, historical installation/verification artifacts and disposable task staging were removed after provenance/dependency review. Required Control Git and mixed protected backups remain.

## Publishing configuration migration

`/home/jeremy/Publishing` now uses `git@github.com:jallanxjallan/publish.git`, local branch **publishing-config**, tracking **origin/publishing-config**. Its original commit **d0b2d8350ff15d4c7adbd33ddbf578f12cb66abd**, history and all 50 tracked file contents were preserved. Final status is clean and `pull --ff-only` reports up to date. The software branch remains main; its remote-tracking ref now correctly identifies D4F893. The original Dropbox bare repository was untouched. No Dropbox path remains configured as this working tree's remote. Publication configuration is authoritative on the client; the server deployer selects software main only.

Client Publish provenance now records the configuration Git revision when available, preserves an explicit dirty flag and permits an unavailable revision. Resolved-package validation and production reports carry additive schema, resource/source/font and actual engine provenance. Changes are committed upstream; **client packages were not installed** under this order.

## Verification

The narrow checks passed: Services retention safety (6), Publish terminal retention (1), resolved-package authority/integrity/slug validation (4), client provenance (2), Post retention (2), mocked Cloudflare boundary (5), Agent deployment health (2), and provider-free installed Agent v2.1 registration contract (1). Changed Python source compilation, Git whitespace checks and Control helper shell syntax also passed.

Final read-only checks verify seven SQLite stores with full integrity and foreign-key checks, protected database fingerprints, Redis RDB/AOF validity, empty execution state, service/timer health, current and retained Publish/Post integrity, both processing launchers, current/standby Agent discovery, Plan Manager socket catalogue, nine font fingerprints, credential modes and zero broken executable symlinks. No system service is failed. Redis and Workbench listen only on loopback; SSH is the only externally listening application port found. The versioned baseline verifier is read-only and returns zero findings. Re-run it with `sudo /home/jeremy/.local/bin/biznet-baseline`.

One rollback-preparation attempt used an incorrectly transcribed commit and failed at Git fetch before preparation/activation. It was retried with the exact installed manifest commit and passed. Preparatory Post staging errors were corrected before activation. No failed attempt changed the active selection.

## Explicit retained exceptions and limits

1. **Mixed historical backups:** secured Redis snapshots and the mixed pre-qualified archive include protected Agent/Control/credentials or potentially unique configuration. They were not blanket-deleted or rewritten. Separable job ledgers were removed. No active startup/recovery selects an old execution snapshot. This is an active-state reset, not secure eradication of historical bytes. Old Control/configuration backups and mixed recent shared journals remain separately reviewable.
2. **Dependency roots:** the existing Workbench environment provider, Post native provider, consumer-pinned Extensions and old Templates are live infrastructure dependencies. The old Template files restored for processing integrity do not grant active Publish configuration authority.
3. **Processing finite retention:** cleaned minimal identity rows retain the existing deduplication/retrieve acknowledgment contract. A finite-age migration needs a reviewed contract change; no unreviewed age-based deletion was introduced. Historical rows authorized by Addendum A are now zero.
4. **Required client behavior:** Retrieve `writenew` and `append` remain intended operations. Existing incomplete client support was not falsely declared implemented or retired. No client application install was performed.
5. **Acceptance limits:** no real paid or externally delivered workload was used. Release/source fingerprints, offline contract tests and read-only production interfaces establish this baseline; they do not claim a newly exercised end-to-end paid delivery.

The machine-readable verification file contains the final inventory, exact source commits, protected-state proofs and storage measurements. The NDJSON log contains deletions, deployments, preservation actions and their reasons; it deliberately contains hashes/counts rather than stored job or credential payloads.
