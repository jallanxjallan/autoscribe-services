#!/usr/bin/env python3
from pathlib import Path
import re
import shutil
from datetime import datetime

TARGET = Path.home() / "services" / "bins" / "srv-control-ingest" / "src" / "main.rs"

PARSER_BLOCK = r'''
struct ReusableStepRecord {
    id: String,
    label: String,
    engine_kind: String,
    engine: String,
    model: Option<String>,
    script: Option<String>,
    rag_profile: Option<String>,
    args_json: String,
    instructions: Vec<InstructionRef>,
    source_path: String,
    source_commit: String,
    content_sha256: String,
}

struct PlanStepLink {
    position: i64,
    step_id: String,
}

struct ReusablePlanRecord {
    id: String,
    label: String,
    description: String,
    scope: Option<String>,
    source_path: String,
    source_commit: String,
    content_sha256: String,
    steps: Vec<PlanStepLink>,
}

fn is_reusable_step_path(path: &str) -> bool {
    let mut parts = path.split('/');
    matches!(parts.next(), Some("steps"))
        && matches!(parts.next(), Some(name) if name.ends_with(".json"))
        && parts.next().is_none()
}

fn validate_reusable_step_identity(identity: &str) -> Result<()> {
    const STEP_ID_ALPHABET: &str = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

    let suffix = identity
        .strip_prefix("stp_")
        .ok_or_else(|| anyhow::anyhow!("step identity must begin with stp_"))?;

    if suffix.len() != 16
        || !suffix
            .chars()
            .all(|ch| ch.is_ascii() && STEP_ID_ALPHABET.contains(ch))
    {
        bail!(
            "step identity must be stp_ followed by 16 uppercase Crockford Base32 characters"
        );
    }
    Ok(())
}

fn parse_instruction_refs(step_id: &str, value: &Value) -> Result<Vec<InstructionRef>> {
    let obj = value
        .as_object()
        .ok_or_else(|| anyhow::anyhow!("step {step_id} instructions must be an object"))?;

    let expected = ["role", "context", "task"];
    if obj.len() != expected.len() || expected.iter().any(|key| !obj.contains_key(*key)) {
        bail!(
            "step {step_id} instructions must contain exactly role, context and task arrays"
        );
    }

    let mut refs = Vec::new();
    let mut seen = HashSet::new();

    for component in expected {
        let values = obj
            .get(component)
            .and_then(Value::as_array)
            .ok_or_else(|| {
                anyhow::anyhow!(
                    "step {step_id} instruction component {component} must be an array"
                )
            })?;

        for (index, value) in values.iter().enumerate() {
            let identity = value.as_str().ok_or_else(|| {
                anyhow::anyhow!("step {step_id} instruction identities must be strings")
            })?;
            validate_instruction_identity(identity, component)
                .with_context(|| format!("step {step_id}"))?;
            if !seen.insert(identity.to_string()) {
                bail!("step {step_id} repeats instruction {identity}");
            }
            refs.push(InstructionRef {
                component: component.to_string(),
                position: (index + 1) as i64,
                instruction_id: identity.to_string(),
            });
        }
    }

    Ok(refs)
}

fn parse_reusable_step_record(path: &str, text: String, commit: &str) -> Result<ReusableStepRecord> {
    let step: Value =
        serde_json::from_str(&text).with_context(|| format!("invalid JSON step in {path}"))?;
    reject_reserved_keys(&step).with_context(|| path.to_string())?;

    let map = step
        .as_object()
        .ok_or_else(|| anyhow::anyhow!("step {path} must be a JSON object"))?;

    let id = required_string(map, "identity").with_context(|| path.to_string())?;
    validate_reusable_step_identity(&id).with_context(|| path.to_string())?;

    let expected_path = format!("steps/{id}.json");
    if path != expected_path {
        bail!("step identity/filename mismatch: {path} contains {id}");
    }

    let label = required_string(map, "label").with_context(|| path.to_string())?;
    let engine =
        required_string(map, "engine").with_context(|| format!("step {id}"))?;
    let engine_kind =
        required_string(map, "engine_kind").with_context(|| format!("step {id}"))?;

    let (model, script, rag_profile) = match engine_kind.as_str() {
        "llm" => (
            Some(required_string(map, "model").with_context(|| format!("step {id}"))?),
            None,
            None,
        ),
        "script" => (
            None,
            Some(required_string(map, "script").with_context(|| format!("step {id}"))?),
            None,
        ),
        "rag" => (
            None,
            None,
            Some(
                required_string(map, "rag_profile")
                    .with_context(|| format!("step {id}"))?,
            ),
        ),
        other => bail!("step {id} engine_kind must be llm, script or rag, not {other}"),
    };

    for (field, allowed) in [
        ("model", engine_kind == "llm"),
        ("script", engine_kind == "script"),
        ("rag_profile", engine_kind == "rag"),
    ] {
        if !allowed && map.contains_key(field) {
            bail!("step {id} has conflicting field {field}");
        }
    }

    let args = match map.get("args") {
        None | Some(Value::Null) => serde_json::Map::new(),
        Some(Value::Object(value)) => value.clone(),
        Some(_) => bail!("step {id} args must be an object when present"),
    };
    let args_json = String::from_utf8(canonical_json_bytes(&Value::Object(args))?)?;

    let instructions = match map.get("instructions") {
        None | Some(Value::Null) => Vec::new(),
        Some(value) => parse_instruction_refs(&id, value)?,
    };

    Ok(ReusableStepRecord {
        id,
        label,
        engine_kind,
        engine,
        model,
        script,
        rag_profile,
        args_json,
        instructions,
        source_path: path.to_string(),
        source_commit: commit.to_string(),
        content_sha256: sha256_hex(text.as_bytes()),
    })
}

fn parse_plan_record(path: &str, text: String, commit: &str) -> Result<ReusablePlanRecord> {
    let plan: Value =
        serde_json::from_str(&text).with_context(|| format!("invalid JSON plan in {path}"))?;
    reject_reserved_keys(&plan).with_context(|| path.to_string())?;

    let map = plan
        .as_object()
        .ok_or_else(|| anyhow::anyhow!("plan {path} must be a JSON object"))?;

    let id = required_string(map, "identity").with_context(|| path.to_string())?;
    validate_plan_identity(&id).with_context(|| path.to_string())?;
    let label = required_string(map, "title").with_context(|| path.to_string())?;
    let description = optional_string(map, "description")
        .with_context(|| path.to_string())?
        .unwrap_or_default();
    let scope = optional_string(map, "scope").with_context(|| path.to_string())?;

    let steps_array = map
        .get("steps")
        .and_then(Value::as_array)
        .ok_or_else(|| anyhow::anyhow!("plan {path} steps must be an array of step identities"))?;
    if steps_array.is_empty() {
        bail!("plan {path} must include at least one step");
    }

    let mut steps = Vec::with_capacity(steps_array.len());
    for (index, value) in steps_array.iter().enumerate() {
        let step_id = value.as_str().ok_or_else(|| {
            anyhow::anyhow!("plan {path} step {} must be a step identity string", index + 1)
        })?;
        validate_reusable_step_identity(step_id)
            .with_context(|| format!("plan {path} step {}", index + 1))?;
        steps.push(PlanStepLink {
            position: (index + 1) as i64,
            step_id: step_id.to_string(),
        });
    }

    Ok(ReusablePlanRecord {
        id,
        label,
        description,
        scope,
        source_path: path.to_string(),
        source_commit: commit.to_string(),
        content_sha256: sha256_hex(text.as_bytes()),
        steps,
    })
}

fn validate_cross_references(
    instructions: &[InstructionRecord],
    steps: &[ReusableStepRecord],
    plans: &[ReusablePlanRecord],
) -> Result<()> {
    let instruction_kinds: HashMap<&str, &str> = instructions
        .iter()
        .map(|record| (record.id.as_str(), record.kind.as_str()))
        .collect();

    for step in steps {
        for reference in &step.instructions {
            let actual = instruction_kinds
                .get(reference.instruction_id.as_str())
                .ok_or_else(|| {
                    anyhow::anyhow!(
                        "step {} references missing instruction {}",
                        step.id,
                        reference.instruction_id
                    )
                })?;
            if *actual != reference.component.as_str() {
                bail!(
                    "step {} references {} as {}, but instruction kind is {}",
                    step.id,
                    reference.instruction_id,
                    reference.component,
                    actual
                );
            }
        }
    }

    let step_ids: HashSet<&str> = steps.iter().map(|step| step.id.as_str()).collect();
    for plan in plans {
        for link in &plan.steps {
            if !step_ids.contains(link.step_id.as_str()) {
                bail!(
                    "plan {} step {} references missing reusable step {}",
                    plan.source_path,
                    link.position,
                    link.step_id
                );
            }
        }
    }

    Ok(())
}

'''

SCHEMA_BLOCK = r'''fn create_schema(tx: &Transaction<'_>) -> Result<()> {
    tx.execute_batch(
        r#"DROP TABLE IF EXISTS control_records;
           DROP TABLE IF EXISTS plan_steps;
           DROP TABLE IF EXISTS step_instructions;
           DROP TABLE IF EXISTS steps;
           DROP TABLE IF EXISTS plans;
           DROP TABLE IF EXISTS instructions;
           DROP TABLE IF EXISTS control_meta;

           CREATE TABLE instructions (
              id TEXT PRIMARY KEY,
              kind TEXT NOT NULL CHECK (kind IN ('role', 'context', 'task')),
              label TEXT NOT NULL,
              body TEXT NOT NULL,
              source_path TEXT NOT NULL UNIQUE,
              source_commit TEXT NOT NULL,
              content_sha256 TEXT NOT NULL
           );

           CREATE TABLE steps (
              id TEXT PRIMARY KEY,
              label TEXT NOT NULL,
              engine_kind TEXT NOT NULL CHECK (engine_kind IN ('llm', 'script', 'rag')),
              engine TEXT NOT NULL,
              model TEXT,
              script TEXT,
              rag_profile TEXT,
              args_json TEXT NOT NULL DEFAULT '{}',
              source_path TEXT NOT NULL UNIQUE,
              source_commit TEXT NOT NULL,
              content_sha256 TEXT NOT NULL,
              CHECK (
                  (engine_kind = 'llm' AND model IS NOT NULL AND script IS NULL AND rag_profile IS NULL)
                  OR
                  (engine_kind = 'script' AND model IS NULL AND script IS NOT NULL AND rag_profile IS NULL)
                  OR
                  (engine_kind = 'rag' AND model IS NULL AND script IS NULL AND rag_profile IS NOT NULL)
              )
           );

           CREATE TABLE step_instructions (
              step_id TEXT NOT NULL REFERENCES steps(id) ON DELETE CASCADE,
              instruction_id TEXT NOT NULL REFERENCES instructions(id) ON DELETE RESTRICT,
              component TEXT NOT NULL CHECK (component IN ('role', 'context', 'task')),
              position INTEGER NOT NULL CHECK (position >= 1),
              PRIMARY KEY (step_id, component, position),
              UNIQUE (step_id, instruction_id)
           );

           CREATE TABLE plans (
              id TEXT PRIMARY KEY,
              label TEXT NOT NULL,
              description TEXT NOT NULL DEFAULT '',
              scope TEXT,
              source_path TEXT NOT NULL UNIQUE,
              source_commit TEXT NOT NULL,
              content_sha256 TEXT NOT NULL
           );

           CREATE TABLE plan_steps (
              plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
              step_id TEXT NOT NULL REFERENCES steps(id) ON DELETE RESTRICT,
              position INTEGER NOT NULL CHECK (position >= 1),
              PRIMARY KEY (plan_id, position)
           );

           CREATE TABLE control_meta (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
           );

           CREATE INDEX instructions_kind_idx ON instructions(kind);
           CREATE INDEX step_instructions_instruction_idx
              ON step_instructions(instruction_id);
           CREATE INDEX plan_steps_step_idx ON plan_steps(step_id);
           CREATE INDEX plan_steps_plan_idx ON plan_steps(plan_id, position);"#,
    )?;
    Ok(())
}

'''

REBUILD_BLOCK = r'''fn rebuild_db(
    conn: &mut Connection,
    instructions: &[InstructionRecord],
    steps: &[ReusableStepRecord],
    plans: &[ReusablePlanRecord],
    commit: &str,
) -> Result<(usize, usize, usize)> {
    let tx = conn.transaction()?;
    create_schema(&tx)?;

    for record in instructions {
        tx.execute(
            "INSERT INTO instructions
             (id, kind, label, body, source_path, source_commit, content_sha256)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![
                &record.id,
                &record.kind,
                &record.label,
                &record.body,
                &record.source_path,
                &record.source_commit,
                &record.content_sha256,
            ],
        )?;
    }

    let mut instruction_link_count = 0usize;
    for step in steps {
        tx.execute(
            "INSERT INTO steps
             (id, label, engine_kind, engine, model, script, rag_profile, args_json,
              source_path, source_commit, content_sha256)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
            params![
                &step.id,
                &step.label,
                &step.engine_kind,
                &step.engine,
                step.model.as_deref(),
                step.script.as_deref(),
                step.rag_profile.as_deref(),
                &step.args_json,
                &step.source_path,
                &step.source_commit,
                &step.content_sha256,
            ],
        )?;

        for reference in &step.instructions {
            tx.execute(
                "INSERT INTO step_instructions
                 (step_id, instruction_id, component, position)
                 VALUES (?1, ?2, ?3, ?4)",
                params![
                    &step.id,
                    &reference.instruction_id,
                    &reference.component,
                    reference.position,
                ],
            )?;
            instruction_link_count += 1;
        }
    }

    let mut plan_step_count = 0usize;
    for plan in plans {
        tx.execute(
            "INSERT INTO plans
             (id, label, description, scope, source_path, source_commit, content_sha256)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![
                &plan.id,
                &plan.label,
                &plan.description,
                plan.scope.as_deref(),
                &plan.source_path,
                &plan.source_commit,
                &plan.content_sha256,
            ],
        )?;

        for link in &plan.steps {
            tx.execute(
                "INSERT INTO plan_steps(plan_id, step_id, position)
                 VALUES (?1, ?2, ?3)",
                params![&plan.id, &link.step_id, link.position],
            )?;
            plan_step_count += 1;
        }
    }

    for (key, value) in [
        ("schema_version", "3".to_string()),
        ("source_commit", commit.to_string()),
        ("instruction_count", instructions.len().to_string()),
        ("step_count", steps.len().to_string()),
        ("plan_count", plans.len().to_string()),
        ("plan_step_count", plan_step_count.to_string()),
        (
            "step_instruction_count",
            instruction_link_count.to_string(),
        ),
    ] {
        tx.execute(
            "INSERT INTO control_meta(key, value) VALUES (?1, ?2)",
            params![key, value],
        )?;
    }

    tx.commit()?;
    Ok((steps.len(), plan_step_count, instruction_link_count))
}

'''

MAIN_BLOCK = r'''fn main() -> Result<()> {
    let args = Args::parse();
    let policy = load_policy(&args.policy)?;
    let repo = validate_absolute_target(&args.repo, &policy.paths.repo_roots)?;
    if !repo.is_dir() {
        bail!("Control repo is not a directory: {}", repo.display());
    }

    let commit = resolve_commit(&repo, &args.commit)?;
    let paths = list_paths(&repo, &commit)?;

    let mut instructions = Vec::new();
    let mut steps = Vec::new();
    let mut plans = Vec::new();
    let mut identities = HashSet::new();
    let mut source_paths = HashSet::new();
    let mut source_record_count = 0usize;

    for path in paths {
        let is_step = is_reusable_step_path(&path);
        let kind = if is_step {
            None
        } else {
            classify_record_path(&path)
        };

        if !is_step && kind.is_none() {
            continue;
        }

        source_record_count += 1;
        if source_record_count > policy.limits.max_control_records {
            bail!(
                "control snapshot exceeds {} source records",
                policy.limits.max_control_records
            );
        }

        if !source_paths.insert(path.clone()) {
            bail!("duplicate Control source path: {path}");
        }

        let blob = read_blob(&repo, &commit, &path)?;
        let text = checked_text(&path, blob, policy.limits.max_control_file_bytes)?;

        if is_step {
            let record = parse_reusable_step_record(&path, text, &commit)?;
            if !identities.insert(record.id.clone()) {
                bail!("duplicate Control identity: {}", record.id);
            }
            steps.push(record);
            continue;
        }

        match kind.expect("record kind checked above") {
            RecordKind::Instruction(expected_scope) => {
                let record = parse_instruction_record(&path, text, &commit, expected_scope)?;
                if !identities.insert(record.id.clone()) {
                    bail!("duplicate Control identity: {}", record.id);
                }
                instructions.push(record);
            }
            RecordKind::Plan => {
                let record = parse_plan_record(&path, text, &commit)?;
                if !identities.insert(record.id.clone()) {
                    bail!("duplicate Control identity: {}", record.id);
                }
                plans.push(record);
            }
        }
    }

    validate_cross_references(&instructions, &steps, &plans)?;

    let plan_step_count: usize = plans.iter().map(|plan| plan.steps.len()).sum();
    let instruction_link_count: usize =
        steps.iter().map(|step| step.instructions.len()).sum();

    if args.check_only {
        println!(
            "validated {} instructions, {} reusable steps, {} plans, {} plan-step links and {} step-instruction links at {}",
            instructions.len(),
            steps.len(),
            plans.len(),
            plan_step_count,
            instruction_link_count,
            commit
        );
        return Ok(());
    }

    let db_path = args.db.unwrap_or_else(|| policy.paths.control_db.clone());
    let mut conn = open_db(&db_path)?;
    let (written_steps, written_plan_steps, written_instruction_links) =
        rebuild_db(&mut conn, &instructions, &steps, &plans, &commit)?;

    println!(
        "ingested {} instructions, {} reusable steps, {} plans, {} plan-step links and {} step-instruction links from {} into {}",
        instructions.len(),
        written_steps,
        plans.len(),
        written_plan_steps,
        written_instruction_links,
        commit,
        db_path.display()
    );
    Ok(())
}

'''

def replace_once(text, pattern, replacement, label):
    new, count = re.subn(pattern, replacement, text, count=1, flags=re.S | re.M)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one match, found {count}")
    return new

def main():
    if not TARGET.is_file():
        raise SystemExit(f"Not found: {TARGET}")

    text = TARGET.read_text(encoding="utf-8")

    if "CREATE TABLE plan_steps" in text or "struct ReusableStepRecord" in text:
        raise SystemExit("main.rs already appears to contain the reusable-step refactor")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = TARGET.with_name(f"main.rs.before-reusable-steps-{stamp}")
    shutil.copy2(TARGET, backup)

    text = replace_once(
        text,
        r"fn parse_instruction_refs\(.*?(?=fn open_db\()",
        PARSER_BLOCK,
        "parser block",
    )
    text = replace_once(
        text,
        r"fn create_schema\(.*?(?=fn rebuild_db\()",
        SCHEMA_BLOCK,
        "schema block",
    )
    text = replace_once(
        text,
        r"fn rebuild_db\(.*?(?=fn main\()",
        REBUILD_BLOCK,
        "rebuild block",
    )
    text = replace_once(
        text,
        r"fn main\(\) -> Result<\(\)> \{.*?(?=#\[cfg\(test\)\])",
        MAIN_BLOCK,
        "main block",
    )

    TARGET.write_text(text, encoding="utf-8")
    print(f"Patched: {TARGET}")
    print(f"Backup:  {backup}")
    print()
    print("Next:")
    print("  cd ~/services")
    print("  cargo fmt -- bins/srv-control-ingest/src/main.rs")
    print("  cargo build --release --manifest-path bins/srv-control-ingest/Cargo.toml")

if __name__ == "__main__":
    main()
