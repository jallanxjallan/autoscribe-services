import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {canonical,encode,frame,sha256} from "../src/protocol.mjs";

export async function checkReturns({call,exec,fixture,project,origin,stream,reserve,submission,upload,assertStage,randomUUID,pinnedClient}) {
  async function sealed(n=1) {
    const batch=await submission(n);
    const id=await reserve(batch);
    assert.equal((await upload(id,batch)).status,202);
    return {batch,id};
  }

  async function success(sealedJob,body="Output\r\n𝄞 β",runtime) {
    const {id,batch}=sealedJob;
    const binding=batch.handshake;
    const digest=await sha256(encode.encode(body));
    const files=binding.slugs.map(slug=>({slug,body_sha256:digest}));
    const unsigned={job_id:id,project_id:project,source_commit_sha:binding.source_commit_sha,plan:binding.plan,
      package_sha256:binding.package_sha256,response_id:"output_"+id,files};
    const manifest={...unsigned,response_sha256:await sha256(encode.encode(canonical(unsigned)))};
    const identity={job_id:id,project_id:project,origin_id:origin,response_id:manifest.response_id,
      response_sha256:manifest.response_sha256};
    const outer={type:"pipeline_result",job_id:id,project_id:project,origin_id:origin,
      runtime_redis_id:runtime ?? "call:opaque/"+id,manifest};
    const bodies=files.map(({slug,body_sha256})=>({type:"body",response_id:manifest.response_id,slug,body_sha256,
      bytes:encode.encode(body).length,body}));
    const end={...identity,type:"transfer_end",count:files.length};
    return {id,identity,manifest,outer,bodies,end,lines:[frame(outer),...bodies.map(frame),frame(end)]};
  }
  const returnPath = id=>"/pipeline/jobs/"+id+"/return";
  const send=(result,kind="pipeline",lines=result.lines,interrupt=false)=>{
    return call(returnPath(result.id),stream(lines,true,interrupt),kind);
  };
  const discover=(response,cursor)=>call("/jobs/acceptances",
    {type:"discover",origin_id:origin,project_id:project,tagged_job_ids:[response.id],...(cursor?{cursor}:{})},"retrieve");
  const collect=(jobs,cursor)=>call("/responses/collect",{type:"collect",jobs,...(cursor?{cursor}:{})},"retrieve");
  const triple=job_id=>({job_id,project_id:project,origin_id:origin});
  const fetchResult=(result,options)=>call("/responses/fetch",{type:"fetch",...result.identity},"retrieve",options);
  const notice=result=>call("/responses/acknowledge",{type:"delivery_notice",...result.identity},"retrieve");
  const row=async id => (await exec("SELECT stage,disposition,runtime_redis_id FROM jobs WHERE id=?",id)).results[0];
  const pending=id=>"pending/"+id+"/response.ndjson";
  const forensic=id=>"forensic/"+id+"/response.ndjson";
  const indexed=async id=>(await exec("SELECT COUNT(*) n FROM responses WHERE job_id=?",id)).results[0].n;
  const putBodyLengths=[];
  const capture=()=>({...fixture.counts});
  const metrics=(label)=>console.log("RETURN_PATH",label,JSON.stringify(capture()));
  async function resultCase(n,body) {
    const result=await success(await sealed(n),body);
    fixture.reset();
    const returned=await send(result);
    assert.equal(returned.status,202,JSON.stringify(returned));
    metrics("publish-"+n);
    assert.equal(fixture.counts.external,0);
    const downloaded=await fetchResult(result);
    assert.deepEqual(downloaded.rows,[{...result.identity,type:"manifest",manifest:result.manifest},...result.bodies,result.end]);
    assert.equal((await row(result.id)).runtime_redis_id,result.outer.runtime_redis_id);
    assert.equal(await indexed(result.id),1);
    return result;
  }

  const one=await resultCase(1);
  const many=await resultCase(22);
  const large=await success(await sealed(3),"x".repeat(2*1024*1024)+"\r\nβ");
  fixture.hooks.afterPut=object=>putBodyLengths.push(object.size);
  fixture.reset();
  assert.equal((await call(returnPath(large.id),stream(large.lines),"pipeline")).status,202);
  metrics("publish-large");
  delete fixture.hooks.afterPut;
  assert.ok(putBodyLengths.some(size=>size>6*1024*1024));
  assert.equal((await fetchResult(large)).status,200);

  const days = 86400000;
  await exec("UPDATE responses SET forensic_at=?,forensic_expires_at=? WHERE job_id=?",
    new Date(Date.now()-45*days).toISOString(),new Date(Date.now()-15*days).toISOString(),one.id);
  fixture.objects.delete(forensic(one.id)); // Simulated expiry before day 45.
  const inspected = await call("/operator/jobs/"+one.id,null,"operator");
  assert.equal(inspected.rows[0].response.forensic_evidence,"expired");
  assert.equal(inspected.rows[0].response.pending_evidence,"checksum_matches");
  assert.ok(fixture.objects.has(pending(one.id)));
  fixture.reset();
  assert.equal((await collect([triple(many.id)])).rows[0].state,"ready");
  metrics("collect-22");
  fixture.reset();
  assert.equal((await fetchResult(many)).status,200);
  metrics("fetch-22");
  fixture.reset();
  const discovered=await discover(one);
  metrics("discover");
  const discoveryPages = {"":discovered.text};
  const discoveryRows = [...discovered.rows];
  let nextCursor = discovered.rows.at(-1).next_cursor;
  while (nextCursor) {
    const page = await discover(one,nextCursor);
    assert.equal(page.status,200);
    discoveryPages[nextCursor] = page.text;
    discoveryRows.push(...page.rows);
    nextCursor = page.rows.at(-1).next_cursor;
  }
  const discoveredJob=discoveryRows.find(row=>row.job_id===one.id);
  assert.equal(discoveredJob.delivery,"outstanding");
  assert.deepEqual(discoveredJob.response,{response_id:one.identity.response_id,
    response_sha256:one.identity.response_sha256});
  assert.ok(!Object.hasOwn(discoveredJob,"runtime_redis_id"));
  fixture.reset();
  const collected=await collect([triple(one.id)]);
  metrics("collect");
  assert.equal(collected.rows[0].state,"ready");
  fixture.reset();
  const fetched=await fetchResult(one);
  metrics("fetch");
  assert.equal(fetched.status,200);
  assert.equal((await row(one.id)).disposition,null);
  assert.ok(fixture.objects.has(pending(one.id)));
  const input = JSON.stringify({payloads:{"/jobs/acceptances":discoveryPages,
    "/responses/collect":{"":collected.text},"/responses/fetch":{"":fetched.text}},
    identity:one.identity,job:{manifest:discoveredJob.manifest,package_sha256:one.manifest.package_sha256,
    slugs:one.manifest.files.map(file=>file.slug)},
    bodies:Object.fromEntries(one.bodies.map(body=>[body.slug,body.body]))});
  await new Promise((resolve,reject) => {
    const child=spawn("/opt/autoscribe-client/.venv/bin/python",[
      new URL("./client_reader.py",import.meta.url).pathname,pinnedClient,
    ],{stdio:["pipe","pipe","pipe"]});
    const deadline=setTimeout(()=>{ child.kill("SIGKILL"); reject(new Error("Pinned client check timed out")); },10000);
    let out="",err="";
    child.stdout.on("data",chunk=>{ out+=chunk; });
    child.stderr.on("data",chunk=>{ err+=chunk; });
    child.on("error",error=>{ clearTimeout(deadline); reject(error); });
    child.on("close",code=>{
      clearTimeout(deadline);
      if (code!==0) reject(new Error(err || `Pinned client exited ${code}`));
      else { console.log(out.trim()); resolve(); }
    });
    child.stdin.on("error",error=>{ clearTimeout(deadline); reject(error); });
    child.stdin.end(input);
  });

  const interrupted=await fetchResult(one,{headersOnly:true});
  const reader=interrupted.response.body.getReader();
  await reader.read();
  await reader.cancel();
  assert.equal((await row(one.id)).disposition,null);
  assert.ok(fixture.objects.has(pending(one.id)));
  assert.equal((await call("/responses/acknowledge",stream([frame({type:"delivery_notice",...one.identity}).slice(0,-1)]),
    "retrieve")).status,400);
  assert.equal((await notice({...one,identity:{...one.identity,response_sha256:"0".repeat(64)}})).status,409);
  assert.ok(fixture.objects.has(pending(one.id)));
  fixture.hooks.beforeSQL=stmt=>{
    if (stmt.sql.startsWith("UPDATE jobs SET disposition='delivered'")) throw new Error("fixture delivery commit interrupted");
  };
  fixture.reset();
  assert.equal((await notice(one)).status,503);
  metrics("notice-commit-interruption");
  delete fixture.hooks.beforeSQL;
  assert.equal((await row(one.id)).disposition,null);
  assert.ok(fixture.objects.has(pending(one.id)));
  fixture.reset();
  assert.equal((await notice(one)).rows[0].cleanup,"removed");
  metrics("notice");
  assert.ok(!fixture.objects.has(pending(one.id)));
  assert.equal((await notice(one)).rows[0].cleanup,"unchanged");
  assert.equal((await fetchResult(one)).status,404);

  fixture.hooks.beforeDelete=keys=>{ if (keys===pending(many.id)) throw new Error("fixture cleanup"); };
  assert.equal((await notice(many)).rows[0].cleanup,"manual");
  assert.equal((await row(many.id)).disposition,"delivered");
  assert.ok(fixture.objects.has(pending(many.id)));
  delete fixture.hooks.beforeDelete;
  assert.equal((await notice(many)).rows[0].cleanup,"unchanged");
  assert.ok(fixture.objects.has(pending(many.id)));
  assert.equal((await call("/operator/jobs/"+many.id+"/cleanup",{type:"cleanup"},"operator")).status,200);
  assert.ok(!fixture.objects.has(pending(many.id)));

  const raced=await resultCase(1);
  const discard={type:"discard",response_id:raced.identity.response_id,response_sha256:raced.identity.response_sha256,
    reason_code:"operator_review"};
  const race=await Promise.all([notice(raced),call("/operator/jobs/"+raced.id+"/discard",discard,"operator")]);
  assert.deepEqual(race.map(x=>x.status).sort(),[200,409]);
  const disposition=(await row(raced.id)).disposition;
  assert.equal((await fetchResult(raced)).status,404);
  if (disposition==="discarded") assert.ok(fixture.objects.has(pending(raced.id)));
  else assert.equal(disposition,"delivered");

  // Force verified metadata with missing storage and distinguish it from an
  // explicit unknown ID in the same complete collection.
  fixture.objects.delete(pending(large.id));
  assert.equal((await collect([triple(large.id)])).rows[0].state,"unavailable");
  assert.equal((await fetchResult(large)).status,503);
  const unknown=randomUUID();
  assert.equal((await collect([triple(unknown)])).rows[0].state,"unknown");
  assert.deepEqual((await collect([])).rows,[{type:"page_end",count:0,next_cursor:null}]);

  for (const [code,native] of [["execution_failed","native:opaque/Ω"],["allocation_failed",undefined]]) {
    const failed=await sealed();
    const {source_commit_sha,plan,package_sha256}=failed.batch.handshake;
    const failure={type:"pipeline_failure",...triple(failed.id),source_commit_sha,plan,package_sha256,failure_code:code};
    if (native) failure.runtime_redis_id=native;
    fixture.reset();
    assert.equal((await call(returnPath(failed.id),failure,"pipeline")).status,202);
    metrics("failure-"+code);
    assert.equal(await indexed(failed.id),0);
    assert.deepEqual(await row(failed.id),{stage:"failed",disposition:null,runtime_redis_id:native??null});
    assert.equal((await collect([triple(failed.id)])).rows[0].state,"failed");
    assert.equal((await call(returnPath(failed.id),failure,"pipeline")).status,409);
  }

  const contested=await success(await sealed());
  const competingFailure={type:"pipeline_failure",...triple(contested.id),source_commit_sha:contested.manifest.source_commit_sha,
    plan:contested.manifest.plan,package_sha256:contested.manifest.package_sha256,
    runtime_redis_id:contested.outer.runtime_redis_id,failure_code:"execution_failed"};
  const competing=await Promise.all([send(contested),call(returnPath(contested.id),competingFailure,"pipeline")]);
  assert.deepEqual(competing.map(x=>x.status).sort(),[202,409]);
  const winner=competing[0].status===202 ? "ready" : "failed";
  await assertStage(contested.id,winner);
  assert.equal(await indexed(contested.id),winner==="ready"?1:0);

  const duplicate=await success(await sealed());
  assert.equal((await send(duplicate,"other")).status,404);
  assert.equal((await send(duplicate,"retrieve")).status,404);
  const parallel=await Promise.all([send(duplicate),send(duplicate)]);
  assert.deepEqual(parallel.map(r=>r.status).sort(),[202,409]);
  assert.equal(await indexed(duplicate.id),1);
  const mismatch=[frame({...duplicate.outer,runtime_redis_id:"different"}),...duplicate.lines.slice(1)];
  assert.equal((await send(duplicate,"pipeline",mismatch)).status,409);
  assert.equal((await row(duplicate.id)).runtime_redis_id,duplicate.outer.runtime_redis_id);
  const reuse=await success(await sealed(),"Other",duplicate.outer.runtime_redis_id);
  assert.equal((await send(reuse)).status,409);
  assert.equal((await row(reuse.id)).runtime_redis_id,null);
  const conflictEvents=await exec("SELECT COUNT(*) AS n FROM job_events WHERE kind='binding_conflict'");
  assert.ok(conflictEvents.results[0].n>=2);

  for (const failure of ["trailing","absent","wrong-slug","body","digest","invalid-utf8","stage","forensic","pending","publication","disconnect"]) {
    const result=await success(await sealed());
    let lines=result.lines;
    if (failure==="trailing") lines=[...lines,frame({type:"extra"})];
    if (failure==="absent") lines=[lines[0],lines[2]];
    if (failure==="wrong-slug") lines=[lines[0],frame({...result.bodies[0],slug:"psg_0000000000000000"}),lines[2]];
    if (failure==="body") lines=[lines[0],frame({...result.bodies[0],body:"tampered"}),lines[2]];
    if (failure==="digest") lines=[frame({...result.outer,manifest:{...result.manifest,response_sha256:"0".repeat(64)}}),...lines.slice(1)];
    if (failure==="invalid-utf8") lines=[lines[0],new Uint8Array([123,255,125,10]),lines[2]];
    fixture.hooks.beforePut=key=>{
      if (failure==="stage" && key.includes("return-stage")) throw new Error("fixture staging interrupted");
      if (failure==="forensic" && key===forensic(result.id)) throw new Error("fixture forensic interrupted");
      if (failure==="pending" && key===pending(result.id)) throw new Error("fixture pending interrupted");
    };
    if (failure==="publication") fixture.hooks.beforeSQL=stmt=>{
      if (stmt.sql.startsWith("INSERT INTO responses")) throw new Error("fixture publication interrupted");
    };
    fixture.reset();
    assert.notEqual((await send(result,"pipeline",lines,failure==="disconnect")).status,202);
    metrics("interrupt-"+failure);
    delete fixture.hooks.beforePut;
    delete fixture.hooks.beforeSQL;
    assert.equal(await indexed(result.id),0);
    assert.notEqual((await row(result.id)).stage,"failed");
    assert.equal((await row(result.id)).runtime_redis_id,failure==="digest"?null:result.outer.runtime_redis_id);
    assert.notEqual((await collect([triple(result.id)])).rows[0].state,"ready");
    if (failure==="publication") {
      assert.ok(fixture.objects.has(forensic(result.id)) && fixture.objects.has(pending(result.id)));
      assert.equal((await call("/operator/jobs/"+result.id+"/objects/pending",null,"operator")).rows[0].objects[0].indexed,false);
      assert.equal((await call("/operator/jobs/"+result.id+"/cleanup",{type:"cleanup"},"operator")).status,409);
      assert.equal((await call("/operator/jobs/"+result.id+"/close",{type:"close"},"operator")).status,409);
      assert.equal((await call("/operator/jobs/"+result.id+"/cleanup-staging",{type:"cleanup-staging"},"operator")).status,200);
      assert.ok(fixture.objects.has(pending(result.id)));
    }
  }

  // Force two pages with explicit unknown identities. Arrange a ready response
  // on the second page, deliver it between pages, and keep its frozen manifest.
  const paged=await resultCase(1);
  const arrives=await success(await sealed());
  const filler=Array.from({length:33},(_,i)=>"00000000-0000-4000-8000-"+i.toString(16).padStart(12,"0"));
  const query=[...filler.map(triple),triple(paged.id),triple(arrives.id)];
  const first=await collect(query);
  const cursor=first.rows.at(-1).next_cursor;
  assert.ok(cursor);
  assert.ok(!first.rows.some(row=>row.job_id===paged.id));
  assert.equal((await collect(query.slice(1),cursor)).status,409);
  assert.equal((await notice(paged)).status,200);
  assert.equal((await send(arrives)).status,202);
  const next=await collect(query,cursor);
  assert.equal(next.status,200);
  const old=next.rows.find(row=>row.job_id===paged.id);
  assert.equal(old.state,"ready");
  assert.deepEqual(old.response_manifest,paged.manifest);
  assert.equal(next.rows.find(row=>row.job_id===arrives.id).state,"queued");
  assert.equal((await collect([triple(arrives.id)])).rows[0].state,"ready");
  assert.equal((await fetchResult(paged)).status,404);
  assert.equal((await collect([triple(paged.id)])).rows[0].state,"unavailable");
  const wrongScope=await collect([{...triple(paged.id),origin_id:"not-authorized"}]);
  assert.equal(wrongScope.status,403);
  console.log("WORKER-003 isolated return, compatibility, race, forensic retention and disconnect checks passed.");
}
