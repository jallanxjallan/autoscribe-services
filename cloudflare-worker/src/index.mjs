import {authenticate} from "./auth.mjs";
import {check, clientControl, control, Fault, fields, ID, MIME, reply, ULID, valid} from "./protocol.mjs";
import {collect, lookup, plans, snapshot} from "./discovery.mjs";
import {deliveryNotice, fetchResponse} from "./delivery.mjs";
import {cleanupStaging, pipelineReturn} from "./returns.mjs";
import {ingest} from "./ingestion.mjs";
import {inspect, listObjects, offset} from "./operator.mjs";
import {jobFor, assign, closeStale, discard, housekeeping, reserve} from "./register.mjs";
import {cleanupPending, readInput, readResponse} from "./storage.mjs";

const dispatchRoutes = new Set(["GET /plans","POST /jobs/handshake","POST /jobs","POST /jobs/status",
  "POST /jobs/acceptances","POST /jobs/lookup"]);
const responseRoutes = new Set(["POST /responses/collect","POST /responses/fetch","POST /responses/acknowledge"]);

function attachment(object) {
  return new Response(object.body,{headers:{"Content-Type":MIME,"Cache-Control":"no-store",
    "Content-Disposition":"attachment","X-Content-Type-Options":"nosniff"}});
}

async function route(request, env, ctx) {
  const actor = await authenticate(request, env);
  const url = new URL(request.url);
  const path = url.pathname.split("/").slice(1);
  const pipelineReturnRoute = request.method === "POST" && path.length === 4 && path[0] === "pipeline" &&
    path[1] === "jobs" && path[3] === "return";
  if (responseRoutes.has(request.method+" "+url.pathname) || pipelineReturnRoute) {
    check(env.AUTOSCRIBE_RESPONSE_ENABLED === "true","response_disabled",503);
  }
  if (pipelineReturnRoute) return reply(await pipelineReturn(request,env,actor,path[2],ctx),202);
  if (dispatchRoutes.has(request.method+" "+url.pathname) || path[0] === "pipeline") {
    check(env.AUTOSCRIBE_DISPATCH_ENABLED === "true","dispatch_disabled",503);
  }
  if (request.method === "GET" && url.pathname === "/plans") return plans(env,actor,request.headers.get("Accept"));
  if (request.method === "GET" && path.length === 5 && path[0] === "pipeline" &&
      path[1] === "jobs" && path[3] === "snapshot") {
    const job = await jobFor(env,actor,"input_read",path[2]);
    check(!job.disposition && ["queued","running"].includes(job.stage),"expired_job",409);
    const row = await env.DB.prepare("SELECT snapshot,digest FROM runtime_plans WHERE job_id=? AND runtime_id=?")
      .bind(job.id,path[4]).first();
    check(row?.snapshot,"snapshot_unavailable",404);
    return reply({type:"snapshot",...row});
  }
  if (request.method === "GET" && path.length === 5 && path[0] === "pipeline" &&
    path[1] === "jobs" && path[3] === "input") {
    return attachment(await readInput(env,actor,path[2],offset(path[4])));
  }
  if (request.method === "POST") {
    switch (url.pathname) {
      case "/responses/collect": return collect(env,actor,await clientControl(request));
      case "/responses/fetch": return fetchResponse(request,env,actor);
      case "/responses/acknowledge": return deliveryNotice(request,env,actor,ctx);
      case "/jobs/handshake": return reply(await reserve(env,actor,await clientControl(request)));
      case "/jobs": return reply({type:"upload",job_id:await ingest(request,env,actor,ctx),state:"queued"},202);
      case "/jobs/status": return snapshot(env,actor,await clientControl(request),"status");
      case "/jobs/acceptances": return snapshot(env,actor,await clientControl(request),"discover");
      case "/jobs/lookup": return lookup(env,actor,await clientControl(request));
    }
  }
  check(path[0] === "operator" && actor.role === "operator", "route_not_found", 404);
  if (request.method === "POST" && path.length === 2 && path[1] === "housekeeping") {
    const value = await control(request);
    check(fields(value, ["type"]) && value.type === "housekeeping", "invalid_housekeeping");
    return reply({type:"housekeeping", deleted:await housekeeping(env, actor)});
  }

  const id = path[2];
  check(path[1] === "jobs" && valid(ULID,id), "route_not_found", 404);
  if (request.method === "GET") {
    if (path.length === 3) return reply(await inspect(env,actor,id,url));
    if (path.length === 5 && path[3] === "objects") {
      return reply(await listObjects(env,actor,id,path[4],url.searchParams.get("cursor")));
    }
    if (path.length === 6 && path[3] === "content") {
      const object = path[4] === "input" ? await readInput(env,actor,id,offset(path[5]),"content") :
        path[4] === "response" ? await readResponse(env,actor,id,path[5],null,"content") : null;
      check(object, "route_not_found", 404);
      return new Response(object.body, {headers: {"Content-Type": MIME, "Cache-Control":"no-store",
        "Content-Disposition":"attachment", "X-Content-Type-Options":"nosniff"}});
    }
  }
  if (request.method === "POST" && path.length === 4) {
    const operation = path[3];
    check(["assign","discard","close","cleanup","cleanup-staging"].includes(operation), "route_not_found", 404);
    const value = await control(request);
    check(value.type === operation, "invalid_operation");
    if (operation === "assign") {
      check(fields(value, ["type","server_id"]), "invalid_assignment");
      await assign(env,actor,id,value.server_id);
    } else if (operation === "discard") {
      check(fields(value, ["type","response_id","response_sha256","reason_code"]), "invalid_discard");
      await discard(env,actor,id,value.response_id,value.response_sha256,value.reason_code);
    } else {
      check(fields(value, ["type"]), "invalid_operation");
      if (operation === "close") await closeStale(env,actor,id);
      else if (operation === "cleanup-staging") return reply(await cleanupStaging(env,actor,id));
      else await cleanupPending(env,actor,id);
    }
    return reply({type:"operator_result", operation, job_id:id});
  }
  throw new Fault(404,"route_not_found");
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await route(request, env, ctx);
    } catch (error) {
      if (error instanceof Fault) return reply({type:"error",error:error.message,...error.details},error.status);
      return reply({type:"error",error:"worker_unavailable"},503);
    }
  },
};
