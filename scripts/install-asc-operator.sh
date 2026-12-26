#!/bin/bash
# Run from a source release installed and verified by biznet-deploy.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
base=$(dirname "$(dirname "$(realpath "$0")")")
[[ $base =~ ^/opt/autoscribe/services/releases/source-autoscribe-services-[a-f0-9]{40}-[a-f0-9]{64}/autoscribe-services$ ]]
[[ -f $base/../.biznet-provenance.json && $(stat -c '%u:%a' "$base") == 0:555 ]]
[[ $(id -Gn ascoperator) == ascoperator ]]
[[ $(id -Gn autoscribe-pipeline) == autoscribe-pipeline ]]
policy=/etc/sudoers.d/80-asc-operator
command=/usr/local/bin/asc
listener_source=/etc/autoscribe/production/cloudflare/serve.py
[[ ! -L $policy && ! -L $command && ! -L $listener_source ]]
[[ ! -e $policy && ! -e $command && -f $listener_source ]]
backup=$(mktemp -d /root/ASC-PRODUCTION-001.operator.XXXXXXXX)
cp -a "$listener_source" "$backup/serve.py"
python=/opt/autoscribe/.venv/bin/python
entrypoint=$base/scripts/asc-operator.py
printf 'ascoperator ALL=(autoscribe-pipeline) NOPASSWD:NOSETENV: %s -I -B %s query\n' "$python" "$entrypoint" > "$backup/sudoers"
printf '#!/bin/sh\nexec %s -I -B %s client "$@"\n' "$python" "$entrypoint" > "$backup/asc"
/usr/sbin/visudo -cf "$backup/sudoers"
"$python" -I -B -c 'import ast, pathlib, sys; [ast.parse(pathlib.Path(p).read_bytes()) for p in sys.argv[1:]]' \
    "$entrypoint" "$base/config/biznet/bridge/production/serve.py"
trap 'rm -f -- "$policy" "$command"; cp -a "$backup/serve.py" "$listener_source"' ERR
install -m 0440 "$backup/sudoers" "$policy"
/usr/sbin/visudo -c
install -m 0755 "$backup/asc" "$command"
pending=$(mktemp "${listener_source%/*}/.serve.XXXXXXXX")
install -m 0640 -o root -g autoscribe-pipeline "$base/config/biznet/bridge/production/serve.py" "$pending"
mv -T "$pending" "$listener_source"
trap - ERR
printf 'Operator backup %s\n' "$backup"
