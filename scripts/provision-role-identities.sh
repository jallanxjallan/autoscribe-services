#!/bin/sh
# Provision locked OS identities without changing running services or granting access.
set -eu

if [ "$(/usr/bin/id -u)" != 0 ]; then
    printf '%s\n' 'Run this host provisioning step as root.' >&2
    exit 1
fi

case "$#:${1-}" in
    1:--nuc) set -- autoscribe-client autoscribe-agent autoscribe-pipeline ;;
    1:--server) set -- autoscribe-agent autoscribe-pipeline ;;
    *)
        printf '%s\n' 'Usage: provision-role-identities.sh --nuc|--server' >&2
        exit 2
        ;;
esac

verify_account() {
    account=$1
    /usr/bin/getent passwd "$account" | /usr/bin/awk -F: -v name="$account" '
        $1 == name && $3 > 0 && $6 == "/nonexistent" && $7 == "/usr/sbin/nologin" { valid = 1 }
        END { exit !valid }
    ' || return 1
    uid=$(/usr/bin/id -u "$account") || return 1
    gid=$(/usr/bin/id -g "$account") || return 1
    [ "$(/usr/bin/id -G "$account")" = "$gid" ] || return 1
    [ "$(/usr/bin/id -gn "$account")" = "$account" ] || return 1
    [ "$(/usr/bin/getent passwd "$uid" | /usr/bin/cut -d: -f1)" = "$account" ] || return 1
    /usr/bin/getent passwd | /usr/bin/awk -F: -v name="$account" -v uid="$uid" -v gid="$gid" '
        $1 != name && ($3 == uid || $4 == gid) { shared = 1 }
        END { exit shared }
    ' || return 1
    group=$(/usr/bin/getent group "$gid") || return 1
    [ "${group##*:}" = '' ] || return 1
    /usr/bin/passwd -S "$account" | /usr/bin/awk '
        $2 == "L" || $2 == "LK" { locked = 1 }
        END { exit !locked }
    '
}

# Validate all existing accounts before attempting to create any missing account.
for role do
    if /usr/bin/getent passwd "$role" >/dev/null; then
        verify_account "$role" || {
            printf '%s\n' "Existing account $role requires administrator review." >&2
            exit 1
        }
    fi
done

for role do
    if ! /usr/bin/getent passwd "$role" >/dev/null; then
        /usr/sbin/useradd --system --user-group --no-create-home \
            --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
    fi
    verify_account "$role" || {
        printf '%s\n' "Unable to verify account $role." >&2
        exit 1
    }
    printf '%s uid=%s gid=%s\n' "$role" "$(/usr/bin/id -u "$role")" "$(/usr/bin/id -g "$role")"
done
