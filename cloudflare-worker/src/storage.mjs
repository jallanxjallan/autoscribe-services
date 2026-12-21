import {jobFor, manifest} from "./register.mjs";
import {canonical, check, encode, fields, hex, ID, MIME, parseFrame, SHA, sha256, TRANSFER, valid} from "./protocol.mjs";

const FORENSIC_MS = 30 * 86400000;
export const inputKey = (id, ordinal) => `forensic/${id}/input/${String(ordinal).padStart(8, "0")}.ndjson`;
export const responseKey = (id, copy) => `${copy}/${id}/response.ndjson`;

export function objectMatches(object, size, digest) {
  return object && object.size === size && object.checksums?.sha256 && hex(object.checksums.sha256) === digest;
}

async function createObject(env, key, data, size, checksum) {
  const stored = await env.EVIDENCE.put(key, data, {
    onlyIf: new Headers({"If-None-Match": "*"}),
    storageClass: "Standard",
    sha256: checksum,
    httpMetadata: {contentType: MIME, cacheControl: "no-store"},
  });
  check(stored, "object_already_exists_manual_review", 409);
  const verified = await env.EVIDENCE.head(key);
  check(objectMatches(verified, size, checksum), "object_verification_failed", 503);
  const uploaded = verified.uploaded.toISOString();
  return {uploaded, expires: new Date(verified.uploaded.getTime() + FORENSIC_MS).toISOString()};
}

export async function storeInputRecord(env, actor, id, ordinal, bytes) {
  const job = await jobFor(env, actor, "submit", id);
  check(job.disposition === null && ["handshake","incomplete"].includes(job.stage) &&
    ordinal === job.next_input, "input_state_conflict", 409);
  const value = parseFrame(bytes);
  check(job.input_bytes + bytes.length <= TRANSFER, "input_exceeds_transfer_limit", 413);
  const expected = manifest(job);
  const count = expected.files.length;
  let slug = null, bodyBytes = null, bodyDigest = null;
  if (ordinal === 0) {
    check(canonical(value) === canonical({type:"manifest", job_id:id, origin_id:job.origin,
      manifest:expected, package_sha256:job.package_sha256}), "input_manifest_mismatch");
  } else if (ordinal <= count) {
    slug = expected.files[ordinal - 1].slug;
    check(fields(value, ["type","slug","body","bytes","body_sha256"]) && value.type === "body" &&
      value.slug === slug && typeof value.body === "string" && value.body.isWellFormed(), "input_body_mismatch");
    const decoded = encode.encode(value.body);
    bodyBytes = decoded.length;
    bodyDigest = await sha256(decoded);
    check(value.bytes === bodyBytes && value.body_sha256 === bodyDigest, "input_digest_mismatch");
  } else {
    check(ordinal === count + 1 && canonical(value) === canonical({type:"transfer_end", job_id:id,
      count, package_sha256:job.package_sha256}), "input_end_mismatch");
  }
  const key = inputKey(id, ordinal);
  const checksum = await sha256(bytes);
  const times = await createObject(env, key, bytes, bytes.length, checksum);
  // Trigger checks ordinal, exact slot and state again and publishes the event.
  await env.DB.prepare(`INSERT INTO input_records(job_id,ordinal,kind,slug,object_key,object_bytes,object_sha256,
      body_bytes,body_sha256,stored_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(id,ordinal,value.type,slug,key,bytes.length,checksum,bodyBytes,bodyDigest,times.uploaded,times.expires).run();
}

export async function finishInput(env, actor, id, streamEnded) {
  // The HTTP reader in WORKER-002 must read through EOF, rejecting any
  // records beyond the end frame, before it may request release.
  check(streamEnded === true, "input_stream_not_complete", 409);
  const job = await jobFor(env, actor, "submit", id);
  const expected = manifest(job);
  check(job.stage === "incomplete" && job.disposition === null &&
    job.next_input === expected.files.length + 2, "input_incomplete", 409);
  const {results} = await env.DB.prepare("SELECT * FROM input_records WHERE job_id=? ORDER BY slug COLLATE BINARY")
    .bind(id).all();
  check(results.length === job.next_input &&
    results.filter(row => row.kind === "manifest" && row.ordinal === 0).length === 1 &&
    results.filter(row => row.kind === "transfer_end" && row.ordinal === expected.files.length + 1).length === 1,
    "input_index_incomplete", 409);
  const hash = new crypto.DigestStream("SHA-256");
  const writer = hash.getWriter();
  const digestResult = hash.digest.then(bytes => hex(bytes), () => null);
  try {
    await writer.write(encode.encode('{"bodies":{'));
    let comma = "";
    for (const row of results) {
      check(row.object_key === inputKey(id, row.ordinal), "input_reference_mismatch", 409);
      if (row.kind !== "body") {
        const object = await env.EVIDENCE.head(row.object_key);
        check(objectMatches(object, row.object_bytes, row.object_sha256), "input_evidence_unavailable", 503);
        continue;
      }
      const file = expected.files[row.ordinal - 1];
      check(file?.slug === row.slug, "input_index_mismatch", 409);
      const object = await env.EVIDENCE.get(row.object_key);
      check(objectMatches(object, row.object_bytes, row.object_sha256), "input_evidence_unavailable", 503);
      const bytes = new Uint8Array(await object.arrayBuffer());
      check(await sha256(bytes) === row.object_sha256, "input_evidence_corrupt", 503);
      const value = parseFrame(bytes);
      check(value.slug === row.slug && value.bytes === row.body_bytes && value.body_sha256 === row.body_sha256,
        "input_index_mismatch", 409);
      await writer.write(encode.encode(comma + canonical(file.body) + ":" + canonical(value.body)));
      comma = ",";
    }
    await writer.write(encode.encode('},"manifest":' + canonical(expected) + "}"));
    await writer.close();
  } catch (error) {
    await writer.abort().catch(() => {});
    throw error;
  }
  check(await digestResult === job.package_sha256, "package_digest_mismatch", 409);
  const row = await env.DB.prepare(`UPDATE jobs SET stage='queued' WHERE id=? AND stage='incomplete'
    AND disposition IS NULL AND next_input=? RETURNING id`).bind(id, expected.files.length + 2).first();
  check(row, "input_release_conflict", 409);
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
  check(objectMatches(object, size, checksum), "evidence_unavailable_or_unverified", 503);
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

export async function publishResponse(env, actor, id, artifact) {
  const job = await jobFor(env, actor, "response", id);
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
    AND stage IN ('queued','running') RETURNING job_id`).bind(m.response_id,response_sha256,canonical(m.files),
      pending,forensic,artifact.bytes,artifact.sha256,p.uploaded,f.uploaded,f.expires,id,job.assigned_server).first();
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
  return readChecked(env, key, row.object_bytes, row.object_sha256,
    copy === "forensic" ? row.forensic_expires_at : null);
}

export async function cleanupPending(env, actor, id) {
  const job = await jobFor(env, actor, "cleanup", id);
  check(["delivered","discarded"].includes(job.disposition), "pending_protected", 409);
  const row = await env.DB.prepare("SELECT pending_key,pending_removed_at FROM responses WHERE job_id=?").bind(id).first();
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
