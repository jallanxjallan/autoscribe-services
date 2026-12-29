-- Preserve historical rows. Pin every new reservation in the same transaction.
ALTER TABLE jobs ADD COLUMN control_revision TEXT;
CREATE TRIGGER pin_reserved_revision AFTER INSERT ON jobs
BEGIN
  UPDATE jobs SET control_revision = (
    SELECT control_revision FROM dispatch_catalogue WHERE plan_id = NEW.plan
  ) WHERE id = NEW.id;
END;
CREATE TRIGGER immutable_job_revision BEFORE UPDATE OF control_revision ON jobs
WHEN OLD.control_revision IS NOT NULL AND OLD.control_revision IS NOT NEW.control_revision
BEGIN SELECT RAISE(ABORT,'immutable_job_revision'); END;
DROP TRIGGER registered_execution;
CREATE TRIGGER registered_execution BEFORE UPDATE OF stage ON jobs
WHEN NEW.stage IN ('queued','running') AND NEW.stage IS NOT OLD.stage
  AND NEW.control_revision IS NULL
  AND NOT EXISTS (SELECT 1 FROM dispatch_catalogue WHERE plan_id=NEW.plan)
BEGIN SELECT RAISE(ABORT,'worker_plan_not_authorized'); END;

-- One insert performs the compare-and-swap, publishes and records atomically.
CREATE TABLE plan_operations (
  proposal TEXT PRIMARY KEY NOT NULL,
  operation TEXT NOT NULL CHECK (operation IN ('promote','update','withdraw','restore','rollback')),
  plan_id TEXT NOT NULL,
  previous_revision TEXT,
  revision TEXT NOT NULL CHECK (length(revision)=40 AND revision NOT GLOB '*[^a-f0-9]*'),
  previous_operation TEXT REFERENCES plan_operations(proposal),
  label TEXT NOT NULL,
  approval TEXT NOT NULL CHECK (length(approval)>0),
  evidence TEXT NOT NULL CHECK (json_valid(evidence)),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX plan_operations_history ON plan_operations(plan_id);
CREATE INDEX jobs_legacy_reservations ON jobs(plan,stage)
  WHERE control_revision IS NULL AND disposition IS NULL;

CREATE TRIGGER plan_operation_publish AFTER INSERT ON plan_operations
BEGIN
  SELECT RAISE(ABORT,'stale_plan_proposal') WHERE
    NEW.previous_revision IS NOT (SELECT control_revision FROM dispatch_catalogue WHERE plan_id=NEW.plan_id)
    OR NEW.previous_operation IS NOT (
      SELECT proposal FROM plan_operations WHERE plan_id=NEW.plan_id AND rowid<NEW.rowid ORDER BY rowid DESC LIMIT 1
    );
  SELECT RAISE(ABORT,'legacy_reservations_outstanding') WHERE EXISTS (
    SELECT 1 FROM jobs WHERE plan=NEW.plan_id AND control_revision IS NULL AND disposition IS NULL
    AND stage IN ('handshake','incomplete','queued','running')
  );
  SELECT RAISE(ABORT,'invalid_plan_transition') WHERE
    (NEW.operation IN ('promote','restore')) <> (NEW.previous_revision IS NULL)
    OR (NEW.operation='promote' AND NEW.previous_operation IS NOT NULL)
    OR (NEW.operation='withdraw' AND NEW.revision IS NOT NEW.previous_revision)
    OR (NEW.operation IN ('update','rollback') AND NEW.revision IS NEW.previous_revision)
    OR (NEW.operation IN ('restore','rollback') AND NOT EXISTS (
      SELECT 1 FROM plan_operations WHERE plan_id=NEW.plan_id AND rowid<NEW.rowid
      AND (revision=NEW.revision OR previous_revision=NEW.revision)
    ));
  DELETE FROM dispatch_catalogue WHERE plan_id=NEW.plan_id AND NEW.operation='withdraw';
  INSERT INTO dispatch_catalogue(plan_id,label,control_revision)
    SELECT NEW.plan_id,NEW.label,NEW.revision WHERE NEW.operation<>'withdraw'
    ON CONFLICT(plan_id) DO UPDATE SET label=excluded.label,control_revision=excluded.control_revision;
END;
CREATE TRIGGER immutable_plan_operation_update BEFORE UPDATE ON plan_operations
BEGIN SELECT RAISE(ABORT,'immutable_plan_operation'); END;
CREATE TRIGGER immutable_plan_operation_delete BEFORE DELETE ON plan_operations
BEGIN SELECT RAISE(ABORT,'immutable_plan_operation'); END;
