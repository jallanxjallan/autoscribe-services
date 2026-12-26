-- Apply with production intake quiesced and no retained jobs.
CREATE TABLE _m6_empty_guard (job_count INTEGER CHECK (job_count = 0));
INSERT INTO _m6_empty_guard SELECT COUNT(*) FROM jobs;
DROP TABLE _m6_empty_guard;
DROP TRIGGER immutable_job;
ALTER TABLE jobs DROP COLUMN plan_id;
CREATE TRIGGER immutable_job BEFORE UPDATE ON jobs WHEN OLD.id IS NOT NEW.id OR OLD.owner_id IS NOT NEW.owner_id OR
  OLD.origin IS NOT NEW.origin OR OLD.commit_sha IS NOT NEW.commit_sha OR OLD.plan IS NOT NEW.plan OR
  OLD.slugs IS NOT NEW.slugs OR OLD.submission_key IS NOT NEW.submission_key OR
  OLD.package_sha256 IS NOT NEW.package_sha256 OR OLD.created_at IS NOT NEW.created_at OR
  (OLD.assigned_server IS NOT NULL AND NEW.assigned_server IS NOT OLD.assigned_server) OR
  (OLD.runtime_redis_id IS NOT NULL AND NEW.runtime_redis_id IS NOT OLD.runtime_redis_id) OR
  (OLD.disposition IS NOT NULL AND (NEW.disposition IS NOT OLD.disposition OR NEW.disposition_at IS NOT OLD.disposition_at OR
  NEW.disposition_actor IS NOT OLD.disposition_actor OR NEW.disposition_reason IS NOT OLD.disposition_reason))
BEGIN SELECT RAISE(ABORT,'immutable_job'); END;

ALTER TABLE dispatch_catalogue RENAME TO _m6_catalogue;
CREATE TABLE dispatch_catalogue (
  plan_id TEXT PRIMARY KEY NOT NULL,
  label TEXT,
  control_revision TEXT NOT NULL
);
INSERT INTO dispatch_catalogue SELECT slug, label, control_revision
  FROM _m6_catalogue WHERE slug = 'book-mechanical-proofreading';
DROP TABLE _m6_catalogue;
