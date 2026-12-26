import {check, ID, SHA, valid} from "./protocol.mjs";

const roleOperations = {
  dispatch: ["reserve", "submit", "status"],
  retrieve: ["discover", "status", "fetch", "deliver"],
  pipeline: ["input_read", "runtime", "response", "failure"],
  operator: ["inspect", "content", "discard", "close", "cleanup", "housekeeping", "assign"],
};

export async function authenticate(request, env) {
  const match = /^Bearer ([A-Za-z0-9._~+/=-]{32,512})$/.exec(request.headers.get("Authorization") ?? "");
  check(match, "authentication_required", 401);
  let records;
  try {
    const existing = JSON.parse(env.AUTOSCRIBE_PRINCIPALS);
    const editorial = JSON.parse(env.AUTOSCRIBE_EDITORIAL_PRINCIPALS);
    check(Array.isArray(editorial) && editorial.every(record =>
      ["dispatch", "retrieve", "operator"].includes(record.role) && valid(ID, record.owner_id)),
      "authorization_configuration", 503);
    records = [...existing.filter(record => record.role === "pipeline"), ...editorial];
  } catch { check(false, "authorization_configuration", 503); }
  check(Array.isArray(records) && records.length > 0 && records.length <= 32, "authorization_configuration", 503);
  const credential = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(match[1])));
  const matches = [];
  for (const record of records) {
    check(record && valid(SHA, record.token_sha256), "authorization_configuration", 503);
    const hash = Uint8Array.from(record.token_sha256.match(/../g), byte => parseInt(byte, 16));
    if (crypto.subtle.timingSafeEqual(hash, credential)) matches.push(record);
  }
  check(matches.length === 1 && matches[0].enabled === true, "authentication_required", 401);
  const actor = matches[0];
  check(valid(ID, actor.id) && Object.hasOwn(roleOperations, actor.role) && Array.isArray(actor.grants),
    "authorization_configuration", 503);
  // Pass only the authorization context to the service layer.
  if (actor.owner_id !== undefined) check(valid(ID, actor.owner_id), "authorization_configuration", 503);
  return {id: actor.id, role: actor.role, ownerId: actor.owner_id ?? null, originId: actor.origin_id ?? null, grants: actor.grants};
}

export function authorize(actor, operation, {server, ownerId} = {}) {
  check(roleOperations[actor.role]?.includes(operation), "forbidden", 403);
  if (actor.role === "pipeline") {
    check(actor.grants.some(grant => grant && Array.isArray(grant.operations) &&
      grant.operations.includes(operation) && valid(ID, server) && grant.server === server), "forbidden", 403);
    return;
  }
  check(ownerId !== undefined && ownerId !== null && actor.ownerId === ownerId &&
    actor.grants.some(grant => grant && Array.isArray(grant.operations) &&
      grant.operations.includes(operation) && grant.owner_id === ownerId), "forbidden", 403);
}
