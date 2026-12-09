#!/opt/autoscribe/.venv/bin/python
"""Read-only comparison with the version-controlled Biznet production baseline."""
from pathlib import Path
import argparse
import json
import os
import re
import sqlite3
import subprocess
import time
from release_policy import ROOTS,plan


def verify(baseline):
    findings=[];checks=[]
    def finding(category,path,detail):findings.append(dict(category=category,path=str(path),detail=detail))
    for parent,names in baseline['application_directories'].items():
        if not Path(parent).exists():continue
        for p in Path(parent).iterdir():
            if p.is_dir() and not p.name.startswith('.') and p.name not in names:finding('unexpected_directory',p,'Undocumented application directory')
    for component in baseline['components']:
        for path in component.get('required_paths',[]):
            if not Path(path).exists():finding('missing_path',path,component['name'])
        for unit in component.get('services',[]):
            result=subprocess.run(['/usr/bin/systemctl','is-active',unit],capture_output=True,text=True,timeout=10)
            checks.append(dict(service=unit,state=result.stdout.strip()))
            if result.returncode:finding('service',unit,'Required service is not active')
    wrappers=Path('/home/jeremy/.local/bin')
    for p in wrappers.iterdir():
        if p.name not in baseline['executables']:finding('orphan_wrapper',p,'Executable is absent from baseline')
        if p.is_symlink() and not p.exists():finding('orphan_wrapper',p,'Broken executable symlink')
    allowed=set(baseline['system_application_units'])
    for base in ['/etc/systemd/system','/home/jeremy/.config/systemd/user']:
        for p in Path(base).glob('*'):
            if p.suffix not in ('.service','.timer','.socket','.path'):continue
            if p.name.startswith(('autoscribe','biznet','post-','publish-')) and p.name not in allowed:finding('undocumented_unit',p,'Application unit absent from baseline')
    for root in ROOTS:
        if not root.exists():continue
        try:
            candidates,reasons=plan(root)
            for p in root.iterdir():
                if p.is_dir() and not p.is_symlink() and p not in candidates and str(p) not in reasons:
                    finding('unrecognized_release',p,'Not identified by current release policy; review ownership')
            for p in candidates:finding('excess_release',p,'Outside live dependency and bounded rollback policy')
        except (OSError,ValueError) as e:finding('release_policy',root,type(e).__name__)
    incoming=Path('/home/jeremy/incoming')
    for path in incoming.iterdir():
        if not path.is_dir() or path.is_symlink():continue
        receipt=path/'.publish-status.json'
        if receipt.is_file():
            value=json.loads(receipt.read_text())
            if value.get('work_cleaned') and time.time()-value.get('finished_at',time.time())>30*86400:finding('stale_workspace',path,'Terminal publishing receipt exceeds 30 days')
        elif time.time()-path.stat().st_mtime>30*86400:finding('stale_workspace',path,'Unrecognized old workspace; review ownership before deletion')
    for path in baseline.get('application_configuration',[]):
        if not Path(path).exists():finding('configuration',path,'Declared configuration is missing')
    for path in Path('/etc/autoscribe').iterdir():
        if path.is_file() and str(path) not in baseline.get('application_configuration',[]):finding('unrecognized_configuration',path,'Application-owned configuration absent from baseline')
    for database in baseline['durable_databases']:
        path=Path(database)
        if not path.exists():finding('database',path,'Required operational database missing');continue
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            integrity=db.execute('PRAGMA quick_check').fetchall();checks.append(dict(database=database,integrity=integrity))
            if integrity!=[('ok',)]:finding('database',path,'SQLite integrity failure')
    return dict(schema='biznet.baseline-verification.v1',read_only=True,checks=checks,findings=findings,exceptions=baseline.get('exceptions',[]))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--baseline',type=Path,default=Path(__file__).resolve().parent/'biznet-server-baseline.yaml');args=parser.parse_args()
    print(json.dumps(verify(json.loads(args.baseline.read_text())),indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
