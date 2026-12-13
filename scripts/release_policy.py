#!/opt/autoscribe/.venv/bin/python
"""Bounded release retention; explicit deployment keeps plus live dependency closure."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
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


def references(value,roots=ROOTS):
    if isinstance(value,dict):
        for key,item in value.items():
            if key not in IGNORE:
                yield from references(str(key),roots);yield from references(item,roots)
    elif isinstance(value,list):
        for item in value:yield from references(item,roots)
    elif isinstance(value,str):
        if value.startswith('/') and not any(c.isspace() for c in value):yield value
        if len(value)<128 and '/' not in value and not any(c.isspace() for c in value):
            for root in roots:
                if (root/value).is_dir():yield str(root/value)
        for match in PATTERN.finditer(value):yield match.group()
        for root in roots:
            for match in re.finditer(re.escape(str(root))+r'''/[^\s"'<>;,)]+''',value):yield match.group()


def verified(root):
    """Verify recorded own-file fingerprints without running application jobs."""
    manifest=next((p for p in (root/'release-manifest.json',root/'manifest.json') if p.is_file()),None)
    if manifest is None:return False
    value=json.loads(manifest.read_text())
    if not value.get('files') and isinstance(value.get('sha256'),str) and (root/'publication-ledger.py').is_file():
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


LIVE_INCOMING=Path('/home/jeremy/incoming')
LIVE_LEDGER=Path('/var/lib/autoscribe/ledger.sqlite')


def job_references(incoming=None,ledger=None):
    incoming=LIVE_INCOMING if incoming is None else incoming
    ledger=LIVE_LEDGER if ledger is None else ledger
    if ledger.exists():
        with sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True) as db:
            tables={row[0] for row in db.execute("select name from sqlite_master where type='table'")}
            if 'ssh_jobs' in tables:
                for (identity,) in db.execute("select dispatch_id from ssh_jobs where state!='cleaned'"):
                    if not (incoming/identity/'execution-release.json').is_file():
                        raise ValueError('An uncleaned processing job has no verifiable release binding; defer pruning')
    if not incoming.exists():return
    for path in incoming.iterdir():
        if not path.is_dir() or path.is_symlink():continue
        execution=path/'execution-release.json'
        if execution.exists():
            if execution.is_symlink():raise ValueError('Unsafe processing release binding; defer pruning')
            yield from references(json.loads(execution.read_text()))
        status=path/'.publish-status.json'
        if status.exists():
            if status.is_symlink():raise ValueError('Unsafe publishing receipt; defer pruning')
            state=json.loads(status.read_text())
            if state.get('work_cleaned'):continue
            context=path/'publication-context.json'
            if not context.is_file() or context.is_symlink():
                raise ValueError('Publishing recovery ownership is uncertain; defer pruning')
            value=json.loads(context.read_text());release=value.get('release')
            if not isinstance(release,str) or not re.fullmatch('[a-f0-9]{40}',release):
                raise ValueError('Invalid publishing release binding; defer pruning')
            yield '/opt/autoscribe/publish/releases/'+release
            yield from references(value)



def transient_unit_references():
    prefix=[] if os.geteuid()!=0 else ['/usr/sbin/runuser','-u','jeremy','--','/usr/bin/env','XDG_RUNTIME_DIR=/run/user/1000']
    command=prefix+['/usr/bin/systemctl','--user']
    result=subprocess.run(command+['list-units','--all','--no-legend','--plain','asc-*','publish-*','post-*','documentation-index-*'],capture_output=True,text=True,timeout=15)
    if result.returncode:raise ValueError('Cannot inspect transient execution units; defer pruning')
    for line in result.stdout.splitlines():
        name=line.split()[0]
        state=subprocess.run(command+['show',name,'-p','ActiveState','-p','Job','-p','ExecStart'],capture_output=True,text=True,timeout=10)
        if state.returncode:raise ValueError('Cannot inspect a transient execution binding; defer pruning')
        fields=dict(value.split('=',1) for value in state.stdout.splitlines() if '=' in value)
        if fields.get('ActiveState') in ('active','activating','reloading','deactivating') or fields.get('Job','') not in ('','0','0 /'):
            yield from references(fields.get('ExecStart',''))



def durable_references():
    if os.geteuid()==0:
        # Root performs filesystem retention, while durable reads reuse the
        # established application owner's credential without copying secrets.
        code="import sys,json;sys.path.insert(0,sys.argv[1]);import release_policy;print(json.dumps(list(release_policy.durable_references())))"
        result=subprocess.run(['/usr/sbin/runuser','-u','jeremy','--','/opt/autoscribe/.venv/bin/python','-B','-c',code,str(Path(__file__).resolve().parent)],capture_output=True,text=True,timeout=180)
        if result.returncode:raise ValueError('Durable reference subprocess failed (exit '+str(result.returncode)+'); defer pruning and inspect the application-owner durable read')
        values=json.loads(result.stdout)
        if not isinstance(values,list) or any(not isinstance(x,str) for x in values):raise ValueError('Invalid durable retention references; defer pruning')
        yield from values
        return

    # Permanent accepted jobs retain engines even after local workspace loss.
    # Storage failure stops pruning; never infer no pins from an outage.
    from durable_files import Store
    for namespace,owner in (('websites','jeremyallan.com'),('publishing','publish')):
        store=Store(namespace,owner)
        for name in store.names():
            if (namespace=='websites' and re.fullmatch(r'package-[0-9a-f]{32}.json',name)) or (namespace=='publishing' and re.fullmatch(r'jobs/publish-[0-9a-f]{32}/input.json',name)):
                item=store.get(name)
                if item is None:raise ValueError('Durable release binding disappeared; defer pruning')
                record=json.loads(item[0])
                yield from references(record)
                if namespace=='publishing':yield '/opt/autoscribe/publish/releases/'+record['engine_release']

def seeds(roots=ROOTS):
    keep=set();reasons={}
    def add(path,reason):
        p=release_for(path,roots)
        if p is None:p=release_for(Path(path).resolve(),roots)
        if '/.venv/' in str(path):reason='interpreter provider'
        if p and p.exists():keep.add(p);reasons.setdefault(str(p),[]).append(reason)
    if roots==ROOTS:
        for path in durable_references():add(path,'durable accepted release binding')
    for path in job_references():add(path,'active or recoverable job binding')
    for path in transient_unit_references():add(path,'active or queued transient unit')
    for process in Path('/proc').glob('[0-9]*'):
        try:
            for value in (process/'cmdline').read_bytes().split(b'\0'):
                for path in references(value.decode(errors='replace')):add(path,'running process')
        except (PermissionError,FileNotFoundError,ProcessLookupError):continue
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
    # Matching deployment receipts may designate a freshly requalified rollback,
    # whose timestamp is newer than the active package. Never substitute a stale
    # predecessor merely because it is older on disk.
    explicit=set()
    for receipt in Path('/var/backups').glob('autoscribe-manual-*-previous.json'):
        try:
            data=json.loads(receipt.read_text())
            active=Path(data['target_agent']);runtime=Path(data['target_runtime'])
            prior=Path(data['previous_agent']);old_runtime=Path(data['previous_runtime'])
            if active not in keep or runtime not in keep:continue
            if release_for(prior,roots)!=prior or release_for(old_runtime,roots)!=old_runtime:continue
            if not verified(prior) or not verified(old_runtime):continue
            descriptor=json.loads((prior/'capability-contracts.json').read_text())
            if descriptor.get('runtime_release')!=old_runtime.name:continue
            add(prior,'matching verified rollback receipt');add(old_runtime,'matching verified rollback runtime')
            explicit.add(active)
        except (OSError,ValueError,KeyError):continue
    # One verified predecessor per active software family. Shared resource roots
    # without own manifests are pinned by consumers and explicit deployment keeps.
    for active in list(keep):
        if active in explicit or 'matching verified rollback receipt' in reasons.get(str(active),[]):continue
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
            for path in references(json.loads(p.read_text()),roots):
                target=release_for(path,roots)
                if target is None:target=release_for(Path(path).resolve(),roots)
                if target and target.exists() and target not in keep:
                    keep.add(target);pending.append(target);reasons.setdefault(str(target),[]).append('dependency of '+str(root))
        # Runtime roots can also be pinned in executable code (older Plan Manager
        # packages do this), not just in JSON descriptors. Ignore tests and docs.
        for p in root.rglob('*'):
            relative=p.relative_to(root)
            if (not p.is_file() or p.is_symlink() or p.stat().st_size>262144
                    or any(part in ('tests','__pycache__','.venv','node_modules') for part in relative.parts)
                    or p.name.startswith('test_')):continue
            if p.suffix not in ('.py','.sh') and not os.access(p,os.X_OK):continue
            try:text=p.read_text()
            except UnicodeError:continue
            for path in references(text,roots):
                target=release_for(path,roots)
                if target is None:target=release_for(Path(path).resolve(),roots)
                if target and target.exists() and target not in keep:
                    keep.add(target);pending.append(target);reasons.setdefault(str(target),[]).append('runtime code dependency of '+str(root))
    return keep,reasons


def plan(root,extra=(),roots=ROOTS):
    root=Path(root)
    if root not in roots:raise ValueError('Unrecognized application release root')
    keep,reasons=seeds(roots)
    for p in map(Path,extra):
        if p.parent!=root or not p.is_dir() or p.is_symlink():raise ValueError('Invalid explicit deployment keep')
        keep.add(p);reasons.setdefault(str(p),[]).append('explicit deployment keep')
    keep,reasons=closure(keep,reasons,roots)
    known=re.compile(r'(?:[a-f0-9]{40}|qualified-[a-f0-9]+(?:-[a-f0-9]+){1,2}|(?:workbench|plan-manager)-[a-f0-9]+-[a-f0-9]+(?:-[a-f0-9]+)?|(?:publication-ledger|baseline)-[a-f0-9]{40}|(?:dropbox-dispatch|ingest-v3)-[a-f0-9]+-[a-f0-9]+|ndjson-[0-9]{8}-[a-f0-9]+|reusable-steps-[0-9]{8}-[0-9]{6})')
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
    try:paths,reasons=plan(args.root,args.keep)
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        print(json.dumps(dict(event='release_pruning_deferred',root=str(args.root),reason=str(error))),flush=True);return
    for path in paths:
        # Recompute immediately before each deletion. Callers hold their existing
        # deployment guard; live dependency changes cause conservative retention.
        if args.apply:
            try:current,_=plan(args.root,args.keep)
            except (OSError,ValueError,subprocess.SubprocessError) as error:
                print(json.dumps(dict(event='release_pruning_deferred',root=str(args.root),reason=str(error))),flush=True);return
            if path not in current:continue
            print(json.dumps(remove_release(path)),flush=True)
        else:print(json.dumps(dict(event='release_candidate',path=str(path))),flush=True)
    print(json.dumps(dict(event='release_policy',root=str(args.root),retained={k:v for k,v in reasons.items() if Path(k).parent==args.root})),flush=True)

if __name__=='__main__':main()
