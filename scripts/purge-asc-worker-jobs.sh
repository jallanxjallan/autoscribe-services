#!/bin/bash
# Administrative, irreversible reset of the two dedicated Worker job stores.
set -euo pipefail
[[ $EUID == 0 && $# == 1 && $1 == --confirm-both-worker-environments ]]
exec 9>/run/lock/autoscribe-worker-job-purge.lock
flock -n 9
production=/var/lib/autoscribe/production/cloudflare
staging=/var/lib/autoscribe/staging/cloudflare
listener=autoscribe-worker-prod-ingress.service
handoff=autoscribe-prod-handoff.socket
redis=autoscribe-worker-prod-redis.service
backup=/root/BIZNET-IDENTITY-004.staging.BCHMPxMv/state
for unit in autoscribe-cloudflare-staging.service autoscribe-cloudflare-staging-redis.service autoscribe-staging-handoff.socket; do
    [[ $(systemctl show "$unit" -p LoadState --value) == masked ]]
done
idle() {
    [[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating \
        'autoscribe-worker-prod-job@*.service' 'autoscribe-worker-job@*.service' \
        'autoscribe-prod-handoff@*.service' 'autoscribe-staging-handoff@*.service') ]]
}
idle
systemctl is-active --quiet "$listener" "$handoff" "$redis"
trap 'systemctl start "$redis" "$handoff" "$listener"' EXIT
systemctl stop "$listener" "$handoff"
idle
systemctl stop "$redis"
for environment in production staging; do
    if [[ $environment == production ]]; then
        state=$production
        account=autoscribe-pipeline
    else
        state=$staging
        account=asc-staging
    fi
    [[ $(realpath "$state") == "$state" && ! -L $state/ledger.sqlite ]]
    /usr/sbin/runuser -u "$account" -- /usr/bin/python3 -I -B - "$state/ledger.sqlite" <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

order = ("exports", "responses", "ssh_jobs", "enqueue_inputs", "call_keys", "calls", "client_submissions")
with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=rw", uri=True, timeout=2)) as db:
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA secure_delete=ON")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not tables <= set(order) | {"sqlite_sequence"} or "client_submissions" not in tables:
        raise SystemExit("Unexpected Worker ledger schema")
    with db:
        for name in order:
            if name in tables:
                cursor = db.execute(f'DELETE FROM "{name}"')
                print(name, cursor.rowcount)
        if "sqlite_sequence" in tables:
            db.execute("DELETE FROM sqlite_sequence")
    db.execute("VACUUM")
    checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if checkpoint[0]:
        raise SystemExit("Worker ledger checkpoint is busy")
PY
done
/usr/bin/python3 -I -B - "$production" "$staging" "$backup" <<'PY'
from pathlib import Path
from shutil import rmtree
import sys

production, staging, backup = map(Path, sys.argv[1:])
def empty(path):
    if not path.is_dir() or path.resolve() != path:
        raise ValueError(f"Job path is missing or redirected: {path}")
    count = 0
    for child in path.iterdir():
        if child.is_dir() and not child.is_symlink():
            rmtree(child)
        else:
            child.unlink()
        count += 1
    print(path, count)

for state in (production, staging):
    for directory in ("intake", "export", "redis"):
        empty(state / directory)
for name in ("autoscribe-production-redis", "autoscribe-staging-redis"):
    empty(Path("/var/lib") / name)

if backup.exists():
    if backup.resolve() != backup:
        raise ValueError("Redirected historical job backup")
    for directory in ("intake", "export", "redis"):
        if (backup / directory).exists():
            empty(backup / directory)
    for filename in ("ledger.sqlite", "ledger.sqlite-wal", "ledger.sqlite-shm", "ledger.sqlite-journal"):
        (backup / filename).unlink(missing_ok=True)
PY
systemctl start "$redis" "$handoff" "$listener"
trap - EXIT
