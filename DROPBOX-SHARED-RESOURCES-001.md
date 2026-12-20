# Dropbox shared resources migration checkpoint

20 December 2026. The shared resource library and bootstrap changes are staged. The public NUC Python launchers now point to the existing Python 3.13.18 environment. The production storage migration and dispatch cutover are pending role isolation and application integration.

## Storage and roles

| Dropbox path | Purpose | Status |
| --- | --- | --- |
| `/Data/Resources/Working` | Shared editor working files organized by resource family | Proposed |
| `/Data/Resources/Revisions` | Content objects and complete validated manifests | Proposed |
| `/Data/Resources/Activation/active.json` | Conditional active pointer, with activation history under `Activation/events` | Proposed |
| `/Data/Jobs` | One intake/result tree with ownership enforcement across all clients and workers | Proposed |
| `/Data/Websites/jeremyallan.com`, `/Data/Publishing/publish`, `/Data/Operations/publication-ledger` | Existing durable sources, artifacts, delivery evidence and publication ledger | Current |

The current posting roots are `/ingest/dispatch`, `/post/incoming` and `/publish-staging`. Both NUC Dropbox configurations could inspect metadata for those roots. Metadata for `/Data/Resources` and `/Data/Jobs` was unavailable. This observation alone cannot distinguish an absent object from a denied request.

| Role | Required access |
| --- | --- |
| Resource editor | Read and edit Working. Read approved revisions as required. No Jobs grants or broad token. |
| Agent | Approved resource inputs appropriate to its task. No Dropbox Jobs grants. |
| Client | Submit under its own job ID and fetch its authorized results through scoped operations. No overwrite, approval, receipt or Resources access. |
| Trusted pipeline | Read posted payloads and revisions, enforce job ownership and writer eligibility, write receipts and outputs. Resource promotion requires the existing approval path and a resource-specific entry point. |

The NUC client and the NUC Workbench user service ran as `jeremy`. That UID could read the synced Dropbox tree and the owner-only server Dropbox configuration. Biznet Workbench also ran as `jeremy`, with read access to the deployed rclone configuration. Implement distinct service identities and remove inherited access through local sync and credentials before assigning grants. A broker must authenticate the client and enforce per-object create/read semantics if direct Dropbox grants cannot do so. Keep the broker credential inaccessible to both the client process and the Workbench agent. The live NUC deployment file recorded production writes enabled. The older installation manifest recorded the installation-time default of disabled writes. Existing runtime writer policy was preserved.

## Migration inventory

This is a family-level inventory of observed release paths and source consumers. It does not enumerate all dependencies or authorize copying anything yet. Bindings and schema code need classification before extracting editable values from mixed trees.

| Family and observed location | Effective source and consumers | Proposed destination and editor | Validation, reload, rollback |
| --- | --- | --- | --- |
| Catalogue plans, contexts, tasks, roles, steps and proposals in `/opt/autoscribe/control/releases/5e9423e4af2e6ffba37e58dfa199e2a90a420a70` on NUC | Versioned catalogue snapshot and existing ingest. AutoScribe, plan discovery, Workbench plan management. Biznet engine manifest records the same Control revision. | `Working/Control`, plan editors via existing approval policy. | Validate registered identities, links, dependency closure and slug agreement. Reload on activation for new jobs. Recover from installed revision and prior active pointer. |
| Publishing `Common`, `Online`, `Print`, `config/structure.yaml` under `/opt/autoscribe/publish/configuration/current` | Both hosts select `a60dc82532127cc1dfa7db0a920ce49d75bc424b` from the `publishing-config` branch. Publish and Post use the current publishing configuration reader. Publishing Manager operates against the publishing configuration lineage. | `Working/Publishing`, publishing editors. | Preserve document mappings, publishing approval and server-owned target selection. Validate complete profiles and cross-family references, including Post’s `Online/authoring.json` lookup. Existing branch and release are recovery references. |
| Monty and Typst under `/opt/autoscribe/publish/current/typst/destination-guide` | Publish/Monty runtime. Installed Biznet and NUC families diverge. This directory contains Python plus editable includes/layouts. | Editable assets under `Working/Publishing`. Code and enforcement remain in the Publish repository. | Extract include closure, restrict filesystem and executable capabilities, preserve fonts as a host binding. Roll back with exact Publish release and resource pointer. |
| Hugo layouts, partials, settings and static assets under `/opt/autoscribe/post/current/site`; website rules in `website-policy.json` | Post site/review paths and Workbench Website Manager. Installed Biznet and NUC site families diverge. Website policy file matched. | `Working/Websites`, website editors. | Split authoring values from writer allowlists. Validate site policy and includes with a credential-free render boundary. Preserve durable site records and deployment receipts. Retain both site baselines. |
| Workbench prompts, routes, plan-manager config and provider config within each Workbench release | Workbench server, Plan Manager and provider setup read installed files. `plan-manager.json` diverges between hosts. | Editable inputs under `Working/Workbench`. Privileged capability routing remains Git-owned and machine-local bindings stay protected. | Validate plan and model selections through existing registered operations. Preserve divergent edits until compared against effective settings. Recover each exact Workbench release. |
| Generic templates, resource registry, Pandoc defaults and Obsidian profiles under the deployed Templates and Extensions releases | Installed versioned release lookup. Verify individual consumers and executable Lua/filters before splitting. The standalone Templates release label is the same on both hosts; installed family digests differed. | Editable items under `Working/Templates`. Keep registered extensions, executable filters and enforcement in Git. | Validate profiles, include closure and rendering boundaries. Retain the separate installed copies until reconciled. |
| Obsidian authoring config and discovery settings | NUC `~/.config/obsidian-vault/config/authoring.yaml`, applicable per-vault paths and discovery defaults. Local pre-connection and vault authoring behavior need independent classification. | Shared rules under `Working/Authoring`; vault content and machine bindings stay in place. | Validate authored types, raw frontmatter preservation and slug agreement. Keep authoring vaults intact. |
| Service settings, endpoint selection, permissions and retention | `/opt/autoscribe/deployment.json`, service policy TOML, `~/.config/autoscribe/servers.json`, unit and environment overrides. The current NUC client selection is `local`. | Protected bootstrap for locators and identity. Move shared business settings after separating them from privilege-bearing values. | Preserve writer controls and configured assignment history. Keep the current selection until compatible endpoints have been deployed. Biznet becomes the initial default for the new handoff. |
| Posted packages, results, receipts and ledger | Existing posting roots, durable `Data` families above, server-local intake and receipt projections. | New jobs in `/Data/Jobs` through authenticated operations. Preserve existing human delivery locations and historic job references. | Verify each package and its entitlement asynchronously. Never submit an archived package merely because it exists. |

### Fingerprints

Fingerprints cover the observed family, including possible executable files in mixed families. Each digest is SHA-256 over the lexically sorted relative filenames followed by a NUL and their raw 32-byte SHA-256 digests. Tests, dependency directories, Git metadata, symlinks and Python caches were omitted.

| Family | NUC | Biznet |
| --- | --- | --- |
| Control snapshot | `0692d0a079c65d10d697ea27905c0c7948c900810716a3ed818ae043da4f95d2` | Release revision from manifest only |
| Publishing Common | `43a52ba38397c97fb7679821423d98f6cdee92db479c3784f65b453a854e843f` | Same |
| Publishing Online | `3750e17ede29478976a327bb75b9dcae22ac7efa7ece9e3f6e83cdd69b0b57e7` | Same |
| Publishing Print | `37688b710c6f295a520f7c50b36a1056e1ae6191a4b23126c1df2a2c94ce701b` | Same |
| Publishing structure | `23a4eefb5e05801390c6846dcf2b5a429ce8e51bb7a9d0527245f09eec073b9f` | Same |
| Monty and Typst family | `2cb4780f6b3066442b272811116ef9c508c90c8ec9877624ac217a983f4c3a0b` | `080e7254e2a48f76033386c2b3bf03156442600fe3e94fae1e676f97b724459d` |
| Post site | `7f19f4f7f7efac89bc847d6667c7f2c7391abb3be8e62505cf39ceb2a8eba64f` | `ad07c06368f41de7ce7c8b2129c7bedeaf19f229911d71cff143fc096e6ba339` |
| Post website policy | `c6a31e895a0fd5d6ea770e573ab945c463b93663f624427ef2970d6a38cb47ee` | Same |
| Workbench instructions | `8ece4370bb0960c2ca086ea67b12b03dfd45ef1304768a0b6096fa5141c40ba5` | Same |
| Workbench routes | `44345a9b4140619b5f21d2ff751e970cf2170f6b04410965a9e07fa99ca14f83` | Same |
| Workbench OpenCode settings | `bd0d37da8b58819bdbdac17f93885b7d4c6b87d41ab3a05f0fc63378be1be9c0` | Same |
| Workbench plan manager | `94e6f44ce41d828086c4248e32b5ecd6e3261a266839f36324202ba2e9317689` | `50c42ce9631166a9fdf9afa600b6c6631dca265de82065aa0efecb7c3df2324a` |
| Templates | `1aab53b20742ba3bbd9b04243b4192ac325879057f57e828a56bf701dd084a06` | `bc76c5766aa31d4129bc4d07751b9911699ff9db854fc92254ce06dfd9274183` |
| Obsidian authoring settings | `16f8af6cbfe9192ee8ffb41acd5693fff3136b3b62b2ff667806e19f8653a10a` | NUC authoring role |

## Source and installed releases

All 18 repositories from the current autoscribe-client repository register were recovered through `git.py`. Installed references below are abbreviated. The active NUC release links were used where its installation-time manifest was stale.

| Component | GitHub main at inventory | NUC active or installed reference | Biznet active reference |
| --- | --- | --- | --- |
| autoscribe-client | `1e76535d3e5f` | `0.7.2+plans.1` in Python3.13Env. Installation-time manifest identifies `06dfcd7f2dda3` for the older client. | `9f58d25398f8` in engine manifest |
| biznet-client-common | `0481d8349f8f` | `0481d8349f8f` | Not inventoried as an end-user client |
| biznet-client | `1787f147fc49` | `1787f147fc49` | Not inventoried as an end-user client |
| post-client | `11f2ee5852f7` | `11f2ee5852f7` | Not inventoried as an end-user client |
| publish-client | `7583a3438c18` | `7583a3438c18` | Not inventoried as an end-user client |
| model-management-client | `150b80cb66dc` | `150b80cb66dc` | Not inventoried as an end-user client |
| autoscribe-server | `9c6e80136fac` | `9c6e80136fac` | `5da9df069c86` |
| autoscribe-services | `8c8e1f217c1e` | `8c8e1f217c1e` | `a2e7cf6ad4a7` |
| biznet-common | `06afd89ad33f` | Engine `06afd89ad33f`. Existing client environment has an earlier copy from `e1ce4103ca4a`. | Engine `832af64265b0` |
| biznet-agent | `3fd7d3d74068` | `3fd7d3d74068` | `2b217124b4f4` |
| autoscribe-control | `5e9423e4af2e` | `5e9423e4af2e` | `5e9423e4af2e` |
| autoscribe-pipeline | `9cd2f2c85768` | `9cd2f2c85768` in manifest | Pending |
| extensions | `c84b130f4df5` | `c84b130f4df5` | `c84b130f4df5` |
| templates | `5d3fce141e2e` | `5d3fce141e2e` | `1b7ae328c9e7` bundled and standalone `5d3fce141e2e` |
| post | `d490536514b9` | `d490536514b9` | `1e21b475631a2` |
| publish | `cb84efb86f30` | `cb84efb86f30` | `48903eab80c8` |
| documentation-index | `4b0feeaeced6` | `4b0feeaeced6` in manifest | Pending |
| obsidian | `831f30cb02da` | Authoring policy fingerprint captured | NUC authoring role |

## Dispatch and recovery

AutoScribe currently deposits the ID, digest, object location and metadata before a separate ID notification. Post sends the ID with the site and source object metadata. Publish sends the ID with archive location, digest and target through `submit-archive`, after a ledger binding. The shared client registry already supports one server and durable origin pins. Preserve those pins. Replace the submission operations with a single ID-only durable receipt on the selected host. Persist the package metadata in the posted package. Move worker checks, resource resolution and approval checks into processing with the same trust boundaries. Keep existing retrieval and diagnostic commands available on demand.

AutoScribe engine diagnostics use `asc:call:<call-id>`. The runtime default is 72 hours once retention has been scheduled, with a configurable override. Post stores job state under `post:v1:jeremyallan.com:job:<job-id>`. The source assigns a 30-day expiry on the existing completion path. Publish uses Redis for the public ID index and durable receipts for job truth. A unified failure-by-job operator lookup, retained Redis outage spool and a verified expiry policy still need implementation.

The Biznet ledger snapshot showed one cleaned AutoScribe job, one accepted intake row and one pending publication-ledger row. A read-only NUC AutoScribe snapshot showed zero job and intake rows, with no WAL or file change observed during the read. The NUC publication-ledger file was unavailable at the inspected path. The Post pending-list length was zero on both hosts. Reconcile all in-flight obligations against the original ledgers and authority pins before fencing or switching admissions.

Once caller and permission integration is complete, editors change one file under Working and request approval of the exact candidate revision. The promotion operation validates that complete set, records the approval subject and conditionally updates the pointer. Operators check the active revision against the approved candidate and inspect new job pins. Revert using the current pointer revision and the prior approved digest. Keep older revisions for pinned jobs. For software rollback, fence admissions and workers, reconcile uploaded and acknowledged IDs against local and external receipts, restore the compatible bindings, and reopen one intake route.

The NUC launcher changes were limited to executable symlink targets. The old same-name files remain under `/opt/autoscribe-client/.venv/bin` for recovery from a launcher problem. Restore only affected symlinks after reviewing which launcher failed. There was no production resource pointer to roll back at this checkpoint.

## Installation and access verification

- Verified the eleven NUC client launcher links, executable access and direct interpreter directives against `/home/jeremy/Python3.13Env/bin/python` (3.13.18). The desktop Workbench shortcut already resolves through the repointed public launcher.
- Built the Common wheel from commit `3433be8662b135cd941e17dba185af59385dfac3` with Python 3.13.18, setuptools 82.0.0 and the commit timestamp as `SOURCE_DATE_EPOCH`. Wheel SHA-256 was `2a5711f9a881cf8db0da51780ee9d1ccfd5bed2fe2cff3e0c4e23d6978d36e83`. Installed it into a disposable staging directory using the existing interpreter and confirmed both resource modules loaded from the staged package. Production service release bindings did not use the staged package.
- Inspected effective Workbench identities, local credential read privileges, synced Dropbox tree traversal, and Dropbox metadata access through the installed configurations on NUC and Biznet. The existing access model fails the required co-located role separation. Provisioning distinct credentials and proving their effective privileges remain prerequisites for using the new roots.
- Verification was limited to installation and access at the owner's request. No submissions, template renders, Dropbox writes, simulated failures, acceptance tests or production cutover were performed.

## Role isolation continuation

| Host | Dedicated role | Observed UID | Verified privileges |
| --- | --- | --- | --- |
| NUC | `autoscribe-client` | 999 | No direct read or write access to the existing Dropbox credential files. No read, write or traverse access to the existing sync root. |
| NUC | `autoscribe-agent` | 998 | Same direct and sync-path restrictions as the client. |
| NUC | `autoscribe-pipeline` | 997 | No direct access to the operator Dropbox files. A transient systemd credential allowed an authenticated metadata read of `/Data/Operations`. |
| Biznet | `autoscribe-agent` | 997 | No direct read or write access to the operator credential files. No local Dropbox sync path exists at the inspected location. |
| Biznet | `autoscribe-pipeline` | 996 | No direct access to the operator credential files. A transient systemd credential allowed an authenticated metadata read of `/Data/Operations`. |

The NUC operator authenticated in a terminal and executed the same provisioning
and verification scripts used for the Biznet candidate roles. Both candidates
returned Dropbox HTTP 409 for metadata on the proposed roots. This does not
establish the final cross-tree privileges, since those roots and their live scoped
operations are pending. The NUC's existing operator and server rclone files carry
the same access token. The existing Workbench service on each host executes as
`jeremy`. The Python launchers still run under whichever OS user invokes them.

Permanently route the Workbench specialist calls through narrowly scoped
operations before changing its service identity. Website and Publishing Manager
currently launch their production helpers from the same process that handles
operator approvals. Their approval handlers check UID 1000. Plan Manager also
uses the operator's user systemd session for privileged work. Moving the whole
service to `autoscribe-agent` would break current approvals and launcher bindings.
Keep approval authentication in the trusted operator or pipeline path while the
agent runs with its dedicated UID. Leave the existing writer restrictions in force.

The job courier stages the client storage boundary under `autoscribe-pipeline`.
Its Unix socket is restricted to the client account and the service compares the
peer UID against that account independently. The client can post a single
immutable package or fetch a result under the configured client partition. No
route exposes approvals, receipts, arbitrary paths or Resources. The service
reports ready when it has the socket. Credential reads occur during storage
operations. Upload and result-read failures are logged on the courier host.

Courier source commit is `cc81a17dac864ec6caec91145468e5a54cb8890b` in
biznet-common. The NUC installer stages the checked Python archive and systemd
units, checks the socket permissions and starts only the courier. Once the
courier is ready, the installer provisions a pipeline-only credential at
`/etc/autoscribe-job-courier.conf` and checks its local access separately. It does not
enable the socket across boot, migrate an existing application route or create
a Dropbox root. Archive SHA-256 is
`32168000f9fd099c21a3b33bd3967b1676cd2df3d5daa71c58c1ca71246ea38d`.

The first NUC installation verified socket ownership and role access before
rolling back on a credential startup failure. The NUC's systemd 249 sets up
credentials for the main service command, after running start-pre commands. The
current service separates readiness from credential loading altogether.
The production execution-server handoff needs the same separation. Its
acknowledgement follows the durable local ID receipt, and any later credential
or input failures belong to the selected server's background processing.

The final NUC installation succeeded. The running courier used UID and GID
997, both units reported active, and the socket remained disabled for boot.
The installed Python archive and unit digests matched the bundle. Live access
checks allowed the dedicated client on the socket, denied the agent on the
socket, and allowed only the pipeline role to read the new mode-0400 credential.
The installer reported the courier ready before checking credential access.
No job, acceptance test or Dropbox write was run. The existing Workbench service
and client submission paths still require integration with the dedicated roles.

## AutoScribe ID-only source integration

The staged AutoScribe endpoint accepts `asc client handoff UUID` under the
dedicated pipeline UID. It records the canonical UUID and local authority in
the runtime ledger before acknowledging. The acknowledgement path has no
Dropbox credential, package, control catalogue, Redis or worker dependency.
Repeated handoff of the same UUID returns the same acknowledgement.

The staged `asc handoff-worker` drains a bounded batch from the local receipt
table. It uses the existing package manifest format and raw frontmatter and
slug validation. It reuses the existing execution claim and publishes a
retained, digest-checked response into the client's Jobs partition. A run
found in progress after interruption is flagged for reconciliation. The
worker does not replay it automatically. Intake failures are retained in the
local ledger first and mirrored to `asc:intake-failure:<UUID>` with a 30-day
expiry when Redis is reachable. `asc client handoff-status UUID` reads the
selected host's local receipt and safe diagnostics on demand.

The client transport uses the restricted NUC courier to upload the package
before sending the ID. It pins the selected server in the existing registry,
validates the ID and server in the bounded reply, and reports receipt separately
from processing. It makes no post-acknowledgement status request. Earlier
selection and duplicate checks still use the current catalogue and submission
inventory. The source enables the new client operation only for a registry
entry with `handoff` set to `id-only.v1`. Server binding requires an enabled
`id_handoff` policy and a fixed principal matching the client partition.

Keep those bindings disabled until the selected servers have authenticated
routes into the pipeline-only receipt command and a local scheduler for the
drain. The pipeline account needs protected access to the runtime, ledger and
provider dependencies. The source work here covers AutoScribe. Post and Publish
still need their corresponding authenticated ID operations, compatibility
handling for existing assignments, and use of the common resource resolver.
The Workbench operator approval boundary and the client authoring and Git
privileges also need separate bindings before production role activation.

Staged source references are autoscribe-server `ae108297fd31841f8f82521862b232c2333154eb`,
biznet-client-common `d1fda235b50780230d84aa2e82f7b309b3fd798a`, and
autoscribe-client `f019ab0b80f0cce7b17c53d7ea1769b2bc01ea4a`. The server
entry point and handoff modules loaded from the staging checkout. The
client wheels installed and imported in disposable staging through the
existing Python 3.13.18 interpreter. No job, acknowledgement, render or
Dropbox write was run as a verification step.

## Owner-only roots

The owner authorized two private folders in the personal Dropbox namespace.
The path mapping in earlier sections was proposed and is superseded by this
table. Dropbox metadata through the Biznet pipeline credential confirmed both
paths are readable, with neither direct nor inherited folder sharing. The
Dropbox connector listed zero direct shared links for each folder.

| Dropbox path | File ID | Binding |
| --- | --- | --- |
| `/Resources` | `id:uBS0zO-mMQUAAAAAAAvl9w` | Owner-only Working, Revisions and Activation root |
| `/Jobs` | `id:uBS0zO-mMQUAAAAAAAvl-A` | Owner-only shared job tree accessed via the trusted pipeline |
| `/Data` | `id:uBS0zO-mMQUAAAAAAAvciQ` | Legacy records and project-specific folders |

The native Dropbox API reports that `/Data` has no direct or inherited folder
sharing. The connector listed zero direct links on `/Data`. No grant on
`/Data` needed removal. Existing project-level grants were preserved.

Common commit `5af6d0369ce5f58738396322709e0ca1f5228946` contains the confirmed
paths. The NUC operator installed the new courier and both the service and socket
reported active. Its installed Python archive digest is
`35ceb5bb2cefe79901103053a7033403bf6999bd6c00366b7e3f62f2dac4d568`.
Credential access and installation were checked without submitting a job. The
existing application submission commands still require migration to the courier.

The pipeline seeded `/Resources/Working/Publishing` with 46 files from
the pinned publishing revision `a60dc82532127cc1dfa7db0a920ce49d75bc424b`.
These are the manifest-listed YAML, JSON, TOML, Markdown and Typst files in
the Common, Online, Print and config families. Executable Python, other files
outside those families and the prior operational manifests were excluded.
Each copied file passed its source hash check and Dropbox read-back. All 46
files were created without replacing any working files. The pipeline also
created `/Resources/Working/Workbench/instructions.md` from the identical
installed copies on both hosts, with SHA-256
`31dffe7a92026ac6802838ab05e98d75ba6faaf3b76c9c58d1a320e5d47e016b`.
No active revision was published. Complete the other resource families,
resolve divergent effective copies and connect the full validator before
promoting an active revision.

Rollback of the standalone courier is to stop
`autoscribe-job-courier.service` and `autoscribe-job-courier.socket`. The
existing client and server bindings do not use that socket. Rollback of later
production routing must reconcile the original and new intake stores first.
