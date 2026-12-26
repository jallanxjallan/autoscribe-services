#!/bin/bash
# Install from a protected export of an approved autoscribe-services main commit.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 1 && $1 =~ ^[a-f0-9]{40}$ ]]
source_revision=$1
cd "$(dirname "$(realpath "$0")")"
[[ $(stat -c '%u:%a' /opt/autoscribe/services) == 0:755 ]]
stage=$(mktemp -d /opt/autoscribe/services/.trusted-deploy.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
install -m 0444 trusted-deploy.py deployment-git.py "$stage/"
printf '%s\n' "$source_revision" > "$stage/SOURCE-REVISION"
chmod 0444 "$stage/SOURCE-REVISION"
chmod 0755 "$stage"
target="/opt/autoscribe/services/trusted-deploy-$source_revision"
if [[ -e $target ]]; then
    for file in trusted-deploy.py deployment-git.py SOURCE-REVISION; do
        cmp "$stage/$file" "$target/$file"
    done
else
    mv -T -- "$stage" "$target"
fi
wrapper=/usr/local/sbin/biznet-deploy
backup=$(mktemp -d /root/BIZNET-IDENTITY-004B.XXXXXXXX)
if [[ -e $wrapper ]]; then cp -a "$wrapper" "$backup/"; fi
printf '#!/bin/sh\nexec /opt/autoscribe/.venv/bin/python -I -B %s/trusted-deploy.py "$@"\n' "$target" > "$backup/wrapper"
pending=$(mktemp /usr/local/sbin/.biznet-deploy.XXXXXXXX)
install -m 0755 "$backup/wrapper" "$pending"
mv -T -- "$pending" "$wrapper"
printf 'Deployment tools %s\nRollback snapshot %s\n' "$target" "$backup"
