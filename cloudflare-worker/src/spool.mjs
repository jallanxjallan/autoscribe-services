import {createObject,objectMatches} from "./storage.mjs";
import {check,frame,hex,LINE,sha256,TRANSFER} from "./protocol.mjs";

export const stagePrefix = (job,claim) => `forensic/${job}/return-stage/${claim}/`;

export function responseSpool(env, job, claim) {
  const prefix = stagePrefix(job,claim);
  const parts = [];
  const hash = new crypto.DigestStream("SHA-256");
  const writer = hash.getWriter();
  const digest = hash.digest.then(hex, () => null);
  let length = 0;
  return {
    async append(record) {
      const bytes = frame(record);
      check(bytes.length <= LINE && length + bytes.length <= TRANSFER,"response_transfer_too_large",413);
      const sha = await sha256(bytes);
      const key = prefix+String(parts.length).padStart(8,"0")+".ndjson";
      await createObject(env,key,bytes,bytes.length,sha,false);
      await writer.write(bytes);
      parts.push({key,size:bytes.length,sha});
      length += bytes.length;
    },
    async finish(manifest) {
      await writer.close();
      const sha256 = await digest;
      check(sha256,"response_spool_digest_unavailable",503);
      return {manifest,bytes:length,sha256,open:() => readParts(env,parts)};
    },
    async abort() {
      await writer.abort().catch(() => {});
    },
    async cleanup() {
      for (let i=0;i<parts.length;i+=1000) await env.EVIDENCE.delete(parts.slice(i,i+1000).map(part=>part.key));
    },
  };
}

function readParts(env, parts) {
  let index = 0, reader, ended = false;
  return new ReadableStream({
    async pull(controller) {
      try {
        for (;;) {
          if (!reader) {
            if (index === parts.length) { controller.close(); return; }
            const part = parts[index++];
            const object = await env.EVIDENCE.get(part.key);
            if (ended) {
              if (object) await object.body.cancel().catch(() => {});
              return;
            }
            if (!objectMatches(object,part.size,part.sha)) {
              if (object) await object.body.cancel().catch(() => {});
              check(false,"response_spool_unavailable",503);
            }
            reader = object.body.getReader();
          }
          const current = reader;
          const data = await current.read();
          if (ended) return;
          if (!data.done) { controller.enqueue(data.value); return; }
          current.releaseLock();
          reader = undefined;
        }
      } catch (error) {
        if (!ended) controller.error(error);
        if (reader) await reader.cancel().catch(() => {});
      }
    },
    async cancel(reason) {
      ended = true;
      if (reader) await reader.cancel(reason).catch(() => {});
    },
  },{highWaterMark:0});
}
