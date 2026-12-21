CREATE TABLE return_attempts (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  claim TEXT NOT NULL UNIQUE,
  server TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('result','failure')),
  phase TEXT NOT NULL DEFAULT 'receiving'
    CHECK(phase IN ('receiving','verified','published','failed','interrupted')),
  response_id TEXT,
  response_sha256 TEXT,
  issue TEXT,
  copies_started_at TEXT,
  started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CHECK((kind='result')=(response_id IS NOT NULL AND response_sha256 IS NOT NULL))
);

CREATE TRIGGER return_claimed AFTER INSERT ON return_attempts BEGIN
  INSERT INTO job_events(job_id,kind) VALUES(NEW.job_id,'return_claimed');
END;

CREATE TRIGGER return_interrupted AFTER UPDATE OF phase ON return_attempts
WHEN NEW.phase='interrupted' AND OLD.phase<>'interrupted'
BEGIN INSERT INTO job_events(job_id,kind,code) VALUES(NEW.job_id,'return_interrupted',NEW.issue); END;

CREATE TRIGGER guard_response_publication BEFORE INSERT ON responses WHEN NOT EXISTS (
  SELECT 1 FROM return_attempts a JOIN jobs j ON j.id=a.job_id
  WHERE a.job_id=NEW.job_id AND a.server=j.assigned_server AND a.phase='verified' AND a.kind='result'
    AND a.response_id=NEW.response_id AND a.response_sha256=NEW.response_sha256
    AND j.stage IN ('queued','running') AND j.disposition IS NULL
) BEGIN SELECT RAISE(ABORT,'response_without_verified_return'); END;

CREATE TRIGGER return_published AFTER INSERT ON responses BEGIN
  UPDATE return_attempts SET phase='published' WHERE job_id=NEW.job_id;
END;

CREATE TRIGGER return_failed AFTER UPDATE OF stage ON jobs
WHEN NEW.stage='failed' AND OLD.stage<>'failed'
BEGIN
  UPDATE return_attempts SET phase='failed' WHERE job_id=NEW.id AND kind='failure' AND phase='receiving';
END;
