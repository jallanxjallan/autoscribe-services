#!/bin/sh
# Bind the installed NUC courier to the confirmed owner-only Jobs root.
set -eu

[ "$(/usr/bin/id -u)" = 0 ] && [ "$#" = 1 ] || exit 2
case "$1" in
    /*) bundle=$1 ;;
    *) exit 2 ;;
esac

installed=/usr/local/lib/autoscribe-job-courier.pyz
credential=/etc/autoscribe-job-courier.conf
unit=autoscribe-job-courier.service
original=4cf848120f68dee367c6cf8582b3e1ed7824dd773ae6c6e9999f298082badafc
work=$(/usr/bin/mktemp -d /tmp/autoscribe-courier-root.XXXXXXXX)
replacement=
updated=no

cleanup() {
    status=$?
    trap - EXIT
    if [ "$updated" = yes ] && [ "$status" -ne 0 ]; then
        /usr/bin/install -m 0644 "$work/previous.pyz" "$replacement"
        /usr/bin/mv -T "$replacement" "$installed"
        /usr/bin/systemctl restart "$unit" || :
    fi
    if [ -n "$replacement" ]; then
        /usr/bin/rm -f "$replacement"
    fi
    /usr/bin/rm -rf "$work"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

[ -f "$installed" ] && [ ! -L "$installed" ]
/usr/bin/install -m 0644 "$bundle/autoscribe-job-courier.pyz" "$work/autoscribe-job-courier.pyz"
/usr/bin/install -m 0644 "$bundle/SHA256SUMS" "$work/SHA256SUMS"
(
    cd "$work"
    /usr/bin/sha256sum --check --strict SHA256SUMS
)

active=$(/usr/bin/sha256sum "$installed")
next=$(/usr/bin/sha256sum "$work/autoscribe-job-courier.pyz")
if [ "${active%% *}" != "${next%% *}" ]; then
    [ "${active%% *}" = "$original" ] || {
        printf '%s\n' 'Courier installation differs from the inspected release.' >&2
        exit 1
    }
    /usr/bin/install -m 0644 "$installed" "$work/previous.pyz"
    replacement=$(/usr/bin/mktemp /usr/local/lib/.autoscribe-job-courier.XXXXXXXX)
    /usr/bin/install -m 0644 "$work/autoscribe-job-courier.pyz" "$replacement"
    updated=yes
    /usr/bin/mv -T "$replacement" "$installed"
    /usr/bin/systemctl restart "$unit"
fi

/usr/bin/systemctl is-active "$unit" autoscribe-job-courier.socket
[ "$(/usr/bin/systemctl show --property=User --value "$unit")" = autoscribe-pipeline ]
/usr/sbin/runuser -u autoscribe-pipeline -- /usr/bin/env -i RCLONE_CONFIG="$credential" \
    /usr/bin/python3.13 -I -B "$installed" --principal nuc --check-installation
/usr/bin/sha256sum "$installed"
