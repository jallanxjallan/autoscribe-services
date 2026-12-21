import {clientControl,check,fields,ID,MIME,reply,SHA,UUID,valid} from "./protocol.mjs";
import {markDelivery} from "./register.mjs";
import {readResponse,removeDisposedPending} from "./storage.mjs";

function identity(value, type) {
  check(fields(value,["type","job_id","project_id","origin_id","response_id","response_sha256"]) &&
    value.type === type && valid(UUID,value.job_id) && valid(ID,value.project_id) &&
    valid(ID,value.origin_id) && valid(ID,value.response_id) && valid(SHA,value.response_sha256),
    "invalid_response_identity");
}

export async function fetchResponse(request,env,actor) {
  const value = await clientControl(request);
  identity(value,"fetch");
  const object = await readResponse(env,actor,value.job_id,"pending",value);
  return new Response(object.body,{headers:{"Content-Type":MIME,"Cache-Control":"no-store",
    "Content-Length":String(object.size),"X-Content-Type-Options":"nosniff"}});
}

export async function deliveryNotice(request,env,actor,ctx) {
  const notice = await clientControl(request);
  identity(notice,"delivery_notice");
  const completion = (async () => {
    const changed = await markDelivery(env,actor,notice);
    if (!changed) return "unchanged";
    try {
      await removeDisposedPending(env,actor,notice.job_id);
      return "removed";
    } catch {
      await env.DB.prepare("INSERT INTO job_events(job_id,kind,actor,code) VALUES(?,'pending_cleanup_issue',?,'cleanup_needs_operator')")
        .bind(notice.job_id,actor.id).run().catch(() => {});
      return "manual";
    }
  })();
  ctx.waitUntil(completion.catch(() => {}));
  return reply({type:"delivery_recorded",job_id:notice.job_id,response_id:notice.response_id,
    cleanup:await completion});
}
