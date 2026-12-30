#!/bin/sh
set -eu
umask 077
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "$(/usr/bin/node --version)" != v20.20.2 ] || [ "$(/usr/bin/npm --version)" != 11.12.1 ]; then
    printf '%s\n' 'Installation requires Node.js 20.20.2 and npm 11.12.1 under /usr/bin.' >&2
    exit 2
fi
/home/jeremy/Python3.13Env/bin/python -B -c 'import sys; assert sys.version_info[:2] == (3, 13)'
install -d -m 0700 "$HOME/.local/share/cloudflare-admin"
install -d -m 0700 "$HOME/.config/cloudflare-admin"
mkdir -p "$HOME/.local/bin"
target=$HOME/.local/share/cloudflare-admin
install -m 0600 "$source_dir/package.json" "$source_dir/package-lock.json" "$target/"
/usr/bin/npm --prefix "$target" ci --no-audit --no-fund
install -m 0700 "$source_dir/wrangler" "$HOME/.local/bin/wrangler"
install -m 0700 "$source_dir/cfadmin" "$source_dir/cfadmin-save-token" "$HOME/.local/bin/"
