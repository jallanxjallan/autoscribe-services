import {authorize} from "./auth.mjs";
import {canonical, check, encode, Fault, fields, ID, newJobId, SHA, sha256, SLUG, ULID, valid} from "./protocol.mjs";

const nowSQL = "strftime('%Y-%m-%dT%H:%M:%fZ','now')";
export const planPattern = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/;

export async function executionPlan(env, plan) {
  const route = await env.DB.prepare("SELECT plan_id,control_revision FROM dispatch_catalogue WHERE plan_id=?").bind(plan).first();
  check(route && route.plan_id === plan && valid(planPattern,plan), "worker_plan_not_authorized", 403);
  check(valid(/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/,route.control_revision), "catalogue_inconsistent", 503);
  return route;
}

export function scope(job) {
  return {ownerId: job.owner_id, server: job.assigned_server};
}

export async function jobFor(env, actor, operation, id) {
  check(valid(ULID, id), "job_not_found", 404);
  const job = await env.DB.prepare("SELECT * FROM jobs WHERE id=?").bind(id).first();
  if (!job) throw new Fault(404, "job_not_found");
  for (const candidate of Array.isArray(operation) ? operation : [operation]) {
    try {
      authorize(actor,candidate,scope(job));
      return job;
    } catch (error) {
      if (!(error instanceof Fault) || error.status !== 403) throw error;
    }
  }
  throw new Fault(404,"job_not_found");
}

export function manifest(job) {
  return {source_commit_sha: job.commit_sha, plan: job.plan,
    submission_key: job.submission_key, files: JSON.parse(job.slugs).map(slug => ({slug, body: slug + ".md"}))};
}

export async function reserve(env, actor, request) {
  const keys = ["type", "origin_id", "source_commit_sha", "plan", "slugs", "submission_key", "package_sha256"];
  const routes = request.record_plans;
  if (routes !== undefined) {
    keys.push("record_plans");
    check(Array.isArray(routes) && routes.length === request.slugs?.length &&
      routes[0] === request.plan && routes.every(p=>valid(planPattern,p)) &&
      new Set(routes).size > 1 && new Set(routes).size <= 128, "invalid_record_plans");
  }
  check(fields(request, keys) && request.type === "handshake" && valid(ID, request.origin_id) &&
    valid(/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/, request.source_commit_sha) &&
    valid(planPattern, request.plan) &&
    valid(SHA, request.submission_key) && valid(SHA, request.package_sha256) &&
    Array.isArray(request.slugs) && request.slugs.length > 0 && request.slugs.every(s => valid(SLUG, s)) &&
    new Set(request.slugs).size === request.slugs.length, "invalid_reservation");
  const {origin_id, source_commit_sha, plan, slugs, submission_key, package_sha256} = request;
  check(actor.ownerId, "owner_not_configured", 503);
  authorize(actor, "reserve", {ownerId: actor.ownerId});
  check(origin_id === actor.originId, "origin_not_authorized", 403);
  check(submission_key === await sha256(encode.encode(canonical({source_commit_sha, plan, slugs, ...(routes ? {record_plans:routes} : {})}))),
    "submission_key_mismatch");
  for (const slug of new Set(routes ?? [plan])) await executionPlan(env, slug);
  const id = newJobId();
  const ordered = canonical(slugs);
  try {
    // A single statement and its trigger reserve each slug or roll everything back.
    await env.DB.prepare(`INSERT INTO jobs(id,owner_id,origin,commit_sha,plan,slugs,submission_key,package_sha256,record_plans)
      VALUES(?,?,?,?,?,?,?,?,?)`).bind(id, actor.ownerId, origin_id, source_commit_sha, plan, ordered, submission_key, package_sha256, routes ? canonical(routes) : null).run();
  } catch (error) {
    const previous = await env.DB.prepare("SELECT id,package_sha256 FROM jobs WHERE owner_id=? AND submission_key=?")
      .bind(actor.ownerId, submission_key).first();
    if (previous) throw new Fault(409,
      previous.package_sha256 === package_sha256 ? "existing_reservation" : "submission_digest_conflict",
      {job_id:previous.id});
    const active = await env.DB.prepare(`SELECT 1 AS present FROM active_slugs
      WHERE owner_id=? AND slug IN (SELECT value FROM json_each(?)) LIMIT 1`).bind(actor.ownerId, ordered).first();
    if (active) throw new Fault(409, "slug_reserved");
    // The plan can be withdrawn between preflight and the insert trigger.
    await executionPlan(env, plan);
    throw error;
  }
  return {...request, job_id: id, state: "reserved", fresh: true};
}

export async function assign(env, actor, id, server) {
  await jobFor(env, actor, "assign", id);
  check(valid(ID, server) && configuredServer(env, server), "unknown_server");
  const row = await env.DB.prepare(`UPDATE jobs SET assigned_server=? WHERE id=? AND stage='queued'
    AND disposition IS NULL AND assigned_server IS NULL RETURNING id`).bind(server, id).first();
  check(row, "assignment_conflict", 409);
}

export function configuredServer(env, server) {
  try {
    const value = JSON.parse(env.AUTOSCRIBE_SERVER_IDS);
    return Array.isArray(value) && value.includes(server);
  } catch {
    return false;
  }
}

export async function bindRuntime(env, actor, id, runtime) {
  const job = await jobFor(env, actor, "runtime", id);
  check(runtime === undefined || typeof runtime === "string" && runtime.length > 0 &&
    runtime.isWellFormed() && encode.encode(runtime).length <= PAGE_RUNTIME, "invalid_runtime_id");
  if (runtime === undefined || job.runtime_redis_id === runtime) return;
  try {
    const changed = await env.DB.prepare(`UPDATE jobs SET runtime_redis_id=?,stage=CASE WHEN stage='queued' THEN 'running' ELSE stage END
      WHERE id=? AND assigned_server=? AND disposition IS NULL AND runtime_redis_id IS NULL AND stage IN ('queued','running','failed','ready')
      RETURNING id`).bind(runtime, id, job.assigned_server).first();
    if (changed) return;
  } catch (error) {
    const other = await env.DB.prepare("SELECT id FROM jobs WHERE assigned_server=? AND runtime_redis_id=?")
      .bind(job.assigned_server, runtime).first();
    if (!other || other.id === id) {
      if (other?.id === id) return;
      throw error;
    }
  }
  const current = await jobFor(env, actor, "runtime", id);
  if (current.runtime_redis_id === runtime) return;
  await env.DB.prepare("INSERT INTO job_events(job_id,kind,actor,code) VALUES(?,'binding_conflict',?,'runtime_binding_conflict')")
    .bind(id, actor.id).run();
  throw new Fault(409, "runtime_binding_conflict");
}
const PAGE_RUNTIME = 512;

export const failureCodes = new Set(["allocation_failed", "execution_failed", "runtime_data_unavailable", "export_failed", "interrupted"]);
const discardCodes = new Set(["operator_review", "superseded", "corrupt_result", "withdrawn"]);

export async function claimReturn(env, job, kind, output) {
  const claim = crypto.randomUUID();
  const row = await env.DB.prepare(`INSERT INTO return_attempts(job_id,claim,server,kind,response_id,response_sha256)
    SELECT id,?,assigned_server,?,?,? FROM jobs WHERE id=? AND assigned_server=? AND stage IN ('queued','running')
      AND disposition IS NULL ON CONFLICT(job_id) DO UPDATE SET
        claim=excluded.claim,phase='receiving',issue=NULL,started_at=${nowSQL}
      WHERE return_attempts.server=excluded.server AND return_attempts.kind='result'
        AND excluded.kind='result' AND return_attempts.phase='interrupted'
        AND return_attempts.issue='response_end_mismatch' AND return_attempts.copies_started_at IS NULL
        AND return_attempts.response_id=excluded.response_id
        AND return_attempts.response_sha256=excluded.response_sha256 RETURNING claim`)
    .bind(claim,kind,output?.response_id ?? null,output?.response_sha256 ?? null,job.id,job.assigned_server).first();
  check(row?.claim === claim,"return_already_claimed_or_ineligible",409);
  return claim;
}

export async function verifyReturn(env, job, claim) {
  const row = await env.DB.prepare(`UPDATE return_attempts SET phase='verified',copies_started_at=${nowSQL} WHERE job_id=? AND claim=?
    AND kind='result' AND phase='receiving' AND EXISTS(
      SELECT 1 FROM jobs WHERE id=? AND assigned_server=return_attempts.server AND disposition IS NULL
        AND stage IN ('queued','running')) RETURNING claim`).bind(job.id,claim,job.id).first();
  check(row?.claim === claim,"return_state_conflict",409);
}

export async function interruptReturn(env, job, claim, issue) {
  await env.DB.prepare(`UPDATE return_attempts SET phase='interrupted',issue=?
    WHERE job_id=? AND claim=? AND phase IN ('receiving','verified') RETURNING claim`).bind(issue,job.id,claim).first();
}

export async function recordFailure(env, job, claim, code) {
  const changed = await env.DB.prepare(`UPDATE jobs SET stage='failed',failure_code=? WHERE id=? AND assigned_server=?
    AND disposition IS NULL AND stage IN ('queued','running') AND (? <> 'allocation_failed' OR runtime_redis_id IS NULL)
    AND EXISTS(SELECT 1 FROM return_attempts WHERE job_id=jobs.id AND server=jobs.assigned_server AND kind='failure'
      AND phase='receiving' AND claim=?) RETURNING id`).bind(code,job.id,job.assigned_server,code,claim).first();
  check(changed?.id === job.id,"failure_state_conflict",409);
}

export async function markDelivery(env, actor, notice) {
  const job = await jobFor(env, actor, "deliver", notice.job_id);
  check(fields(notice, ["type","job_id","response_id","response_sha256"]) &&
    notice.type === "delivery_notice" &&
    valid(ID, notice.response_id) && valid(SHA, notice.response_sha256), "invalid_delivery");
  const changed = await env.DB.prepare(`UPDATE jobs SET disposition='delivered',disposition_at=${nowSQL},disposition_actor=?
    WHERE id=? AND stage='ready' AND disposition IS NULL AND EXISTS(SELECT 1 FROM responses
      WHERE job_id=jobs.id AND response_id=? AND response_sha256=?) RETURNING id`)
    .bind(actor.id, job.id, notice.response_id, notice.response_sha256).first();
  if (changed) return job;
  const prior = await env.DB.prepare(`SELECT j.disposition FROM jobs j JOIN responses r ON r.job_id=j.id
    WHERE j.id=? AND r.response_id=? AND r.response_sha256=?`).bind(job.id, notice.response_id, notice.response_sha256).first();
  check(prior?.disposition === "delivered", "delivery_conflict", 409);
  return null;
}

export async function discard(env, actor, id, response, digest, reason) {
  await jobFor(env, actor, "discard", id);
  check(valid(ID, response) && valid(SHA, digest) && discardCodes.has(reason), "invalid_discard");
  const row = await env.DB.prepare(`UPDATE jobs SET disposition='discarded',disposition_at=${nowSQL},
    disposition_actor=?,disposition_reason=? WHERE id=? AND stage='ready' AND disposition IS NULL AND EXISTS(
      SELECT 1 FROM responses WHERE job_id=jobs.id AND response_id=? AND response_sha256=?) RETURNING id`)
    .bind(actor.id, reason, id, response, digest).first();
  check(row, "discard_conflict", 409);
}

export async function closeStale(env, actor, id) {
  await jobFor(env, actor, "close", id);
  const row = await env.DB.prepare(`UPDATE jobs SET disposition=CASE WHEN stage='failed' THEN 'closed_failed' ELSE 'abandoned' END,
    disposition_at=${nowSQL},disposition_actor=?,disposition_reason='manual_disposition' WHERE id=?
    AND disposition IS NULL AND (stage IN ('handshake','incomplete','failed') OR
    (stage IN ('queued','running') AND EXISTS(SELECT 1 FROM return_attempts
      WHERE job_id=jobs.id AND phase='interrupted' AND copies_started_at IS NULL))) RETURNING id`).bind(actor.id,id).first();
  check(row, "close_conflict", 409);
}

export async function housekeeping(env, actor) {
  check(actor.ownerId, "owner_not_configured", 503);
  authorize(actor,"housekeeping",{ownerId:actor.ownerId});
  const cutoff = new Date(Date.now() - 90 * 86400000).toISOString();
  const result = await env.DB.prepare(`DELETE FROM jobs WHERE id IN (SELECT j.id FROM jobs j
    WHERE j.owner_id=? AND j.disposition_at<=? AND NOT EXISTS (SELECT 1 FROM responses r WHERE r.job_id=j.id
      AND r.pending_removed_at IS NULL) ORDER BY j.disposition_at,j.id LIMIT 25)`).bind(actor.ownerId, cutoff).run();
  const cursorCutoff = new Date(Date.now() - 6*60*1000).toISOString();
  await env.DB.prepare(`DELETE FROM public_job_identity WHERE id IN (
    SELECT v.job_id FROM public_job_version v JOIN public_job_identity i ON i.id=v.job_id
    WHERE i.owner_id=? AND v.deleted_at<=? ORDER BY v.deleted_at LIMIT 25)`).bind(actor.ownerId,cursorCutoff).run();
  return result.meta.changes;
}

export async function claimUpload(env, actor, id, firstFrame) {
  const job = await jobFor(env,actor,"submit",id);
  check(canonical(firstFrame) === canonical({type:"manifest",job_id:id,origin_id:job.origin,
    manifest:manifest(job),package_sha256:job.package_sha256}),"input_manifest_mismatch");
  const claim = crypto.randomUUID();
  const result = await env.DB.prepare(`UPDATE jobs SET upload_claim=?,stage='incomplete' WHERE id=?
    AND stage='handshake' AND upload_claim IS NULL AND disposition IS NULL AND next_input=0 RETURNING id`)
    .bind(claim,id).first();
  check(result,"upload_already_claimed",409);
  return {...job, upload_claim:claim};
}

export async function uploadIssue(env, job, code) {
  await env.DB.prepare(`UPDATE jobs SET upload_issue=? WHERE id=? AND upload_claim=? AND stage='incomplete'
    AND disposition IS NULL AND upload_issue IS NULL RETURNING id`).bind(code,job.id,job.upload_claim).first();
}

export async function sealUpload(env, job, count, server) {
  const result = await env.DB.prepare(`UPDATE jobs SET stage='queued',assigned_server=? WHERE id=?
    AND stage='incomplete' AND disposition IS NULL AND upload_claim=? AND next_input=? AND
    upload_issue IS NULL AND assigned_server IS NULL RETURNING id`).bind(server,job.id,job.upload_claim,count).first();
  check(result,"input_release_conflict",409);
}

export async function claimNotification(env, job, server) {
  return env.DB.prepare(`INSERT INTO notifications(job_id,server)
    SELECT id,assigned_server FROM jobs WHERE id=? AND assigned_server=? AND stage='queued' AND disposition IS NULL
    ON CONFLICT(job_id) DO NOTHING RETURNING job_id`).bind(job.id,server).first();
}

export async function finishNotification(env, job, server, outcome, status) {
  const result = await env.DB.prepare(`UPDATE notifications SET outcome=?,http_status=?,finished_at=${nowSQL}
    WHERE job_id=? AND server=? AND finished_at IS NULL RETURNING job_id`).bind(outcome,status,job.id,server).first();
  check(result,"notification_state_conflict",409);
}
