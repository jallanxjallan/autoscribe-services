#!/opt/autoscribe/.venv/bin/python
"""Install only the finite publication-ledger command in existing Biznet release paths."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import pwd
import re
import subprocess
import tempfile

RELEASES=Path('/opt/autoscribe/services/releases')
ENTRY=Path('/home/jeremy/.local/bin/publication-ledger')
PYTHON=Path('/opt/autoscribe/.venv/bin/python')
DATABASE=Path('/var/lib/autoscribe/publication-ledger.sqlite')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retention-only',action='store_true',help='Install retention helper only; preserve ledger and baseline entrypoints')
    parser.add_argument('source',type=Path)
    parser.add_argument('commit')
    args=parser.parse_args()
    if not re.fullmatch('[0-9a-f]{40}',args.commit):raise ValueError('Exact GitHub source revision required')
    if not RELEASES.is_dir() or not ENTRY.parent.is_dir() or not DATABASE.parent.is_dir():raise ValueError('Existing deployment paths required')
    source=args.source.read_bytes();digest=hashlib.sha256(source).hexdigest()
    target=RELEASES/('publication-ledger-'+args.commit)
    if target.is_symlink():raise ValueError('Unsafe release path')
    target.mkdir(mode=0o755,exist_ok=True)
    script=target/'publication-ledger.py'
    if script.exists():
        if script.is_symlink() or script.read_bytes()!=source:raise ValueError('Immutable ledger release differs')
    else:
        with script.open('xb') as handle:handle.write(source);handle.flush();os.fsync(handle.fileno())
        script.chmod(0o755)
    extra={}
    for name in ('durable_files.py','shared-runtime.json','release_policy.py','biznet_baseline.py','biznet-server-baseline.yaml'):
        origin=args.source.parent.parent/name if name=='biznet-server-baseline.yaml' else args.source.parent/name
        raw=origin.read_bytes();destination=target/name
        if destination.exists() and destination.read_bytes()!=raw:raise ValueError('Immutable ledger dependency differs')
        if not destination.exists():destination.write_bytes(raw);destination.chmod(0o444)
        extra[name]=hashlib.sha256(raw).hexdigest()
    manifest=dict(repository='https://github.com/jallanxjallan/autoscribe-services',commit=args.commit,sha256=digest,files={'publication-ledger.py':digest,**extra})
    metadata=target/'manifest.json'
    if metadata.exists():
        if json.loads(metadata.read_text())!=manifest:raise ValueError('Immutable provenance differs')
    else:metadata.write_text(json.dumps(manifest,sort_keys=True)+'\n');metadata.chmod(0o644)
    account=pwd.getpwnam('jeremy')
    if args.retention_only:
        prune=ENTRY.with_name('biznet-release-prune')
        if not prune.is_file() or prune.is_symlink():raise ValueError('Existing release pruning entrypoint required')
        body='#!/bin/sh\nexec '+str(PYTHON)+' -B '+str(target/'release_policy.py')+' "$@"\n'
        fd,name=tempfile.mkstemp(prefix='.release-prune-',dir=prune.parent)
        try:
            with os.fdopen(fd,'w') as stream:stream.write(body);stream.flush();os.fsync(stream.fileno())
            Path(name).chmod(0o755)
            if os.geteuid()==0:os.chown(name,account.pw_uid,account.pw_gid)
            os.replace(name,prune)
        finally:Path(name).unlink(missing_ok=True)
        print(json.dumps(dict(installed=str(prune),release=str(target),source_commit=args.commit,ledger_unchanged=True,pruning_performed=False)))
        return
    prefix=['/usr/bin/sudo','-n','-u','jeremy'] if os.geteuid()==0 else []
    subprocess.run(prefix+[str(PYTHON),'-B',str(script),'--init'],check=True)
    subprocess.run(prefix+[str(PYTHON),'-B',str(script),'--check'],check=True)
    wrapper='#!/bin/sh\nexec '+str(PYTHON)+' -B '+str(script)+' "$@"\n'
    if ENTRY.is_symlink():raise ValueError('Unexpected ledger entrypoint symlink')
    fd,name=tempfile.mkstemp(prefix='.publication-ledger-',dir=ENTRY.parent)
    try:
        with os.fdopen(fd,'w') as handle:handle.write(wrapper);handle.flush();os.fsync(handle.fileno())
        Path(name).chmod(0o755)
        if os.geteuid()==0:os.chown(name,account.pw_uid,account.pw_gid)
        os.replace(name,ENTRY)
    finally:Path(name).unlink(missing_ok=True)
    prune=ENTRY.with_name('biznet-release-prune')
    if not prune.is_file() or prune.is_symlink():raise ValueError('Existing release pruning entrypoint required')
    body='#!/bin/sh\nexec '+str(PYTHON)+' -B '+str(target/'release_policy.py')+' "$@"\n'
    fd,name=tempfile.mkstemp(prefix='.release-prune-',dir=prune.parent)
    with os.fdopen(fd,'w') as stream:stream.write(body);stream.flush();os.fsync(stream.fileno())
    Path(name).chmod(0o755)
    if os.geteuid()==0:os.chown(name,account.pw_uid,account.pw_gid)
    os.replace(name,prune)
    baseline=ENTRY.with_name('biznet-baseline')
    if not baseline.is_file() or baseline.is_symlink():raise ValueError('Existing baseline entrypoint required')
    body='#!/bin/sh\nexec '+str(PYTHON)+' -B '+str(target/'biznet_baseline.py')+' "$@"\n'
    fd,name=tempfile.mkstemp(prefix='.baseline-',dir=baseline.parent)
    with os.fdopen(fd,'w') as stream:stream.write(body);stream.flush();os.fsync(stream.fileno())
    Path(name).chmod(0o755)
    if os.geteuid()==0:os.chown(name,account.pw_uid,account.pw_gid)
    os.replace(name,baseline)
    print(json.dumps(dict(installed=str(ENTRY),release=str(target),database=str(DATABASE),source_commit=args.commit)))


if __name__=='__main__':main()
