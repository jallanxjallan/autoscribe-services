#!/bin/bash
set -euo pipefail
umask 077
[[ $EUID == 0 && ${1:-} == --edge-quiesced ]]
bundle=$(dirname "$(dirname "$(dirname "$(realpath "$0")")")")
[[ $bundle =~ ^/opt/autoscribe/services/releases/source-autoscribe-services-[a-f0-9]{40}-[a-f0-9]{64}$ && -f $bundle/.biznet-provenance.json ]]
state=/var/lib/autoscribe/production/cloudflare
application=/opt/autoscribe/production/cloudflare/app/asc
listener=autoscribe-worker-prod-ingress.service
socket=autoscribe-prod-handoff.socket
files=(worker_wire.py worker_bridge.py preprocess.py enqueue.py)
backup=$(mktemp -d /root/ASC-PRODUCTION-003.plan.XXXXXXXX)
echo "Rollback backup $backup"
systemctl stop "$listener" "$socket"
[[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating 'autoscribe-worker-prod-job@*.service' 'autoscribe-prod-handoff@*.service') ]]
[[ $(/usr/bin/redis-cli -h 127.0.0.1 -p 16380 DBSIZE) == 0 ]]
/usr/bin/python3 -I -B - "$state" "$backup" <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

state, backup = map(Path, sys.argv[1:])
with closing(sqlite3.connect((state / 'ledger.sqlite').as_uri() + '?mode=ro', uri=True)) as ledger:
    for (name,) in ledger.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        assert name in {'client_submissions','calls','call_keys','responses','exports','ssh_jobs','enqueue_inputs'}, name
        assert not ledger.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone(), name
for name in ('intake', 'export'):
    assert not any((state / name).iterdir()), name
with closing(sqlite3.connect(state / 'control.sqlite')) as db:
    db.execute('PRAGMA foreign_keys=ON')
    with closing(sqlite3.connect(backup / 'control.sqlite')) as saved:
        db.backup(saved)
    old = 'pln_K9X7H2M4R6Q8V3TN'
    new = 'book-mechanical-proofreading'
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        assert db.execute('UPDATE plans SET id=? WHERE id=?', (new, old)).rowcount == 1
        assert db.execute('UPDATE plan_steps SET plan_id=? WHERE plan_id=?', (new, old)).rowcount > 0
        db.execute("DELETE FROM plans WHERE id <> ?", (new,))
        assert not db.execute('PRAGMA foreign_key_check').fetchone()
    print('Published only book-mechanical-proofreading in the production Control snapshot')
PY
for name in "${files[@]}"; do
    cp -a "$application/$name" "$backup/$name"
    install -m 0644 "$bundle/autoscribe-server/app/asc/$name" "$application/$name"
done
systemctl start "$socket" "$listener"
systemctl is-active "$listener"
