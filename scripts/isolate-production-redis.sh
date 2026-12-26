#!/bin/bash
# Run as root on the existing production canary host.
set -Eeuo pipefail
umask 077
redis=autoscribe-worker-prod-redis.service
listener=autoscribe-worker-prod-ingress.service
unit=/etc/systemd/system/$redis
account=asc-prod-redis
old=/var/lib/autoscribe/production/cloudflare/redis
data=/var/lib/autoscribe-production-redis
exec 9>/run/lock/autoscribe-production-redis.lock
flock -n 9
[[ $EUID == 0 && -f $unit && ! -L $unit ]]
if [[ $(systemctl show "$redis" -p User --value) == "$account" ]]; then
    systemctl is-active --quiet "$redis"
    [[ $(stat -c %U:%a "$data") == "$account:700" ]]
    exit 0
fi
[[ ! -e $data && ! -L $data && $(realpath -e "$old") == "$old" ]]
[[ $(stat -c %U:%a "$old") == jeremy:700 ]]
grep -Fxq User=jeremy "$unit"
grep -Fxq Group=jeremy "$unit"
grep -Fq -- "--dir $old " "$unit"
grep -Fxq "ReadWritePaths=$old" "$unit"
systemctl is-active --quiet "$listener"
systemctl is-active --quiet "$redis"
if ! id "$account" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
fi
[[ $(id -Gn "$account") == "$account" ]]
[[ $(getent passwd "$account" | cut -d: -f6-) == /nonexistent:/usr/sbin/nologin ]]
[[ $(passwd -S "$account" | awk '{print $2}') == L ]]
backup=$(mktemp -d /root/BIZNET-IDENTITY-004.redis.XXXXXXXX)
echo "$backup"
cp -a "$unit" "$backup/original"
sed -e "s/^User=jeremy$/User=$account/" -e "s/^Group=jeremy$/Group=$account/" \
    -e "s|$old|$data|g" "$unit" > "$backup/$redis"
systemd-analyze verify "$backup/$redis"
idle() {
    [[ -z $(systemctl list-units --state=active,activating,deactivating --no-legend 'autoscribe-worker-prod-job@*.service' 'autoscribe-prod-handoff@*.service') ]]
}
idle
rollback() {
    trap - ERR
    systemctl stop "$redis"
    cp -a "$backup/original" "$unit"
    systemctl daemon-reload
    systemctl start "$redis" "$listener"
}
trap 'systemctl start "$listener"' ERR
systemctl stop "$listener"
idle
trap rollback ERR
systemctl stop "$redis"
# Copy only regular data from the stopped instance, retaining the original for rollback.
install -d -m 0700 -o "$account" -g "$account" "$data"
runuser -u jeremy -- /usr/bin/tar -C "$old" -cf - . |
    runuser -u "$account" -- /usr/bin/tar --no-same-owner --no-same-permissions -C "$data" -xf -
[[ -z $(find "$data" ! -type d ! \( -type f -links 1 \) -print -quit) ]]
diff -qr --no-dereference "$old" "$data"
install -m 0644 "$backup/$redis" "$unit"
systemctl daemon-reload
systemctl start "$redis"
sleep 2
systemctl is-active --quiet "$redis"
pid=$(systemctl show -p MainPID --value "$redis")
[[ $(stat -c %U "/proc/$pid") == "$account" ]]
[[ $(readlink "/proc/$pid/cwd") == "$data" ]]
systemctl start "$listener"
trap - ERR
sleep 2
systemctl is-active "$listener"
systemctl is-active "$redis"
