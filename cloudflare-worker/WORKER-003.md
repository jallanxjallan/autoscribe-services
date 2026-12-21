# WORKER-003 review candidate

Local continuation of WORKER-002 (`618f932b571bd5ed50d70be3f1c38aed0277ba98`).
Earlier branches remain intact. Both deployment environments disable routing;
`AUTOSCRIBE_DISPATCH_ENABLED` and `AUTOSCRIBE_RESPONSE_ENABLED` are
`false`. No bindings, credentials, endpoints, vaults, Redis data, or Git job
tags were changed.

The protocol pins remain the [Dispatch contract](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/dispatch-worker.md)
and [Retrieve contract](https://github.com/jallanxjallan/autoscribe-client/blob/7439cf9fb78cba2cec85f9b82cd54ce4aa389c60/docs/contracts/retrieve-worker.md)
at `7439cf9fb78cba2cec85f9b82cd54ce4aa389c60`. The actual pinned Python
reader had a mismatch: the Dispatch manifest omits `job_id`, but the
Retrieve validator tried to read it there. The separate local client
correction `a6e0704a5c704a8b4f4bcce368cd8b1fd474b121` checks the response job ID
against the UUID obtained from the `in-flight/<job-id>` tag. The Dispatch
manifest, package digest, and either wire contract are unchanged. The
installed client remains untouched.

## What changed

- [Pipeline return v1](PIPELINE-RETURN-v1.md) defines the one-way assigned
  server route, exact NDJSON records, safe failures, reproducible digests
  and synthetic examples. An existing runtime ID must agree with the
  return. The server assignment and exclusive D1 claim stop competing
  writers. Clean EOF is required even for a one-record failure.
- `src/returns.mjs`, `src/spool.mjs`, and `src/storage.mjs` stage and verify
  the return. Staging stores individual normalized frames under
  `forensic/<job-id>/return-stage/<claim>/`. It retains frame byte counts
  and digests in memory, streams the aggregate digest, and opens each frame
  independently when creating the two immutable final copies. The Worker
  never collects the whole response body in memory or D1.
- `src/discovery.mjs`, `src/delivery.mjs`, and `src/index.mjs` implement
  collection, fetch, and delivery notices. Collection uses the pinned D1
  projection watermark and exact requested identities. A logged response
  with missing or mismatched protected storage reports `unavailable`.
  If delivery/discard occurs after the snapshot, collection can still report
  its earlier ready state and fetch checks the current state. Fetch returns
  the exact five identity fields in both transfer bookends.
- `0004_pipeline_return.sql` adds one return-attempt claim per job. Its
  guard and triggers tie the verified attempt to response insertion.
  The response insert and existing triggers publish the ordered file
  metadata, ready state, public projection and events in the same D1
  statement. Existing WORKER-002 data is preserved. Operator inspection
  now shows return claims and interruption state.

## Operator recovery and retention

Start with `GET /operator/jobs/<job-id>`. A released job without a return
claim or runtime reference is a missing return. A job with a runtime binding
but without published output can still have run on Biznet. Keep its native
runtime reference private and use the existing server inspection process.
Reverse lookup by Worker job UUID and verified 30-day retention of linked
runtime evidence remain server prerequisites.

Compare `.../objects/forensic` and `.../objects/pending` with inspection.
Staging and final keys are deterministic and never overwritten. A stranded
forensic copy, stranded pending copy, and a fully published result are
different states. If either copy fails or D1 publication fails, the job
does not become ready. An unindexed pending copy remains protected. Ordinary
cleanup cannot authorize deleting it, and ordinary close cannot abandon a
return once final copying might have begun. Preserve it for authorized
manual review, verify the key, checksums, disposition and alternatives,
and ensure the writer is stopped. There is no automated republish,
reassignment, deletion, or replay of stranded pending copies.

To remove only the forensic staging frames of an interrupted, published,
failed, or otherwise disposed attempt, an operator with the cleanup grant
can send one LF-terminated `{"type":"cleanup-staging"}` to
`POST /operator/jobs/<job-id>/cleanup-staging`. The operation deletes at most
128 frame objects per invocation and reports whether more remain. It never
deletes the final forensic or pending object. For a claim still marked
receiving or verified, investigate the writer and repository evidence first.
A lost request can leave that phase durable. The 30-day forensic lifecycle
also covers staging.

A successful or interrupted download does not count as delivery. At day 45
the forensic response may be gone while the protected pending copy remains
collectible. A matching, complete delivery notice commits disposition before
cleanup. If cleanup fails, inspection shows the leftover copy and a
cleanup issue where that event could be recorded. A duplicate notice
does not retry cleanup. A matching acknowledgement after cleanup remains
harmless, and an explicit discard cannot race past a committed delivery.
Use the existing operator cleanup after verifying disposition. The
30-day forensic deadline does not restart and the 90-day terminal history
policy is unchanged.

## Offline verification and counts

Run `node offline/check.mjs` here. The harness creates isolated SQLite
databases, models conditional R2 and simulated disconnects, and intercepts
the notification fetch. It calls the real client discovery, collection,
manifest/digest validation and fetch readers from the local corrected
checkout. `AUTOSCRIBE_PINNED_CLIENT` can point to another checkout at the same
correction revision. The harness verifies the parent pin and expects a
clean checkout. A valid response is accepted and a checksummed response for
a different in-flight UUID is rejected.

The fixtures cover fresh migrations and upgrade from 002 with prior indexed
evidence; handshake, sealed input and assigned read; success and failure
with or without a runtime ID; cross-server and conflicting bindings;
competing return/failure; malformed UTF-8, slugs, lengths and digests;
interruption before EOF, during staging, each copy and D1 publication;
interrupted fetch, cleanup and delivery notice; duplicate notices and a
discard race; forensic expiry with a collectible pending copy; bound cursors
and changes between pages. Unicode and CRLF are preserved, with the
inherited line and transfer boundary checks and a streamed result over
6 MiB. No live endpoint participated.

| Invocation | D1 calls | SQL statements | R2 PUT | R2 GET | R2 HEAD | R2 delete calls | External fetch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Upload, 1 file | 7 | 9 | 3 | 1 | 0 | 0 | 1 |
| Upload, 22 files | 8 | 30 | 24 | 22 | 0 | 0 | 1 |
| Publish, 1 file | 6 | 6 | 5 | 6 | 2 | 1 | 0 |
| Publish, 22 files | 6 | 6 | 26 | 48 | 2 | 1 | 0 |
| Runtime failure, with ID / before allocation | 5 / 3 | 5 / 3 | 0 | 0 | 0 | 0 | 0 |
| Discovery, first page | 2 | 2 | 0 | 0 | 0 | 0 | 0 |
| Collection, 1 ready job | 2 | 2 | 0 | 0 | 1 | 0 | 0 |
| Fetch, either file count | 3 | 3 | 0 | 1 | 0 | 0 | 0 |
| Delivery notice with cleanup | 4 | 5 | 0 | 0 | 0 | 1 | 0 |

Successful publication PUTs include staging plus the two final copies.
The 22-file upload still totals 46 R2 calls and one simulated notification.
A single upload can still cross the modeled 1,000 internal-call allowance
at 481 files. That accepted limitation is unchanged. Return cost also grows
with frame count: a successful publication with one staging deletion batch
uses `3N+11` R2 calls for `N` files, before six D1 calls. As a planning
estimate this alone can cross 1,000 internal calls at 328 files, independently
of the upload shape. No artificial file cap is added, and no large file-count
batch is qualified for deployment. CPU, heap peak, actual binding limits,
R2 conditional semantics, cancellation and post-disconnect lifetime all
remain unverified on Cloudflare.

## Rollback

Keep both route flags false. A source rollback to WORKER-002 must keep the
same D1 and R2 bindings, all four numbered migrations, each return claim,
and published and unindexed evidence. Do not down-migrate, replay return
claims, or remove pending data. If a prior version cannot interpret a state,
leave clients disabled and use the current read-only operator inspection
until the recorded condition has been reconciled.
