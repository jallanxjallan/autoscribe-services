export const MIME = "application/x-ndjson";
export const PAGE = 4 * 1024 * 1024;
export const LINE = 8 * 1024 * 1024;
export const TRANSFER = 64 * 1024 * 1024;
export const ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
export const ULID = /^[0-7][0-9A-HJKMNP-TV-Z]{25}$/;

// Encode the 48-bit millisecond timestamp and 80 bits from Web Crypto.
export function newJobId() {
  let value = BigInt(Date.now());
  if (value < 0n || value >= (1n << 48n)) throw new RangeError("ULID timestamp out of range");
  for (const byte of crypto.getRandomValues(new Uint8Array(10))) {
    value = (value << 8n) | BigInt(byte);
  }
  let encoded = "";
  for (let index = 0; index < 26; index++) {
    encoded = CROCKFORD[Number(value & 31n)] + encoded;
    value >>= 5n;
  }
  return encoded;
}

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
  let stringStart = 0, stringEnd = 0;
  // JSON.parse has validated the grammar. Walk only the structure to detect
  // duplicate keys, without recursive descent or backtracking over body text.
  for (let i=0; i<text.length; i++) {
    const token = text[i];
    if (token === '"') {
      stringStart = i;
      let quote = i;
      for (;;) {
        quote = text.indexOf('"',quote+1);
        check(quote >= 0,"invalid_frame");
        let slash = quote-1;
        while (text[slash] === "\\") slash--;
        if ((quote-1-slash)%2 === 0) break;
      }
      stringEnd = quote+1;
      i = quote;
    } else if (token === "{" || token === "[") {
      nesting.push(token === "{" ? new Set() : null);
    } else if (token === "}" || token === "]") {
      nesting.pop();
    } else if (token === ":") {
      const keys = nesting.at(-1);
      const key = JSON.parse(text.slice(stringStart,stringEnd));
      check(keys && !keys.has(key),"duplicate_json_key");
      keys.add(key);
    }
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

export async function* readFrames(request, totalLimit = TRANSFER, lineLimit = LINE) {
  check(request.headers.get("Content-Type")?.split(";")[0].trim() === MIME &&
    (!request.headers.has("Content-Encoding") || request.headers.get("Content-Encoding") === "identity") &&
    request.body, "invalid_content_type", 415);
  const reader = request.body.getReader();
  let bytes = 0, used = 0;
  let line = new Uint8Array(Math.min(4096, lineLimit));
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      bytes += value.length;
      check(bytes <= totalLimit, "transfer_too_large", 413);
      let start = 0;
      while (start < value.length) {
        const end = value.indexOf(10, start);
        const stop = end < 0 ? value.length : end + 1;
        const length = used + stop - start;
        check(length <= lineLimit && (end >= 0 || length < lineLimit), "line_too_large", 413);
        if (length > line.length) {
          const next = new Uint8Array(Math.min(lineLimit, Math.max(length,line.length * 2)));
          next.set(line.subarray(0,used));
          line = next;
        }
        line.set(value.subarray(start,stop),used);
        used = length;
        start = stop;
        if (end >= 0) {
          const complete = line.subarray(0,used);
          line = new Uint8Array(Math.min(4096,lineLimit));
          used = 0;
          yield {bytes:complete, value:parseFrame(complete,lineLimit)};
        }
      }
    }
    check(used === 0, "truncated_frame");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function clientControl(request) {
  const records = readFrames(request,PAGE,Math.min(PAGE,LINE));
  try {
    const first = await records.next();
    check(!first.done && (await records.next()).done, "expected_one_control");
    return first.value.value;
  } finally {
    await records.return();
  }
}

export function pageReply(records, cursor = null) {
  const lines = records.map(frame);
  lines.push(frame({type:"page_end",count:records.length,next_cursor:cursor}));
  check(lines.reduce((size,line) => size+line.length,0) <= PAGE,"page_too_large",503);
  return new Response(new Blob(lines), {headers:{"Content-Type":MIME,"Cache-Control":"no-store",
    "X-Content-Type-Options":"nosniff"}});
}
