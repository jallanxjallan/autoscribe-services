#!/bin/bash
# Activate the source-verified production ingress and handoff pair.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
root=$(dirname "$(dirname "$(realpath "$0")")")
[[ $root =~ ^/opt/autoscribe/services/releases/source-autoscribe-services-[a-f0-9]{40}-[a-f0-9]{64}/autoscribe-services$ ]]
[[ -f $root/../.biznet-provenance.json ]]
source=$root/config/biznet/bridge/production
target=/etc/autoscribe/production/cloudflare
ingress=autoscribe-worker-prod-ingress.service
socket=autoscribe-prod-handoff.socket
for unit in "$ingress" "$socket" autoscribe-prod-tunnel.service autoscribe-worker-prod-redis.service; do
    systemctl is-active --quiet "$unit"
done
idle() {
    [[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating \
        'autoscribe-worker-prod-job@*.service' 'autoscribe-prod-handoff@*.service') ]]
}
idle
for name in serve.py handoff.py bridge.json; do
    [[ -f $target/$name && ! -L $target/$name && $(stat -c %u "$target/$name") == 0 ]]
done
/usr/bin/python3 -I -B - "$source" "$target/bridge.json" <<'PY'
import json
from pathlib import Path
import sys
root, config = map(Path, sys.argv[1:])
for name in ("serve.py", "handoff.py"):
    path = root / name
    compile(path.read_bytes(), str(path), "exec")
bridge = json.loads(config.read_text())
assert set(bridge) == {"worker_origin", "worker_credential", "spool", "ingress_credential"}
assert all(isinstance(value, str) and value for value in bridge.values())

PY
backup=$(mktemp -d /root/ASC-PRODUCTION-002.routing.XXXXXXXX)
cp -a "$target"/{serve,handoff}.py "$backup/"
trap 'cp -a "$backup"/{serve,handoff}.py "$target/"; systemctl start "$socket" "$ingress"' ERR
systemctl stop "$ingress" "$socket"
idle
install -o root -g autoscribe-pipeline -m 0640 "$source/serve.py" "$target/serve.py"
install -o root -g root -m 0600 "$source/handoff.py" "$target/handoff.py"
systemctl start "$socket" "$ingress"
systemctl is-active --quiet "$ingress"
trap - ERR
printf 'Routing backup %s\n' "$backup"
