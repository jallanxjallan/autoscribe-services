#!/bin/bash
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
backup=$(mktemp -d /root/BIZNET-IDENTITY-004.paths.XXXXXXXX)
echo "$backup"
dirs=(/opt/agents /opt/autoscribe /opt/autoscribe/{production,staging}
      /opt/autoscribe/{production,staging}/cloudflare
      /opt/autoscribe/{templates,extensions} /opt/autoscribe/{templates,extensions}/releases)
for path in "${dirs[@]}"; do
    [[ -d $path && $(realpath -e "$path") == "$path" ]]
    [[ $(stat -c %a "$path") =~ ^7[57]5$ ]]
    stat -c 'chown %u:%g %n && chmod %a %n' "$path" >> "$backup/restore.sh"
done
for path in "${dirs[@]}"; do
    chown -h root:root "$path"
    chmod 0755 "$path"
done
for path in /opt/autoscribe/{production/cloudflared,staging/cloudflare/cloudflared,.venv/bin/python} \
            /opt/agents/opencode-boundary/server.py; do
    [[ -f $path ]]
    current=$(realpath -e "$path")
    while [[ $current != / ]]; do
        [[ $(stat -c %u "$current") == 0 ]]
        (( (8#$(stat -c %a "$current") & 022) == 0 ))
        current=$(dirname "$current")
    done
done
