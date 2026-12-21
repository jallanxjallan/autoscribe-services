# AutoScribe pipeline return v1

This is the interface for AUTOSCRIBE-SERVER-001 and the Worker candidate.
Existing ASC exports for other consumers are unchanged.

Send one authenticated `POST /pipeline/jobs/<worker-job-uuid>/return` with
`Content-Type: application/x-ndjson`. Use the assigned server's bearer token.
The grant must match the job's project and its stored server and allow
`response` for success or `failure` for failure. A return with a runtime ID
also needs `runtime`. A Worker UUID is a locator and conveys no authority.
Only released queued or running jobs without an active return claim or
terminal disposition are eligible. The assigned server sends once and does
not wait for a receipt. There is no return handshake or protocol retry.

The Worker uses strict UTF-8 and requires one JSON object and exactly one
terminating LF per record. JSON-escape CR and LF in manuscript strings.
The 8 MiB limit includes LF and applies separately to every pipeline record,
including outer metadata. The normalized client transfer is at most 64 MiB,
including its first and last frames. The pipeline request has a separate
72 MiB upper bound (that transfer budget plus one 8 MiB outer metadata
allowance). Both limits are enforced. Control requests and collection
pages use the pinned 4 MiB limit.

## Success records, in order

1. `type: "pipeline_result"`, `job_id`, `project_id`, `origin_id`,
   `runtime_redis_id`, and `manifest`. The manifest contains exactly
   `job_id`, `project_id`, `source_commit_sha`, `plan`, `package_sha256`,
   `response_id`, `response_sha256`, and `files`. Each file contains
   `slug` and `body_sha256`, in the original sealed upload order.
2. One `body` record per manifest file, in order, containing exactly
   `type`, `response_id`, `slug`, `body`, `bytes`, and `body_sha256`.
   The length and SHA-256 cover decoded UTF-8 body bytes.
3. One `transfer_end` with exactly `type`, `job_id`, `project_id`,
   `origin_id`, `response_id`, `response_sha256`, and `count`.
   `count` equals the number of body records. Clean EOF is required.

Object key order is immaterial. Digests are lowercase hexadecimal SHA-256.
For `response_sha256`, canonically encode the other seven manifest fields
as compact recursively key-sorted UTF-8 JSON with non-ASCII characters
unescaped and no trailing newline, following the pinned client contract.
This digest is distinct from the checksum over the entire stored NDJSON
wire transfer. Runtime metadata is stripped from that client transfer.

Use the native ASC `call_id` as `runtime_redis_id`. Preserve the original
nonempty UTF-8 string without parsing, normalization, or numeric conversion.
The current bound is 512 UTF-8 bytes, pending Biznet confirmation. The Worker
accepts a matching prior binding. A mismatch or reuse by a different job on
the same server records a safe conflict without replacing the original.
A validated binding survives interrupted body transfer.

## Failure record

Send one LF-terminated `pipeline_failure` record containing `type`,
`job_id`, `project_id`, `origin_id`, `source_commit_sha`, `plan`,
`package_sha256`, and `failure_code`. Include `runtime_redis_id` if
allocated. Codes are `allocation_failed`, `execution_failed`,
`export_failed`, and `interrupted`. Allocation failure must omit the
ID. An ID is required if the job already has a runtime binding. No
additional records are allowed. A failure is recorded only after clean
EOF; a disconnected request is not a processing failure. A job cannot
publish both a result and a failure.

The diagnostic response is one NDJSON record. HTTP 202 indicates the
verified result or failure was recorded. HTTP 400 covers malformed
records, invalid identity, wrong membership or digest; 401 means bearer
authentication failed. HTTP 404 conceals missing jobs or wrong grants.
HTTP 409 covers a prior attempt, runtime binding conflict or stale state.
HTTP 413 covers size limits, 415 invalid media or content encoding, and
503 disabled routing or unavailable storage. Errors contain a safe
`error` code and no manuscript, credential or runtime identifier.

## Synthetic examples

Each example line is UTF-8 with a terminating LF, including the final
line. The success example's sealed input has one slug
`psg_0123456789ABCDEF` and the body `Draft\r\n` (decoded CRLF).
The processed body is `Édité 🧭\r\n`. Its `bytes` field counts UTF-8 bytes,
not characters.

```ndjson
{"job_id":"10000000-0000-4000-8000-000000000001","manifest":{"files":[{"body_sha256":"eb1299e5a888b5f6907f48870dd6594a11e702a853dfd89b2cd6f2b14bd17752","slug":"psg_0123456789ABCDEF"}],"job_id":"10000000-0000-4000-8000-000000000001","package_sha256":"4fcdb402a4e325a349a84061ea310b138b61be81e16ad81e8636ef5103e26ef4","plan":"edit","project_id":"book-demo","response_id":"result-demo-1","response_sha256":"0ea821aedb54688e33d09ba9177a8c123e0ff7fa2e970c7fdf24c32783c1ae0d","source_commit_sha":"1111111111111111111111111111111111111111"},"origin_id":"desktop-demo","project_id":"book-demo","runtime_redis_id":"call:opaque/demo-Ω","type":"pipeline_result"}
{"body":"Édité 🧭\r\n","body_sha256":"eb1299e5a888b5f6907f48870dd6594a11e702a853dfd89b2cd6f2b14bd17752","bytes":14,"response_id":"result-demo-1","slug":"psg_0123456789ABCDEF","type":"body"}
{"count":1,"job_id":"10000000-0000-4000-8000-000000000001","origin_id":"desktop-demo","project_id":"book-demo","response_id":"result-demo-1","response_sha256":"0ea821aedb54688e33d09ba9177a8c123e0ff7fa2e970c7fdf24c32783c1ae0d","type":"transfer_end"}
```

```ndjson
{"failure_code":"execution_failed","job_id":"10000000-0000-4000-8000-000000000002","origin_id":"desktop-demo","package_sha256":"4fcdb402a4e325a349a84061ea310b138b61be81e16ad81e8636ef5103e26ef4","plan":"edit","project_id":"book-demo","runtime_redis_id":"call:failed/demo","source_commit_sha":"1111111111111111111111111111111111111111","type":"pipeline_failure"}
```

```ndjson
{"failure_code":"allocation_failed","job_id":"10000000-0000-4000-8000-000000000003","origin_id":"desktop-demo","package_sha256":"4fcdb402a4e325a349a84061ea310b138b61be81e16ad81e8636ef5103e26ef4","plan":"edit","project_id":"book-demo","source_commit_sha":"1111111111111111111111111111111111111111","type":"pipeline_failure"}
```

Digest reproduction using the pinned canonical JSON convention:

```python
import hashlib, json
pack = lambda value: json.dumps(value, sort_keys=True, ensure_ascii=False,
                                 separators=(',', ':')).encode('utf-8')
sha = lambda data: hashlib.sha256(data).hexdigest()
slug = 'psg_0123456789ABCDEF'
key = dict(project_id='book-demo', source_commit_sha='1'*40, plan='edit', slugs=[slug])
original = dict(project_id=key['project_id'], source_commit_sha=key['source_commit_sha'],
                plan=key['plan'], submission_key=sha(pack(key)),
                files=[dict(slug=slug, body=slug+'.md')])
package_sha256 = sha(pack(dict(manifest=original, bodies={slug+'.md':'Draft\r\n'})))
body = 'Édité 🧭\r\n'.encode('utf-8')
manifest = dict(job_id='10000000-0000-4000-8000-000000000001', project_id='book-demo',
                source_commit_sha='1'*40, plan='edit', package_sha256=package_sha256,
                response_id='result-demo-1', files=[dict(slug=slug, body_sha256=sha(body))])
print(len(body), sha(body), package_sha256, sha(pack(manifest)), sep='\n')
```

## Disconnect and server handoff

Before EOF the Worker keeps individually verified forensic staging frames,
an exclusive claim, and any validated runtime binding. EOF, exact order and
terminal identity are prerequisites for publication. After EOF the bounded
copy and D1 task is attached to the request lifetime through `waitUntil`.
It can still be interrupted by the edge. The Worker makes both create-only
copies and verifies their checksums before making the response visible.
Neither interrupted copy nor an HTTP disconnect authorizes retry or failure
inference. Inspect the Worker attempt and object listings manually.

Keep prompts, raw provider replies, intermediate artifacts and failure
artifacts in the existing server runtime store. Never send them in return
frames. Put the Worker job UUID in existing ASC runtime metadata at
allocation and provide an authorized reverse lookup through the existing
server register. That lookup is still missing for loss of all return
events. The linked runtime evidence's 30-day retention and interrupted-run
policy are also unverified and remain AUTOSCRIBE-SERVER-001 prerequisites.
