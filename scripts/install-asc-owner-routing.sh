#!/bin/bash
# Activate a verified combined source release while Cloudflare intake is disabled.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 == --edge-quiesced ]]
bundle=$(dirname "$(dirname "$(dirname "$(realpath "$0")")")")
[[ $bundle =~ ^/opt/autoscribe/services/releases/source-autoscribe-services-[a-f0-9]{40}-[a-f0-9]{64}$ ]]
[[ -f $bundle/.biznet-provenance.json ]]
server=$bundle/autoscribe-server
services=$bundle/autoscribe-services
pending=/etc/autoscribe/production/cloudflare
application=/opt/autoscribe/production/cloudflare/app
wrapper=/usr/local/bin/asc
sudoers=/etc/sudoers.d/80-asc-operator
ledger=/var/lib/autoscribe/production/cloudflare/ledger.sqlite
listener=autoscribe-worker-prod-ingress.service
socket=autoscribe-prod-handoff.socket
files=(ids.py worker_batch.py worker_bridge.py worker_intake.py worker_wire.py)
for location in "$pending" "$application" "$application/asc" "$wrapper" "$sudoers"; do
    [[ $(realpath -e "$location") == "$location" && $(stat -c %u "$location") == 0 ]]
done
idle() {
    [[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating \
        'autoscribe-worker-prod-job@*.service' 'autoscribe-prod-handoff@*.service') ]]
    [[ $(/usr/bin/redis-cli -h 127.0.0.1 -p 16380 DBSIZE) == 0 ]]
    /usr/bin/python3 -I -B - "$ledger" <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)) as db:
    names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for name in names:
        assert name in {"client_submissions", "calls", "call_keys", "responses", "exports", "ssh_jobs", "enqueue_inputs"}
        if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
            raise SystemExit(f"Production table is not empty: {name}")
for name in ("intake", "export"):
    assert not any((Path(sys.argv[1]).parent / name).iterdir()), name
PY
}
idle
backup=$(mktemp -d /root/ASC-PRODUCTION-003.routing.XXXXXXXX)
echo "Routing backup $backup"
mkdir "$backup/asc" "$backup/cloudflare"
for name in "${files[@]}"; do cp -a "$application/asc/$name" "$backup/asc/"; done
cp -a "$pending"/{bridge.json,serve.py,handoff.py} "$backup/cloudflare/"
cp -a "$wrapper" "$backup/launcher"
cp -a "$sudoers" "$backup/"
cat > "$backup/rollback.sh" <<'ROLLBACK'
#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
systemctl stop autoscribe-worker-prod-ingress.service autoscribe-prod-handoff.socket
cp -a asc/*.py /opt/autoscribe/production/cloudflare/app/asc/
cp -a cloudflare/* /etc/autoscribe/production/cloudflare/
cp -a launcher /usr/local/bin/asc
cp -a 80-asc-operator /etc/sudoers.d/80-asc-operator
/usr/sbin/visudo -c
systemctl start autoscribe-prod-handoff.socket autoscribe-worker-prod-ingress.service
ROLLBACK
chmod 0700 "$backup/rollback.sh"
/usr/bin/python3 -I -B - "$backup" "$server" "$services" <<'PY'
from pathlib import Path
import json
import sys

backup, server, services = map(Path, sys.argv[1:])
config=json.loads((backup / "cloudflare/bridge.json").read_text())
credentials = {value["ingress_credential"] for value in config.pop("projects").values()}
assert len(credentials) == 1, "Select the existing allowed ingress credential explicitly"
config["ingress_credential"] = credentials.pop()
(backup / "bridge.new").write_text(json.dumps(config, indent=2) + "\n")
for source in [*list((server / "app/asc").glob("worker_*.py")), server / "app/asc/ids.py",
               services / "scripts/asc-operator.py", *list((services / "config/biznet/bridge/production").glob("*.py"))]:
    compile(source.read_bytes(), str(source), "exec")
PY
python=/opt/autoscribe/.venv/bin/python
entrypoint=$services/scripts/asc-operator.py
printf 'ascoperator ALL=(autoscribe-pipeline) NOPASSWD:NOSETENV: %s -I -B %s query\n' "$python" "$entrypoint" > "$backup/operator.new"
printf '#!/bin/sh\nexec %s -I -B %s client "$@"\n' "$python" "$entrypoint" > "$backup/launcher.new"
/usr/sbin/visudo -cf "$backup/operator.new"
trap 'bash "$backup/rollback.sh"' ERR
systemctl stop "$listener" "$socket"
idle
for name in "${files[@]}"; do install -m 0644 "$server/app/asc/$name" "$application/asc/$name"; done
install -m 0640 -o root -g autoscribe-pipeline "$backup/bridge.new" "$pending/bridge.json"
install -m 0640 -o root -g autoscribe-pipeline "$services/config/biznet/bridge/production/serve.py" "$pending/serve.py"
install -m 0600 "$services/config/biznet/bridge/production/handoff.py" "$pending/handoff.py"
install -m 0440 "$backup/operator.new" "$sudoers"
install -m 0755 "$backup/launcher.new" "$wrapper"
/usr/sbin/visudo -c
systemctl start "$socket" "$listener"
systemctl is-active --quiet "$listener"
trap - ERR
