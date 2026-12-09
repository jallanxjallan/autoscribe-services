"""Durable Model Management intake over the existing Biznet SSH principal."""
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import yaml

ROOT = Path("/opt/autoscribe/model-management")
MAX_PACKAGE = 4_194_304
SHA256 = re.compile(r"[0-9a-f]{64}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(receipt, raw):
    if not SHA256.fullmatch(receipt) or len(raw) > MAX_PACKAGE or digest(raw) != receipt:
        raise ValueError("Training package size or receipt checksum mismatch")
    record = json.loads(raw)
    if record["schema"] != "model-management.training-input.v1":
        raise ValueError("Unsupported training input schema")
    source = record["source"]
    path = source["path"]
    if (not SHA256.fullmatch(source["vault_id"]) or not path.endswith(".md")
            or any(c in path for c in "\\:")
            or any(ord(c) < 32 or ord(c) == 127 for c in path)
            or any(part.lower() in ("", ".", "..", ".git") for part in path.split("/"))):
        raise ValueError("Invalid training source coordinates")
    metadata = record["metadata"]
    if metadata["type"] != "training" or any(
        not isinstance(metadata[key], str) or not metadata[key].strip()
        for key in ("dataset", "classification")
    ):
        raise ValueError("Training dataset and classification are required")
    for field in ("raw_markdown", "content"):
        value = record[field].encode("utf-8")
        if len(value) > 1_048_576 or digest(value) != record[f"{field}_sha256"]:
            raise ValueError(f"Training {field} size or checksum mismatch")
    assets = record["assets"]
    if not isinstance(assets, list):
        raise ValueError("Invalid training assets")
    seen = set()
    for asset in assets:
        path = asset["path"]
        encoded = asset["content_hex"]
        if (not re.fullmatch(r"assets/[0-9a-f]{64}\.[a-z0-9]+", path)
                or path in seen or not re.fullmatch(r"(?:[0-9a-f]{2})+", encoded)
                or digest(bytes.fromhex(encoded)) != asset["sha256"]
                or Path(path).stem != asset["sha256"]):
            raise ValueError(f"Invalid training asset path or checksum: {path}")
        seen.add(path)
    return record


def frontmatter(markdown):
    match = re.match(r"\A(?:\ufeff)?---\r?\n(.*?)^---(?:\r?\n|$)", markdown, re.M | re.S)
    if match is None:
        raise ValueError("Training frontmatter is required")
    return match[0], yaml.safe_load(match[1]), markdown[match.end():]


def store(database, receipt, raw):
    record = validate(receipt, raw)
    front, metadata, _ = frontmatter(record["raw_markdown"])
    resolved_front, _, resolved_body = frontmatter(record["content"])
    slug = record["metadata"].get("slug")
    if (not isinstance(slug, str) or not re.fullmatch(r"nte_[0-9A-HJKMNP-TV-Z]{16}", slug)
            or not isinstance(metadata, dict) or slug != metadata.get("slug")):
        raise ValueError("Invalid training slug or slug mismatch")
    if front != resolved_front or not resolved_body.strip():
        raise ValueError("Resolved training must preserve frontmatter and contain prose")
    # The receipt fingerprints the canonical source record reconstructed by
    # source_record. Dropbox paths and transfer manifests are outside that record.
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS training_input (
            receipt TEXT PRIMARY KEY, dataset TEXT NOT NULL, classification TEXT NOT NULL,
            package BLOB NOT NULL, accepted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        existing = db.execute("""SELECT receipt FROM training_input
            WHERE json_extract(CAST(package AS TEXT), '$.metadata.slug') = ?""", (slug,)).fetchone()
        if existing is not None and existing[0] != receipt:
            raise ValueError(f"Training identity conflict for {slug}: accepted receipt {existing[0]}")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS training_source_slug
            ON training_input (json_extract(CAST(package AS TEXT), '$.metadata.slug'))""")
        if existing is not None:
            return False
        db.execute("""INSERT INTO training_input(receipt, dataset, classification, package)
            VALUES (?, ?, ?, ?)""",
            (receipt, record["metadata"]["dataset"], record["metadata"]["classification"], raw))
        return True


def retrieve(database, receipt):
    if not SHA256.fullmatch(receipt):
        raise ValueError("Invalid training receipt")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT package FROM training_input WHERE receipt = ?", (receipt,)).fetchone()
    if row is None:
        raise ValueError("Training receipt not found")
    validate(receipt, row[0])
    return row[0]


def source_record(files):
    files = dict(files)
    record = json.loads(files.pop("training.json"))
    record["raw_markdown"] = files.pop("original.md").decode("utf-8")
    record["content"] = files.pop("resolved.md").decode("utf-8")
    for asset in record["assets"]:
        asset["content_hex"] = files.pop(asset["path"]).hex()
    if files:
        raise ValueError("Unexpected files in training source package")
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                       allow_nan=False) + "\n").encode("utf-8")


def main():
    if len(sys.argv) < 3:
        raise ValueError("Usage: train-submit.py submit RECEIPT DIGEST DROPBOX_LOCATION | retrieve|status RECEIPT")
    operation, receipt, *args = sys.argv[1:]
    database = ROOT / "data" / "training.sqlite"
    if operation == "submit" and len(args) == 2:
        from dropbox_package import retrieve as fetch
        raw = source_record(fetch("train", receipt, *args, MAX_PACKAGE))
        created = store(database, receipt, raw)
        print(json.dumps({"receipt": receipt, "stored": True, "created": created}))
    elif operation == "retrieve" and not args:
        sys.stdout.buffer.write(retrieve(database, receipt))
    elif operation == "status" and not args:
        retrieve(database, receipt)
        print(json.dumps({"receipt": receipt, "stored": True, "created": False}))
    else:
        raise ValueError("Invalid training intake operation or arguments")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, UnicodeError, AttributeError, KeyError, TypeError, OSError, yaml.YAMLError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"Training intake: {exc}")
