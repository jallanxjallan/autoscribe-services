CREATE TABLE input_records (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('manifest','body','transfer_end')),
  slug TEXT,
  object_key TEXT NOT NULL UNIQUE,
  object_bytes INTEGER NOT NULL CHECK(object_bytes > 0),
  object_sha256 TEXT NOT NULL,
  body_bytes INTEGER,
  body_sha256 TEXT,
  stored_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  PRIMARY KEY(job_id, ordinal),
  CHECK((kind = 'body') = (slug IS NOT NULL AND body_bytes IS NOT NULL AND body_sha256 IS NOT NULL))
);
CREATE TRIGGER input_order BEFORE INSERT ON input_records WHEN NOT EXISTS (
  SELECT 1 FROM jobs WHERE id=NEW.job_id AND disposition IS NULL AND stage IN ('handshake','incomplete')
    AND next_input=NEW.ordinal AND input_bytes + NEW.object_bytes <= 67108864
    AND CASE NEW.kind
      WHEN 'manifest' THEN NEW.ordinal=0
      WHEN 'body' THEN EXISTS (SELECT 1 FROM job_slugs WHERE job_id=NEW.job_id AND ordinal=NEW.ordinal-1 AND slug=NEW.slug)
      ELSE NEW.ordinal=json_array_length(slugs)+1
    END
) BEGIN SELECT RAISE(ABORT, 'input_order_or_state'); END;
CREATE TRIGGER input_recorded AFTER INSERT ON input_records BEGIN
  UPDATE jobs SET stage='incomplete', next_input=next_input+1, input_bytes=input_bytes+NEW.object_bytes WHERE id=NEW.job_id;
  INSERT INTO job_events(job_id, kind) VALUES(NEW.job_id,'input_' || NEW.kind);
END;

CREATE TABLE responses (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  response_id TEXT NOT NULL UNIQUE,
  response_sha256 TEXT NOT NULL,
  files TEXT NOT NULL CHECK(json_valid(files)),
  pending_key TEXT NOT NULL UNIQUE,
  forensic_key TEXT NOT NULL UNIQUE,
  object_bytes INTEGER NOT NULL CHECK(object_bytes > 0),
  object_sha256 TEXT NOT NULL,
  pending_at TEXT NOT NULL,
  forensic_at TEXT NOT NULL,
  forensic_expires_at TEXT NOT NULL,
  pending_removed_at TEXT
);
CREATE TABLE response_members (
  job_id TEXT NOT NULL REFERENCES responses(job_id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL,
  slug TEXT NOT NULL,
  body_sha256 TEXT NOT NULL,
  PRIMARY KEY(job_id, ordinal),
  UNIQUE(job_id, slug)
);
CREATE TRIGGER response_ready AFTER INSERT ON responses BEGIN
  INSERT INTO response_members SELECT NEW.job_id, CAST(key AS INTEGER),
    json_extract(value,'$.slug'), json_extract(value,'$.body_sha256') FROM json_each(NEW.files);
  UPDATE jobs SET stage='ready' WHERE id=NEW.job_id;
  INSERT INTO job_events(job_id, kind) VALUES(NEW.job_id,'response_available');
END;
