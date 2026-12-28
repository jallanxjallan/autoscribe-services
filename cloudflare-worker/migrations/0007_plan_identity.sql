-- Restrict production discovery and reservations. Retain all job evidence.
DELETE FROM dispatch_catalogue WHERE plan_id <> 'book-mechanical-proofreading';
UPDATE dispatch_catalogue SET control_revision='d83e3d54b162cd901f4caa4adafaa5c2cad1b08b'
WHERE plan_id='book-mechanical-proofreading';
CREATE TRIGGER canonical_plan_insert BEFORE INSERT ON dispatch_catalogue
WHEN NEW.plan_id NOT GLOB '[a-z]*' OR NEW.plan_id GLOB '*[^a-z0-9-]*'
  OR NEW.plan_id LIKE '%--%' OR NEW.plan_id LIKE '%-' OR instr(NEW.plan_id,char(0))>0
BEGIN SELECT RAISE(ABORT,'invalid_plan_id'); END;
CREATE TRIGGER immutable_plan_id BEFORE UPDATE OF plan_id ON dispatch_catalogue
WHEN OLD.plan_id IS NOT NEW.plan_id
BEGIN SELECT RAISE(ABORT,'immutable_plan_id'); END;
CREATE TRIGGER registered_plan BEFORE INSERT ON jobs
WHEN NOT EXISTS (SELECT 1 FROM dispatch_catalogue WHERE plan_id=NEW.plan)
BEGIN SELECT RAISE(ABORT,'worker_plan_not_authorized'); END;
CREATE TRIGGER registered_execution BEFORE UPDATE OF stage ON jobs
WHEN NEW.stage IN ('queued','running') AND NEW.stage IS NOT OLD.stage
  AND NOT EXISTS (SELECT 1 FROM dispatch_catalogue WHERE plan_id=NEW.plan)
BEGIN SELECT RAISE(ABORT,'worker_plan_not_authorized'); END;
