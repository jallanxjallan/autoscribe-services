"""Build and query isolated Model Management candidates."""
import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
import uuid
from contextlib import closing
from pathlib import Path

from biznet_common.llm import LLMError, embed

DB = Path("/opt/autoscribe/model-management/data/training.sqlite")
SERVICE = "model-management"
SCHEMA = """
CREATE TABLE IF NOT EXISTS retrieval_candidate (
    id TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('building','ready','failed')),
    manifest TEXT NOT NULL, manifest_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS retrieval_chunk (
    candidate TEXT NOT NULL REFERENCES retrieval_candidate(id),
    chunk TEXT NOT NULL, receipt TEXT NOT NULL REFERENCES training_input(receipt),
    metadata TEXT NOT NULL, vector TEXT NOT NULL,
    PRIMARY KEY(candidate, chunk)
);
"""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def chunks(body, maximum, overlap):
    """Yield exact character ranges with paragraph-preferred boundaries."""
    start, end = 0, 0
    breaks = [match.end() for match in re.finditer(r"\n(?:[ \t]*\n)+", body)]
    while start < len(body):
        end = min(start + maximum, len(body))
        if end < len(body):
            preferred = [point for point in breaks if max(start + maximum // 2, start + overlap) < point <= end]
            if preferred:
                end = preferred[-1]
            else:
                space = body.rfind(" ", start + maximum // 2, end)
                if space > start + overlap:
                    end = space + 1
        if body[start:end].strip():
            yield start, end, body[start:end]
        if end == len(body):
            break
        start = end - overlap


def corpus(db, manifest, config):
    snapshot = dict(manifest)
    fingerprint = snapshot.pop("snapshot_sha256")
    require(sha(canonical(snapshot)) == fingerprint, "Receipt manifest hash mismatch")
    dataset = snapshot["dataset"]
    sources = snapshot["sources"]
    require(sources and len({s["slug"] for s in sources}) == len(sources)
            and len({s["receipt"] for s in sources}) == len(sources), "Empty or duplicate sources")
    result = []
    for source in sources:
        receipt = source["receipt"]
        row = db.execute("SELECT dataset,classification,package FROM training_input WHERE receipt=?",
                         (receipt,)).fetchone()
        require(row and row[0] == dataset and row[1] == source["classification"]
                and sha(row[2]) == receipt == source["package_sha256"], f"Invalid receipt {receipt}")
        record = json.loads(row[2])
        meta = record["metadata"]
        original, resolved = record["raw_markdown"], record["content"]
        links = re.findall(r"obsidian://[^)]+", original)
        assets = [{key: asset[key] for key in ("path", "sha256")} for asset in record["assets"]]
        require(meta["slug"] == source["slug"] and meta["tags"] == source["tags"]
                and meta["dataset"] == dataset and record["source"] == source["source"]
                and links == [source["source_uri"]] and assets == source["assets"]
                and all(sha(bytes.fromhex(a["content_hex"])) == a["sha256"] for a in record["assets"])
                and sha(original) == record["raw_markdown_sha256"] == source["raw_markdown_sha256"]
                and sha(resolved) == record["content_sha256"] == source["resolved_content_sha256"],
                f"Source attribution or checksum mismatch for {receipt}")
        front = re.match(r"\A(?:\ufeff)?---\r?\n.*?^---(?:\r?\n|$)", resolved, re.M | re.S)
        require(front and resolved.startswith(front[0]) and original.startswith(front[0])
                and resolved[front.end():].strip(), f"Missing resolved prose for {receipt}")
        for ordinal, (start, end, text) in enumerate(chunks(resolved[front.end():], config["maximum"], config["overlap"])):
            chunk = {"slug": source["slug"], "receipt": receipt, "uri": source["source_uri"],
                     "tags": source["tags"], "ordinal": ordinal, "start": front.end() + start,
                     "end": front.end() + end, "content_sha256": sha(text)}
            chunk["chunk_id"] = sha(canonical([config, chunk]))
            result.append({**chunk, "passage": text})
    return result


def unit(vector, dimensions):
    require(isinstance(vector, list) and len(vector) == dimensions
            and all(type(x) in (int, float) and math.isfinite(x) for x in vector),
            "Invalid vector dimensions or values")
    norm = math.hypot(*vector)
    require(math.isfinite(norm) and norm > 0, "Invalid vector norm")
    return [x / norm for x in vector]


def build(db, args):
    config = {"algorithm": "paragraph-character-v1", "maximum": args.maximum, "overlap": args.overlap}
    require(128 <= args.maximum <= 8000 and 0 <= args.overlap < args.maximum // 2, "Invalid chunk settings")
    receipts = json.load(sys.stdin)
    passages = corpus(db, receipts, config)
    require(passages, "No passages")
    embedding = {"provider": "OpenAI", "model": args.model, "dimensions": args.dimensions, "batch_size": 32}
    candidate = "candidate_" + uuid.uuid4().hex
    manifest = {"schema": 1, "candidate_id": candidate, "dataset": receipts["dataset"],
                "receipt_snapshot": receipts, "chunking": config, "embedding": embedding,
                "chunks": [{k: v for k, v in chunk.items() if k != "passage"} for chunk in passages]}
    initial = canonical(manifest)
    db.executescript(SCHEMA)
    with db:
        db.execute("INSERT INTO retrieval_candidate VALUES (?, 'building', ?, ?)",
                   (candidate, initial, sha(initial)))
    try:
        rows = []
        for start in range(0, len(passages), embedding["batch_size"]):
            batch = passages[start:start + embedding["batch_size"]]
            vectors = embed(SERVICE, args.model, [c["passage"] for c in batch],
                            dimensions=args.dimensions, purpose="document")
            for chunk, vector in zip(batch, vectors, strict=True):
                unit(vector, args.dimensions)
                encoded = canonical(vector)
                rows.append((candidate, chunk["chunk_id"], chunk["receipt"], canonical(chunk), encoded))
        manifest["vector_sha256"] = [sha(row[4]) for row in rows]
        manifest["failed_embeddings"] = 0
        complete = canonical(manifest)
        with db:
            db.executemany("INSERT INTO retrieval_chunk VALUES (?,?,?,?,?)", rows)
            db.execute("UPDATE retrieval_candidate SET state='ready', manifest=?, manifest_hash=? WHERE id=?",
                       (complete, sha(complete), candidate))
        return {"state": "ready", "manifest_sha256": sha(complete), "manifest": manifest}
    except (Exception, KeyboardInterrupt):
        with db:
            db.execute("UPDATE retrieval_candidate SET state='failed' WHERE id=? AND state='building'", (candidate,))
        print(f"Candidate {candidate} failed", file=sys.stderr)
        raise


def retrieve(db, args):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='retrieval_candidate'").fetchone()
    row = db.execute("SELECT state,manifest,manifest_hash FROM retrieval_candidate WHERE id=?",
                     (args.candidate,)).fetchone() if exists else None
    require(row, "Unknown candidate ID")
    state, encoded, fingerprint = row
    require(state == "ready" and sha(encoded) == fingerprint, "Candidate is not ready or manifest is corrupt")
    manifest = json.loads(encoded)
    cfg = manifest["embedding"]
    require(manifest["schema"] == 1 and cfg["provider"] == "OpenAI", "Incompatible candidate configuration")
    require(1 <= args.top <= 100 and args.query.strip(), "Invalid query or top-K")
    stored = {chunk: (receipt, metadata, vector) for chunk, receipt, metadata, vector in db.execute(
        "SELECT chunk,receipt,metadata,vector FROM retrieval_chunk WHERE candidate=?", (args.candidate,))}
    require(len(stored) == len(manifest["chunks"]) > 0, "Incomplete candidate")
    eligible = []
    for expected, vector_hash in zip(manifest["chunks"], manifest["vector_sha256"], strict=True):
        receipt, metadata, vector = stored[expected["chunk_id"]]
        chunk = json.loads(metadata)
        passage = chunk.pop("passage")
        normalized = unit(json.loads(vector), cfg["dimensions"])
        require(chunk == expected and receipt == chunk["receipt"] and sha(passage) == chunk["content_sha256"]
                and sha(vector) == vector_hash, "Candidate chunk or vector integrity mismatch")
        if set(args.tag).issubset(chunk["tags"]):
            eligible.append(({**chunk, "passage": passage}, normalized))
    scores = []
    if eligible:
        query, = embed(SERVICE, cfg["model"], [args.query], dimensions=cfg["dimensions"], purpose="query")
        query = unit(query, cfg["dimensions"])
        scores = [(math.fsum(x * y for x, y in zip(query, vector, strict=True)), chunk)
                  for chunk, vector in eligible]
        scores.sort(key=lambda pair: (-pair[0], pair[1]["chunk_id"]))
    return {"candidate_id": args.candidate, "query": args.query, "tags": args.tag,
            "results": [{**chunk, "rank": rank, "score": score}
                        for rank, (score, chunk) in enumerate(scores[:args.top], 1)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    ops = parser.add_subparsers(dest="op", required=True)
    builder = ops.add_parser("build", help="Read the receipt manifest from standard input")
    builder.add_argument("--model", default="text-embedding-3-small")
    builder.add_argument("--dimensions", type=int, default=512)
    builder.add_argument("--maximum", type=int, default=1600)
    builder.add_argument("--overlap", type=int, default=160)
    search = ops.add_parser("retrieve")
    search.add_argument("candidate")
    search.add_argument("query")
    search.add_argument("--top", type=int, default=5)
    search.add_argument("--tag", action="append", default=[])
    args = parser.parse_args()
    mode = "rw" if args.op == "build" else "ro"
    with closing(sqlite3.connect(DB.as_uri() + "?mode=" + mode, uri=True, timeout=30)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        result = build(db, args) if args.op == "build" else retrieve(db, args)
    print(canonical(result))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, LLMError, KeyError) as error:
        sys.exit(f"Candidate operation failed: {error}")
