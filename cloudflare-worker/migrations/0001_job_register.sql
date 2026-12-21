CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  project TEXT NOT NULL,
  origin TEXT NOT NULL,
  commit_sha TEXT NOT NULL,
  plan TEXT NOT NULL,
  slugs TEXT NOT NULL CHECK(json_valid(slugs) AND json_type(slugs) = 'array' AND json_array_length(slugs) > 0),
  submission_key TEXT NOT NULL,
  package_sha256 TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT 'handshake' CHECK(stage IN ('handshake','incomplete','queued','running','failed','ready')),
  disposition TEXT CHECK(disposition IN ('delivered','discarded','abandoned','closed_failed')),
  disposition_at TEXT,
  disposition_actor TEXT,
  disposition_reason TEXT,
  assigned_server TEXT,
  runtime_redis_id TEXT,
  failure_code TEXT,
  next_input INTEGER NOT NULL DEFAULT 0,
  input_bytes INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE(project, origin, submission_key),
  UNIQUE(assigned_server, runtime_redis_id),
  CHECK((disposition IS NULL) = (disposition_at IS NULL)),
  CHECK(runtime_redis_id IS NULL OR assigned_server IS NOT NULL)
);
CREATE INDEX jobs_scope ON jobs(project, origin, created_at, id);
CREATE INDEX jobs_terminal ON jobs(disposition_at, id) WHERE disposition_at IS NOT NULL;

CREATE TABLE job_slugs (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL,
  slug TEXT NOT NULL,
  PRIMARY KEY(job_id, ordinal),
  UNIQUE(job_id, slug)
);
CREATE TABLE active_slugs (
  project TEXT NOT NULL,
  slug TEXT NOT NULL,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  PRIMARY KEY(project, slug)
);
CREATE INDEX active_slugs_job ON active_slugs(job_id);

CREATE TABLE job_events (
  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  actor TEXT,
  code TEXT,
  occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX job_events_job ON job_events(job_id, sequence);

CREATE TRIGGER reserve_job AFTER INSERT ON jobs BEGIN
  INSERT INTO job_slugs SELECT NEW.id, CAST(key AS INTEGER), value FROM json_each(NEW.slugs);
  INSERT INTO active_slugs SELECT NEW.project, value, NEW.id FROM json_each(NEW.slugs);
  INSERT INTO job_events(job_id, kind) VALUES (NEW.id, 'reserved');
END;

CREATE TRIGGER immutable_job BEFORE UPDATE ON jobs WHEN
  OLD.id IS NOT NEW.id OR OLD.project IS NOT NEW.project OR OLD.origin IS NOT NEW.origin OR
  OLD.commit_sha IS NOT NEW.commit_sha OR OLD.plan IS NOT NEW.plan OR OLD.slugs IS NOT NEW.slugs OR
  OLD.submission_key IS NOT NEW.submission_key OR OLD.package_sha256 IS NOT NEW.package_sha256 OR
  OLD.created_at IS NOT NEW.created_at OR
  (OLD.assigned_server IS NOT NULL AND NEW.assigned_server IS NOT OLD.assigned_server) OR
  (OLD.runtime_redis_id IS NOT NULL AND NEW.runtime_redis_id IS NOT OLD.runtime_redis_id) OR
  (OLD.disposition IS NOT NULL AND (NEW.disposition IS NOT OLD.disposition OR NEW.disposition_at IS NOT OLD.disposition_at OR
    NEW.disposition_actor IS NOT OLD.disposition_actor OR NEW.disposition_reason IS NOT OLD.disposition_reason))
BEGIN SELECT RAISE(ABORT, 'immutable_job'); END;

CREATE TRIGGER release_slugs AFTER UPDATE OF disposition ON jobs
WHEN OLD.disposition IS NULL AND NEW.disposition IS NOT NULL
BEGIN
  DELETE FROM active_slugs WHERE job_id = NEW.id;
  INSERT INTO job_events(job_id, kind, actor, code)
    VALUES(NEW.id, NEW.disposition, NEW.disposition_actor, NEW.disposition_reason);
END;

CREATE TRIGGER stage_event AFTER UPDATE OF stage ON jobs
WHEN OLD.stage IS NOT NEW.stage AND NEW.stage IN ('queued','running','failed')
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.id,NEW.stage,NEW.failure_code); END;

CREATE TRIGGER server_assigned AFTER UPDATE OF assigned_server ON jobs
WHEN OLD.assigned_server IS NULL AND NEW.assigned_server IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'server_assigned'); END;

CREATE TRIGGER runtime_bound AFTER UPDATE OF runtime_redis_id ON jobs
WHEN OLD.runtime_redis_id IS NULL AND NEW.runtime_redis_id IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'runtime_bound'); END;
