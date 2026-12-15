# LOCAL-SERVER-INSTALLATION-001 — Implementation report

15 December 2026 · Asia/Jakarta. Supersedes the earlier blocked preflight report.

## Installed outcome and readiness

Local software installation is complete. Workbench is running on
`http://127.0.0.1:8765`, with Plan Manager, Publishing Manager and Website Manager.
Local is the default execution server. All three manager backend reads passed;
17 Control plans and three durable publication registrations are accessible.
The documentation command uses an installed materialized release and shared server
selection. Existing Python 3.13.18 was reused; no additional environment was created.

**Local operations are authorized and available. Normal public website/configuration
production mutations are not enabled:** Post acceptance/deployment and manager
configuration application remain gated until competing external writers and the
old Biznet credentials are fenced. A local selector is not claimed to fence Biznet.
No additional approval is required merely to operate the local server.
Accepted-job rerun implementation was explicitly deferred by Jeremy and is not
installed. This is not a claim that every original migration enhancement is complete.

## Repository-free deployment and exact provenance

Execution runtimes contain actual files and release manifests, never persistent
repositories or mirrors. Control is now read from checksummed files under
`/opt/autoscribe/control/releases/<commit>`. The obsolete `/opt/autoscribe/control.git`
was removed only after verifying it had no unique commits. Final inspection found
zero Git repositories under `/opt/autoscribe`, `/opt/agents` and `/var/lib/autoscribe`.
Existing authoring-vault repositories and unrelated development changes were preserved.

Installers/updaters fetch exact GitHub commits through git.py and export files.
Plan Manager uses disposable checkouts for explicit reconciliation and approved
source editing, then materializes the accepted commit and compiles the catalogue.
No server Git receive hook is required. Temporary installation checkouts and
compiler output are removed at handover; deferred unique source is archived.

| Installed source | Exact GitHub revision |
| --- | --- |
| autoscribe-client | `06dfcd7f2dda36994d0a7e4415d1c29dd1c8a07c` |
| autoscribe-control | `5e9423e4af2e6ffba37e58dfa199e2a90a420a70` |
| autoscribe-pipeline | `9cd2f2c85768ef9f45e6aa2cf0e1adbde116a41f` |
| autoscribe-server | `b99b6de92751454b623d03666c94643870f98cfe` |
| autoscribe-services | `47605f8ae26fade007e611fd56b08259320d734c` |
| biznet-agent | `a363d94c49f56a5fa3e3b4061599db129da17974` |
| biznet-client | `1787f147fc4913fff526276a9528c6db7fdcefd5` |
| biznet-client-common | `0481d8349f8fdc0ea6cad9693e63c4d40de6a027` |
| biznet-common | `e1ce4103ca4a080b36d917d76a392f95a87c4b3a` |
| documentation-index | `4b0feeaeced6e8abc1e775adfadf160bad44ce4e` |
| extensions | `c84b130f4df580cf95d2d8964f8911d58030a700` |
| model-management-client | `150b80cb66dc41d25c8c5b8c7c2513281336eb61` |
| post | `d935ded3dff9368cf82efd9d23a920f779c0b771` |
| post-client | `11f2ee5852f75d6b6cbf5cd3104faaba988ffbfb` |
| publish | `e8c05cdf587b69b0c3fe7f58ba73e61f36b822a9` |
| publish-client | `7583a3438c184a9fde35b0e26b54c9aa3e0c4933` |
| templates | `5d3fce141e2e8892e1013d0f48260b9e742a0430` |

Publishing configuration: `a60dc82532127cc1dfa7db0a920ce49d75bc424b`.
Installed engine: `/opt/autoscribe/services/releases/qualified-b99b6de92751-9db56ce54f0528f11842`.
Workbench release: `/opt/agents/releases/workbench-a363d94c49f5-e1ce4103ca4a-9db56ce54f0528f11842`.
Bootstrap implementation: `47605f8ae26fade007e611fd56b08259320d734c`.
The complete installed file, dependency/source and nine-font fingerprint inventory
is retained in `LOCAL-SERVER-INSTALLATION-001-installed-manifest.json` and
`/opt/autoscribe/installation-manifest.json`. The final report commit changes
documentation only; it does not relabel the installed implementation revisions.

## Completed migration and service changes

Preserved the five universal authoring types, root Manifest composition,
server-resolved immutable production inputs, Review-first publishing, stable
identities/routes, Dropbox accepted sources/receipts, explicit website deployment
and manual external reposting. No authored vault files were changed.

Post now launches each newly accepted job as a finite transient unit. Post and
Publish recovery service/timer definitions were removed from deployment source;
automatic recovery commands are disabled. Explicit status inspection reports
interrupted/indeterminate work without restarting it. Latent Publish abandoned-job
inspection no longer resumes pipelines. Existing serialization locks remain where
they protect actual application commits. Redis and Workbench are retained as
ordinary infrastructure/request-serving services; no idle pipeline worker was added.

Shared terminal outcome records retain job/server, stage/reason, diagnostics,
input/artifact locations, external-change evidence and manual recovery guidance.
Receipts survive notification failure; desktop notification is best effort and
adds no notification daemon. Origin server identity is persisted with intake/jobs
and receipts. Historical origin remains explicitly Biznet rather than being
silently relabelled Local.

The generic Website lifecycle capability now supports one destination page plus
its card/navigation/reference dependencies, with one coherent proposal, one exact
approval and one coordinated public deployment. Withdrawal retains original raw
source and restoration history. Unlinking preserves headings and surrounding
prose. Restoration refuses changed dependencies. Unknown HTML/reference-link
forms fail closed for explicit editing. Body-only updates reject nested
frontmatter. General metadata editing, route moves and unrelated multi-page
transactions are not exposed by this capability. No live proposal or withdrawal
was submitted as an installation check.

The interrupted website restoration was verified from durable records: completed
job `b12bb1fa2bf26c4dc1f115b4e396f71e`, public verification
`2026-12-14T01:16:09.894909+00:00`, source revision
`abb16ee2866c78e3d0da2fe8007488fac8b0ad4dba45439da74d546b69a731f2`.
The corrected page matches its valid original bytes, all other page records and
route identities are unchanged, and none of the 11 retained pages has nested
frontmatter. This installation did not perform the corrective deployment.

## Commands, failure handling and deferred reruns

```text
execution-server --list
execution-server local
execution-server biznet
execution-server
plans --server local --list
biznet-workbench --server local
```

Selection is remembered until explicitly changed. `--server NAME` is a shared
noninteractive override. Biznet remains registered as unavailable authenticated
SSH; future servers are configuration entries. Existing-job operations follow
recorded authority. Connection errors never silently fail over.

On failure, inspect the original job receipt and retained diagnostics. Shared
outcomes are retained locally under `/var/lib/autoscribe/outcomes` and delivered
through the existing Dropbox adapter when available. Do not blindly repeat
uncertain deployment/provider operations. **Accepted-job rerun commands are not
installed.** Existing `dispatch --retry SUBMISSION_ID` retains its narrow meaning:
explicit retry of a rejected pre-acceptance submission, not an accepted failed job.

Deferred source is preserved in
`LOCAL-SERVER-INSTALLATION-001-RERUN-DEFERRED-20261215T122822Z.tar.gz`
(SHA-256 `3dd4fb44c6b337e64a090fda3b77742c50c5ced74d42f8eef19c5ad8e3841266`).
It includes mixed development context; compare final main before selectively
resuming, and do not apply every archived patch over the installed release.

## Essential verification and resources

- Python 3.13.18 and installed client provenance verified; dependency check reported
  no broken requirements. Pinned Workbench packages and rendering tools installed.
- Workbench loopback health ready, all three managers registered and backend reads
  successful. Plan Manager reads 17 checksummed source plans without a repository.
- Publishing Manager reads three durable book registrations; server configuration
  resolves three templates at the exact configuration revision above.
- Website Manager source/configuration inspection and Dropbox metadata access passed.
- Documentation launcher help succeeded locally without a development checkout.
- Runtime repository inventory empty; no Post/Publish recovery units running;
  Redis AOF enabled, loopback binding and noeviction verified.
- Narrow isolated checks covered transport/origin selection, read-only shared-write
  protection, retained failure receipt, interruption reporting, receipt-origin schema,
  generic withdrawal/restoration and preservation of unrelated prose. Pinned Hugo
  parsed the changed card template with an isolated home-page fixture.
- No paid model request, commercial book production, real indexing run, public
  deployment, external publication or operator production approval was performed.
  Deferred rerun draft checks are not evidence of an installed rerun capability.

Idle Workbench sample: 68.2 MiB systemd memory, 1.047 seconds
cumulative CPU after startup; no pipeline jobs were running. Host inventory was
four logical CPUs (Core i3-10110U), 7.5 GiB RAM, 5.7 GiB swap and approximately
92 GiB free root space before temporary builds. No sustained capacity benchmark ran.

## Credentials, unrecovered state and replacement provisioning

Existing local credentials were restored through the established owner-only
`~/.config/autoscribe/credentials.env`; rclone credentials remain owner-only.
No secrets were printed, committed or placed in ordinary Dropbox data. Rotation
or revocation of credentials previously resident on Biznet remains outstanding;
public website/configuration mutations stay gated. No automatic authority return
to Biznet or automatic failover was configured.

Biznet live Redis/session state and any later indexing/training corpus changes
were not recovered or declared irrecoverable. Original local indexing checkpoints,
models/caches and durable records were preserved. No corpus fitting, re-indexing,
model-weight download or historical runtime image restoration was performed.

For another NUC/Biznet/Singapore host, use the same committed
`autoscribe-services/LOCAL-EXECUTION-SERVER.md` procedure and
`scripts/bootstrap-execution-server.py`: create operator-owned `/opt/autoscribe`,
`/opt/agents`, `/var/lib/autoscribe`; provision compatible Python 3.13, Redis and
listed system tools; restore credentials securely; obtain temporary current GitHub
checkouts; install pinned dependencies; pass exact configuration commit, server
identity and a temporary compiler/build path. No working Biznet server is required.
The current profile uses conventional Linux runtime paths; arbitrary alternate
path layouts are not advertised as qualified. Secure shared production authority
before opening the existing external-write gate. Remove temporary checkouts/builds.

All implementation changes were committed and pushed to their authoritative
repositories before installation. This final report is committed and pushed to
autoscribe-services separately. Rerun work remains explicitly deferred.
