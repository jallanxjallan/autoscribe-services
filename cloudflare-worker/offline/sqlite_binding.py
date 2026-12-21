"""Line RPC for the offline harness. All statements execute in one isolated SQLite database."""
import json
from pathlib import Path
import sqlite3
import sys

db = sqlite3.connect(":memory:", isolation_level=None)
db.execute("PRAGMA foreign_keys=ON")
db.row_factory = sqlite3.Row
migrations = sorted((Path(__file__).resolve().parents[1] / "migrations").glob("*.sql"))


def statement(item):
    before = db.total_changes
    cursor = db.execute(item["sql"], item.get("params", []))
    rows = [dict(row) for row in cursor.fetchall()] if cursor.description else []
    return dict(success=True, results=rows, meta=dict(changes=max(cursor.rowcount, 0), sqlite_writes=db.total_changes-before, returned=len(rows)))


def perform(request):
    if request.get("type") == "migrate":
        db.executescript(migrations[request["index"]].read_text())
        return None
    if request.get("type") != "batch":
        return statement(request)
    db.execute("BEGIN")
    try:
        results = [statement(item) for item in request["items"]]
    except Exception:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
    return results


for line in sys.stdin:
    try:
        print(json.dumps({"result": perform(json.loads(line))}), flush=True)
    except Exception as error:
        print(json.dumps({"error": str(error)}), flush=True)
