-- Require the legacy operational tables to be empty before changing identity.
CREATE TABLE _m5_empty (total INTEGER CHECK (total = 0));
INSERT INTO _m5_empty SELECT (SELECT count(*) FROM jobs) +
  (SELECT count(*) FROM job_slugs) +
  (SELECT count(*) FROM active_slugs) +
  (SELECT count(*) FROM job_events) +
  (SELECT count(*) FROM input_records) +
  (SELECT count(*) FROM responses) +
  (SELECT count(*) FROM response_members) +
  (SELECT count(*) FROM notifications) +
  (SELECT count(*) FROM return_attempts) +
  (SELECT count(*) FROM public_job_identity) +
  (SELECT count(*) FROM public_job_version);
DROP TABLE _m5_empty;

DROP TRIGGER IF EXISTS reserve_job;
DROP TRIGGER IF EXISTS immutable_job;
DROP TRIGGER IF EXISTS release_slugs;
DROP TRIGGER IF EXISTS stage_event;
DROP TRIGGER IF EXISTS server_assigned;
DROP TRIGGER IF EXISTS runtime_bound;
DROP TRIGGER IF EXISTS upload_claim_immutable;
DROP TRIGGER IF EXISTS upload_claim_event;
DROP TRIGGER IF EXISTS upload_issue_event;
DROP TRIGGER IF EXISTS notification_claimed;
DROP TRIGGER IF EXISTS notification_finished;
DROP TRIGGER IF EXISTS snapshot_create;
DROP TRIGGER IF EXISTS snapshot_change;
DROP TRIGGER IF EXISTS snapshot_delete;
DROP TRIGGER IF EXISTS input_order;
DROP TRIGGER IF EXISTS input_recorded;
DROP TRIGGER IF EXISTS response_ready;
DROP TRIGGER IF EXISTS return_claimed;
DROP TRIGGER IF EXISTS return_interrupted;
DROP TRIGGER IF EXISTS guard_response_publication;
DROP TRIGGER IF EXISTS return_published;
DROP TRIGGER IF EXISTS return_failed;

DROP TABLE response_members;
DROP TABLE responses;
DROP TABLE input_records;
DROP TABLE notifications;
DROP TABLE return_attempts;
DROP TABLE active_slugs;
DROP TABLE job_slugs;
DROP TABLE job_events;
DROP TABLE public_job_version;
DROP TABLE public_job_identity;
DROP TABLE jobs;

CREATE TABLE jobs (
  id TEXT PRIMARY KEY NOT NULL CHECK (length(id)=26 AND substr(id,1,1) GLOB '[0-7]' AND id NOT GLOB '*[^0123456789ABCDEFGHJKMNPQRSTVWXYZ]*'),
  owner_id TEXT NOT NULL,
  origin TEXT NOT NULL,
  commit_sha TEXT NOT NULL,
  plan TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  slugs TEXT NOT NULL CHECK(json_valid(slugs) AND json_type(slugs)='array' AND json_array_length(slugs)>0),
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
  upload_claim TEXT,
  upload_issue TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  UNIQUE(assigned_server,runtime_redis_id),
  CHECK((disposition IS NULL)=(disposition_at IS NULL)),
  CHECK(runtime_redis_id IS NULL OR assigned_server IS NOT NULL)
);
CREATE UNIQUE INDEX jobs_owner_submission ON jobs(owner_id,submission_key) WHERE owner_id IS NOT NULL;
CREATE INDEX jobs_owner_scope ON jobs(owner_id,created_at,id);
CREATE INDEX jobs_terminal ON jobs(disposition_at,id) WHERE disposition_at IS NOT NULL;

CREATE TABLE job_slugs(job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,ordinal INTEGER NOT NULL,slug TEXT NOT NULL,
  PRIMARY KEY(job_id,ordinal),UNIQUE(job_id,slug));
CREATE TABLE active_slugs(owner_id TEXT NOT NULL,slug TEXT NOT NULL,job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  PRIMARY KEY(job_id,slug));
CREATE UNIQUE INDEX active_slugs_owner ON active_slugs(owner_id,slug) WHERE owner_id IS NOT NULL;
CREATE INDEX active_slugs_job ON active_slugs(job_id);
CREATE TABLE job_events(sequence INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,actor TEXT,code TEXT,occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE INDEX job_events_job ON job_events(job_id,sequence);

CREATE TABLE input_records(job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,ordinal INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('manifest','body','transfer_end')),slug TEXT,object_key TEXT NOT NULL UNIQUE,
  object_bytes INTEGER NOT NULL CHECK(object_bytes>0),object_sha256 TEXT NOT NULL,body_bytes INTEGER,body_sha256 TEXT,
  stored_at TEXT NOT NULL,expires_at TEXT NOT NULL,PRIMARY KEY(job_id,ordinal),
  CHECK((kind='body')=(slug IS NOT NULL AND body_bytes IS NOT NULL AND body_sha256 IS NOT NULL)));
CREATE TABLE responses(job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,response_id TEXT NOT NULL UNIQUE,
  response_sha256 TEXT NOT NULL,files TEXT NOT NULL CHECK(json_valid(files)),pending_key TEXT NOT NULL UNIQUE,
  forensic_key TEXT NOT NULL UNIQUE,object_bytes INTEGER NOT NULL CHECK(object_bytes>0),object_sha256 TEXT NOT NULL,
  pending_at TEXT NOT NULL,forensic_at TEXT NOT NULL,forensic_expires_at TEXT NOT NULL,pending_removed_at TEXT);
CREATE TABLE response_members(job_id TEXT NOT NULL REFERENCES responses(job_id) ON DELETE CASCADE,ordinal INTEGER NOT NULL,
  slug TEXT NOT NULL,body_sha256 TEXT NOT NULL,PRIMARY KEY(job_id,ordinal),UNIQUE(job_id,slug));
CREATE TABLE notifications(job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,server TEXT NOT NULL,
  attempted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  outcome TEXT NOT NULL DEFAULT 'uncertain' CHECK(outcome IN ('uncertain','headers_received','transport_error')),
  http_status INTEGER,finished_at TEXT);
CREATE TABLE return_attempts(job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,claim TEXT NOT NULL UNIQUE,
  server TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('result','failure')),
  phase TEXT NOT NULL DEFAULT 'receiving' CHECK(phase IN ('receiving','verified','published','failed','interrupted')),
  response_id TEXT,response_sha256 TEXT,issue TEXT,copies_started_at TEXT,
  started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CHECK((kind='result')=(response_id IS NOT NULL AND response_sha256 IS NOT NULL)));

CREATE TABLE public_job_identity(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,origin TEXT NOT NULL,commit_sha TEXT NOT NULL,
  plan TEXT NOT NULL,slugs TEXT NOT NULL,submission_key TEXT NOT NULL,package_sha256 TEXT NOT NULL);
CREATE INDEX public_job_scope ON public_job_identity(owner_id,id);
CREATE TABLE public_job_version(sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES public_job_identity(id) ON DELETE CASCADE,stage TEXT NOT NULL,disposition TEXT,
  failure_code TEXT,response_id TEXT,response_sha256 TEXT,deleted_at TEXT);
CREATE INDEX public_job_history ON public_job_version(job_id,sequence DESC);
CREATE INDEX public_job_deleted ON public_job_version(deleted_at,job_id) WHERE deleted_at IS NOT NULL;

ALTER TABLE dispatch_catalogue RENAME TO _m5_dispatch_catalogue_old;
CREATE TABLE dispatch_catalogue(slug TEXT PRIMARY KEY,plan_id TEXT NOT NULL,label TEXT,control_revision TEXT NOT NULL);
INSERT INTO dispatch_catalogue(slug,plan_id,label,control_revision)
  SELECT slug,plan_id,MAX(label),MAX(control_revision) FROM _m5_dispatch_catalogue_old GROUP BY slug,plan_id;
DROP TABLE _m5_dispatch_catalogue_old;

CREATE TRIGGER reserve_job AFTER INSERT ON jobs BEGIN
  INSERT INTO job_slugs SELECT NEW.id,CAST(key AS INTEGER),value FROM json_each(NEW.slugs);
  INSERT INTO active_slugs SELECT NEW.owner_id,value,NEW.id FROM json_each(NEW.slugs);
  INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'reserved');
END;
CREATE TRIGGER immutable_job BEFORE UPDATE ON jobs WHEN OLD.id IS NOT NEW.id OR OLD.owner_id IS NOT NEW.owner_id OR
  OLD.origin IS NOT NEW.origin OR OLD.commit_sha IS NOT NEW.commit_sha OR OLD.plan IS NOT NEW.plan OR OLD.plan_id IS NOT NEW.plan_id OR
  OLD.slugs IS NOT NEW.slugs OR OLD.submission_key IS NOT NEW.submission_key OR
  OLD.package_sha256 IS NOT NEW.package_sha256 OR OLD.created_at IS NOT NEW.created_at OR
  (OLD.assigned_server IS NOT NULL AND NEW.assigned_server IS NOT OLD.assigned_server) OR
  (OLD.runtime_redis_id IS NOT NULL AND NEW.runtime_redis_id IS NOT OLD.runtime_redis_id) OR
  (OLD.disposition IS NOT NULL AND (NEW.disposition IS NOT OLD.disposition OR NEW.disposition_at IS NOT OLD.disposition_at OR
  NEW.disposition_actor IS NOT OLD.disposition_actor OR NEW.disposition_reason IS NOT OLD.disposition_reason))
BEGIN SELECT RAISE(ABORT,'immutable_job'); END;
CREATE TRIGGER release_slugs AFTER UPDATE OF disposition ON jobs WHEN OLD.disposition IS NULL AND NEW.disposition IS NOT NULL
BEGIN DELETE FROM active_slugs WHERE job_id=NEW.id;
  INSERT INTO job_events(job_id,kind,actor,code) VALUES(NEW.id,NEW.disposition,NEW.disposition_actor,NEW.disposition_reason); END;
CREATE TRIGGER stage_event AFTER UPDATE OF stage ON jobs WHEN OLD.stage IS NOT NEW.stage AND NEW.stage IN ('queued','running','failed')
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.id,NEW.stage,NEW.failure_code); END;
CREATE TRIGGER server_assigned AFTER UPDATE OF assigned_server ON jobs WHEN OLD.assigned_server IS NULL AND NEW.assigned_server IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'server_assigned'); END;
CREATE TRIGGER runtime_bound AFTER UPDATE OF runtime_redis_id ON jobs WHEN OLD.runtime_redis_id IS NULL AND NEW.runtime_redis_id IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'runtime_bound'); END;
CREATE TRIGGER upload_claim_immutable BEFORE UPDATE OF upload_claim ON jobs WHEN OLD.upload_claim IS NOT NULL AND NEW.upload_claim IS NOT OLD.upload_claim
BEGIN SELECT RAISE(ABORT,'immutable_upload_claim'); END;
CREATE TRIGGER upload_claim_event AFTER UPDATE OF upload_claim ON jobs WHEN OLD.upload_claim IS NULL AND NEW.upload_claim IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'upload_claimed'); END;
CREATE TRIGGER upload_issue_event AFTER UPDATE OF upload_issue ON jobs WHEN NEW.upload_issue IS NOT NULL AND OLD.upload_issue IS NULL
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.id,'upload_interrupted',NEW.upload_issue); END;
CREATE TRIGGER notification_claimed AFTER INSERT ON notifications BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'notification_claimed'); END;
CREATE TRIGGER notification_finished AFTER UPDATE OF finished_at ON notifications WHEN OLD.finished_at IS NULL AND NEW.finished_at IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.job_id,'notification_finished',NEW.outcome); END;
CREATE TRIGGER snapshot_create AFTER INSERT ON jobs BEGIN
  INSERT INTO public_job_identity VALUES(NEW.id,NEW.owner_id,NEW.origin,NEW.commit_sha,NEW.plan,NEW.slugs,NEW.submission_key,NEW.package_sha256);
  INSERT INTO public_job_version(job_id,stage,disposition,failure_code) VALUES(NEW.id,NEW.stage,NEW.disposition,NEW.failure_code);
END;
CREATE TRIGGER snapshot_change AFTER UPDATE OF stage,disposition,failure_code ON jobs WHEN OLD.stage IS NOT NEW.stage OR OLD.disposition IS NOT NEW.disposition OR OLD.failure_code IS NOT NEW.failure_code
BEGIN INSERT INTO public_job_version(job_id,stage,disposition,failure_code,response_id,response_sha256)
  VALUES(NEW.id,NEW.stage,NEW.disposition,NEW.failure_code,(SELECT response_id FROM responses WHERE job_id=NEW.id),
    (SELECT response_sha256 FROM responses WHERE job_id=NEW.id)); END;
CREATE TRIGGER snapshot_delete BEFORE DELETE ON jobs BEGIN
  INSERT INTO public_job_version(job_id,stage,disposition,deleted_at) VALUES(OLD.id,OLD.stage,OLD.disposition,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
END;
CREATE TRIGGER input_order BEFORE INSERT ON input_records WHEN NOT EXISTS(
  SELECT 1 FROM jobs WHERE id=NEW.job_id AND disposition IS NULL AND stage IN ('handshake','incomplete')
    AND next_input=NEW.ordinal AND input_bytes+NEW.object_bytes<=67108864
    AND CASE NEW.kind WHEN 'manifest' THEN NEW.ordinal=0
      WHEN 'body' THEN EXISTS(SELECT 1 FROM job_slugs WHERE job_id=NEW.job_id AND ordinal=NEW.ordinal-1 AND slug=NEW.slug)
      ELSE NEW.ordinal=json_array_length(slugs)+1 END)
BEGIN SELECT RAISE(ABORT,'input_order_or_state'); END;
CREATE TRIGGER input_recorded AFTER INSERT ON input_records BEGIN
  UPDATE jobs SET stage='incomplete',next_input=next_input+1,input_bytes=input_bytes+NEW.object_bytes WHERE id=NEW.job_id;
  INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'input_'||NEW.kind); END;
CREATE TRIGGER response_ready AFTER INSERT ON responses BEGIN
  INSERT INTO response_members SELECT NEW.job_id,CAST(key AS INTEGER),json_extract(value,'$.slug'),json_extract(value,'$.body_sha256') FROM json_each(NEW.files);
  UPDATE jobs SET stage='ready' WHERE id=NEW.job_id;
  INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'response_available'); END;
CREATE TRIGGER return_claimed AFTER INSERT ON return_attempts BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'return_claimed'); END;
CREATE TRIGGER return_interrupted AFTER UPDATE OF phase ON return_attempts WHEN NEW.phase='interrupted' AND OLD.phase<>'interrupted'
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.job_id,'return_interrupted',NEW.issue); END;
CREATE TRIGGER guard_response_publication BEFORE INSERT ON responses WHEN NOT EXISTS(
  SELECT 1 FROM return_attempts a JOIN jobs j ON j.id=a.job_id WHERE a.job_id=NEW.job_id AND a.server=j.assigned_server
    AND a.phase='verified' AND a.kind='result' AND a.response_id=NEW.response_id AND a.response_sha256=NEW.response_sha256
    AND j.stage IN ('queued','running') AND j.disposition IS NULL)
BEGIN SELECT RAISE(ABORT,'response_without_verified_return'); END;
CREATE TRIGGER return_published AFTER INSERT ON responses BEGIN UPDATE return_attempts SET phase='published' WHERE job_id=NEW.job_id; END;
CREATE TRIGGER return_failed AFTER UPDATE OF stage ON jobs WHEN NEW.stage='failed' AND OLD.stage<>'failed'
BEGIN UPDATE return_attempts SET phase='failed' WHERE job_id=NEW.id AND kind='failure' AND phase='receiving'; END;
