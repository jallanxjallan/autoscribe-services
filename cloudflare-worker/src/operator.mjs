import {check} from "./protocol.mjs";
import {jobFor} from "./register.mjs";
import {inputKey, objectMatches, responseKey} from "./storage.mjs";

export function offset(value) {
  const number = Number(value ?? 0);
  check((value === null || /^(0|[1-9][0-9]*)$/.test(value)) &&
    Number.isSafeInteger(number) && number >= 0, "invalid_cursor");
  return number;
}

async function evidence(env, key, size, digest, expires) {
  const object = await env.EVIDENCE.head(key);
  if (!object) return expires && expires <= new Date().toISOString() ? "expired" : "missing";
  return objectMatches(object, size, digest) ? "checksum_matches" : "unverified";
}

export async function inspect(env, actor, id, url) {
  const job = await jobFor(env, actor, "inspect", id);
  const start = offset(url.searchParams.get("slot"));
  const after = offset(url.searchParams.get("after"));
  const count = JSON.parse(job.slugs).length;
  const [inputRows, events, responses, members] = await env.DB.batch([
    env.DB.prepare(`WITH expected(ordinal,slug,kind) AS (
      SELECT 0,NULL,'manifest' UNION ALL
      SELECT ordinal+1,slug,'body' FROM job_slugs WHERE job_id=? UNION ALL SELECT ?,NULL,'transfer_end')
      SELECT e.ordinal,e.slug,e.kind,i.object_key,i.object_bytes,i.object_sha256,i.body_bytes,
      i.body_sha256,i.stored_at,i.expires_at FROM expected e LEFT JOIN input_records i
      ON i.job_id=? AND i.ordinal=e.ordinal WHERE e.ordinal>=? ORDER BY e.ordinal LIMIT 8`).bind(id,count+1,id,start),
    env.DB.prepare(`SELECT sequence,kind,actor,code,occurred_at FROM job_events
      WHERE job_id=? AND sequence>? ORDER BY sequence LIMIT 26`).bind(id,after),
    env.DB.prepare("SELECT * FROM responses WHERE job_id=?").bind(id),
    env.DB.prepare(`SELECT ordinal,slug,body_sha256 FROM response_members WHERE job_id=? AND ordinal>=?
      ORDER BY ordinal LIMIT 8`).bind(id,Math.max(0,start-1)),
  ]);
  const notification = await env.DB.prepare("SELECT server,attempted_at,outcome,http_status,finished_at FROM notifications WHERE job_id=?").bind(id).first();
  const returnAttempt = await env.DB.prepare(`SELECT claim,server,kind,phase,response_id,response_sha256,issue,started_at,copies_started_at
    FROM return_attempts WHERE job_id=?`).bind(id).first();
  const inputs = [];
  for (const row of inputRows.results) {
    const key = inputKey(id,row.ordinal);
    const state = row.object_key === null ? "not_indexed" : row.object_key !== key ? "invalid_reference" :
      await evidence(env,key,row.object_bytes,row.object_sha256,row.expires_at);
    inputs.push({...row, expected_key:key, evidence:state});
  }
  const response = responses.results[0] ?? null;
  if (response) {
    response.forensic_evidence = response.forensic_key === responseKey(id,"forensic") ?
      await evidence(env,response.forensic_key,response.object_bytes,response.object_sha256,response.forensic_expires_at) :
      "invalid_reference";
    response.pending_evidence = response.pending_removed_at ? "removed_after_disposition" :
      response.pending_key === responseKey(id,"pending") ?
      await evidence(env,response.pending_key,response.object_bytes,response.object_sha256,null) : "invalid_reference";
    delete response.files;
  }
  const eventPage = events.results.slice(0,25);
  const nextSlot = start + inputs.length;
  return {type:"inspection", job_id:id, project_id:job.project, origin_id:job.origin, source_commit_sha:job.commit_sha,
    plan:job.plan, submission_key:job.submission_key, package_sha256:job.package_sha256, reserved_at:job.created_at,
    state:job.stage, disposition:job.disposition, disposition_at:job.disposition_at,
    failure_code:job.failure_code, assigned_server:job.assigned_server, runtime_redis_id:job.runtime_redis_id,
    runtime_reference:job.runtime_redis_id === null ? "unknown" : "bound_server_evidence_unverified",
    history_eligible_at:job.disposition_at ? new Date(Date.parse(job.disposition_at)+90*86400000).toISOString() : null,
    upload_claimed:job.upload_claim !== null, upload_issue:job.upload_issue, notification, return_attempt:returnAttempt, input_expected:count+2, input_indexed:job.next_input, input_bytes:job.input_bytes, inputs, response,
    response_members:members.results, next_slot:nextSlot < count+2 ? nextSlot : null,
    events:eventPage, next_event:events.results.length > 25 ? eventPage.at(-1).sequence : null};
}

export async function listObjects(env, actor, id, copy, cursor) {
  await jobFor(env, actor, "inspect", id);
  check(copy === "forensic" || copy === "pending", "invalid_prefix");
  check(cursor === null || cursor.length <= 2048, "invalid_cursor");
  const page = await env.EVIDENCE.list({prefix:`${copy}/${id}/`, limit:16, cursor:cursor ?? undefined});
  const keys = JSON.stringify(page.objects.map(object => object.key));
  const {results} = await env.DB.prepare(`SELECT object_key AS key FROM input_records WHERE job_id=? AND
    object_key IN (SELECT value FROM json_each(?))
    UNION ALL SELECT CASE ? WHEN 'pending' THEN pending_key ELSE forensic_key END FROM responses WHERE job_id=?`)
    .bind(id,keys,copy,id).all();
  const indexed = new Set(results.map(row => row.key));
  return {type:"object_page",job_id:id,objects:page.objects.map(object => ({
    key:object.key,bytes:object.size,uploaded:object.uploaded.toISOString(),indexed:indexed.has(object.key),
  })),next_cursor:page.truncated ? page.cursor : null};
}
