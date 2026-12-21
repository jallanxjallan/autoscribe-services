import {authorize} from "./auth.mjs";
import {bindRuntime,claimReturn,failureCodes,interruptReturn,jobFor,recordFailure,scope,verifyReturn} from "./register.mjs";
import {canonical,check,encode,Fault,fields,frame,ID,LINE,readFrames,SHA,sha256,TRANSFER,UUID,valid} from "./protocol.mjs";
import {publishResponse} from "./storage.mjs";
import {responseSpool,stagePrefix} from "./spool.mjs";

export const RESPONSE_FIELDS = ["job_id","project_id","source_commit_sha","plan","package_sha256",
  "response_id","response_sha256","files"];

export function transferIdentity(job, output) {
  return {job_id:job.id,project_id:job.project,origin_id:job.origin,
    response_id:output.response_id,response_sha256:output.response_sha256};
}

async function checkedManifest(job, value) {
  check(fields(value,RESPONSE_FIELDS) && value.job_id === job.id && value.project_id === job.project &&
    value.source_commit_sha === job.commit_sha && value.plan === job.plan && value.package_sha256 === job.package_sha256 &&
    valid(ID,value.response_id) && valid(SHA,value.response_sha256),"response_identity_mismatch");
  const slugs = JSON.parse(job.slugs);
  check(Array.isArray(value.files) && value.files.length === slugs.length && value.files.every((file,i)=>
    fields(file,["slug","body_sha256"]) && file.slug === slugs[i] && valid(SHA,file.body_sha256)),
    "response_membership_mismatch");
  const {response_sha256,...unsigned} = value;
  check(await sha256(encode.encode(canonical(unsigned))) === response_sha256,"response_digest_mismatch");
}

async function bodyFrame(value, file, responseID) {
  check(fields(value,["type","response_id","slug","bytes","body_sha256","body"]) && value.type === "body" &&
    value.response_id === responseID && value.slug === file.slug && typeof value.body === "string" &&
    value.body.isWellFormed(),"response_body_mismatch");
  const decoded = encode.encode(value.body);
  check(value.bytes === decoded.length && value.body_sha256 === file.body_sha256 &&
    await sha256(decoded) === file.body_sha256,"response_body_digest_mismatch");
}

export async function pipelineReturn(request, env, actor, id, ctx) {
  // The outer metadata has an independent line allowance. The normalized
  // client transfer is bounded again as frames are written into the spool.
  const job = await jobFor(env,actor,["response","failure"],id);
  const records = readFrames(request,TRANSFER+LINE);
  let claim, spool, continuing = false;
  const markInterrupted = async error => {
    if (claim) await interruptReturn(env,job,claim,error instanceof Fault ? error.message : "pipeline_return_interrupted")
      .catch(() => {});
  };
  try {
    const first = await records.next();
    check(!first.done,"missing_return_metadata");
    const value = first.value.value;
    const success = value.type === "pipeline_result";
    check(success || value.type === "pipeline_failure","invalid_return_metadata");
    try {
      authorize(actor,success ? "response" : "failure",scope(job));
    } catch (error) {
      if (!(error instanceof Fault) || error.status !== 403) throw error;
      throw new Fault(404,"job_not_found");
    }
    const keys = ["type","job_id","project_id","origin_id",success ? "manifest" : "failure_code"];
    if (!success) keys.push("source_commit_sha","plan","package_sha256");
    if (Object.hasOwn(value,"runtime_redis_id")) keys.push("runtime_redis_id");
    check(fields(value,keys) && value.job_id === job.id && value.project_id === job.project &&
      value.origin_id === job.origin,"return_identity_mismatch");
    const runtime = value.runtime_redis_id;
    check(runtime === undefined || typeof runtime === "string" && runtime.length > 0 && runtime.isWellFormed() &&
      encode.encode(runtime).length <= 512,"invalid_runtime_id");
    if (success) {
      check(runtime !== undefined,"runtime_id_required");
      await checkedManifest(job,value.manifest);
    } else {
      check(value.source_commit_sha === job.commit_sha && value.plan === job.plan &&
        value.package_sha256 === job.package_sha256,"return_identity_mismatch");
      check(failureCodes.has(value.failure_code) && (value.failure_code === "allocation_failed" ?
        runtime === undefined && job.runtime_redis_id === null :
        runtime !== undefined || job.runtime_redis_id === null),"invalid_failure_metadata");
    }
    if (runtime !== undefined && job.runtime_redis_id !== null && job.runtime_redis_id !== runtime) {
      // The existing binding cannot be changed. The helper records the safe conflict event.
      await bindRuntime(env,actor,id,runtime);
    }
    claim = await claimReturn(env,job,success ? "result" : "failure",value.manifest);
    if (runtime !== undefined) await bindRuntime(env,actor,id,runtime);
    let artifact;
    if (success) {
      const manifest = value.manifest;
      const identity = transferIdentity(job,manifest);
      const header = {...identity,type:"manifest",manifest};
      check(frame(header).length <= LINE,"response_manifest_too_large",413);
      spool = responseSpool(env,job.id,claim);
      await spool.append(header);
      for (const file of manifest.files) {
        const next = await records.next();
        check(!next.done,"missing_response_body");
        await bodyFrame(next.value.value,file,manifest.response_id);
        await spool.append(next.value.value);
      }
      const end = {...identity,type:"transfer_end",count:manifest.files.length};
      const terminal = await records.next();
      check(!terminal.done && canonical(terminal.value.value) === canonical(end),"response_end_mismatch");
      await spool.append(end);
    }
    check((await records.next()).done,"extra_pipeline_return_record");
    continuing = true;
    const completion = (async () => {
      try {
        if (success) {
          artifact = await spool.finish(value.manifest);
          await verifyReturn(env,job,claim);
          await publishResponse(env,job,claim,artifact);
          // Both durable copies are published before deleting staging. An
          // interrupted cleanup leaves only forensic staging for inspection.
          await spool.cleanup().catch(() => {});
        } else {
          await recordFailure(env,job,claim,value.failure_code);
        }
      } catch (error) {
        await markInterrupted(error);
        throw error;
      } finally {
        if (spool) await spool.abort();
      }
    })();
    ctx.waitUntil(completion.catch(() => {}));
    await completion;
    return {type:"pipeline_return",job_id:id,state:success ? "ready" : "failed"};
  } catch (error) {
    if (!continuing) {
      await markInterrupted(error);
      if (spool) await spool.abort();
    }
    throw error;
  } finally {
    await records.return();
  }
}

export async function cleanupStaging(env, actor, id) {
  const job = await jobFor(env,actor,"cleanup",id);
  const attempt = await env.DB.prepare("SELECT claim,phase FROM return_attempts WHERE job_id=?").bind(id).first();
  check(attempt && valid(UUID,attempt.claim) && (job.disposition !== null ||
    ["interrupted","published","failed"].includes(attempt.phase)),"staging_cleanup_not_safe",409);
  const {objects,truncated} = await env.EVIDENCE.list({prefix:stagePrefix(id,attempt.claim),limit:128});
  const keys = objects.map(object => object.key);
  if (keys.length) await env.EVIDENCE.delete(keys);
  return {type:"staging_cleanup",job_id:id,removed:keys.length,more:truncated};
}
