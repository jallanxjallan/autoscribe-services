import {admit} from "./snapshot.mjs";
import {claimNotification, claimUpload, configuredServer, finishNotification, sealUpload, uploadIssue} from "./register.mjs";
import {finishInput, storeInputRecord, uploadContext} from "./storage.mjs";
import {check, Fault, frame, ID, MIME, readFrames, ULID, valid} from "./protocol.mjs";

function destination(env) {
  let target, url;
  try {
    const configured = Object.values(JSON.parse(env.AUTOSCRIBE_NOTIFICATION_TARGETS));
    const candidates = configured.filter(item => item?.server === "biznet-prod" &&
      item.url === "https://asc.jeremyallan.com/autoscribe/worker/v1/input-available");
    if (candidates.length !== 1) throw new Error("Ambiguous production target");
    [target] = candidates;
    url = new URL(target?.url);
  } catch {
    throw new Fault(503,"notification_target_unconfigured");
  }
  const server = target.server ?? "biznet";
  check(valid(ID,server) && configuredServer(env,server) && url.protocol === "https:" &&
    !url.username && !url.password && !url.search && !url.hash &&
    valid(/^[A-Za-z0-9._~+/=-]{32,512}$/,target.token),"notification_target_unconfigured",503);
  return {server,url,token:target.token};
}

async function admitGroups(env, job, target, send) {
  const slugs = JSON.parse(job.slugs);
  const routes = job.record_plans ? JSON.parse(job.record_plans) : slugs.map(()=>job.plan);
  const groups = [];
  for (const plan of new Set(routes)) {
    const binding = await admit(env,{...job,plan},target,send);
    groups.push({...binding,plan_id:plan,slugs:slugs.filter((_,i)=>routes[i]===plan)});
  }
  return groups;
}

export async function notify(env, job, target, send = fetch, groups = null) {
  groups ??= await admitGroups(env,job,target,send);
  if (!await claimNotification(env,job,target.server)) return;
  let response;
  try {
    const options = {
      method:"POST",redirect:"manual",
      headers:{Authorization:"Bearer "+target.token,"Content-Type":MIME,Accept:MIME},
      body:frame({groups,type:"input_available",job_id:job.id,owner_id:job.owner_id,plan_id:job.plan,control_revision:job.control_revision,
        origin_id:job.origin,source_commit_sha:job.commit_sha,package_sha256:job.package_sha256}),
    };
    for (let attempt=0; attempt<2; attempt++) {
      try {
        response = await send(target.url, {...options,signal:AbortSignal.timeout(15000)});
        if (response.status < 500 || attempt) break;
        await response.body?.cancel();
      } catch (error) {
        if (attempt) throw error;
      }
    }
  } catch {
    await finishNotification(env,job,target.server,"transport_error",null);
    return;
  }
  if (response.body) void response.body.cancel().catch(() => {});
  await finishNotification(env,job,target.server,"headers_received",response.status);
}

const safeCode = error => error instanceof Fault ? error.message : "upload_interrupted";

export async function ingest(request, env, actor, ctx) {
  let job;
  let continuing = false;
  try {
    let input;
    for await (const record of readFrames(request)) {
      if (!input) {
        check(record.value.type === "manifest" && valid(ULID,record.value.job_id),"expected_manifest");
        job = await claimUpload(env,actor,record.value.job_id,record.value);
        input = uploadContext(job);
      }
      await storeInputRecord(env,input,record);
    }
    check(input && input.ordinal === input.expected.files.length+2,"input_incomplete");
    // Only a clean EOF can reach this point. On disconnect, Cloudflare may
    // cancel earlier work. Keep the bounded post-EOF continuation attached.
    continuing = true;
    const completion = (async () => {
      let sealed = false;
      try {
        await finishInput(env,input);
        const target = destination(env);
        const groups = await admitGroups(env,job,target,fetch);
        await sealUpload(env,job,input.ordinal,target.server);
        sealed = true;
        await notify(env,job,target,fetch,groups);
      } catch (error) {
        if (!sealed) await uploadIssue(env,job,safeCode(error)).catch(() => {});
        throw error;
      }
    })();
    ctx.waitUntil(completion.catch(() => {}));
    await completion;
    return job.id;
  } catch (error) {
    // Do not retry a seal, a D1 write or an external handoff.
    if (job && !continuing) await uploadIssue(env,job,safeCode(error)).catch(() => {});
    throw error;
  }
}
