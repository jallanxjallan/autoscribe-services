export const MIME = "application/x-ndjson";
export const PAGE = 4 * 1024 * 1024;
export const LINE = 8 * 1024 * 1024;
export const TRANSFER = 64 * 1024 * 1024;
export const ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
export const SHA = /^[0-9a-f]{64}$/;
export const SLUG = /^[a-z]{3}_[0-9A-HJKMNP-TV-Z]{16}$/;
export const encode = new TextEncoder();

export class Fault extends Error {
  constructor(status, code, details = {}) {
    super(code);
    this.status = status;
    this.details = details;
  }
}

export function check(condition, code = "invalid_request", status = 400) {
  if (!condition) throw new Fault(status, code);
}

export function valid(pattern, value) {
  return typeof value === "string" && pattern.exec(value)?.[0] === value;
}

export function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") {
    return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }
  return JSON.stringify(value);
}

export function hex(buffer) {
  return Array.from(new Uint8Array(buffer), b => b.toString(16).padStart(2, "0")).join("");
}

export async function sha256(bytes) {
  return hex(await crypto.subtle.digest("SHA-256", bytes));
}

export function frame(value) {
  return encode.encode(canonical(value) + "\n");
}

export function fields(value, keys) {
  return value !== null && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
}

// A stream parser supplies a single complete line including its LF.
export function parseFrame(bytes, limit = LINE) {
  check(bytes instanceof Uint8Array && bytes.length > 1 && bytes.length <= limit &&
    bytes.at(-1) === 10, "invalid_frame");
  let text, value;
  try {
    text = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(bytes);
    value = JSON.parse(text);
  } catch {
    throw new Fault(400, "invalid_frame");
  }
  check(value && typeof value === "object" && !Array.isArray(value) &&
    !text.slice(0, -1).includes("\n") && !text.includes("\r"), "invalid_frame");
  const nesting = [];
  const tokens = /"(?:[^"\\]|\\.)*"|[{}\[\]:]/gs;
  let last;
  for (const match of text.matchAll(tokens)) {
    const token = match[0];
    if (token === "{" || token === "[") nesting.push(token === "{" ? new Set() : null);
    else if (token === "}" || token === "]") nesting.pop();
    else if (token === ":") {
      const keys = nesting.at(-1);
      const key = JSON.parse(last);
      check(keys && !keys.has(key), "duplicate_json_key");
      keys.add(key);
    }
    last = token;
  }
  return value;
}

export async function control(request) {
  check(request.headers.get("Content-Type")?.split(";")[0].trim() === MIME &&
    (!request.headers.has("Content-Encoding") || request.headers.get("Content-Encoding") === "identity") &&
    request.body, "invalid_content_type", 415);
  // Infrastructure-only operator controls are deliberately limited to a small
  // single record. Client route limits are owned by the later route orders.
  const reader = request.body.getReader();
  const buffer = new Uint8Array(4096);
  let offset = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      check(offset + value.length <= buffer.length, "control_too_large", 413);
      buffer.set(value, offset);
      offset += value.length;
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  return parseFrame(buffer.subarray(0, offset), buffer.length);
}

export function reply(record, status = 200) {
  return new Response(frame(record), {status, headers: {"Content-Type": MIME, "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff"}});
}
