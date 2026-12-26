// receiver.mjs
var receiver_default = { async fetch(request, env) {
  if (request.method !== "POST" || new URL(request.url).pathname !== "/notification") return new Response(null, { status: 404 });
  const enc = new TextEncoder(), auth = enc.encode(request.headers.get("Authorization") || ""), expected = enc.encode("Bearer " + env.INGRESS);
  if (!env.INGRESS || auth.length !== expected.length || !crypto.subtle.timingSafeEqual(auth, expected)) return new Response(null, { status: 403 });
  if (request.headers.get("Content-Type") !== "application/x-ndjson" || !request.body) return new Response(null, { status: 415 });
  const reader = request.body.getReader(), body = new Uint8Array(4096);
  let size = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (size + value.length > body.length) {
        await reader.cancel();
        return new Response(null, { status: 413 });
      }
      body.set(value, size);
      size += value.length;
    }
    const text = new TextDecoder("utf-8", { fatal: true }).decode(body.subarray(0, size));
    if (!text.endsWith("\n") || /[\r\n]/.test(text.slice(0, -1))) return new Response(null, { status: 400 });
    const v = JSON.parse(text);
    if (Object.keys(v).sort().join(",") !== "job_id,origin_id,package_sha256,project_id,source_commit_sha,type" || v.type !== "input_available" || v.project_id !== "autoscribe-dev-004" || v.origin_id !== "worker005-desk" || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(v.job_id) || !/^[a-f0-9]{40}$/.test(v.source_commit_sha) || !/^[a-f0-9]{64}$/.test(v.package_sha256)) return new Response(null, { status: 400 });
    console.log("notification-received", v.job_id);
    return new Response(null, { status: 204 });
  } catch {
    return new Response(null, { status: 400 });
  }
} };
export {
  receiver_default as default
};
//# sourceMappingURL=receiver.js.map
