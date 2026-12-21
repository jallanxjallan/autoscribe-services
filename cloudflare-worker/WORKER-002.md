# WORKER-002 review candidate

Base `e7f78efab9ab9e94288ab3956a8531d220ee61bf` on `cloudflare-worker-001`.
[Dispatch](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/dispatch-worker.md)
and [Retrieve](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/retrieve-worker.md)
are pinned to client revision `7439cf9fb78cba2cec85f9b82cd54ce4aa389c60`.

This extends the [001 runbook](README.md). WORKER-003 still owns pipeline
returns, response collection, response fetch, and delivery notices. Those
client endpoints remain unavailable. Both environments leave
`AUTOSCRIBE_DISPATCH_ENABLED="false"`, Workers.dev and preview URLs disabled,
and no deployment routes configured. No production resources were changed.

## Routes and configuration

The Worker implements the pinned `GET /plans`, `POST /jobs/handshake`,
`POST /jobs`, `POST /jobs/status`, `POST /jobs/acceptances`, and
`POST /jobs/lookup` routes. GET Plans negotiates the existing
`autoscribe.plan-index.v1` JSON response for the Plans CLI and the
`plan` / `page_end` NDJSON representation for Dispatch. Client controls use
a single LF-terminated NDJSON frame. Upload frames are parsed across arbitrary
chunks with the 8 MiB line and 64 MiB transfer limits. Control and response
pages are bounded at 4 MiB. Exact decoded UTF-8 bytes are used for body checks
and canonical JSON for the package digest. Raw R2 objects retain the original
NDJSON frames. Errors are safe NDJSON.

The actual Worker catalogue is the D1 `dispatch_catalogue` table in migration
003. Seed it in a later authorized rollout from an approved revision of the
[Control catalogue](https://github.com/jallanxjallan/autoscribe-control).
Use the current exported plan ID and display label and the explicitly
approved permanent plan slug for each authorized project. Record the exact
Control revision in `control_revision`. Do not derive slugs from labels or
load an unreviewed server catalogue at request time. The source candidate
seeds no entries. An empty deployment reports unavailable and denies
reservation for an unprovisioned plan. Plans authenticates using its existing
bearer token; the catalogue is the union of exact project/origin reserve
grants on that token. Conflicting definitions of one slug fail closed.

Add these secrets separately for each environment during authorized review:

- `AUTOSCRIBE_CURSOR_KEY` is an independent high-entropy secret of at least
  32 characters. It signs opaque five-minute cursors bound to actor, role,
  authorized projects, origin, requested IDs, operation, and a state watermark.
  Rotate it independently of client tokens. Rotation invalidates open cursors.
- `AUTOSCRIBE_NOTIFICATION_TARGETS` maps each project to its approved HTTPS
  URL and independent server ingress token. The optional `server` defaults to
  `biznet` and must be present in the existing `AUTOSCRIBE_SERVER_IDS` secret.
  Use a project-specific entry, without wildcards or redirects. Store the
  token only in a Worker secret and the approved server listener's
  credential configuration. It is separate from the inbound pipeline token.

```json
{"<project>":{"server":"biznet","url":"<approved HTTPS server ingress>","token":"<server ingress bearer token>"}}
```

Status and discovery perform no downstream calls. Migration 003 stores an
append-only client-visible state projection with an immutable identity row.
A keyset cursor reads state at its original watermark, including explicit
unknown outcomes and visible orphan jobs. A later job creation, update or
deletion cannot change that snapshot. Housekeeping prunes deleted projections
only after all older five-minute cursors are expired, with one extra minute
of margin. Metadata is copied once per identity and status versions carry
only state fields. Read-only queries have no access to raw prompts, R2 keys,
or runtime IDs. Data or query failures return an error, never an empty result.

## Input and notification

An authenticated manifest first loads and authorizes its immutable D1 binding.
A single conditional update claims that job for its first valid upload
attempt. Each valid frame goes immediately to its deterministic create-only
R2 key. The R2 API verifies the supplied SHA-256 and returns object key, length
and the stored checksum; successful PUT metadata replaces a separate HEAD.
Only small index rows are grouped into transactional D1 batches of 16
statements. Each statement matches the exclusive claim, open stage and
disposition, and the existing triggers enforce ordinal, slug and byte
constraints. Each affected-row count must be exactly one. R2 writes and D1
statements cannot share a transaction. Disposition can therefore leave
unindexed R2 evidence from a formerly authorized upload, but it cannot publish
new index rows or a release after the disposition.

After clean EOF, flush the last index group and independently verify ordinal
coverage, object references, exact slug set, total wire bytes and the
canonical package digest. In canonical slug order, reread each body and
verify the stored frame against D1 before streaming its decoded text through
the canonical digest. Verify the manifest and end frame against the PUT
checksums already obtained on this same exclusive invocation. The seal and
trusted server assignment are committed together. No partial input may be
released.

A separate unique D1 row claims the one outbound notification attempt. Its
initial outcome is uncertain. The Worker sends one HTTPS POST, refuses
redirects and stops waiting for headers after three seconds. It neither reads
the response body nor waits for processing. A recorded HTTP status represents
headers received, including rejection. A transport failure is uncertain as to
server receipt. A crash or D1 failure after the claim leaves the uncertainty
visible. There is no retry, fallback destination, or reassignment.

### Server interface for AUTOSCRIBE-SERVER-001

The new trusted listener receives one LF-terminated NDJSON notification
under its server ingress bearer token:

```ndjson
{"type":"input_available","job_id":"<worker UUID>","project_id":"<project>","origin_id":"<origin>","source_commit_sha":"<commit>","package_sha256":"<digest>"}
```

The server authorizes its own listener before recording the notification and
uses the Worker UUID as its intake identity. It obtains each sealed record
with `GET /pipeline/jobs/<job-id>/input/<ordinal>`, starting with manifest
ordinal 0, using a pipeline bearer grant for the assigned server and
project. The terminal ordinal is file count plus one. Only that server can
read the sealed batch through this route. `Content-Type` is
`application/x-ndjson`. No server has direct storage credentials. The
notification contains no manuscript, Redis ID, or pretense of processing
acknowledgement. No existing HTTPS Biznet listener for this Worker contract
was established in 001; implementing it remains a server-order dependency.

### Disconnect and operator handling

Only the task started after clean EOF is attached to `ctx.waitUntil`.
Cloudflare may give it up to 30 seconds after disconnect. This cannot supply
missing bytes and cannot guarantee sealing or notification on the live edge.
If interrupted before EOF, the claim and any complete R2 records survive.
The index can lag by a partial metadata group; a failed group can also leave
up to a full group unindexed. Use the 001 inspection route and object listing
to compare indexed ordinals with deterministic R2 keys. A stored end frame
alone does not prove clean EOF, because extra bytes could follow it. An
`upload_issue` records a safe failure when the invocation could record one.
An absent issue field establishes neither success nor interruption. Inspect the D1
stage, assignment and notification claim. A sealed queued job without a claim
may have stopped before the notification; an existing unfinished claim is
uncertain. Leave both cases for manual investigation.
[Workers request lifetime and limits](https://developers.cloudflare.com/workers/platform/limits/)

The 001 R2 forensic/pending separation and D1 retention remain in force.
Prompt, model reply, intermediate or failure artifact retention is still
unverified on Biznet for 30 days. Allocation-time Worker UUID recording and
reverse lookup remain missing on reviewed server sources. The
[pipeline return addendum](PIPELINE-RETURN-v1.md) still governs the single
native runtime reference. The edge does not connect to Redis.

## Offline measurements and release gate

Run from this directory with Node 20 and the existing Python 3.13 environment:

```sh
node offline/check.mjs
```

The harness uses isolated SQLite, an in-memory conditional R2 binding, and a
fake outbound HTTPS fetch. It instruments binding calls and SQL statements
during the actual route functions. SQLite rows changed include triggers.
Returned rows are measured separately. They are not Cloudflare rows scanned,
index charges or billed rows. No live Cloudflare or Biznet requests run.

| Files | 001 estimated D1 / R2 | 002 observed D1 / R2 | SQL statements | SQLite changed rows | External fetch |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 9 / 9 | 7 / 4 | 9 | 20 | 1 |
| 21 | 49 / 69 | 8 / 44 | 29 | 80 | 1 |
| **22** | **51 / 72** | **8 / 46** | **30** | **83** | **1** |
| 23 | 53 / 75 | 8 / 48 | 31 | 86 | 1 |
| 180 short files | 367 / 546 | 18 / 362 | 188 | 557 | 1 |
| Two 2 MiB bodies | 11 / 12 | 7 / 6 | 10 | 23 | 1 |
| 480 short files | 967 / 1,446 | 37 / 962 | 488 | 1,457 | 1 |

With `N` bodies, expected complete-upload calls are
`6 + ceil((N+2)/16)` D1, `2N+2` R2, and one external fetch. The D1 count
includes job authorization, exclusive claim, index batches and trigger
events, independent index check, seal/assignment, and notification claim
and outcome. Handshake is separate: observed two D1 calls on success and
up to three for conflicts. Observed maxima for other paths were Plans 1
D1; status and discovery 2 D1 per first page; lookup 1 D1; pipeline input
2 D1 plus 1 R2; operator inspection 3 D1 plus 1 R2 for the seeded fixture.
A resumed snapshot page uses one D1 call. The tested invalid upload paths
used at most 5 D1 and 4 R2 calls and made no external fetch. Authenticated
routes such as list/lookup do not call Biznet. SQL and binding calls count
differently; batching saves binding calls rather than SQLite writes.
[Cloudflare D1 batch accounting](https://developers.cloudflare.com/d1/platform/limits/)
[D1 batch transaction semantics](https://developers.cloudflare.com/d1/worker-api/d1-database/)

**Remaining release blocker:** A contract-valid 481-file empty-body batch
hits the modeled 1,000 internal-binding limit at binding operation 1,001
(37 D1 + 964 R2). The separate external fetch count is one; the modeled
limit is reached at notification outcome bookkeeping after the durable
claim. The 480-file fixture used 999 internal calls and passed. Actual
platform CPU or memory can fail earlier, so neither fixture qualifies a
live limit. An approved remedy is required before enabling ingress.
One option for review is a verified object-store spool and a bounded
post-receipt verification design that preserves per-frame evidence and the
existing one-way contract. Any architecture change needs explicit approval
and measurement. This candidate does not add a file-count cap, split an
upload, lower a digest, or enable billing.

There are also legal byte shapes beyond other limits. A reservation of
90,000 short slugs fits the 4 MiB handshake and ordered manifest framing but
the canonical `slugs` array alone measures 2,070,001 bytes. D1 limits an
individual string and row to 2 MB, so a normalized reservation representation
is needed for that shape. Very large body strings can expand up to six times
when JSON escaped, independently of transfer size. The harness exercised a
full 8 MiB record and 64 MiB transfer boundary, rejecting the next byte. The
parser has to hold the current frame, decoded string and verification bytes;
the isolated heap peak, per-request 10 ms CPU budget, runtime cross-isolate
concurrency, D1 result/row and binding accounting, R2 create-only/checksum
semantics, TLS and Cloudflare disconnect behavior are still unmeasured live.
[Workers platform limits](https://developers.cloudflare.com/workers/platform/limits/)

The offline run checks fresh and 001-upgrade migrations, prior evidence
inspection, both plan formats, unknown jobs, orphan visibility and pagination
during state changes and deletion. It covers wrong origin and server,
competing reservations and uploads, interrupted and invalid frames, package
digest checks, metadata failure, object mismatch, disposition during upload
and one notification claim. In-memory and SQLite disconnection/failure
fixtures do not predict Cloudflare request lifetime.

## Rollback

Keep the dispatch feature flag false. If this candidate is eventually enabled,
disable entry routes first or roll back Worker source to the 001 revision
with unchanged D1 and R2 bindings. Migration 003 is additive; retain its
columns, version state and notification claims. Do not run a down migration,
delete forensic objects, or replay claimed jobs. Reconcile open or uncertain
jobs manually. If a later migration or secret rotation exists, preserve its
history and revoked credentials. No remote migration was run for this order.
