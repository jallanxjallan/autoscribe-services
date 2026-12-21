# AutoScribe pipeline return addendum v1

This addendum is for WORKER-003 and AUTOSCRIBE-SERVER-001. It adds only the
forensic field `runtime_redis_id` to job-level pipeline return metadata. It
does not change the client-facing response manifest, manuscript frames, or
response digest. Pipeline routes and runtime changes are outside this release.

The assigned server sends its existing opaque runtime identifier. The
canonical ASC implementation calls it the native `call_id`. Map that value
to `runtime_redis_id` at the Worker boundary. Leave the server's existing
return dialect intact for existing consumers. Forward the native value as
a string without deriving, parsing, or normalizing it. The Worker accepts
up to 512 UTF-8 bytes. Confirm that bound against the selected pipeline
before rollout. The job UUID names the Worker job, the runtime identifier
names a run on that server, and the response ID names an immutable output.

Attach the value once to the existing job-level success metadata, before
the manuscript frames. Put it in the existing failure record when a runtime
was allocated. An existing start or progress event that already has the
identifier may bind it earlier. Neither case adds a network round trip.
The examples below show only the outer pipeline metadata. The existing
success manifest and body frames follow the first record. Field names
apart from the addendum field are illustrative where the later pipeline
return dialect has yet to be established.

```ndjson
{"type":"manifest","job_id":"10000000-0000-4000-8000-000000000001","response_id":"result_example_01","runtime_redis_id":"call_example_native"}
{"type":"failure","job_id":"10000000-0000-4000-8000-000000000002","failure_code":"execution_failed","runtime_redis_id":"call_example_failed"}
{"type":"failure","job_id":"10000000-0000-4000-8000-000000000003","failure_code":"allocation_failed"}
```

Authenticate the request using the assigned server grant. Resolve server
identity from the grant and job assignment. When a request repeats the
same runtime binding, accept the binding idempotently. Record a safe
conflict event when the same job has a different identifier or when
the same server identifier is already bound to another job. Preserve
the first binding. If no start, progress, failure or success reaches the
Worker, the runtime reference remains unknown. A missing return is not
evidence that execution did not happen.

Keep prompts, raw provider replies, intermediate artifacts and failure
artifacts on the authorized server. Send only the existing processed
response and the reference or allowlisted failure code. Put the Worker job
UUID in existing runtime metadata at allocation. Add an authorized
Worker-job-to-runtime lookup within the existing server register for the
lost-return case. The reviewed sources do not yet offer that lookup for
the proposed Worker UUID. No second registry or Redis credentials at the
edge are needed.
