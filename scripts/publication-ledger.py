#!/opt/autoscribe/.venv/bin/python
"""Finite JSON requests for the Biznet publication timestamp ledger; no payload storage."""
from contextlib import closing
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import uuid

DATABASE = Path('/var/lib/autoscribe/publication-ledger.sqlite')
LOCK = Path('/home/jeremy/.local/state/post/publication-ledger.lock')
SCHEMA = 'publication.ledger.v1'
DDL = '''CREATE TABLE IF NOT EXISTS deliveries (
 application TEXT NOT NULL, source TEXT NOT NULL, destination TEXT NOT NULL,
 inputs TEXT NOT NULL, token TEXT NOT NULL, state TEXT NOT NULL,
 binding TEXT NOT NULL, updated_at REAL NOT NULL,
 PRIMARY KEY(application,source,destination))'''


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def server_inputs(application):
    names = ['post'] if application == 'post' else ['publish', 'publish/configuration']
    return {'server:'+name: (Path('/opt/autoscribe')/name/'current').lstat().st_mtime_ns for name in names}


def binding(value, application):
    if not isinstance(value, dict): raise ValueError('Invalid job binding')
    kind = value.get('kind')
    if kind == 'manual' and application == 'post' and set(value) == {'kind'}: return value
    if kind == 'preparing' and application == 'publish' and set(value) == {'kind'}: return value
    if kind not in ('post','publish') or kind != application: raise ValueError('Binding/application mismatch')
    fields = {'kind','job_id','source_sha256'} if kind == 'post' else {'kind','job_id','package_sha256'}
    if set(value) != fields: raise ValueError('Invalid job binding fields')
    expression = r'[0-9a-f]{32}' if kind == 'post' else r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}-[0-9a-f]{32}'
    if not isinstance(value['job_id'],str) or not re.fullmatch(expression,value['job_id']): raise ValueError('Invalid job identity')
    checksum = value['source_sha256' if kind == 'post' else 'package_sha256']
    if not isinstance(checksum,str) or not re.fullmatch(r'[0-9a-f]{64}',checksum): raise ValueError('Invalid transport identity')
    return value


def job_state(value):
    """Read existing job receipts only; never launch, recover, upload or inspect output files."""
    if value['kind'] == 'manual': return 'manual'
    if value['kind'] == 'preparing': return 'absent'
    if value['kind'] == 'post':
        result=subprocess.run(['/opt/autoscribe/post/current/post-submit','status',value['job_id']],capture_output=True,text=True,check=True,timeout=60)
        receipt=json.loads(result.stdout)
        if not receipt.get('accepted'):return 'absent'
        if any(receipt.get(key) != value[key] for key in ('job_id','source_sha256')): raise ValueError('Post receipt identity mismatch')
        if receipt.get('accepted') is True and receipt.get('state') == 'completed' and receipt.get('public_verified_at'): return 'completed'
    else:
        result=subprocess.run(['/home/jeremy/.local/bin/publish-submit','status','/home/jeremy/incoming/'+value['job_id'],value['package_sha256']],capture_output=True,text=True,check=True,timeout=60)
        receipt=json.loads(result.stdout)
        if not receipt.get('accepted'):return 'absent'
        if any(receipt.get(key) != value[key] for key in ('job_id','package_sha256')): raise ValueError('Publishing receipt identity mismatch')
        if receipt.get('accepted') is True and receipt.get('state') == 'completed' and receipt.get('delivery') == 'delivered': return 'completed'
    if receipt.get('state') in {'failed','rejected','rolled_back'}: return 'failed'
    return 'pending'


class Ledger:
    def __init__(self, path=DATABASE, versions=server_inputs, probe=job_state):
        self.path, self.versions, self.probe = Path(path), versions, probe

    def initialize(self):
        if self.path.is_symlink() or not self.path.parent.is_dir(): raise ValueError('Unsafe ledger path')
        os.umask(0o077)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('PRAGMA journal_mode=WAL'); db.execute(DDL)
        self.path.chmod(0o600)

    def request(self, request):
        if self.path.is_symlink() or not self.path.is_file(): raise ValueError('Publication ledger must be initialized')
        operation = request.get('operation')
        if operation not in {'check','begin','bind','prepared','confirm','uploaded','reset'}: raise ValueError('Unknown ledger operation')
        application = request.get('application')
        if application not in {'post','publish'}: raise ValueError('Invalid application')
        entries = request.get('entries')
        if not isinstance(entries,list) or not 1 <= len(entries) <= 1000: raise ValueError('Invalid ledger entries')
        normalized=[]; keys=set(); versions=self.versions(application)
        for entry in entries:
            source,destination,inputs = (entry.get(k) for k in ('source','destination','inputs'))
            if any(not isinstance(v,str) or not v or len(v)>4096 or any(ord(c)<32 for c in v) for v in (source,destination)):
                raise ValueError('Invalid source/destination identity')
            if (not isinstance(inputs,dict) or not inputs or len(inputs)>10000 or
                any(not isinstance(k,str) or not k or k.startswith('server:') or len(k)>4096 or type(v) is not int or v<0 for k,v in inputs.items())):
                raise ValueError('Invalid input timestamps')
            key=(application,source,destination)
            if key in keys: raise ValueError('Duplicate ledger entry')
            keys.add(key); normalized.append((key,canonical({**inputs,**versions})))
        if operation == 'begin':
            bound=binding(request.get('binding'),application)
            if application=='publish' and request.get('templates_root') is not None and request['templates_root']!=str(Path('/opt/autoscribe/templates/current').resolve()):
                raise ValueError('Selected Templates release changed during preparation; run publish again')
        with closing(sqlite3.connect(self.path,timeout=15)) as db, db:
            db.row_factory=sqlite3.Row; db.execute('BEGIN IMMEDIATE'); results=[]
            for key,inputs in normalized:
                row=db.execute('SELECT * FROM deliveries WHERE application=? AND source=? AND destination=?',key).fetchone()
                if row and row['state']=='pending':
                    state=self.probe(json.loads(row['binding']))
                    if state in {'completed','failed'}:
                        db.execute('UPDATE deliveries SET state=?,updated_at=? WHERE application=? AND source=? AND destination=? AND token=?',(state,time.time(),*key,row['token']))
                        row=db.execute('SELECT * FROM deliveries WHERE application=? AND source=? AND destination=?',key).fetchone()
                if not row: state='new'; send=True
                elif row['state']=='pending': state='pending'; send=json.loads(row['binding'])['kind']=='manual'
                elif row['inputs']!=inputs: state='changed'; send=True
                else: state=row['state']; send=state=='failed'
                result=dict(source=key[1],destination=key[2],state=state,send=send,
                    token=row['token'] if row else None,binding=json.loads(row['binding']) if row else None)
                if operation in {'bind','prepared','confirm','uploaded','reset'}:
                    if not row or request.get('token')!=row['token']: raise ValueError('Stale publication ledger token')
                    if operation=='bind':
                        bound=binding(request.get('binding'),application)
                        if row['state']!='pending' or row['inputs']!=inputs or json.loads(row['binding'])['kind']!='preparing' or bound['kind']!='publish':
                            raise ValueError('Invalid publication binding transition')
                        db.execute('UPDATE deliveries SET binding=?,updated_at=? WHERE application=? AND source=? AND destination=? AND token=?',(canonical(bound),time.time(),*key,row['token']))
                        result.update(binding=bound)
                        results.append(result); continue
                    if operation=='reset':
                        if row['state']=='pending' and self.probe(json.loads(row['binding'])) not in {'absent','manual','failed'}:
                            raise ValueError('An accepted or uncertain job must be preserved')
                        state='failed'
                    else:
                        if operation=='uploaded':
                            previous={k:v for k,v in json.loads(row['inputs']).items() if not k.startswith('server:')}
                            current={k:v for k,v in json.loads(inputs).items() if not k.startswith('server:')}
                            if previous!=current: raise ValueError('Export timestamps differ from the selected prepared artifact')
                        elif row['inputs']!=inputs: raise ValueError('Input timestamps changed since preparation')
                        if json.loads(row['binding'])['kind']!='manual': raise ValueError('Only operator-confirmed manual exports use this operation')
                        if operation=='prepared' and row['state']!='pending': raise ValueError('Export is not awaiting preparation')
                        if operation=='confirm' and row['state'] not in {'prepared','completed','uploaded'}: raise ValueError('Export has not been prepared')
                        if operation=='uploaded' and row['state'] not in {'prepared','completed','uploaded'}: raise ValueError('Export has not been prepared')
                        state='uploaded' if operation=='uploaded' else 'prepared' if operation=='prepared' else 'completed'
                    db.execute('UPDATE deliveries SET state=?,updated_at=? WHERE application=? AND source=? AND destination=? AND token=?',(state,time.time(),*key,row['token']))
                    result.update(state=state,send=state=='failed')
                results.append(result)
            if operation=='begin':
                if not all(r['send'] for r in results): return dict(schema=SCHEMA,claimed=False,entries=results)
                token=uuid.uuid4().hex
                for (key,inputs),result in zip(normalized,results):
                    db.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(application,source,destination) DO UPDATE SET inputs=excluded.inputs,token=excluded.token,state=excluded.state,binding=excluded.binding,updated_at=excluded.updated_at',
                        (*key,inputs,token,'pending',canonical(bound),time.time()))
                    result.update(state='pending',send=False,token=token,binding=bound)
                return dict(schema=SCHEMA,claimed=True,token=token,entries=results)
            return dict(schema=SCHEMA,entries=results)


def durable_request(request=None,*,check=False):
    """Existing SQLite contract, serialized as one conditional API object.

    The database on disk is an isolated reconstructible transaction projection.
    The old live database remains untouched migration evidence.
    """
    import fcntl,tempfile
    if request is not None and request.get('operation') != 'check':
        from biznet_common.deployment import require_writes
        require_writes()
    from durable_files import Store
    store=Store('operations','publication-ledger')
    with LOCK.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        original=store.get('ledger.sqlite')
        if original is None:raise ValueError('Durable publication ledger is not provisioned; no claim accepted')
        with tempfile.TemporaryDirectory(prefix='publication-ledger-') as work:
            database=Path(work)/'ledger.sqlite';database.write_bytes(original[0]);database.chmod(0o600)
            with closing(sqlite3.connect(database)) as db:
                if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Durable ledger integrity failed')
                if check:return dict(schema=SCHEMA,integrity='ok',states=db.execute('SELECT application,state,count(*) FROM deliveries GROUP BY application,state').fetchall(),authority='storage:operations/publication-ledger/ledger.sqlite')
            result=Ledger(database).request(request)
            if request.get('operation') == 'check': return result
            with closing(sqlite3.connect(database)) as db:raw=db.serialize()
            store.put('ledger.sqlite',raw,expected_revision=original[1]['rev'])
            return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,default=DATABASE)
    parser.add_argument('--init',action='store_true')
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args(); ledger=Ledger(args.database)
    if args.database==DATABASE and (args.init or args.check):
        print(canonical(durable_request(check=True)));return
    if args.init: ledger.initialize(); print(canonical(dict(schema=SCHEMA,initialized=True)));return
    if args.check:
        with closing(sqlite3.connect(args.database.as_uri()+'?mode=ro',uri=True)) as db:
            print(canonical(dict(schema=SCHEMA,integrity=db.execute('PRAGMA quick_check').fetchone()[0],states=db.execute('SELECT application,state,count(*) FROM deliveries GROUP BY application,state').fetchall())))
        return
    raw=sys.stdin.buffer.read(4*1024*1024+1)
    if len(raw)>4*1024*1024: raise ValueError('Ledger request exceeds bound')
    print(canonical(durable_request(json.loads(raw)) if args.database==DATABASE else ledger.request(json.loads(raw))))


if __name__=='__main__':
    try: main()
    except (ValueError,OSError,sqlite3.Error,subprocess.SubprocessError) as error:
        print(canonical(dict(schema=SCHEMA,error=str(error))),file=sys.stderr);sys.exit(1)
