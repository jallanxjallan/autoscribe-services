import {authorize} from "./auth.mjs";
import {canonical, check, encode, fields, frame, MIME, PAGE, pageReply, reply, SHA, ULID, valid} from "./protocol.mjs";
import {jobFor, manifest, planPattern} from "./register.mjs";
import {objectMatches, responseKey} from "./storage.mjs";

const MAX_ROWS = 32;

function asJob(row) {
  const value = {type:"job",job_id:row.id,origin_id:row.origin,state:"unknown"};
  if (!row.stage) return value;
  value.state = ["abandoned","discarded"].includes(row.disposition) ? "empty" : row.stage;
  value.manifest = manifest(row);
  value.package_sha256 = row.package_sha256;
  value.delivery = row.disposition === "delivered" ? "acknowledged" : "outstanding";
  if (row.failure_code) value.error = row.failure_code;
  if (row.response_id) value.response = {response_id:row.response_id,response_sha256:row.response_sha256};
  return value;
}

function boundedPage(rows) {
  let size = 0;
  for (const row of rows) {
    size += frame(row).length;
    check(size <= PAGE-4096,"job_metadata_cannot_fit_page",503);
  }
  return pageReply(rows,null);
}

function jobIDs(request, operation) {
  check(fields(request,["type","tagged_job_ids"]) && request.type === operation &&
    Array.isArray(request.tagged_job_ids) && request.tagged_job_ids.length <= 128,"invalid_discovery");
  const unique = new Set();
  for (const id of request.tagged_job_ids) {
    check(valid(ULID,id) && !unique.has(id),"invalid_or_duplicate_job_id");
    unique.add(id);
  }
  return [...unique];
}

export async function snapshot(env, actor, request, operation) {
  const ids = jobIDs(request,operation);
  const rows = [];
  for (const id of ids) {
    try {
      const job = await jobFor(env,actor,operation === "status" ? "status" : "discover",id);
      const row = await env.DB.prepare("SELECT j.*,r.response_id,r.response_sha256 FROM jobs j LEFT JOIN responses r ON r.job_id=j.id WHERE j.id=?")
        .bind(id).first();
      rows.push(asJob(row ?? job));
    } catch (error) {
      if (error?.status !== 404) throw error;
      rows.push({type:"job",job_id:id,state:"unknown"});
    }
  }
  check(rows.length <= MAX_ROWS,"discovery_batch_too_large",413);
  return boundedPage(rows);
}

async function collectionRow(env,actor,id) {
  let job;
  try { job = await jobFor(env,actor,"discover",id); }
  catch (error) { if (error?.status === 404) return {type:"job",job_id:id,state:"unknown"}; throw error; }
  const row = await env.DB.prepare("SELECT j.*,r.response_id,r.response_sha256,r.files AS response_files,r.pending_key,r.object_bytes,r.object_sha256,r.pending_removed_at FROM jobs j LEFT JOIN responses r ON r.job_id=j.id WHERE j.id=?")
    .bind(id).first();
  const result = asJob(row);
  if (result.state !== "ready") return result;
  if (row.disposition !== null || !row.response_id || row.pending_removed_at !== null ||
    row.pending_key !== responseKey(id,"pending")) return {...result,state:"unavailable",error:"response_unavailable"};
  const output = {job_id:id,source_commit_sha:row.commit_sha,plan:row.plan,
    package_sha256:row.package_sha256,response_id:row.response_id,response_sha256:row.response_sha256,
    files:JSON.parse(row.response_files)};
  try {
    const object = await env.EVIDENCE.head(row.pending_key);
    if (!objectMatches(object,row.object_bytes,row.object_sha256)) return {...result,state:"unavailable",error:"pending_evidence_unavailable_or_unverified"};
  } catch { return {...result,state:"unavailable",error:"pending_evidence_unavailable_or_unverified"}; }
  return {...result,response_manifest:output};
}

export async function collect(env,actor,request) {
  check(fields(request,["type","jobs"]) && request.type === "collect" && Array.isArray(request.jobs) &&
    request.jobs.length <= MAX_ROWS,"invalid_collection");
  check(actor.role === "retrieve" && actor.ownerId,"forbidden",403);
  const seen = new Set(), rows = [];
  for (const item of request.jobs) {
    check(fields(item,["job_id"]) && valid(ULID,item.job_id) && !seen.has(item.job_id),"invalid_or_duplicate_job_id");
    seen.add(item.job_id);
    rows.push(await collectionRow(env,actor,item.job_id));
  }
  return boundedPage(rows);
}

export async function lookup(env,actor,request) {
  check(fields(request,["type","job_id"]) && request.type === "lookup" && valid(ULID,request.job_id),"invalid_lookup");
  try {
    const job = await jobFor(env,actor,"status",request.job_id);
    const row = await env.DB.prepare("SELECT j.*,r.response_id,r.response_sha256 FROM jobs j LEFT JOIN responses r ON r.job_id=j.id WHERE j.id=?")
      .bind(job.id).first();
    return reply(asJob(row));
  } catch (error) {
    if (error?.status !== 404) throw error;
    return reply({type:"job",job_id:request.job_id,state:"unknown"});
  }
}

export async function plans(env,actor,accept) {
  check(actor.role === "dispatch" && actor.ownerId,"forbidden",403);
  authorize(actor,"reserve",{ownerId:actor.ownerId});
  const {results} = await env.DB.prepare("SELECT slug,plan_id,label FROM dispatch_catalogue ORDER BY slug LIMIT 4097").all();
  check(results.length > 0,"catalogue_not_provisioned",503);
  check(results.length <= 4096,"catalogue_page_unavailable",503);
  const slugs = new Set();
  const rows = results.map(({slug,plan_id,label}) => {
    check(valid(planPattern,slug) && valid(/^pln_[A-Za-z0-9]+$/,plan_id) && !slugs.has(slug) &&
      (label === null || typeof label === "string" && label.trim() && !/[\p{C}\u2028\u2029]/u.test(label)),
      "catalogue_inconsistent",503);
    slugs.add(slug);
    return label === null ? {slug,plan_id} : {slug,plan_id,label};
  });
  if (accept === MIME) return pageReply(rows.map(row => ({type:"plan",...row})),null);
  check(accept === "application/json","unsupported_accept",406);
  const body = canonical({schema:"autoscribe.plan-index.v1",plans:rows});
  check(encode.encode(body).length <= PAGE,"catalogue_page_unavailable",503);
  return new Response(body,{headers:{"Content-Type":"application/json","Cache-Control":"no-store"}});
}
