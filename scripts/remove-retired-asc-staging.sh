#!/bin/bash
# Permanently remove the already retired local staging stack and its local backups.
set -euo pipefail
[[ $EUID == 0 && $# == 1 && $1 == --confirm-local-staging-removal ]]
exec 9>/run/lock/autoscribe-staging-retirement.lock
flock -n 9
unit_root=/etc/systemd/system
units=(autoscribe-cloudflare-staging-tunnel.service autoscribe-cloudflare-staging.service
       autoscribe-staging-handoff.socket autoscribe-staging-handoff@.service
       autoscribe-worker-job@.service autoscribe-cloudflare-staging-redis.service)
[[ -z $(systemctl list-units --no-legend --state=active,activating,deactivating \
    'autoscribe-worker-job@*.service' 'autoscribe-staging-handoff@*.service') ]]
for unit in "${units[@]}"; do
    [[ $(readlink "$unit_root/$unit") == /dev/null ]]
    if [[ $unit != *@.service ]] && systemctl is-active --quiet "$unit"; then exit 1; fi
done
for account in asc-staging asc-stage-redis; do
    [[ $(getent passwd "$account" | cut -d: -f6-) == /nonexistent:/usr/sbin/nologin ]]
    [[ $(id -Gn "$account") == "$account" ]]
    if pgrep -u "$account" >/dev/null; then exit 1; fi
done
if grep -rlE 'asc-staging|asc-stage-redis|/opt/autoscribe/staging|/etc/autoscribe/staging|/var/lib/autoscribe/staging' \
      /etc/systemd/system /etc/cron.d /etc/autoscribe /etc/sudoers.d; then
    printf 'The paths above still reference staging. Review them before retirement.\n' >&2
    exit 1
fi
for directory in /opt/autoscribe/staging /var/lib/autoscribe/staging; do
    [[ $(realpath -e "$directory") == "$directory" ]]
    [[ $(find "$directory" -mindepth 1 -maxdepth 1 -printf '%f\n') == cloudflare ]]
done
[[ $(realpath -e /var/lib/autoscribe-staging-redis) == /var/lib/autoscribe-staging-redis ]]
[[ ! -e /etc/autoscribe/staging && ! -L /etc/autoscribe/staging ]]
/usr/bin/rm -rf --one-file-system -- /opt/autoscribe/staging /var/lib/autoscribe/staging /var/lib/autoscribe-staging-redis
for directory in /root/ASC-PRODUCTION-001.staging.* /root/BIZNET-IDENTITY-004.staging.BCHMPxMv; do
    [[ -d $directory && ! -L $directory ]] || continue
    [[ $(stat -c %u:%a "$directory") == 0:700 ]]
    /usr/bin/rm -rf --one-file-system -- "$directory"
done
for name in autoscribe-cloudflare-staging.service autoscribe-cloudflare-staging.service.d \
            autoscribe-cloudflare-staging-redis.service autoscribe-worker-job@.service autoscribe-worker-job@.service.d; do
    /usr/sbin/runuser -u jeremy -- /usr/bin/rm -rf --one-file-system -- \
        "/home/jeremy/.config/systemd/user/$name.retired-004"
done
for unit in "${units[@]}"; do /usr/bin/unlink "$unit_root/$unit"; done
systemctl daemon-reload
for account in asc-staging asc-stage-redis; do
    /usr/sbin/userdel "$account"
    if getent group "$account" >/dev/null; then /usr/sbin/groupdel "$account"; fi
done
