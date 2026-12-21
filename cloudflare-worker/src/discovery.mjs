import {authorize} from "./auth.mjs";
import {canonical, check, encode, fields, frame, ID, MIME, PAGE, pageReply, reply, sha256, SHA, UUID, valid} from "./protocol.mjs";
import {manifest,planPattern} from "./register.mjs";
import {objectMatches,responseKey} from "./storage.mjs";

const WINDOW = 5 * 60 * 1000;
const MAX_ROWS = 32;
const b64 = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/=/g,"").replace(/\+/g,"-").replace(/\//g,"_");
const unb64 = text => Uint8Array.from(atob(text.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));

async function cursorKey(env) {
  check(typeof env.AUTOSCRIBE_CURSOR_KEY === "string" && env.AUTOSCRIBE_CURSOR_KEY.length >= 32,
    "cursor_configuration_unavailable",503);
  return crypto.subtle.importKey("raw",encode.encode(env.AUTOSCRIBE_CURSOR_KEY),
    {name:"HMAC",hash:"SHA-256"},false,["sign","verify"]);
}
async function sign(key, data) {
  const payload = b64(encode.encode(canonical(data)));
  return payload+"."+b64(await crypto.subtle.sign("HMAC",key,encode.encode(payload)));
}
async function open(key, cursor, binding) {
  check(typeof cursor === "string" && cursor.length <= 4096 && /^[\w-]+\.[\w-]+$/.test(cursor),"invalid_cursor");
  const [payload, signature] = cursor.split(".");
  let data, mac;
  try {
    data = JSON.parse(new TextDecoder().decode(unb64(payload)));
    mac = unb64(signature);
  } catch {
    check(false,"invalid_cursor");
  }
  check(await crypto.subtle.verify("HMAC",key,mac,encode.encode(payload)) &&
    data.binding === binding && Number.isSafeInteger(data.watermark) && data.watermark >= 0 &&
    Number.isSafeInteger(data.expires) && data.expires > Date.now() &&
    typeof data.after === "string","invalid_or_expired_cursor",409);
  return data;
}

function asJob(row, origin) {
  const value = {type:"job",job_id:row.id,project_id:row.project,origin_id:origin,state:"unknown"};
  if (!row.stage || row.deleted_at) return value;
  value.state = ["abandoned","discarded"].includes(row.disposition) ? "empty" : row.stage;
  value.manifest = manifest(row);
  value.package_sha256 = row.package_sha256;
  value.delivery = row.disposition === "delivered" ? "acknowledged" : "outstanding";
  if (row.failure_code) value.error = row.failure_code;
  if (row.response_id) value.response = {
    response_id:row.response_id,response_sha256:row.response_sha256,
  };
  return value;
}

function projectQuery(actor, request, operation) {
  check(valid(ID,request.origin_id),"invalid_origin");
  const status = operation === "status";
  const keys = status ? ["type","origin_id","projects"] : ["type","origin_id","project_id","tagged_job_ids"];
  if (Object.hasOwn(request,"cursor")) keys.push("cursor");
  check(fields(request,keys) && request.type === operation,"invalid_discovery");
  const projects = status ? request.projects : [{project_id:request.project_id,tagged_job_ids:request.tagged_job_ids}];
  check(Array.isArray(projects) && projects.length > 0,"invalid_projects");
  const projectIDs = new Set(), requestedIDs = new Set();
  for (const project of projects) {
    check(fields(project,["project_id","tagged_job_ids"]) && valid(ID,project.project_id) &&
      Array.isArray(project.tagged_job_ids) && !projectIDs.has(project.project_id),"invalid_project_scope");
    authorize(actor,operation,{project:project.project_id,origin:request.origin_id});
    projectIDs.add(project.project_id);
    for (const id of project.tagged_job_ids) {
      check(valid(UUID,id) && !requestedIDs.has(id),"invalid_or_duplicate_job_id");
      requestedIDs.add(id);
    }
  }
  return projects;
}

async function snapshotCursor(env,actor,operation,query,request) {
  const binding = await sha256(encode.encode(canonical({actor:actor.id,role:actor.role,operation,query})));
  const key = await cursorKey(env);
  if (Object.hasOwn(request,"cursor")) return {key,cursor:await open(key,request.cursor,binding)};
  const {seq} = await env.DB.prepare("SELECT COALESCE(MAX(sequence),0) AS seq FROM public_job_version").first();
  return {key,cursor:{binding,watermark:seq,expires:Date.now()+WINDOW,after:""}};
}

export async function snapshot(env, actor, request, operation) {
  const projects = projectQuery(actor,request,operation);
  const {key,cursor} = await snapshotCursor(env,actor,operation,{origin:request.origin_id,projects},request);
  const {results} = await env.DB.prepare(`WITH scopes AS (
      SELECT json_extract(value,'$.project_id') project,json_extract(value,'$.tagged_job_ids') ids FROM json_each(?)
    ), wanted AS (
      SELECT s.project,j.value id FROM scopes s,json_each(s.ids) j
      UNION
      SELECT i.project,i.id FROM scopes s JOIN public_job_identity i ON i.project=s.project AND i.origin=?
      JOIN public_job_version v ON v.sequence=(SELECT max(sequence) FROM public_job_version
        WHERE job_id=i.id AND sequence<=?) WHERE v.deleted_at IS NULL AND v.disposition IS NULL
    ), selected AS (
      SELECT project,id,project||':'||id sort_key FROM wanted WHERE project||':'||id>?
      ORDER BY project||':'||id LIMIT ?
    ), measured AS (
      SELECT s.*,i.commit_sha,i.plan,i.slugs,i.submission_key,i.package_sha256,
        v.stage,v.disposition,v.failure_code,v.response_id,v.response_sha256,v.deleted_at,
        SUM(COALESCE(length(i.slugs),0)*4+2048) OVER(ORDER BY s.sort_key) AS weight,row_number() OVER(ORDER BY s.sort_key) AS position,
        count(*) OVER() AS selected_count
      FROM selected s LEFT JOIN public_job_identity i ON i.id=s.id AND i.project=s.project AND i.origin=?
      LEFT JOIN public_job_version v ON v.sequence=(SELECT max(sequence) FROM public_job_version WHERE job_id=i.id AND sequence<=?)
    ) SELECT * FROM measured WHERE position=1 OR (position<=? AND weight<=?) ORDER BY sort_key`)
    .bind(canonical(projects),request.origin_id,cursor.watermark,cursor.after,MAX_ROWS+1,
      request.origin_id,cursor.watermark,MAX_ROWS,PAGE-4096).all();
  const rows = [];
  let size = 0, last;
  for (const result of results) {
    const row = asJob(result,request.origin_id);
    const bytes = frame(row).length;
    check(bytes <= PAGE-4096,"job_metadata_cannot_fit_page",503);
    if (size+bytes > PAGE-4096) break;
    size += bytes;
    rows.push(row);
    last = result;
  }
  const more = last && last.position < last.selected_count;
  return pageReply(rows,more ? await sign(key,{...cursor,after:last.sort_key}) : null);
}

async function collectionRow(env, row) {
  const result = asJob(row,row.origin);
  if (result.state !== "ready") {
    if (result.response) {
      result.state = "unavailable";
      result.error = "response_disposed_or_inconsistent";
    }
    return result;
  }
  function unavailable(code) { return {...result,state:"unavailable",error:code}; }
  if (row.disposition !== null) return unavailable("response_disposed");
  const key = responseKey(row.id,"pending");
  if (!row.response_id || !row.response_files || row.pending_key !== key) {
    return unavailable("response_index_unavailable");
  }
  const output = {job_id:row.id,project_id:row.project,source_commit_sha:row.commit_sha,plan:row.plan,
    package_sha256:row.package_sha256,response_id:row.response_id,response_sha256:row.response_sha256,
    files:JSON.parse(row.response_files)};
  try {
    const object = await env.EVIDENCE.head(key);
    if (!objectMatches(object,row.object_bytes,row.object_sha256)) {
      // A cursor pins the publication and delivery state. If a matching
      // disposition won after the watermark and removed the protected object,
      // keep the historical row. A new fetch will check the current state.
      if (object || !["delivered","discarded"].includes(row.current_disposition) && !await disposedSinceRead(env,row.id)) {
        return unavailable("pending_evidence_unavailable_or_unverified");
      }
    }
  } catch {
    return unavailable("pending_evidence_unavailable_or_unverified");
  }
  return {...result,response_manifest:output};
}

async function disposedSinceRead(env,id) {
  const current = await env.DB.prepare("SELECT disposition FROM jobs WHERE id=?").bind(id).first();
  return current?.disposition === "delivered" || current?.disposition === "discarded";
}

export async function collect(env,actor,request) {
  const keys = ["type","jobs"];
  if (Object.hasOwn(request,"cursor")) keys.push("cursor");
  check(fields(request,keys) && request.type === "collect" && Array.isArray(request.jobs),"invalid_collection");
  const ids = new Set();
  check(actor.role === "retrieve","forbidden",403);
  for (const job of request.jobs) {
    check(fields(job,["job_id","project_id","origin_id"]) && valid(UUID,job.job_id) &&
      valid(ID,job.project_id) && valid(ID,job.origin_id) && !ids.has(job.job_id),"invalid_or_duplicate_job_id");
    authorize(actor,"discover",{project:job.project_id,origin:job.origin_id});
    ids.add(job.job_id);
  }
  const {key,cursor} = await snapshotCursor(env,actor,"collect",request.jobs,request);
  const {results} = await env.DB.prepare(`WITH requested AS (
      SELECT json_extract(value,'$.job_id') id,json_extract(value,'$.project_id') project,
        json_extract(value,'$.origin_id') origin FROM json_each(?)
    ), selected AS (
      SELECT * FROM requested WHERE id>? ORDER BY id LIMIT ?
    ), measured AS (
      SELECT s.*,i.commit_sha,i.plan,i.slugs,i.submission_key,i.package_sha256,
        v.stage,v.disposition,v.failure_code,v.response_id,v.response_sha256,v.deleted_at,
        r.files AS response_files,r.pending_key,r.object_bytes,r.object_sha256,j.disposition AS current_disposition,
        SUM(COALESCE(length(i.slugs),0)*4+COALESCE(length(r.files),0)+4096) OVER(ORDER BY s.id) AS weight,
        row_number() OVER(ORDER BY s.id) AS position,count(*) OVER() AS selected_count
      FROM selected s LEFT JOIN public_job_identity i ON i.id=s.id AND i.project=s.project AND i.origin=s.origin
      LEFT JOIN public_job_version v ON v.sequence=(SELECT max(sequence) FROM public_job_version WHERE job_id=i.id AND sequence<=?)
      LEFT JOIN responses r ON r.job_id=i.id AND r.response_id=v.response_id AND r.response_sha256=v.response_sha256
      LEFT JOIN jobs j ON j.id=i.id
    ) SELECT * FROM measured WHERE position=1 OR (position<=? AND weight<=?) ORDER BY id`)
    .bind(canonical(request.jobs),cursor.after,MAX_ROWS+1,cursor.watermark,MAX_ROWS,PAGE-4096).all();
  let size = 0,last;
  const rows = [];
  for (const result of results) {
    const row = await collectionRow(env,result);
    const bytes = frame(row).length;
    check(bytes <= PAGE-4096,"job_metadata_cannot_fit_page",503);
    if (size+bytes > PAGE-4096) break;
    rows.push(row);
    last = result;
    size += bytes;
  }
  return pageReply(rows,last && last.position < last.selected_count ? await sign(key,{...cursor,after:last.id}) : null);
}

export async function lookup(env, actor, request) {
  check(fields(request,["type","project_id","origin_id","submission_key"]) && request.type === "lookup" &&
    valid(ID,request.project_id) && valid(ID,request.origin_id) && valid(SHA,request.submission_key),"invalid_lookup");
  authorize(actor,"status",{project:request.project_id,origin:request.origin_id});
  const row = await env.DB.prepare(`SELECT j.*,r.response_id,r.response_sha256 FROM jobs j
    LEFT JOIN responses r ON r.job_id=j.id WHERE j.project=? AND j.origin=? AND j.submission_key=?`)
    .bind(request.project_id,request.origin_id,request.submission_key).first();
  if (row) return reply(asJob(row,request.origin_id));
  return reply({type:"job",project_id:request.project_id,origin_id:request.origin_id,
    submission_key:request.submission_key,state:"unknown"});
}

export async function plans(env, actor, accept) {
  check(actor.role === "dispatch","forbidden",403);
  const projects = new Set();
  for (const grant of actor.grants) {
    if (!grant || !valid(ID,grant.project) || !valid(ID,grant.origin) || !grant.operations?.includes("reserve")) continue;
    authorize(actor,"reserve",{project:grant.project,origin:grant.origin});
    projects.add(grant.project);
  }
  check(projects.size > 0,"forbidden",403);
  const {results} = await env.DB.prepare(`SELECT DISTINCT slug,plan_id,label FROM dispatch_catalogue
    WHERE project IN (SELECT value FROM json_each(?)) ORDER BY slug LIMIT 4097`).bind(canonical([...projects])).all();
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
