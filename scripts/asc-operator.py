"""Read production worker status from its authoritative ledger."""
from contextlib import closing
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import sys
import uuid

LEDGER = Path("/var/lib/autoscribe/production/cloudflare/ledger.sqlite")
PYTHON = "/opt/autoscribe/.venv/bin/python"
SELECT = """SELECT dispatch_id AS job_id, state, submitted_at, worker_plan AS plan,
                   worker_send AS delivery, worker_retained AS retained
            FROM client_submissions WHERE location = 'worker:' || dispatch_id"""
FILTERS = {
    "pending": ("worker-claimed", "worker-running"),
    "failed": ("worker-failed",),
    "completed": ("worker-exported",),
}
USAGE = "asc status | asc list pending|failed|completed | asc inspect JOB_ID"


def output(record):
    print(json.dumps(record, separators=(",", ":"), allow_nan=False))


def command(arguments):
    if arguments == ["status"]:
        return "status", None
    if len(arguments) == 2 and arguments[0] == "list" and arguments[1] in FILTERS:
        return "list", arguments[1]
    if len(arguments) == 2 and arguments[0] == "inspect":
        try:
            job = uuid.UUID(arguments[1])
        except ValueError:
            raise ValueError("invalid_job_id") from None
        if job.version == 4 and str(job) == arguments[1]:
            return "inspect", str(job)
    if arguments and arguments[0] == "export":
        raise ValueError("export_not_supported")
    raise ValueError("unsupported_command")


def query():
    if os.getuid() != pwd.getpwnam("autoscribe-pipeline").pw_uid:
        raise ValueError("wrong_execution_identity")
    request = sys.stdin.buffer.read(4097)
    if len(request) > 4096:
        raise ValueError("request_too_large")
    arguments = json.loads(request)
    if not isinstance(arguments, list) or not all(isinstance(arg, str) for arg in arguments):
        raise ValueError("invalid_request")
    action, operand = command(arguments)
    with closing(sqlite3.connect(LEDGER.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only = ON")
        db.row_factory = sqlite3.Row
        if action == "status":
            rows = db.execute("SELECT state, count(*) AS count FROM (" + SELECT + ") GROUP BY state")
            output({"type": "status", "environment": "production", "states": dict(rows.fetchall())})
        elif action == "list":
            states = FILTERS[operand]
            parameters = ", ".join("?" for _ in states)
            rows = db.execute(SELECT + f" AND state IN ({parameters}) ORDER BY submitted_at, job_id", states)
            for row in rows:
                output({"type": "job", **dict(row)})
        else:
            row = db.execute(SELECT + " AND dispatch_id = ?", (operand,)).fetchone()
            if row is None:
                raise ValueError("job_not_found")
            output({"type": "job", **dict(row)})


def main():
    if sys.argv[1:] == ["query"]:
        query()
        return 0
    arguments = sys.argv[2:] if sys.argv[1:2] == ["client"] else []
    if arguments in (["--help"], ["-h"]):
        output({"type": "usage", "command": USAGE})
        return 0
    command(arguments)
    return subprocess.run(
        ["/usr/bin/sudo", "-n", "-u", "autoscribe-pipeline", "--",
         PYTHON, "-I", "-B", str(Path(__file__).resolve()), "query"],
        input=json.dumps(arguments).encode(), check=False,
    ).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, sqlite3.Error, OSError) as error:
        code = str(error) if type(error) is ValueError else "operation_unavailable"
        output({"type": "error", "code": code})
        sys.exit(1)
