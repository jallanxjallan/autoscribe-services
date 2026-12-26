import pwd
import re
import socket
import struct
import subprocess
import sys

SOCKET_TIMEOUT = 2
LEDGER = "file:/var/lib/autoscribe/production/cloudflare/ledger.sqlite?mode=ro"
CHECK_CLAIM = """
import json, sqlite3, sys
uri, job_id = sys.argv[1:]
with sqlite3.connect(uri, uri=True, timeout=0.25) as db:
    row = db.execute(
        "SELECT metadata FROM client_submissions WHERE dispatch_id=? AND location=? "
        "AND state='worker-claimed' AND worker_send='none'",
        (job_id, 'worker:' + job_id),
    ).fetchone()
if not row:
    sys.exit(1)
notice = json.loads(row[0])['notice']
sys.exit(0 if notice['job_id'] == job_id
         and notice['project_id'] == 'autoscribe-production-canary'
         and notice['origin_id'] == 'dispatch-production' else 1)
"""

peer = pwd.getpwnam("autoscribe-pipeline")
with socket.socket(fileno=0) as connection:
    connection.settimeout(SOCKET_TIMEOUT)
    _, uid, _ = struct.unpack("3i", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
    ))
    if uid != peer.pw_uid:
        sys.exit("Handoff peer rejected")
    with connection.makefile("rb") as stream:
        request = stream.readline(38)
    if request == b"health\n":
        connection.sendall(b"ready\n")
        sys.exit(0)
    if not re.fullmatch(rb"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\n", request):
        connection.sendall(b"rejected\n")
        sys.exit("Invalid handoff identity")
    job_id = request[:-1].decode("ascii")
    claim = subprocess.run(
        ["/usr/bin/python3", "-I", "-c", CHECK_CLAIM, LEDGER, job_id],
        user=peer.pw_uid, group=peer.pw_gid, extra_groups=[],
        timeout=1, check=False,
    )
    if claim.returncode:
        connection.sendall(b"rejected\n")
        sys.exit("No eligible production canary claim")
    subprocess.run(
        ["/usr/bin/systemctl", "start", "--no-block",
         f"autoscribe-worker-prod-job@{job_id}.service"],
        timeout=1, check=True,
    )
    connection.sendall(b"queued\n")
