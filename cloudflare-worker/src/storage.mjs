import {jobFor, manifest} from "./register.mjs";
import {canonical, check, encode, fields, hex, ID, MIME, parseFrame, SHA, sha256, TRANSFER, valid} from "./protocol.mjs";

const FORENSIC_MS = 30 * 86400000;
export const inputKey = (id, ordinal) => `forensic/${id}/input/${String(ordinal).padStart(8, "0")}.ndjson`;
export const responseKey = (id, copy) => `${copy}/${id}/response.ndjson`;

export function objectMatches(object, size, digest) {
  return object && object.size === size && object.checksums?.sha256 && hex(object.checksums.sha256) === digest;
}

export async function createObject(env, key, data, size, checksum, verifyWithHead = true) {
  const stored = await env.EVIDENCE.put(key, data, {
    onlyIf: new Headers({"If-None-Match": "*"}),
    storageClass: "Standard",
    sha256: checksum,
    httpMetadata: {contentType: MIME, cacheControl: "no-store"},
  });
  check(stored, "object_already_exists_manual_review", 409);
  const verified = verifyWithHead ? await env.EVIDENCE.head(key) : stored;
  check(verified?.key === key && objectMatches(verified, size, checksum), "object_verification_failed", 503);
  const uploaded = verified.uploaded.toISOString();
  return {uploaded, expires: new Date(verified.uploaded.getTime() + FORENSIC_MS).toISOString()};
}

// Only the authenticated, exclusively claimed HTTP handler owns this context.
export function uploadContext(job) {
  return {job, expected:manifest(job), ordinal:0, total:0, pending:[], bookends:new Map()};
}

const METADATA_BATCH = 16;
export async function flushInput(env, input) {
  if (!input.pending.length) return;
  const {job} = input;
  const statements = input.pending.map(row => env.DB.prepare(`INSERT INTO input_records(job_id,ordinal,kind,slug,
    object_key,object_bytes,object_sha256,body_bytes,body_sha256,stored_at,expires_at)
    SELECT id,?,?,?,?,?,?,?,?,?,? FROM jobs WHERE id=? AND upload_claim=? AND stage='incomplete'
    AND disposition IS NULL AND upload_issue IS NULL RETURNING ordinal`).bind(...row,job.id,job.upload_claim));
  const results = await env.DB.batch(statements);
  check(results.length === statements.length && results.every((r,i) =>
    r.success && r.results.length === 1 && r.results[0].ordinal === input.pending[i][0]),
    "input_state_conflict",409);
  input.pending.length = 0;
}

export async function storeInputRecord(env, input, {bytes,value}) {
  const {job,expected,ordinal} = input;
  const count = expected.files.length;
  check(input.total + bytes.length <= TRANSFER,"input_exceeds_transfer_limit",413);
  let slug = null, bodyBytes = null, bodyDigest = null;
  if (ordinal === 0) {
    check(canonical(value) === canonical({type:"manifest",job_id:job.id,origin_id:job.origin,
      manifest:expected, package_sha256:job.package_sha256}),"input_manifest_mismatch");
  } else if (ordinal <= count) {
    slug = expected.files[ordinal-1].slug;
    check(fields(value,["type","slug","body","bytes","body_sha256"]) && value.type === "body" &&
      value.slug === slug && typeof value.body === "string" && value.body.isWellFormed(),"input_body_mismatch");
    const decoded = encode.encode(value.body);
    bodyBytes = decoded.length;
    bodyDigest = await sha256(decoded);
    check(value.bytes === bodyBytes && value.body_sha256 === bodyDigest,"input_digest_mismatch");
  } else {
    check(ordinal === count+1 && value.type === "transfer_end","extra_or_invalid_input_record");
    check(canonical(value) === canonical({type:"transfer_end",job_id:job.id,
      count,package_sha256:job.package_sha256}),"input_end_mismatch");
  }
  const key = inputKey(job.id,ordinal);
  const checksum = await sha256(bytes);
  // The conditional PUT verifies the supplied SHA-256 and returns the object's
  // identity and stored checksum. A second HEAD would check identical facts.
  const times = await createObject(env,key,bytes,bytes.length,checksum,false);
  input.pending.push([ordinal,value.type,slug,key,bytes.length,checksum,bodyBytes,bodyDigest,times.uploaded,times.expires]);
  if (value.type !== "body") input.bookends.set(ordinal,checksum);
  input.ordinal++;
  input.total += bytes.length;
  if (input.pending.length === METADATA_BATCH) await flushInput(env,input);
}

export async function finishInput(env, input) {
  const {job,expected} = input;
  check(input.ordinal === expected.files.length+2,"input_incomplete",409);
  await flushInput(env,input);
  const {results} = await env.DB.prepare(`SELECT i.* FROM input_records i JOIN jobs j ON j.id=i.job_id
    WHERE i.job_id=? AND j.upload_claim=? AND j.stage='incomplete' AND j.disposition IS NULL
    AND j.upload_issue IS NULL ORDER BY i.slug COLLATE BINARY`).bind(job.id,job.upload_claim).all();
  const slots = new Set(results.map(row => row.ordinal));
  check(results.length === input.ordinal && slots.size === input.ordinal &&
    results.reduce((sum,row) => sum+row.object_bytes,0) === input.total,"input_index_incomplete",409);
  const hash = new crypto.DigestStream("SHA-256");
  const writer = hash.getWriter();
  const digestResult = hash.digest.then(hex,() => null);
  try {
    await writer.write(encode.encode('{"bodies":{'));
    let comma = "";
    for (const row of results) {
      check(Number.isSafeInteger(row.ordinal) && row.ordinal >= 0 && row.ordinal < input.ordinal &&
        row.object_key === inputKey(job.id,row.ordinal),"input_reference_mismatch",409);
      if (row.ordinal === 0 || row.ordinal === input.ordinal-1) {
        check(row.kind === (row.ordinal === 0 ? "manifest" : "transfer_end") &&
          row.object_sha256 === input.bookends.get(row.ordinal),"input_bookend_mismatch",409);
        continue;
      }
      const file = expected.files[row.ordinal-1];
      check(row.kind === "body" && file.slug === row.slug,"input_index_mismatch",409);
      const object = await env.EVIDENCE.get(row.object_key);
      check(objectMatches(object,row.object_bytes,row.object_sha256),"input_evidence_unavailable",503);
      const bytes = new Uint8Array(await object.arrayBuffer());
      check(await sha256(bytes) === row.object_sha256,"input_evidence_corrupt",503);
      const value = parseFrame(bytes);
      check(value.type === "body" && value.slug === row.slug && value.bytes === row.body_bytes &&
        value.body_sha256 === row.body_sha256,"input_index_mismatch",409);
      await writer.write(encode.encode(comma+canonical(file.body)+":"+canonical(value.body)));
      comma = ",";
    }
    await writer.write(encode.encode('},"manifest":'+canonical(expected)+"}"));
    await writer.close();
  } catch (error) {
    await writer.abort().catch(() => {});
    throw error;
  }
  check(await digestResult === job.package_sha256,"package_digest_mismatch",409);
}

export async function readInput(env, actor, id, ordinal, operation = "input_read") {
  check(Number.isSafeInteger(ordinal) && ordinal >= 0, "record_not_found", 404);
  const job = await jobFor(env, actor, operation, id);
  if (operation === "input_read") check(job.disposition === null &&
    ["queued","running"].includes(job.stage), "input_not_released", 409);
  const row = await env.DB.prepare("SELECT * FROM input_records WHERE job_id=? AND ordinal=?").bind(id,ordinal).first();
  check(row && row.object_key === inputKey(id, ordinal), "record_not_found", 404);
  return readChecked(env, row.object_key, row.object_bytes, row.object_sha256, row.expires_at);
}

async function readChecked(env, key, size, checksum, deadline) {
  const object = await env.EVIDENCE.get(key);
  check(object || !deadline || deadline > new Date().toISOString(), "evidence_expired", 410);
  if (!objectMatches(object, size, checksum)) {
    if (object?.body) await object.body.cancel().catch(() => {});
    check(false,"evidence_unavailable_or_unverified",503);
  }
  return object;
}

// WORKER-003 owns streaming validation and constructs this internal artifact
// from its completed immutable spool. open() supplies an independent read of
// the same verified bytes. Neither a caller path nor arbitrary evidence is accepted.
async function responseCopy(env, key, artifact) {
  const stream = new FixedLengthStream(artifact.bytes);
  const abort = new AbortController();
  const transport = artifact.open().pipeTo(stream.writable, {signal:abort.signal});
  try {
    const [stored] = await Promise.all([
      createObject(env,key,stream.readable,artifact.bytes,artifact.sha256), transport,
    ]);
    return stored;
  } finally {
    abort.abort();
  }
}

export async function publishResponse(env, job, claim, artifact) {
  const id = job.id;
  check(job.disposition === null && ["queued","running"].includes(job.stage), "response_state_conflict", 409);
  const m = artifact.manifest;
  check(fields(m, ["job_id","project_id","source_commit_sha","plan","package_sha256",
    "response_id","response_sha256","files"]) && m.job_id === id && m.project_id === job.project &&
    m.source_commit_sha === job.commit_sha && m.plan === job.plan && m.package_sha256 === job.package_sha256 &&
    valid(ID, m.response_id) && valid(SHA, m.response_sha256), "response_identity_mismatch");
  const slugs = JSON.parse(job.slugs);
  check(Array.isArray(m.files) && m.files.length === slugs.length && m.files.every((file,i) =>
    fields(file, ["slug","body_sha256"]) && file.slug === slugs[i] && valid(SHA,file.body_sha256)), "response_membership_mismatch");
  const {response_sha256, ...unsigned} = m;
  check(await sha256(encode.encode(canonical(unsigned))) === response_sha256, "response_digest_mismatch");
  check(Number.isSafeInteger(artifact.bytes) && artifact.bytes > 0 && artifact.bytes <= TRANSFER &&
    valid(SHA,artifact.sha256) && typeof artifact.open === "function", "invalid_response_artifact");
  const forensic = responseKey(id, "forensic");
  const pending = responseKey(id, "pending");
  const f = await responseCopy(env, forensic, artifact);
  const p = await responseCopy(env, pending, artifact);
  const row = await env.DB.prepare(`INSERT INTO responses(job_id,response_id,response_sha256,files,pending_key,forensic_key,
    object_bytes,object_sha256,pending_at,forensic_at,forensic_expires_at)
    SELECT id,?,?,?,?,?,?,?,?,?,? FROM jobs WHERE id=? AND assigned_server=? AND disposition IS NULL
    AND stage IN ('queued','running') AND EXISTS(SELECT 1 FROM return_attempts WHERE job_id=jobs.id
      AND claim=? AND phase='verified') RETURNING job_id`).bind(m.response_id,response_sha256,canonical(m.files),
      pending,forensic,artifact.bytes,artifact.sha256,p.uploaded,f.uploaded,f.expires,id,job.assigned_server,claim).first();
  check(row, "response_publish_conflict", 409);
}

export async function readResponse(env, actor, id, copy, identity, operation = "fetch") {
  const job = await jobFor(env, actor, operation, id);
  check(copy === "pending" || copy === "forensic", "record_not_found", 404);
  const row = await env.DB.prepare("SELECT * FROM responses WHERE job_id=?").bind(id).first();
  check(row, "record_not_found", 404);
  const key = responseKey(id, copy);
  if (operation === "fetch") {
    check(copy === "pending" && job.disposition === null && job.stage === "ready" &&
      identity?.project_id === job.project && identity?.origin_id === job.origin &&
      identity?.response_id === row.response_id && identity?.response_sha256 === row.response_sha256,
    "response_not_available", 404);
  }
  check(key === row[copy + "_key"] && (copy !== "pending" || row.pending_removed_at === null),
    "record_not_found", 404);
  const object = await readChecked(env, key, row.object_bytes, row.object_sha256,
    copy === "forensic" ? row.forensic_expires_at : null);
  if (operation === "fetch") {
    try {
      const stillAvailable = await env.DB.prepare(`SELECT j.id FROM jobs j JOIN responses r ON r.job_id=j.id
        WHERE j.id=? AND j.stage='ready' AND j.disposition IS NULL AND r.response_id=? AND r.response_sha256=?
          AND r.pending_removed_at IS NULL`).bind(id,identity.response_id,identity.response_sha256).first();
      check(stillAvailable,"response_not_available",404);
    } catch (error) {
      await object.body.cancel().catch(() => {});
      throw error;
    }
  }
  return object;
}

export async function cleanupPending(env, actor, id) {
  const job = await jobFor(env, actor, "cleanup", id);
  check(["delivered","discarded"].includes(job.disposition), "pending_protected", 409);
  return removeDisposedPending(env,actor,id);
}

// Only called after explicit operator authorization or a winning durable notice.
export async function removeDisposedPending(env, actor, id) {
  const row = await env.DB.prepare(`SELECT r.pending_key,r.pending_removed_at FROM responses r JOIN jobs j ON j.id=r.job_id
    WHERE r.job_id=? AND j.disposition IN ('delivered','discarded')`).bind(id).first();
  check(row && row.pending_key === responseKey(id,"pending"), "response_reference_missing", 409);
  if (row.pending_removed_at !== null) return;
  await env.EVIDENCE.delete(row.pending_key);
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO job_events(job_id,kind,actor) SELECT job_id,'pending_removed',? FROM responses
      WHERE job_id=? AND pending_removed_at IS NULL`).bind(actor.id,id),
    env.DB.prepare(`UPDATE responses SET pending_removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
      WHERE job_id=? AND pending_removed_at IS NULL`).bind(id),
  ]);
}
