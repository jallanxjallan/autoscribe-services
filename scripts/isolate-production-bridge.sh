#!/bin/bash
# Apply after protect-runtime-parents and isolate-production-redis.
set -Eeuo pipefail
umask 077
exec 9>/run/lock/autoscribe-production-redis.lock
flock -n 9
service=autoscribe-pipeline
listener=autoscribe-worker-prod-ingress.service
socket=autoscribe-prod-handoff.socket
job=autoscribe-worker-prod-job@.service
units=/etc/systemd/system
config=/etc/autoscribe/production
bridge=$config/cloudflare
base=/var/lib/autoscribe
state=$base/production/cloudflare
pandoc=/opt/autoscribe/production/pandoc
source=/opt/autoscribe/services/releases/.biznet-runtime-parity-001/assets/tools/pandoc
[[ $EUID == 0 && $(id -Gn "$service") == "$service" ]]
[[ $(getent passwd "$service" | cut -d: -f6-) == /nonexistent:/usr/sbin/nologin ]]
[[ $(stat -c %U /opt/autoscribe/production) == root ]]
[[ $(systemctl show autoscribe-worker-prod-redis -p User --value) == asc-prod-redis ]]
if [[ $(systemctl show "$listener" -p User --value) == "$service" ]]; then
    systemctl is-active --quiet "$listener"
    exit 0
fi
[[ $(realpath -e "$state") == "$state" && ! -e $pandoc && ! -L $pandoc ]]
echo "10a980df73e7fea52904375d4de731c4ed61fd1c45fa0900facd2a5972ff0ee1  $source" | sha256sum -c -
echo "48735c0e7c9950b7ebd07a191005871753d1bd3be85b5f2637904ba5a48040b3  $bridge/handoff.py" | sha256sum -c -
for unit in "$listener" "$job"; do
    grep -Fxq User=jeremy "$units/$unit"
    grep -Fxq Group=jeremy "$units/$unit"
done
grep -Fxq SocketGroup=jeremy "$units/$socket"
grep -Fxq 'Environment=AUTOSCRIBE_PANDOC=/home/jeremy/.local/bin/pandoc' "$units/$job"
backup=$(mktemp -d /root/BIZNET-IDENTITY-004.bridge.XXXXXXXX)
echo "$backup"
cp -a "$units/$listener" "$units/$socket" "$units/$job" "$bridge/handoff.py" "$backup/"
paths=("$base" "$base/production" "$state" "$state"/{control.sqlite,ledger.sqlite,intake,export}
       "$config" "$bridge" "$bridge"/{serve.py,services.toml,bridge.json,deployment.json})
for path in "${paths[@]}"; do
    [[ ! -L $path && ( -d $path || ( -f $path && $(stat -c %h "$path") == 1 ) ) ]]
    stat -c 'chown %u:%g %n && chmod %a %n' "$path" >> "$backup/restore-modes"
done
cat > "$backup/rollback.sh" <<'ROLLBACK'
#!/bin/bash
set -eu
cd "$(dirname "$0")"
systemctl stop autoscribe-worker-prod-ingress.service autoscribe-prod-handoff.socket
cp -a autoscribe-* /etc/systemd/system/
cp -a handoff.py /etc/autoscribe/production/cloudflare/
bash restore-modes
systemctl daemon-reload
systemctl start autoscribe-prod-handoff.socket autoscribe-worker-prod-ingress.service
ROLLBACK
idle() {
    [[ -z $(systemctl list-units --state=active,activating,deactivating --no-legend 'autoscribe-worker-prod-job@*.service' 'autoscribe-prod-handoff@*.service') ]]
}
idle
install -m 0755 "$source" "$pandoc"
trap 'systemctl start "$socket" "$listener"' ERR
systemctl stop "$listener" "$socket"
idle
[[ -z $(find "$state/intake" "$state/export" -mindepth 1 -print -quit) ]]
[[ -z $(find "$state" -maxdepth 1 -name '*.sqlite-*' -print -quit) ]]
trap 'bash "$backup/rollback.sh"' ERR
# Sticky group write preserves writer database journals but protects the root-owned subtree.
chown root:jeremy "$base"
chmod 1775 "$base"
chown root:root "$base/production"
chown "$service:$service" "$state" "$state"/{control.sqlite,ledger.sqlite,intake,export}
chgrp "$service" "$config" "$bridge" "$bridge"/{serve.py,services.toml,bridge.json,deployment.json}
sed -i 's/getpwnam("jeremy")/getpwnam("autoscribe-pipeline")/' "$bridge/handoff.py"
sed -i "s/^User=jeremy$/User=$service/;s/^Group=jeremy$/Group=$service/" "$units/$listener" "$units/$job"
sed -i "s|^EnvironmentFile=/etc/autoscribe/production/cloudflare/\.\./cloudflare-provider.env$|EnvironmentFile=/etc/autoscribe/production/cloudflare-provider.env|" "$units/$job"
sed -i "s|^Environment=AUTOSCRIBE_PANDOC=.*|Environment=AUTOSCRIBE_PANDOC=$pandoc|;s/^ProtectHome=read-only$/ProtectHome=yes/" "$units/$job"
sed -i "s/^SocketGroup=jeremy$/SocketGroup=$service/" "$units/$socket"
systemd-analyze verify "$units/$listener" "$units/$socket" "$units/$job"
systemctl daemon-reload
for path in "$bridge"/{serve.py,services.toml,bridge.json,deployment.json} "$state"/{control.sqlite,ledger.sqlite}; do
    runuser -u "$service" -- test -r "$path"
done
systemctl start "$socket" "$listener"
sleep 3
systemctl is-active --quiet "$listener"
[[ $(stat -c %G:%a /run/autoscribe-prod-handoff.sock) == "$service:660" ]]
[[ $(stat -c %U "/proc/$(systemctl show "$listener" -p MainPID --value)") == "$service" ]]
trap - ERR
