# AutoScribe Cloudflare Worker infrastructure candidate

This page records the 001 baseline. See [WORKER-002](WORKER-002.md) for
ingestion and [WORKER-003](WORKER-003.md) for the current local pipeline
return and Retrieve candidate, offline results, and release blockers.

CLOUDFLARE-WORKER-001, revision 1. Source owner for this review is the registered
`autoscribe-services` repository, baseline `8c8e1f217c1e766037e0936744e6aa11b59806e0`.
There is no separately registered Worker repository. This candidate does not
change the canonical client or any deployed service.

Client contract baseline `7439cf9fb78cba2cec85f9b82cd54ce4aa389c60` was verified
against GitHub main and read alongside AUTOSCRIBE-NDJSON-001. Contract paths are
[Dispatch](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/dispatch-worker.md)
and [Retrieve](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/retrieve-worker.md).
The installed client release remains `06dfcd7f2dda36994d0a7e4415d1c29dd1c8a07c`,
which predates these contracts.

## What runs in this candidate

- `src/auth.mjs` verifies bearer tokens and matches exact operation and project
  grants with the origin or assigned server required by the role.
- `src/register.mjs` owns job reservation, assignment, runtime binding, failure
  records, delivery and explicit dispositions. `src/storage.mjs` owns verified,
  create-only R2 publications, input sealing, protected response copies and
  deletion after a recorded disposition.
- `src/index.mjs` exposes authenticated operator routes. `src/operator.mjs`
  reads bounded metadata and locates unindexed objects by job ID.
- `migrations/0001_job_register.sql` sets up the immutable job identity,
  ordered slug list, active locks, events and their indexes.
  `0002_evidence.sql` adds ordered input, response metadata and per-slug
  response state. Both are additive.
- `wrangler.toml` and `r2-lifecycle.json` describe disabled-by-default routing,
  distinct resource bindings and forensic-only expiration.
  [The pipeline return addendum](PIPELINE-RETURN-v1.md) covers the server reference.

No client or pipeline intake route is enabled. The exact handshake and
terminal validation are available as internal functions for WORKER-002.
That order also owns the framing reader, receive lifecycle, client catalogue,
status/discovery/lookup route integration and authorized server notification.
WORKER-003 owns export validation and spooling, response/pipeline return routes,
collection, fetch and one-way delivery notice intake. Response publication
in this order accepts an internal, already validated immutable spool.
AUTOSCRIBE-SERVER-001 owns server runtime linkage and lifecycle. Unfinished
client routes explicitly return NDJSON HTTP 501. No polling or automatic
processing or delivery retries are configured.

### Access matrix

| Role | Scope | Permitted operations |
| --- | --- | --- |
| Dispatch | Authorized project and originating client | Reserve, submit and inspect status through future routes |
| Retrieve | Authorized project and originating client | Discover/fetch processed results and report delivery through future routes |
| Assigned pipeline | Authorized project and the server assigned to the job | Read a sealed input and return processed output, failure codes and the runtime reference through future routes |
| Operator | Explicit project per grant | Inspect metadata; content, assignment, discard, close, cleanup and housekeeping each require a separate grant |

Lookup by ID loads the D1 job and checks a trusted grant. A path, caller
assertion, slug, runtime identifier or UUID on its own grants no access.
Origin and project are immutable. Dispatch and Retrieve grants match the
origin. Pipeline grants match the recorded server. A different server
cannot bind an identifier or write evidence for that job. The ordinary
client projection omits the server, runtime Redis identifier and R2 keys.

## Deployment review and bindings

Do not run the following provisioning steps during this source review.

1. Select the account and create a private **Standard** R2 bucket and D1
   database per environment. Disable public development URLs and public
   domains on both buckets. Leave S3 credentials with authorized infrastructure
   operators. Neither client nor pipeline receives object storage access.
2. Fill in the two `database_id` and `bucket_name` placeholders in
   `wrangler.toml`. The Worker bindings are `DB` and `EVIDENCE`. Validate the
   names and IDs for each environment before applying the numbered migrations.
   Keep routes disabled until explicit review and authorization. No Cron
   triggers, Cloudflare routes, or billing changes are part of this candidate.
3. Add Worker secrets `AUTOSCRIBE_PRINCIPALS` and `AUTOSCRIBE_SERVER_IDS`
   independently in each environment. The latter is a JSON array of stable
   approved server IDs for explicit operator assignment. The former is a
   bounded JSON array of records, as illustrated below. Never commit actual
   secrets or hashes. A token grant does not carry upstream API keys.
4. For each private bucket, use the scoped lifecycle rule in
   `r2-lifecycle.json`. Before importing, export existing rules and merge this
   rule if needed. The set operation replaces the full lifecycle configuration.
   Alternatively the reviewed equivalent is
   `wrangler r2 bucket lifecycle add <bucket> expire-forensic-after-30-days forensic/ --expire-days 30`.
   Verify that no rule expires `pending/` or has a bucket-wide expiration
   condition. Objects may be physically deleted after their scheduled date.
   [Cloudflare R2 lifecycle rules](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)

```json
[
  {"id":"operator-review","role":"operator","enabled":true,"token_sha256":"<64 lowercase hex digits>",
   "grants":[{"project":"sample-project","operations":["inspect"]}]},
  {"id":"client-a-dispatch","role":"dispatch","enabled":true,"token_sha256":"<different token digest>",
   "grants":[{"project":"sample-project","origin":"client-a","operations":["reserve","submit","status"]}]},
  {"id":"biznet-runtime","role":"pipeline","enabled":true,"token_sha256":"<different token digest>",
   "grants":[{"project":"sample-project","server":"biznet","operations":["input_read","runtime","response","failure"]}]}
]
```

Issue an independent, randomly generated 256-bit bearer token per principal
and environment. Store only its SHA-256 digest in the Worker secret; compare
digests using the platform constant-time comparison. Supply the bearer token
through the existing credential manager. To rotate, issue a new token with
the same principal ID and exact grants, overlap briefly, then remove the old
digest. To revoke, remove or disable that record and ensure the version
serving traffic uses the new secret. Do not reintroduce revoked credentials
during rollback. Keep the compact secret below the platform's environment
variable size limit. Grant discard, destructive metadata cleanup, and content
inspection only to explicitly authorized operator identities. The housekeeping
grant is also per project. The code does not log credentials, request frames
or model content, and config disables observability. Keep upstream logging
free of sensitive headers and bodies as well.

## Operator runbook

1. Read the Worker UUID from the vault tag `in-flight/<job-id>` or
   `responded/<job-id>`. Leave the tag untouched. Use your project-scoped
   operator credential with `GET /operator/jobs/<job-id>`. The response
   contains the original commit, stage, assigned server and runtime Redis
   ID when known. It reports expected and indexed input counts, expiry
   deadlines, missing or unverified evidence, response membership and
   append-only events. `?slot=<ordinal>&after=<event-sequence>` pages the
   independent record and event lists. R2 HEAD checks compare the recorded
   size and platform SHA-256 metadata; they are not a fresh read of the body.
2. Compare the indexed records with `GET /operator/jobs/<job-id>/objects/forensic`
   and `.../objects/pending`. Pass the returned cursor as `?cursor=...` for
   another bounded page. An object not in D1 is evidence of an interrupted
   publication or administrative drift. Examine its job and sequence before
   deciding how to reconcile it. An indexed object absent before its deadline
   is unavailable. An absent forensic object beyond its deadline is expired
   evidence, independently of the pending copy. An authorized storage
   operator can inspect unindexed evidence in R2 before taking explicit action.
3. Content access is separate. With the content grant, request one
   `.../content/input/<ordinal>` or `.../content/response/forensic` or
   `.../content/response/pending`. These responses stream one indexed
   artifact as an attachment. The candidate has no bulk content endpoint.
   Validate an obtained stream's SHA-256 against inspection metadata when
   a fresh digest check is required. Restrict access to an authorized
   terminal or evidence destination.
4. On the assigned server, use the existing authorized Redis/runtime access.
   For ASC load the native identifier with the release's
   `asc.models.call.Call.load` and existing authorized Redis client. Inspect
   the immutable source/plan snapshot, each `steps` request and result, final
   reference, receipt and failures. For the staged pipeline, use the native
   call reference to follow the documented `call:<id>:content`,
   `call:<id>:baggage`, `task:<id>:<ordinal>`,
   `result:<id>:<ordinal>:content`, `response:<id>:content` and
   `diagnostic:<id>:*` records using authorized server-side Redis inspection.
   Follow the recorded server artifact references. Never substitute the
   current manuscript or plan for missing historical evidence. Distinguish
   an absent or expired runtime record from an inaccessible server, a missing
   intermediate, and a complete processed response still in R2.
5. To discard a ready response, an operator with the separate discard grant
   sends `POST /operator/jobs/<id>/discard` with one NDJSON line containing
   `type: "discard"`, its exact `response_id`, `response_sha256` and an
   allowlisted `reason_code` (`operator_review`, `superseded`,
   `corrupt_result`, or `withdrawn`). D1 records actor, time and reason before
   any protected object can be removed. No free-text body content is retained.
   The later delivery route will use the same recorded-disposition boundary.
6. With the cleanup grant, send `{"type":"cleanup"}` to
   `POST /operator/jobs/<id>/cleanup` after delivery or discard. The protected
   copy is deleted, and D1 records its removal. If interrupted, inspect D1
   and R2 first. A deliberate repeat after confirming the terminal decision
   is safe. Unindexed pending objects require separate manual review and
   approved disposition, since there is no indexed response to discard.
   Use `{"type":"close"}` on `.../<id>/close` only after explicitly deciding
   to abandon a stale handshake/incomplete upload or close a failed job.
   This releases active slugs; ordinary expiry does not. The optional
   operator assignment operation is `{"type":"assign","server_id":"biznet"}`
   to `.../<id>/assign` for a sealed queued job. It is immutable and does
   not notify the server.
7. Bounded D1 housekeeping is a separate operator operation,
   `POST /operator/housekeeping` with
   `{"type":"housekeeping","project_id":"<project>"}`. It removes at most 25
   terminal jobs per invocation once at least 90 days have elapsed since
   disposition. Cascades remove historical evidence metadata and events.
   It skips a job with an undeleted pending reference and never deletes
   open jobs. Schedule nothing until reviewed. Send each operator control
   as one LF-terminated UTF-8 NDJSON record with the NDJSON content type.

R2 writes and D1 commits are separate. A verified object is written before
its indexed reference. Conditional, deterministic puts refuse overwrite.
Input order and reservation uniqueness are checked in D1. Release follows
verification of the complete frame set and canonical package digest.
Publishing a response verifies both R2 copies before recording availability.
An interruption between the R2 and D1 steps can leave an unindexed object.
The candidate retains it and never reconstructs, re-indexes, reassigns or
replays it automatically.

### Retention examples

- A response written on day 0 has two copies. At day 45 its forensic copy can
  be expired and its pending copy still has the exact processed response
  and verification metadata. A client fetch does not change the retention.
  After local writeback, a lost delivery notice leaves the pending copy
  protected even though the local tag says responded. A confirmed matching
  notice or explicit discard starts terminal retention and permits cleanup.
  Neither changes the original forensic deadline.
- A failed model run may have only a server runtime ID and a safe
  `execution_failed` event. Inspect that runtime. There is no processed
  response to fetch. It stays open until an operator decides its disposition.
- When the return is lost and no event bound a runtime ID, inspection shows
  `unknown` and the assigned server if recorded. Use that server's
  existing history to investigate. The required Worker-ID lookup at runtime
  creation is a later server change. Unknown does not mean the pipeline
  failed to run.

## Server retention gaps for AUTOSCRIBE-SERVER-001

Reviewed GitHub main source snapshots were `autoscribe-server`
`9c6e80136fac916b8209a312ddca98dc45689059`, `autoscribe-pipeline`
`9cd2f2c85768ef9f45e6aa2cf0e1adbde116a41f`, `biznet-common`
`06afd89ad33f65f5d59dc79861f23e33f51f4acf`, and the services baseline above.
This was source inspection only.

- ASC `app/asc/models/call.py`, `settings.py` and `ssh_jobs.py` retain the
  typed aggregate, prompt/result records and failure data with no TTL while
  pending. A fixed TTL normally starts at checksum-authorized cleanup.
  The default is 72 hours and the local execution bootstrap also selects
  259200 seconds. Cleanup removes other server-side package/artifact
  material independently. This does not establish 30 days from terminal
  execution for the aggregate and all linked filesystem artifacts.
- The staged pipeline uses `FORENSIC_TTL = 30 days`. Its `redis_runtime.py`,
  `executor.py`, `worker.py`, `exporter.py` and daemon diagnostic writes
  apply expiry at individual source, task, result, response, diagnostic,
  and receipt creation times. Long or interrupted runs can age out earlier
  links before 30 days after completion or failure. The native staged key
  family is separate from the current ASC aggregate.
- The services baseline describes AOF evidence historically. It does not
  establish the live eviction policy, persisted configuration, effective
  TTLs, backup durability, or every linked artifact's cleanup. The server
  order must verify maxmemory/eviction and persistence on each execution
  server, protect linked runtime evidence for 30 days after completion or
  failure, and define interrupted-run retention without replay. Prove that
  exact provider requests, raw replies, component records and filesystem
  failures remain inspectable. Verify allocation-time Worker UUID metadata
  and the authorized lost-return lookup. No Redis access or setting was
  changed here.

## Free-tier review and release gate

Cloudflare lists 10 ms CPU per free HTTP invocation, 128 MB per isolate,
50 front-door subrequests and a separate limit of 1,000 for internal
services. D1 Free permits 50 queries per invocation, a 2,000,000-byte row or
string, and 500 MB per database. These are independent constraints.
[Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
[D1 limits](https://developers.cloudflare.com/d1/platform/limits/)

For `N` body frames, the candidate would use `2N+7` D1 queries and
`3N+6` R2 operations for a straight-through WORKER-002 upload and seal.
Those are one D1 lookup and insert plus one R2 conditional PUT and one HEAD
per record, including manifest and terminal frames. Sealing adds three D1
queries and one R2 read or HEAD per record. The handshake is a separate
request with one D1 statement and trigger fan-out, excluding conflict
diagnostics. The R2 total is `N+2` Class A writes and `2N+4` Class B checks
and reads. A response adds two Class A writes, two Class B HEADs, and two
D1 queries for authorized publication of the already verified spool. It
does not count the future spool's staging cost. A metadata inspection page
uses five D1 statements and at most ten R2 HEADs.

| Upload shape | D1 queries | R2 calls | CPU and memory estimate |
| --- | ---: | ---: | --- |
| 5 files at roughly 20 KiB each | 17 | 21 | About 100 KiB decoded; bounded to one frame plus metadata. At an illustrative effective 50–200 MiB/s across three data passes, roughly 1.5–6 ms of data work before parser, auth or binding overhead. No Worker measurement. |
| Legal 64 MiB upload with 100 files | 207 | 306 | The same illustrative throughput yields about 1–4 seconds across three data passes; the free CPU budget cannot be assumed. One 8 MiB frame can involve tens of MiB of transient strings, bytes and hashing buffers. Concurrent requests share 128 MB; peak memory is unmeasured. |
| Record-heavy contract maximum | Much greater than 50 | Can exceed 1,000 | The protocol caps bytes and line sizes but has no independent file-count cap. Short bodies allow far more than 100 records. A declaration with approximately 87,000 canonical slugs already approaches D1's 2 MB string limit, before counting other row fields. |

This implementation crosses D1's free query cap at 22 body records, even
when reports are far below the byte ceiling. The byte maximum also needs
CPU and isolate-memory profiling. WORKER-002 must resolve this incompatibility
before enabling the ingress route. Do not silently cap client batches, split
the upload, enable paid resources, or change digest semantics. D1 daily
read/write limits, index fan-out and R2 operation counts also need a measured
workload budget. [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)

Standard R2 includes 10 GB-month, one million Class A, and ten million Class B
operations per month. At 100 KiB input and 100 KiB output, a newly available
job occupies about 300 KiB before overhead: input forensic, response forensic,
and response pending. For 1,000 such jobs with a full 30-day rolling set and
all responses pending, that is about 0.31 GB before overhead. Add each older
unacknowledged protected copy and each incomplete forensic upload separately.
For example, 200 unresolved 64 MiB pending copies occupy about 13.4 GB on
their own. The rolling forensic expiry does not put a bound on pending
storage. This is a usage estimate, not a billing guarantee.
[Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/)

## Rollback and verification

No infrastructure was provisioned. For a later deployed version, disable
ingress or restore the previous compatible Worker version with the same
bindings. Preserve both stores, migration history, R2 prefixes and secret
rotation decisions. Do not restore an older D1 snapshot or run a down
migration as a code rollback; either could erase newer dispositions. Keep the
forensic-only lifecycle rule and inspect open jobs before re-enabling routes.

Offline verification covers JavaScript syntax, NDJSON parsing and duplicate
keys, SQL migration integrity, atomic reservation and guarded disposition
with synthetic rows, and configuration parsing. It does not qualify D1
binding behavior, R2 conditional writes, Cloudflare latency or budgets,
live authorization, Redis availability, or end-to-end ingestion and retrieval.
