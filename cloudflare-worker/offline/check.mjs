import assert from "node:assert/strict";
import {AsyncLocalStorage} from "node:async_hooks";
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {createHash, randomUUID, timingSafeEqual, webcrypto} from "node:crypto";
import {checkReturns} from "./returns-check.mjs";
import worker from "../src/index.mjs";
import {canonical,encode,frame,LINE,MIME,readFrames,SHA,sha256,TRANSFER} from "../src/protocol.mjs";

const subtle = webcrypto.subtle;
subtle.timingSafeEqual = (a,b) => timingSafeEqual(Buffer.from(a),Buffer.from(b));
Object.defineProperty(globalThis,"crypto",{configurable:true,value:{
  subtle,randomUUID,
  DigestStream: class extends WritableStream {
    constructor(name) {
      const hash = createHash(name.replace("-",""));
      let resolve;
      const digest = new Promise(done => { resolve = done; });
      super({write(chunk) { hash.update(chunk); },close() { resolve(hash.digest()); },abort() { resolve(new Uint8Array()); }});
      this.digest = digest;
    }
  },
}});

globalThis.FixedLengthStream = class extends TransformStream {
  constructor(size) {
    let actual = 0;
    super({
      transform(chunk,controller) { actual+=chunk.length; assert.ok(actual<=size); controller.enqueue(chunk); },
      flush() { assert.equal(actual,size); },
    });
  }
};

const project = "book", origin = "machine", server = "biznet";
const tokens = {dispatch:"dispatch_fixture_token_0123456789012",retrieve:"retrieve_fixture_token_0123456789012",
  pipeline:"pipeline_fixture_token_0123456789012",wrong:"wrong_origin_fixture_token_01234567890",
  other:"other_server_fixture_token_01234567890",operator:"operator_fixture_token_0123456789012"};
const rows = [
  ["dispatch","dispatch",origin,null,["reserve","submit","status"]],
  ["retrieve","retrieve",origin,null,["discover","fetch","deliver"]],
  ["pipeline","pipeline",null,server,["input_read","response","failure","runtime"]],
  ["wrong","dispatch","other-machine",null,["reserve","submit","status"]],
  ["other","pipeline",null,"other-server",["input_read","response","failure","runtime"]],
  ["operator","operator",null,null,["inspect","cleanup","discard","close"]],
];
const principals = await Promise.all(rows.map(async ([id,role,origin,server,operations]) =>
  ({id,role,enabled:true,token_sha256:await sha256(encode.encode(tokens[id])),grants:[{project,origin,server,operations}]})));

function binding() {
  const child = spawn("/home/jeremy/Python3.13Env/bin/python",[new URL("./sqlite_binding.py",import.meta.url).pathname],
    {stdio:["pipe","pipe","inherit"]});
  const pending = [];
  createInterface({input:child.stdout}).on("line",line => {
    const {resolve,reject} = pending.shift();
    const response = JSON.parse(line);
    if (response.error) reject(new Error(response.error));
    else resolve(response.result);
  });
  const rpc = input => new Promise((resolve,reject) => {
    pending.push({resolve,reject});
    child.stdin.write(JSON.stringify(input)+"\n");
  });
  return {rpc,close:()=>child.stdin.end()};
}

const requestMetrics = new AsyncLocalStorage();
const maxima = new Map();
function counters() { return {d1:0,sql:0,r2:0,external:0,sqliteWrites:0,returnedRows:0,r2Put:0,r2Get:0,r2Head:0,r2Delete:0,r2List:0}; }
function harness(sql) {
  const counts = counters();
  const hooks = {cap:Infinity};
  const objects = new Map();
  function count(kind,statements = 0) {
    const current = requestMetrics.getStore();
    counts[kind]++;
    counts.sql += statements;
    if (current) {
      current[kind]++;
      current.sql += statements;
    }
    if ((current ?? counts).d1+(current ?? counts).r2 > hooks.cap) throw new Error("offline internal binding limit");
  }
  function work(results) {
    for (const result of results) {
      for (const target of [counts,requestMetrics.getStore()].filter(Boolean)) {
        target.sqliteWrites += result.meta.sqlite_writes;
        target.returnedRows += result.meta.returned;
      }
    }
  }
  const execute = async (stmt,mode) => {
    count("d1",1);
    if (hooks.beforeSQL) await hooks.beforeSQL(stmt);
    const result = await sql.rpc(stmt);
    work([result]);
    return mode === "first" ? result.results[0] ?? null : result;
  };
  const DB = {
    prepare(text) {
      const stmt = {type:"statement",sql:text,params:[]};
      return {
        bind(...params) { stmt.params=params; return this; },
        run:()=>execute(stmt,"run"),first:()=>execute(stmt,"first"),all:()=>execute(stmt,"all"),stmt,
      };
    },
    async batch(items) {
      count("d1",items.length);
      if (hooks.failBatch) throw new Error("fixture batch failure");
      const results = await sql.rpc({type:"batch",items:items.map(item=>item.stmt)});
      work(results);
      return results;
    },
  };
  function r2(kind) {
    count("r2");
    counts[kind]++;
    const current = requestMetrics.getStore();
    if (current) current[kind]++;
  }
  const EVIDENCE = {
    async put(key,data,options) {
      r2("r2Put");
      if (hooks.beforePut) await hooks.beforePut(key);
      if (objects.has(key)) return null;
      const bytes = data instanceof ReadableStream ? new Uint8Array(await new Response(data).arrayBuffer()) : data;
      const hash = await sha256(bytes);
      assert.equal(hash,options.sha256);
      const object = {key,size:bytes.length,checksums:{sha256:Buffer.from(hash,"hex")},uploaded:new Date(),
        arrayBuffer:async()=>bytes,get body() { return new Blob([bytes]).stream(); }};
      objects.set(key,object);
      if (hooks.afterPut) await hooks.afterPut(object);
      return hooks.badPut ? {...object,size:object.size+1} : object;
    },
    async get(key) {
      r2("r2Get");
      if (hooks.get) return hooks.get(key,objects.get(key));
      return objects.get(key) ?? null;
    },
    async head(key) { r2("r2Head"); return objects.get(key) ?? null; },
    async list({prefix,limit}) {
      r2("r2List");
      const matching = [...objects.values()].filter(object=>object.key.startsWith(prefix));
      return {objects:matching.slice(0,limit),truncated:matching.length>limit};
    },
    async delete(keys) {
      r2("r2Delete");
      if (hooks.beforeDelete) await hooks.beforeDelete(keys);
      for (const key of Array.isArray(keys) ? keys : [keys]) objects.delete(key);
    },
  };
  const env = {DB,EVIDENCE,AUTOSCRIBE_DISPATCH_ENABLED:"true",AUTOSCRIBE_RESPONSE_ENABLED:"true",AUTOSCRIBE_PRINCIPALS:JSON.stringify(principals),AUTOSCRIBE_SERVER_IDS:'["biznet"]',
    AUTOSCRIBE_CURSOR_KEY:"offline_cursor_fixture_key_0123456789012",
    AUTOSCRIBE_NOTIFICATION_TARGETS:JSON.stringify({book:{url:"https://biznet.invalid/inbox",token:tokens.pipeline}})};
  globalThis.fetch = async (url,request) => {
    count("external");
    assert.equal(url.href,"https://biznet.invalid/inbox");
    assert.equal(request.redirect,"manual");
    assert.equal(request.headers["Content-Type"],MIME);
    assert.equal(JSON.parse(new TextDecoder().decode(request.body)).type,"input_available");
    if (hooks.failNotify) throw new Error("fixture connection interrupted");
    return new Response(null,{status:202});
  };
  return {env,counts,objects,hooks,reset:()=>Object.keys(counts).forEach(k=>{counts[k]=0;})};
}

const sql = binding();
const exec = (sqlText,...params) => sql.rpc({type:"statement",sql:sqlText,params});
const fixture = harness(sql);
const assertStage = async (id,stage) => assert.equal((await exec("SELECT stage FROM jobs WHERE id=?",id)).results[0].stage,stage);
const messages = [];
function stream(lines,fragment=false,interrupt=false) {
  let index=0,position=0;
  return new ReadableStream({
    pull(controller) {
      if (index === lines.length) {
        if (interrupt) controller.error(new Error("fixture connection lost before EOF"));
        else controller.close();
        return;
      }
      const part = lines[index];
      const end = fragment ? Math.min(part.length,position+17) : part.length;
      controller.enqueue(part.subarray(position,end));
      position=end;
      if (position===part.length) { position=0; index++; }
    },
  });
}
async function call(path, data, kind="dispatch", options={}) {
  const headers = {Authorization:"Bearer "+tokens[kind],Accept:options.accept ?? MIME};
  if (data) headers["Content-Type"] = options.media ?? MIME;
  const stats = counters();
  const response = await requestMetrics.run(stats,() => worker.fetch(new Request("https://worker.invalid"+path,{
    method:options.method ?? (data?"POST":"GET"),headers,
    ...(data ? {body:data instanceof ReadableStream?data:frame(data),duplex:"half"} : {}),
  }),fixture.env,{waitUntil(task){messages.push(task);}}));
  const route = path.startsWith("/pipeline/") ? (path.endsWith("/return") ? "pipeline-return" : "pipeline-input") :
    path.startsWith("/operator/jobs/") ? "operator-inspection" : path;
  const previous = maxima.get(route) ?? counters();
  maxima.set(route,Object.fromEntries(Object.keys(stats).map(k=>[k,Math.max(stats[k],previous[k])])));
  if (options.headersOnly) return {status:response.status,response};
  const text = await response.text();
  return {status:response.status,text,rows:text.trim().split("\n").filter(Boolean).map(line=>JSON.parse(line))};
}
let serial=0;
function slug(n) { return "psg_"+n.toString(16).toUpperCase().padStart(16,"0"); }
async function submission(n,body="x\r\nβ") {
  const tag = ++serial;
  const slugs = Array.from({length:n},(_,i)=>slug(tag*1000+i)).reverse();
  const files = slugs.map(slug=>({slug,body:slug+".md"}));
  const key = {project_id:project,source_commit_sha:tag.toString(16).padStart(40,"0"),plan:"edit",slugs};
  const manifest = {project_id:project,source_commit_sha:key.source_commit_sha,plan:"edit",
    submission_key:await sha256(encode.encode(canonical(key))),files};
  const package_sha256=await sha256(encode.encode(canonical({manifest,bodies:Object.fromEntries(files.map(file=>[file.body,body]))})));
  const handshake = {type:"handshake",origin_id:origin,...key,submission_key:manifest.submission_key,package_sha256};
  const digest = await sha256(encode.encode(body));
  return {handshake,lines:id=>[
    frame({type:"manifest",job_id:id,origin_id:origin,manifest,package_sha256}),
    ...slugs.map(slug=>frame({type:"body",slug,body,bytes:encode.encode(body).length,body_sha256:digest})),
    frame({type:"transfer_end",job_id:id,count:n,package_sha256}),
  ]};
}
async function reserve(batch) {
  const response = await call("/jobs/handshake",batch.handshake);
  assert.equal(response.status,200,JSON.stringify(response));
  assert.equal(response.rows[0].fresh,true);
  assert.match(response.rows[0].package_sha256,SHA);
  return response.rows[0].job_id;
}
async function upload(id,batch,options={}) {
  const lines = batch.lines(id);
  if (options.extra) lines.push(frame({type:"unexpected"}));
  if (options.truncated) lines[lines.length-1] = lines.at(-1).subarray(0,-1);
  return call("/jobs",stream(lines,options.fragment,options.interrupt),options.kind);
}

try {
  await sql.rpc({type:"migrate",index:0});
  await sql.rpc({type:"migrate",index:1});
  const legacy = randomUUID();
  await exec("INSERT INTO jobs(id,project,origin,commit_sha,plan,slugs,submission_key,package_sha256) VALUES(?,?,?,?,?,?,?,?)",
    legacy,project,origin,"a".repeat(40),"edit",JSON.stringify([slug(1)]),"b".repeat(64),"a".repeat(64));
  const legacyBytes = frame({type:"manifest",fixture:"legacy"});
  const legacyHash = await sha256(legacyBytes);
  const legacyKey = `forensic/${legacy}/input/00000000.ndjson`;
  await fixture.env.EVIDENCE.put(legacyKey,legacyBytes,{sha256:legacyHash});
  await exec(`INSERT INTO input_records(job_id,ordinal,kind,object_key,object_bytes,object_sha256,stored_at,expires_at)
    VALUES(?,0,'manifest',?,?,?,'2026-12-01T00:00:00.000Z','2026-12-31T00:00:00.000Z')`,
    legacy,legacyKey,legacyBytes.length,legacyHash);
  await sql.rpc({type:"migrate",index:2});
  assert.equal((await exec("SELECT count(*) AS n FROM public_job_identity WHERE id=?",legacy)).results[0].n,1);
  assert.equal((await exec("SELECT count(*) AS n FROM job_events WHERE job_id=?",legacy)).results[0].n,2);
  assert.equal((await call("/plans",null)).status,503);
  await exec("INSERT INTO dispatch_catalogue VALUES(?,?,?,?,?)",project,"edit","pln_TEST","Edit fixture","test-rev");
  const beforeUpgrade = await submission(1);
  const priorJob = await reserve(beforeUpgrade);
  assert.equal((await upload(priorJob,beforeUpgrade)).status,202);
  await sql.rpc({type:"migrate",index:3});
  await assertStage(priorJob,"queued");
  assert.equal((await call("/operator/jobs/"+legacy,null,"operator")).rows[0].inputs[0].evidence,"checksum_matches");
  assert.equal((await call("/pipeline/jobs/"+priorJob+"/input/1",null,"pipeline")).status,200);
  const fresh = binding();
  try {
    for (let index=0;index<4;index++) await fresh.rpc({type:"migrate",index});
    assert.equal((await fresh.rpc({sql:"PRAGMA integrity_check"})).results[0].integrity_check,"ok");
  } finally { fresh.close(); }

  fixture.env.AUTOSCRIBE_DISPATCH_ENABLED="false";
  assert.equal((await call("/plans",null)).status,503);
  fixture.env.AUTOSCRIBE_DISPATCH_ENABLED="true";
  assert.deepEqual((await call("/plans",null)).rows,[
    {label:"Edit fixture",plan_id:"pln_TEST",slug:"edit",type:"plan"},{count:1,next_cursor:null,type:"page_end"},
  ]);
  assert.equal((await call("/plans",null,"dispatch",{accept:"application/json"})).rows[0].schema,"autoscribe.plan-index.v1");
  fixture.env.AUTOSCRIBE_RESPONSE_ENABLED="false";
  assert.equal((await call("/responses/collect",{type:"collect",jobs:[]},"retrieve")).status,503);
  fixture.env.AUTOSCRIBE_RESPONSE_ENABLED="true";

  for (const [n,body] of [[1,"x\r\nβ"],[21,"x"],[22,"x"],[23,"x"],[180,""],[2,"X".repeat(2*1024*1024)]]) {
    const batch = await submission(n,body);
    fixture.reset();
    const id = await reserve(batch);
    assert.equal(fixture.counts.d1,2);
    fixture.reset();
    const result = await upload(id,batch,{fragment:n===1});
    assert.equal(result.status,202,JSON.stringify(result));
    assert.equal(fixture.counts.d1,6+Math.ceil((n+2)/16));
    assert.equal(fixture.counts.r2,2*n+2);
    assert.equal(fixture.counts.external,1);
    console.log("UPLOAD",n,"body_utf8_bytes",encode.encode(body).length,JSON.stringify(fixture.counts));
    if (n===22) {
      assert.ok(fixture.counts.d1<50);
      const input = await call("/pipeline/jobs/"+id+"/input/1",null,"pipeline");
      assert.equal(input.status,200);
      assert.deepEqual(input.rows[0],JSON.parse(new TextDecoder().decode(batch.lines(id)[1])));
      assert.equal((await call("/pipeline/jobs/"+id+"/input/1",null,"other")).status,404);
    }
  }

  const colliding = await submission(1);
  const reserved = await Promise.all([call("/jobs/handshake",colliding.handshake),call("/jobs/handshake",colliding.handshake)]);
  assert.deepEqual(reserved.map(r=>r.status).sort(),[200,409]);
  const concurrent = reserved.find(r=>r.status===200).rows[0].job_id;
  assert.equal((await upload(concurrent,colliding,{kind:"wrong"})).status,404);
  fixture.reset();
  fixture.hooks.failNotify = true;
  const competing = await Promise.all([upload(concurrent,colliding),upload(concurrent,colliding)]);
  delete fixture.hooks.failNotify;
  assert.deepEqual(competing.map(r=>r.status).sort(),[202,409]);
  assert.equal(fixture.counts.external,1);
  assert.equal((await exec("SELECT outcome FROM notifications WHERE job_id=?",concurrent)).results[0].outcome,"transport_error");
  assert.equal((await upload(concurrent,colliding)).status,409);
  assert.equal(fixture.counts.external,1);

  for (const issue of ["interrupt","extra","truncated","failBatch","badPut","disposition","digest"]) {
    const batch = await submission(1);
    if (issue==="digest") batch.handshake.package_sha256="0".repeat(64);
    const id = await reserve(batch);
    fixture.reset();
    if (issue==="failBatch" || issue==="badPut") fixture.hooks[issue]=true;
    if (issue==="disposition") fixture.hooks.afterPut=async()=>{
      delete fixture.hooks.afterPut;
      await exec("UPDATE jobs SET disposition='abandoned',disposition_at='2026-12-21T00:00:00.000Z' WHERE id=?",id);
    };
    if (issue==="digest") {
      const make = batch.lines;
      batch.lines=id=>{
        const lines=make(id);
        for (const index of [0,lines.length-1]) {
          const row=JSON.parse(new TextDecoder().decode(lines[index]));
          row.package_sha256="0".repeat(64);
          lines[index]=frame(row);
        }
        return lines;
      };
    }
    assert.notEqual((await upload(id,batch,{[issue]:true})).status,202);
    delete fixture.hooks[issue];
    assert.equal(fixture.counts.external,0);
    await assertStage(id,"incomplete");
    assert.ok([...fixture.objects.keys()].some(key=>key.startsWith("forensic/"+id+"/")));
    console.log("FAILURE",issue,JSON.stringify(fixture.counts));
  }

  for (const issue of ["reordered","duplicated","missing","wrong-manifest"]) {
    const batch = await submission(2);
    const id = await reserve(batch);
    const lines = batch.lines(id);
    if (issue==="reordered") [lines[1],lines[2]]=[lines[2],lines[1]];
    if (issue==="duplicated") lines[2]=lines[1];
    if (issue==="missing") lines.splice(1,1);
    if (issue==="wrong-manifest") {
      const row = JSON.parse(new TextDecoder().decode(lines[0]));
      lines[0] = frame({...row,origin_id:"other-machine"});
    }
    fixture.reset();
    assert.equal((await call("/jobs",stream(lines))).status,400);
    assert.equal(fixture.counts.external,0);
    await assertStage(id,issue==="wrong-manifest" ? "handshake" : "incomplete");
    console.log("FAILURE",issue,JSON.stringify(fixture.counts));
  }

  const reservations = [];
  for (let i=0;i<35;i++) reservations.push(await reserve(await submission(1)));
  const unknown = randomUUID();
  const control = {type:"status",origin_id:origin,projects:[{project_id:project,tagged_job_ids:[unknown]}]};
  const before = await call("/jobs/status",control);
  assert.equal(before.status,200);
  const cursor = before.rows.at(-1).next_cursor;
  assert.ok(cursor);
  const sorted = reservations.sort();
  const victim = sorted.at(-1);
  assert.ok(!before.rows.some(row=>row.job_id===victim));
  await exec("UPDATE jobs SET stage='incomplete' WHERE id=?",victim);
  await exec("DELETE FROM jobs WHERE id=?",victim);
  const late = await reserve(await submission(1));
  let page = before;
  const all = [];
  do {
    all.push(...page.rows.slice(0,-1));
    const next = page.rows.at(-1).next_cursor;
    if (!next) break;
    page = await call("/jobs/status",{...control,cursor:next});
    assert.equal(page.status,200);
  } while (true);
  assert.equal(all.find(row=>row.job_id===victim)?.state,"handshake");
  assert.equal(all.find(row=>row.job_id===unknown)?.state,"unknown");
  assert.ok(all.some(row=>row.job_id===legacy && row.state==="incomplete"));
  assert.ok(!all.some(row=>row.job_id===late));
  assert.equal(new Set(all.map(row=>row.job_id)).size,all.length);
  assert.equal((await call("/jobs/status",{...control,projects:[{project_id:project,tagged_job_ids:[]}],cursor})).status,409);
  const discovered = await call("/jobs/acceptances",{type:"discover",project_id:project,origin_id:origin,tagged_job_ids:[unknown]},"retrieve");
  assert.equal(discovered.status,200);
  const recent = await submission(1);
  const recentID = await reserve(recent);
  const lookup = await call("/jobs/lookup",{type:"lookup",origin_id:origin,project_id:project,submission_key:recent.handshake.submission_key});
  assert.equal(lookup.rows[0].job_id,recentID);

  // The first modeled 1,000 internal-binding ceiling for this path is 481
  // files. At that point the verified input may already be sealed and the
  // single notification attempt claimed; bookkeeping must never replay it.
  const fits = await submission(480,"");
  const fitsID = await reserve(fits);
  fixture.reset();
  fixture.hooks.cap=1000;
  assert.equal((await upload(fitsID,fits)).status,202);
  assert.equal(fixture.counts.d1+fixture.counts.r2,999);
  console.log("MODELED_OK",480,JSON.stringify(fixture.counts));
  fixture.hooks.cap=Infinity;
  const large = await submission(481,"");
  const largeID = await reserve(large);
  fixture.reset();
  fixture.hooks.cap=1000;
  assert.equal((await upload(largeID,large)).status,503);
  assert.equal(fixture.counts.d1+fixture.counts.r2,1001);
  assert.equal(fixture.counts.external,1);
  console.log("MODELED_LIMIT",481,JSON.stringify(fixture.counts));
  fixture.hooks.cap=Infinity;
  assert.equal((await exec("SELECT outcome FROM notifications WHERE job_id=?",largeID)).results[0].outcome,"uncertain");
  assert.equal((await upload(largeID,large)).status,409);

  const exact = frame({a:"x".repeat(LINE-9)});
  assert.equal(exact.length,LINE);
  async function consume(lines) {
    const request = new Request("https://worker.invalid",{
      method:"POST",headers:{"Content-Type":MIME},body:stream(lines),duplex:"half",
    });
    let count=0;
    for await (const record of readFrames(request)) count+=record.bytes.length;
    return count;
  }
  assert.equal(await consume(Array(8).fill(exact)),TRANSFER);
  await assert.rejects(consume([...Array(8).fill(exact),frame({x:1})]),/transfer_too_large/);
  await assert.rejects(consume([frame({a:"x".repeat(LINE-8)})]),/line_too_large/);
  await assert.rejects(consume([new Uint8Array([123,34,255,34,58,49,125,10])]),/invalid_frame/);
  await assert.rejects(consume([encode.encode('{"a":1,"a":2}\n')]),/duplicate_json_key/);
  assert.equal((await exec("PRAGMA integrity_check")).results[0].integrity_check,"ok");
  const pinnedClient = process.env.AUTOSCRIBE_PINNED_CLIENT ?? "/home/jeremy/Codex/autoscribe-client";
  await checkReturns({call,exec,fixture,project,origin,stream,reserve,submission,upload,assertStage,randomUUID,pinnedClient});
  await Promise.all(messages);
  console.log("ROUTE_MAXIMA",JSON.stringify(Object.fromEntries(maxima)));
  console.log("Offline checks passed.");
} finally {
  sql.close();
}
