#!/opt/autoscribe/.venv/bin/python
"""Bounded release retention; explicit deployment keeps plus live dependency closure."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess

ROOTS=tuple(Path(p) for p in ('/opt/autoscribe/services/releases','/opt/autoscribe/publish/releases','/opt/autoscribe/post/releases','/opt/autoscribe/templates/releases','/opt/autoscribe/extensions/releases','/opt/autoscribe/model-management/releases','/opt/agents/releases','/home/jeremy/.local/share/documentation-index/releases'))
IGNORE={'previous_release','previous_runtime','previous_agent','reused_runtime','source_provenance','previous_unit','archive_sha256','files','source'}
PATTERN=re.compile(r'/(?:opt/(?:autoscribe|agents)|home/jeremy/\.local/share/documentation-index)/[^\s\"\'<>;,)]+')

def release_for(path, roots=ROOTS):
    path=Path(str(path).rstrip('/.'))
    for root in roots:
        try:relative=path.relative_to(root)
        except ValueError:continue
        if relative.parts:return root/relative.parts[0]
    return None


def references(value):
    if isinstance(value,dict):
        for key,item in value.items():
            if key not in IGNORE:
                yield from references(str(key));yield from references(item)
    elif isinstance(value,list):
        for item in value:yield from references(item)
    elif isinstance(value,str):
        if value.startswith('/') and not any(c.isspace() for c in value):yield value
        for match in PATTERN.finditer(value):yield match.group()


def verified(root):
    """Verify recorded own-file fingerprints without running application jobs."""
    manifest=next((p for p in (root/'release-manifest.json',root/'manifest.json') if p.is_file()),None)
    if manifest is None:return False
    value=json.loads(manifest.read_text())
    if isinstance(value.get('sha256'),str) and (root/'publication-ledger.py').is_file():
        return hashlib.sha256((root/'publication-ledger.py').read_bytes()).hexdigest()==value['sha256']
    group=value.get('publish_files') or value.get('source') or value.get('files')
    if not isinstance(group,dict) or not group:return False
    checked=0
    for name,expected in group.items():
        if not isinstance(expected,str):continue
        relative=Path(name)
        if relative.parts and relative.parts[0]==root.name:relative=Path(*relative.parts[1:])
        elif value.get('schema')=='autoscribe.qualified-release.v1':continue
        path=root/relative
        if not path.resolve().is_relative_to(root.resolve()) or not path.is_file() or path.is_symlink():return False
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:return False
        checked+=1
    return checked>0


def seeds(roots=ROOTS):
    keep=set();reasons={}
    def add(path,reason):
        p=release_for(path,roots)
        if '/.venv/' in str(path):reason='interpreter provider'
        if p and p.exists():keep.add(p);reasons.setdefault(str(p),[]).append(reason)
    for root in roots:
        current=root.parent/'current'
        if current.is_symlink():add(current.resolve(),'active selection')
    for base in ('/etc/systemd/system','/home/jeremy/.config/systemd/user','/home/jeremy/.local/bin'):
        folder=Path(base)
        if not folder.exists():continue
        for p in folder.rglob('*'):
            if p.is_symlink():add(p.resolve(),'installed symlink')
            elif p.is_file() and p.stat().st_size<65536:
                try:
                    for path in references(p.read_text()):add(path,'installed service or executable')
                except (UnicodeError,PermissionError):continue
    # One verified predecessor per active software family. Shared resource roots
    # without own manifests are pinned by consumers and explicit deployment keeps.
    for active in list(keep):
        if (active/'.venv').is_dir():continue  # Required interpreter provider, not another application version.
        prefix=next((prefix for prefix in ('workbench-','plan-manager-','qualified-','publication-ledger-','baseline-') if active.name.startswith(prefix)),'')
        siblings=sorted((p for p in active.parent.iterdir() if p.is_dir() and not p.is_symlink() and p!=active and (not prefix or p.name.startswith(prefix)) and p.stat().st_mtime<=active.stat().st_mtime),key=lambda p:p.stat().st_mtime,reverse=True)
        for p in siblings:
            if verified(p):add(p,'verified predecessor');break
    return keep,reasons


def closure(keep,reasons,roots=ROOTS):
    pending=list(keep)
    while pending:
        root=pending.pop()
        if set(reasons.get(str(root),[]))=={'interpreter provider'}:continue
        for name in ('manifest.json','release-manifest.json','runtime-bindings.json','capability-contracts.json'):
            p=root/name
            if not p.is_file():continue
            for path in references(json.loads(p.read_text())):
                target=release_for(path,roots)
                if target and target.exists() and target not in keep:
                    keep.add(target);pending.append(target);reasons.setdefault(str(target),[]).append('dependency of '+str(root))
    return keep,reasons


def plan(root,extra=(),roots=ROOTS):
    root=Path(root)
    if root not in roots:raise ValueError('Unrecognized application release root')
    keep,reasons=seeds(roots)
    for p in map(Path,extra):
        if p.parent!=root or not p.is_dir() or p.is_symlink():raise ValueError('Invalid explicit deployment keep')
        keep.add(p);reasons.setdefault(str(p),[]).append('explicit deployment keep')
    keep,reasons=closure(keep,reasons,roots)
    known=re.compile(r'(?:[a-f0-9]{40}|qualified-[a-f0-9]+-[a-f0-9]+|(?:workbench|plan-manager)-[a-f0-9]+-[a-f0-9]+(?:-[a-f0-9]+)?|(?:publication-ledger|baseline)-[a-f0-9]{40}|(?:dropbox-dispatch|ingest-v3)-[a-f0-9]+-[a-f0-9]+|ndjson-[0-9]{8}-[a-f0-9]+|reusable-steps-[0-9]{8}-[0-9]{6})')
    candidates=[p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and known.fullmatch(p.name) and p not in keep]
    return candidates,reasons


def remove_release(path):
    device=path.stat().st_dev;size=allocated=files=hardlinked=0
    for base,dirs,names in os.walk(path,followlinks=False):
        for name in dirs+names:
            p=Path(base,name);st=p.lstat()
            if st.st_dev!=device:raise ValueError('Release crosses mount boundary')
            if p.is_symlink() and not p.resolve().is_relative_to(path):
                # Unlinking a release-local convenience link is safe; never follow it.
                continue
            if p.is_file() and not p.is_symlink():size+=st.st_size;allocated+=st.st_blocks*512;files+=1;hardlinked+=int(st.st_nlink>1)
    def writable(function,name,exc):
        p=Path(name);p.parent.chmod(p.parent.stat().st_mode|0o200);p.chmod(p.stat().st_mode|0o200);function(name)
    shutil.rmtree(path,onerror=writable)
    return dict(event='release_removed',path=str(path),files=files,bytes=size,allocated=allocated,hardlinked_files=hardlinked,owner='application deployment',reason='Outside active, verified predecessor and live dependency closure')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--keep',type=Path,action='append',default=[]);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    paths,reasons=plan(args.root,args.keep)
    for path in paths:
        # Recompute immediately before each deletion. Callers hold their existing
        # deployment guard; live dependency changes cause conservative retention.
        if args.apply:
            current,_=plan(args.root,args.keep)
            if path not in current:continue
            print(json.dumps(remove_release(path)),flush=True)
        else:print(json.dumps(dict(event='release_candidate',path=str(path))),flush=True)
    print(json.dumps(dict(event='release_policy',root=str(args.root),retained={k:v for k,v in reasons.items() if Path(k).parent==args.root})),flush=True)

if __name__=='__main__':main()
