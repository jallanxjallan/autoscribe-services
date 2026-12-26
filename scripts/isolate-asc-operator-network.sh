#!/bin/bash
# Extend the existing local nftables account-isolation setup.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
root=$(dirname "$(dirname "$(realpath "$0")")")
[[ $root =~ ^/opt/autoscribe/services/releases/source-autoscribe-services-[a-f0-9]{40}-[a-f0-9]{64}/autoscribe-services$ ]]
[[ -f $root/../.biznet-provenance.json ]]
config=/etc/nftables.conf
source=$root/config/biznet/asc-operator.nft
fragment=/etc/nftables-asc-operator.nft
[[ $(stat -c %u "$config") == 0 && -f $config && ! -L $config && ! -e $fragment && ! -L $fragment ]]
/usr/sbin/nft -c -f "$source"
backup=$(mktemp -d /root/ASC-PRODUCTION-001.network.XXXXXXXX)
cp -a "$config" "$backup/"
candidate=$(mktemp /etc/.nftables-asc.XXXXXXXX)
trap 'rm -f -- "$candidate"' EXIT
trap 'rm -f -- "$fragment"; cp -a "$backup/nftables.conf" "$config"' ERR
install -m 0644 "$source" "$fragment"
cp -a "$config" "$candidate"
printf '\ninclude "%s"\n' "$fragment" >> "$candidate"
/usr/sbin/nft -c -f "$candidate"
mv -T "$candidate" "$config"
# Touch only the operator table in the running ruleset.
/usr/sbin/nft -f "$fragment"
trap - ERR
printf 'Firewall backup %s\n' "$backup"
