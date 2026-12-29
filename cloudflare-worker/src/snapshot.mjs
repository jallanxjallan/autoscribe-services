import {canonical, check, Fault, frame, MIME, sha256} from "./protocol.mjs";

const bytes = new TextEncoder();
const hash = value => sha256(bytes.encode(value));

async function compile(row, job) {
  check(await hash(row.source) === row.approval_digest, "graph_digest_mismatch");
  const {compiler, revision, plan, steps, instructions, versions} = JSON.parse(row.source);
  check(compiler === "asc.graph.v1" && revision === row.revision && plan.identity === job.plan, "invalid_graph");
  const ordered = await Promise.all(plan.steps.map(async (id, i) => {
    const step = steps[id];
    check(step.identity === id, "step_identity_mismatch");
    const parts = [];
    for (const component of ["role","context","task"]) {
      for (const [index, key] of (step.instructions?.[component] ?? []).entries()) {
        const item = instructions[key];
        check(item.id === key && item.kind === component, "instruction_identity_mismatch");
        parts.push({...item,component,position:index+1,source_commit:row.revision,
          content_sha256:await hash(item.body)});
      }
    }
    const {identity, instructions:unused, ...fields} = step;
    return {...fields,id,position:i+1,instructions:parts,source_commit:row.revision,
      content_sha256:await hash(canonical(step))};
  }));
  return canonical({schema:"asc.snapshot.v1",job_id:job.id,owner_id:job.owner_id,
    runtime_id:row.runtime_id,approval:row.approval_digest,versions,
    plan:{id:job.plan,label:plan.title,description:plan.description ?? "",scope:plan.scope ?? null,
      revision:row.revision,steps:ordered}});
}

export async function admit(env,job,target,send) {
  const row = await env.DB.prepare(`SELECT r.*,a.revision,a.source FROM runtime_plans r
    JOIN approved_graphs a USING(approval_digest) WHERE job_id=? AND r.plan_id=?`)
    .bind(job.id,job.plan).first();
  check(row && row.plan_id === job.plan,"missing_reserved_graph");
  const snapshot = row.snapshot ?? await compile(row,job);
  const digest = await hash(snapshot);
  if (!row.snapshot) {
    await env.DB.prepare("UPDATE runtime_plans SET snapshot=?,digest=? WHERE runtime_id=? AND snapshot IS NULL")
      .bind(snapshot,digest,row.runtime_id).run();
    const pinned = await env.DB.prepare("SELECT digest FROM runtime_plans WHERE runtime_id=?")
      .bind(row.runtime_id).first();
    check(pinned.digest === digest,"runtime_conflict");
  } else check(digest === row.digest,"runtime_conflict");
  const response = await send(target.url,{method:"POST",redirect:"manual",signal:AbortSignal.timeout(15000),
    headers:{Authorization:"Bearer "+target.token,"Content-Type":MIME,Accept:MIME},
    body:frame({type:"snapshot",snapshot,digest})});
  const ack = await response.json();
  if (response.status === 422 && ack.state?.code === "component_version_mismatch") {
    const {step,component,required,observed} = ack.state;
    throw new Fault(422,"component_version_mismatch",{step,component,required,observed});
  }
  check(response.status === 202 && ack.state?.runtime_id === row.runtime_id &&
    ack.state.digest === digest,"snapshot_rejected",503);
  return {runtime_id:row.runtime_id,snapshot_digest:digest,control_revision:row.revision};
}
