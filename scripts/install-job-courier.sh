#!/bin/sh
# Stage the NUC courier and check the role boundary without posting jobs.
set -eu

if [ "$(/usr/bin/id -u)" != 0 ] || [ "$#" != 1 ]; then
    printf '%s\n' 'Run as root with the absolute directory containing the courier bundle.' >&2
    exit 2
fi
case "$1" in
    /*) bundle=$1 ;;
    *) exit 2 ;;
esac

for role in autoscribe-client autoscribe-agent autoscribe-pipeline; do
    /usr/bin/id "$role"
done
/usr/bin/python3.13 -I -B -c 'import sys; assert sys.version_info[:2] == (3, 13)'

staging=$(/usr/bin/mktemp -d /tmp/autoscribe-courier-install.XXXXXXXX)
created=''
started=no
service_started=no
cleanup() {
    status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        if [ "$started" = yes ]; then
            /usr/bin/systemctl stop autoscribe-job-courier.socket || :
        fi
        if [ "$service_started" = yes ]; then
            /usr/bin/systemctl stop autoscribe-job-courier.service || :
        fi
        for path in $created; do
            /usr/bin/rm -f "$path"
        done
        /usr/bin/systemctl daemon-reload || :
    fi
    /usr/bin/rm -rf "$staging"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

for name in autoscribe-job-courier.pyz autoscribe-job-courier.socket autoscribe-job-courier.service SHA256SUMS; do
    /usr/bin/install -m 0644 "$bundle/$name" "$staging/$name"
done
(
    cd "$staging"
    /usr/bin/sha256sum --strict --check SHA256SUMS
)
/usr/bin/python3.13 -I -B "$staging/autoscribe-job-courier.pyz" --help >/dev/null
/usr/bin/systemd-analyze verify "$staging/autoscribe-job-courier.service" "$staging/autoscribe-job-courier.socket"

install_file() {
    name=$1
    destination=$2/$name
    if [ -L "$destination" ]; then
        printf '%s\n' "Existing symlink requires administrator review: $destination" >&2
        return 1
    fi
    if [ -e "$destination" ]; then
        /usr/bin/cmp "$staging/$name" "$destination"
    else
        created="$destination $created"
        /usr/bin/install -m 0644 "$staging/$name" "$destination"
    fi
}

install_file autoscribe-job-courier.pyz /usr/local/lib
install_file autoscribe-job-courier.service /etc/systemd/system
install_file autoscribe-job-courier.socket /etc/systemd/system
/usr/bin/systemctl daemon-reload
if ! /usr/bin/systemctl is-active --quiet autoscribe-job-courier.socket; then
    started=yes
    /usr/bin/systemctl start autoscribe-job-courier.socket
fi

socket=/run/autoscribe/job-courier.sock
[ -S "$socket" ]
[ "$(/usr/bin/stat -c '%U:%G:%a' "$socket")" = 'root:autoscribe-client:660' ]
/usr/sbin/runuser -u autoscribe-client -- /usr/bin/env -i /usr/bin/test -w "$socket"
if /usr/sbin/runuser -u autoscribe-agent -- /usr/bin/env -i /usr/bin/test -w "$socket"; then
    printf '%s\n' 'Unexpected Workbench agent access to the courier socket.' >&2
    exit 1
fi
/usr/bin/systemctl is-active autoscribe-job-courier.socket
/usr/bin/stat -c '%n %U:%G:%a' "$socket"
printf '%s\n' 'Client socket access allowed. Workbench agent socket access denied.'
if ! /usr/bin/systemctl is-active --quiet autoscribe-job-courier.service; then
    service_started=yes
    /usr/bin/systemctl start autoscribe-job-courier.service
fi
/usr/bin/systemctl is-active autoscribe-job-courier.service
[ "$(/usr/bin/systemctl show --property=User --value autoscribe-job-courier.service)" = autoscribe-pipeline ]
printf '%s\n' 'Courier ready under the dedicated pipeline identity.'

# The installer inspects storage privileges separately from service startup.
source=/etc/autoscribe/rclone.conf
credential=/etc/autoscribe-job-courier.conf
[ -f "$source" ]
[ ! -L "$source" ]
[ "$(/usr/bin/stat -c '%a' "$source")" = 600 ]
[ ! -L "$credential" ]
if [ -e "$credential" ]; then
    /usr/bin/cmp -s "$source" "$credential"
else
    created="$credential $created"
    /usr/bin/install -o autoscribe-pipeline -g autoscribe-pipeline -m 0400 "$source" "$credential"
fi
[ "$(/usr/bin/stat -c '%U:%G:%a' "$credential")" = 'autoscribe-pipeline:autoscribe-pipeline:400' ]
/usr/sbin/runuser -u autoscribe-pipeline -- /usr/bin/env -i RCLONE_CONFIG="$credential" \
    /usr/bin/python3.13 -I -B /usr/local/lib/autoscribe-job-courier.pyz --principal nuc --check-installation
for role in autoscribe-client autoscribe-agent; do
    if /usr/sbin/runuser -u "$role" -- /usr/bin/env -i /usr/bin/test -r "$credential"; then
        printf '%s\n' "Unexpected $role access to the courier credential." >&2
        exit 1
    fi
done
printf '%s\n' 'Courier credential readable by the pipeline and denied to client and agent.'
