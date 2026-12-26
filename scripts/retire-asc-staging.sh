#!/bin/bash
# Retire only the local staging stack. Preserve all state and unit definitions.
set -euo pipefail
umask 077
[[ $EUID == 0 && ( $# == 0 || ( $# == 1 && $1 == --purge-job-data ) ) ]]
exec 9>/run/lock/autoscribe-staging-retirement.lock
flock -n 9
units=(autoscribe-cloudflare-staging-tunnel.service autoscribe-cloudflare-staging.service
       autoscribe-staging-handoff.socket autoscribe-staging-handoff@.service
       autoscribe-worker-job@.service autoscribe-cloudflare-staging-redis.service)
unit_root=/etc/systemd/system
state=/var/lib/autoscribe/staging/cloudflare
[[ $(realpath "$state") == "$state" ]]
idle() {
    [[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating \
        'autoscribe-worker-job@*.service' 'autoscribe-staging-handoff@*.service') ]]
    /usr/bin/python3 -I -B - "$state/ledger.sqlite" <<'PY'
import sqlite3
import sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True) as db:
    rows = db.execute('SELECT state, count(*) FROM client_submissions GROUP BY state').fetchall()
    if any(state not in {'worker-failed', 'worker-exported'} for state, _ in rows):
        raise SystemExit('Staging has a nonterminal ledger entry')
    print(rows)
PY
}
for unit in "${units[@]}"; do
    [[ -f $unit_root/$unit && ! -L $unit_root/$unit ]]
done
idle
backup=$(mktemp -d /root/ASC-PRODUCTION-001.staging.XXXXXXXX)
printf 'Backup %s\n' "$backup"
mkdir "$backup/units"
for unit in "${units[@]}"; do cp -a "$unit_root/$unit" "$backup/units/"; done
cat > "$backup/rollback.sh" <<'ROLLBACK'
#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
for path in units/*; do
    unit=${path##*/}
    if [[ $(readlink "/etc/systemd/system/$unit" || true) == /dev/null ]]; then
        unlink "/etc/systemd/system/$unit"
    fi
    cp -a "$path" "/etc/systemd/system/$unit"
done
if [[ -d staging-config && ! -e /etc/autoscribe/staging ]]; then
    mv -T staging-config /etc/autoscribe/staging
fi
systemctl daemon-reload
systemctl start autoscribe-cloudflare-staging-redis.service autoscribe-staging-handoff.socket
systemctl start autoscribe-cloudflare-staging.service autoscribe-cloudflare-staging-tunnel.service
ROLLBACK
chmod 0700 "$backup/rollback.sh"
trap 'bash "$backup/rollback.sh"' ERR
systemctl stop "${units[0]}" "${units[1]}" "${units[2]}"
idle
systemctl stop "${units[5]}"
if [[ $# == 0 ]]; then
    tar --acls --xattrs -C / -cf "$backup/state.tar" var/lib/autoscribe/staging/cloudflare var/lib/autoscribe-staging-redis
fi
mv -T /etc/autoscribe/staging "$backup/staging-config"
for unit in "${units[@]}"; do
    mv -T "$unit_root/$unit" "$backup/$unit"
    ln -s /dev/null "$unit_root/$unit"
done
systemctl daemon-reload
for unit in "${units[@]}"; do
    [[ $(readlink "$unit_root/$unit") == /dev/null ]]
    if [[ $unit != *@.service ]] && systemctl is-active --quiet "$unit"; then exit 1; fi
done
trap - ERR
