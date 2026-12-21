ALTER TABLE jobs ADD COLUMN upload_claim TEXT;
ALTER TABLE jobs ADD COLUMN upload_issue TEXT;

CREATE TRIGGER upload_claim_immutable BEFORE UPDATE OF upload_claim ON jobs
WHEN OLD.upload_claim IS NOT NULL AND NEW.upload_claim IS NOT OLD.upload_claim
BEGIN SELECT RAISE(ABORT,'immutable_upload_claim'); END;
CREATE TRIGGER upload_claim_event AFTER UPDATE OF upload_claim ON jobs
WHEN OLD.upload_claim IS NULL AND NEW.upload_claim IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.id,'upload_claimed'); END;
CREATE TRIGGER upload_issue_event AFTER UPDATE OF upload_issue ON jobs
WHEN NEW.upload_issue IS NOT NULL AND OLD.upload_issue IS NULL
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.id,'upload_interrupted',NEW.upload_issue); END;

CREATE TABLE notifications (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  server TEXT NOT NULL,
  attempted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  outcome TEXT NOT NULL DEFAULT 'uncertain' CHECK(outcome IN ('uncertain','headers_received','transport_error')),
  http_status INTEGER,
  finished_at TEXT
);
CREATE TRIGGER notification_claimed AFTER INSERT ON notifications
BEGIN INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'notification_claimed'); END;
CREATE TRIGGER notification_finished AFTER UPDATE OF finished_at ON notifications
WHEN OLD.finished_at IS NULL AND NEW.finished_at IS NOT NULL
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.job_id,'notification_finished',NEW.outcome); END;

-- Metadata only. Populate from a reviewed, revision-pinned Control export.
CREATE TABLE dispatch_catalogue (
  project TEXT NOT NULL,
  slug TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  label TEXT,
  control_revision TEXT NOT NULL,
  PRIMARY KEY(project,slug)
);

-- Immutable job attributes live once, separately from append-only public state.
-- No cascading FK: short-lived cursors can still see a pre-deletion snapshot.
CREATE TABLE public_job_identity (
  id TEXT PRIMARY KEY,
  project TEXT NOT NULL,
  origin TEXT NOT NULL,
  commit_sha TEXT NOT NULL,
  plan TEXT NOT NULL,
  slugs TEXT NOT NULL,
  submission_key TEXT NOT NULL,
  package_sha256 TEXT NOT NULL
);
CREATE INDEX public_job_scope ON public_job_identity(project,origin,id);
CREATE TABLE public_job_version (
  sequence INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES public_job_identity(id) ON DELETE CASCADE,
  stage TEXT NOT NULL,
  disposition TEXT,
  failure_code TEXT,
  response_id TEXT,
  response_sha256 TEXT,
  deleted_at TEXT
);
CREATE INDEX public_job_history ON public_job_version(job_id,sequence DESC);
CREATE INDEX public_job_deleted ON public_job_version(deleted_at,job_id) WHERE deleted_at IS NOT NULL;
INSERT INTO public_job_identity
  SELECT id,project,origin,commit_sha,plan,slugs,submission_key,package_sha256 FROM jobs;
INSERT INTO public_job_version(job_id,stage,disposition,failure_code,response_id,response_sha256)
  SELECT j.id,j.stage,j.disposition,j.failure_code,r.response_id,r.response_sha256
  FROM jobs j LEFT JOIN responses r ON r.job_id=j.id;
CREATE TRIGGER snapshot_create AFTER INSERT ON jobs BEGIN
  INSERT INTO public_job_identity VALUES(NEW.id,NEW.project,NEW.origin,NEW.commit_sha,NEW.plan,NEW.slugs,
    NEW.submission_key,NEW.package_sha256);
  INSERT INTO public_job_version(job_id,stage,disposition,failure_code)
    VALUES(NEW.id,NEW.stage,NEW.disposition,NEW.failure_code);
END;
CREATE TRIGGER snapshot_change AFTER UPDATE OF stage,disposition,failure_code ON jobs WHEN
  OLD.stage IS NOT NEW.stage OR OLD.disposition IS NOT NEW.disposition OR OLD.failure_code IS NOT NEW.failure_code
BEGIN
  INSERT INTO public_job_version(job_id,stage,disposition,failure_code,response_id,response_sha256)
    VALUES(NEW.id,NEW.stage,NEW.disposition,NEW.failure_code,
      (SELECT response_id FROM responses WHERE job_id=NEW.id),(SELECT response_sha256 FROM responses WHERE job_id=NEW.id));
END;
CREATE TRIGGER snapshot_delete BEFORE DELETE ON jobs BEGIN
  INSERT INTO public_job_version(job_id,stage,disposition,deleted_at)
    VALUES(OLD.id,OLD.stage,OLD.disposition,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
END;
