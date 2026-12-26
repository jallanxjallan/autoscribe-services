#!/bin/bash
# Derive the staging units from the installed production canary, keeping ports and credentials independent.
set -Eeuo pipefail
umask 077
exec 9>/run/lock/autoscribe-production-redis.lock
flock -n 9
units=/etc/systemd/system
root=/opt/autoscribe/staging/cloudflare
state=/var/lib/autoscribe/staging/cloudflare
config=/etc/autoscribe/staging
prod=/etc/autoscribe/production/cloudflare
listener=autoscribe-cloudflare-staging.service
redis=autoscribe-cloudflare-staging-redis.service
socket=autoscribe-staging-handoff.socket
handler=autoscribe-staging-handoff@.service
job=autoscribe-worker-job@.service
account=asc-staging
cache=asc-stage-redis
storage=/var/lib/autoscribe-staging-redis
userunits=/home/jeremy/.config/systemd/user
userctl() {
    runuser -u jeremy -- env XDG_RUNTIME_DIR=/run/user/$(id -u jeremy) /usr/bin/systemctl --user "$@"
}
[[ $EUID == 0 && $(stat -c %U "$root") == root ]]
[[ $(realpath -e "$state") == "$state" && $(stat -c %U "$state") == jeremy ]]
[[ ! -e $storage && ! -L $storage ]]
for name in "$listener" "$redis" "$socket" "$handler" "$job"; do
    [[ ! -e $units/$name && ! -L $units/$name ]]
done
echo "110cadaa6090e10b5a6c3eea34c7495feccce564fee17d1657f0bb4facb7a40e  $prod/serve.py" | sha256sum -c -
echo "7e1d6357998566a6c175ea045169a5b8cc35fb0009f88b6d7d6afe914ab98aa4  $prod/handoff.py" | sha256sum -c -
[[ ! -e $config/serve.py && ! -e $config/handoff.py ]]
for identity in "$account" "$cache"; do
    if ! id "$identity" >/dev/null 2>&1; then
        useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$identity"
    fi
    [[ $(id -Gn "$identity") == "$identity" ]]
    [[ $(getent passwd "$identity" | cut -d: -f6-) == /nonexistent:/usr/sbin/nologin ]]
done
backup=$(mktemp -d /root/BIZNET-IDENTITY-004.staging.XXXXXXXX)
echo "$backup"
cp -a "$config" "$backup/config"
cp -a "$userunits/$listener" "$userunits/$listener.d" "$userunits/$redis" "$userunits/$job" "$userunits/$job.d" "$backup/"
stage() {
    sed -e 's/autoscribe-pipeline/asc-staging/g' \
        -e 's/asc-prod-redis/asc-stage-redis/g' \
        -e 's/autoscribe-production-redis/autoscribe-staging-redis/g' \
        -e 's/autoscribe-worker-prod-redis/autoscribe-cloudflare-staging-redis/g' \
        -e 's/autoscribe-worker-prod-job/autoscribe-worker-job/g' \
        -e 's/autoscribe-prod-handoff/autoscribe-staging-handoff/g' \
        -e 's/autoscribe-production-canary/autoscribe-dev-004/g' \
        -e 's/dispatch-production/worker005-desk/g' \
        -e 's|production/cloudflare/bridge.json|staging/cloudflare.yaml|g' \
        -e 's|production/cloudflare/deployment.json|staging/cloudflare-deployment.json|g' \
        -e 's|production/cloudflare/serve.py|staging/serve.py|g' \
        -e 's|production/cloudflare/handoff.py|staging/handoff.py|g' \
        -e 's|/production/worker-pipeline|/staging/cloudflare.env|g' \
        -e 's|/production/|/staging/|g' \
        -e 's|/opt/autoscribe/staging/pandoc|/opt/autoscribe/production/pandoc|g' \
        -e 's/16380/16379/g;s/8767/8766/g;s/production/staging/g' \
        -e 's|/opt/autoscribe/staging/pandoc|/opt/autoscribe/production/pandoc|g' \
        -e '/^\[Install\]/,$d' "$1" > "$backup/new-$2"
}
stage "$prod/serve.py" serve.py
stage "$prod/handoff.py" handoff.py
stage "$units/autoscribe-worker-prod-job@.service" "$job"
stage "$units/autoscribe-worker-prod-redis.service" "$redis"
stage "$units/autoscribe-prod-handoff.socket" "$socket"
stage "$units/autoscribe-prod-handoff@.service" "$handler"
stage "$units/autoscribe-worker-prod-ingress.service" "$listener"
sed -i '/^ExecStart=/d; /^\[Unit\]/a Requires=autoscribe-staging-handoff.socket\nAfter=autoscribe-staging-handoff.socket
/^\[Service\]/a ExecStart=/opt/autoscribe/.venv/bin/python -B /etc/autoscribe/staging/serve.py' "$backup/new-$listener"
grep -Fxq "LoadCredential=worker-pipeline:$config/cloudflare.env" "$backup/new-$job"
grep -Fxq "LoadCredential=worker-ingress-autoscribe-dev-004:$config/worker-ingress-autoscribe-dev-004" "$backup/new-$listener"
grep -Fq " --dir $storage " "$backup/new-$redis"
grep -Fq 'autoscribe-worker-job@' "$backup/new-handoff.py"
userctl is-active --quiet "$listener"
userctl is-active --quiet "$redis"
idle() {
    [[ -z $(userctl list-units --no-legend --state=active,activating,deactivating 'autoscribe-worker-job@*.service') ]]
}
idle
trap 'userctl start "$redis" "$listener"' ERR
userctl stop "$listener"
idle
userctl stop "$redis"
[[ -z $(find "$state" \( ! -user jeremy -o -type l -o \( -type f -links +1 \) \) -print -quit) ]]
cp -a "$state" "$backup/state"
cp -a /opt/autoscribe/production/cloudflare/app "$backup/app"
diff -qr --exclude=__pycache__ --exclude=biznet_common.before-listener-repair "$backup/app" "$root/app"
rollback() {
    trap - ERR
    systemctl stop "$listener" "$socket" "$redis" || true
    for name in "$listener" "$redis" "$socket" "$handler" "$job"; do
        if [[ -f $units/$name ]]; then mv "$units/$name" "$backup/failed-$name"; fi
    done
    systemctl daemon-reload
    mv "$config" "$backup/failed-config"
    cp -a "$backup/config" "$config"
    if [[ -d $backup/old-app ]]; then
        if [[ -d $root/app ]]; then mv "$root/app" "$backup/failed-app"; fi
        mv "$backup/old-app" "$root/app"
    fi
    chgrp jeremy "$state/.."
    chown -hR jeremy:jeremy "$state"
    userctl start "$redis" "$listener"
}
trap rollback ERR
install -d -m 0700 -o "$cache" -g "$cache" "$storage"
cp -a "$backup/state/redis/." "$storage/"
chown -hR "$cache:$cache" "$storage"
chgrp "$account" "$state/.."
chown -hR "$account:$account" "$state"
chgrp "$account" "$config" "$config"/{cloudflare.yaml,cloudflare-deployment.json,cloudflare-services.toml}
chgrp root "$config"/{cloudflare.env,cloudflare-provider.env,worker-ingress-autoscribe-dev-004}
chmod 0600 "$config"/{cloudflare.env,cloudflare-provider.env,worker-ingress-autoscribe-dev-004}
install -m 0640 -g "$account" "$backup/new-serve.py" "$config/serve.py"
install -m 0600 "$backup/new-handoff.py" "$config/handoff.py"
mv "$root/app" "$backup/old-app"
cp -a "$backup/app" "$root/app"
for name in "$listener" "$redis" "$socket" "$handler" "$job"; do
    install -m 0644 "$backup/new-$name" "$units/$name"
done
systemd-analyze verify "$units/$listener" "$units/$job" "$units/$redis" "$units/$socket" "$units/$handler"
systemctl daemon-reload
systemctl start "$listener"
sleep 3
systemctl is-active --quiet "$redis"
systemctl is-active --quiet "$listener"
[[ $(stat -c %U "/proc/$(systemctl show "$listener" -p MainPID --value)") == "$account" ]]
[[ $(stat -c %G /run/autoscribe-staging-handoff.sock) == "$account" ]]
trap - ERR
for name in "$listener" "$listener.d" "$redis" "$job" "$job.d"; do
    runuser -u jeremy -- mv -T --no-clobber "$userunits/$name" "$userunits/$name.retired-004"
done
userctl daemon-reload
