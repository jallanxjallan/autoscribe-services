#!/bin/sh
# Read-only check of candidate account isolation and pipeline Dropbox metadata access.
set -eu

if [ "$(/usr/bin/id -u)" != 0 ]; then
    printf '%s\n' 'Run this privilege inspection as root.' >&2
    exit 1
fi

case "$#:${1-}" in
    1:--nuc)
        set -- autoscribe-client autoscribe-agent autoscribe-pipeline
        source=/etc/autoscribe/rclone.conf
        ;;
    1:--server)
        set -- autoscribe-agent autoscribe-pipeline
        source=/home/jeremy/.config/rclone/rclone.conf
        ;;
    *)
        printf '%s\n' 'Usage: check-role-access.sh --nuc|--server' >&2
        exit 2
        ;;
esac

for role do
    /usr/bin/id "$role"
    for binding in /etc/autoscribe/rclone.conf /etc/autoscribe/credentials.env \
        /home/jeremy/.config/rclone/rclone.conf /home/jeremy/.config/autoscribe/credentials.env \
        /home/jeremy/Dropbox /home/jeremy/Dropbox/Data/Resources /home/jeremy/Dropbox/Data/Jobs; do
        if [ ! -e "$binding" ]; then
            printf '%s absent on host %s\n' "$role" "$binding"
            continue
        fi
        if /usr/sbin/runuser -u "$role" -- /usr/bin/env -i /usr/bin/test -r "$binding" ||
           /usr/sbin/runuser -u "$role" -- /usr/bin/env -i /usr/bin/test -w "$binding" ||
           { [ -d "$binding" ] && /usr/sbin/runuser -u "$role" -- /usr/bin/env -i /usr/bin/test -x "$binding"; }; then
            printf '%s has unexpected access to %s\n' "$role" "$binding" >&2
            exit 1
        fi
        printf '%s has no direct access to %s\n' "$role" "$binding"
    done
done

if [ ! -f "$source" ] || [ -L "$source" ] || [ "$(/usr/bin/stat -c '%a' "$source")" != 600 ]; then
    printf '%s\n' 'Expected an existing private Dropbox configuration.' >&2
    exit 1
fi

# Only this transient pipeline unit receives a copy of the credential. Systemd
# removes the credential with the unit. This does not change the running services.
/usr/bin/systemd-run --quiet --wait --pipe --collect \
    --property=User=autoscribe-pipeline --property=NoNewPrivileges=yes \
    --property="LoadCredential=dropbox:$source" /usr/bin/python3 -I -B - <<'PY'
import configparser
import json
import os
from pathlib import Path
import pwd
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

uid = os.geteuid()
if uid != pwd.getpwnam('autoscribe-pipeline').pw_uid:
    raise SystemExit('Unexpected pipeline identity')
config = configparser.ConfigParser(interpolation=None)
if not config.read(Path(os.environ['CREDENTIALS_DIRECTORY']) / 'dropbox'):
    raise SystemExit('Transient Dropbox credential unavailable')
try:
    token = json.loads(config.get('dropbox', 'token'))['access_token']
except (configparser.Error, ValueError, KeyError):
    raise SystemExit('Invalid Dropbox credential configuration') from None

print('Pipeline effective UID', uid, flush=True)
for path in ('/Data/Operations', '/Data/Resources', '/Data/Jobs'):
    request = Request(
        'https://api.dropboxapi.com/2/files/get_metadata',
        data=json.dumps({'path': path}).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(request, timeout=12) as response:
            print(path, 'metadata readable', response.status, flush=True)
    except HTTPError as error:
        print(path, 'metadata unavailable', error.code, flush=True)
        if path == '/Data/Operations':
            raise SystemExit(1) from None
    except (URLError, TimeoutError):
        raise SystemExit('Dropbox metadata request failed') from None
PY
