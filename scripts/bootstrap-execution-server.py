#!/usr/bin/env python3
"""Bootstrap the same immutable execution releases on a fresh deployment host.

Requires pre-created, operator-owned /opt/autoscribe, /opt/agents and
/var/lib/autoscribe, dedicated server and optional client Python environments, Redis and a modern
Rust toolchain. Sources must be clean, committed and pushed. Never enables
production authority, starts a pipeline or installs a recovery timer.
"""
import argparse
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path('/opt/autoscribe')
AGENTS = Path('/opt/agents')
STATE = Path('/var/lib/autoscribe')
GIT = Path.home()/'.local/bin/git.py'
PYTHON = ROOT/'.venv/bin/python'
sys.dont_write_bytecode = True
ACTIVATE = False
NATIVE = ('srv-output', 'srv-writeback', 'srv-control-ingest', 'srv-plan-select')
CLIENT_COMMANDS = (
    'commands', 'dispatch', 'execution-server', 'plans', 'post', 'publish',
    'repost', 'retrieve', 'status-biznet', 'train', 'biznet-workbench',
)


def run(*args, **kwargs):
    return subprocess.check_output([str(x) for x in args], text=True, **kwargs).strip()


def git(repo, *args):
    return run(sys.executable, GIT, '-C', repo, *args)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def files(root):
    return {str(p.relative_to(root)): digest(p) for p in sorted(root.rglob('*'))
            if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, indent=2, sort_keys=True)+'\n').encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stage = Path(stream.name)
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    stage.chmod(0o600); stage.replace(path)


def point(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        if not path.is_symlink():
            raise ValueError('Preserving existing non-symlink selection: '+str(path))
        if path.resolve() == target.resolve(): return
        if not ACTIVATE:
            raise ValueError('Existing selection requires --activate after quiescence checks: '+str(path))
        stage=path.with_name('.'+path.name+'.bootstrap-new')
        if stage.exists() or stage.is_symlink(): raise ValueError('Existing activation stage requires inspection')
        stage.symlink_to(target);stage.replace(path)
        return
    path.symlink_to(target)


def export(repo, revision, target, *, generated_provenance=False):
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = subprocess.check_output([sys.executable, str(GIT), '-C', str(repo), 'archive', revision])
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.bootstrap-') as work:
        stage = Path(work)/'source'; stage.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if any(item.issym() or item.islnk() for item in archive.getmembers()):
                raise ValueError('Unexpected source symlink')
            archive.extractall(stage, filter='data')
        if target.exists():
            expected = files(stage)
            actual = files(target)
            if generated_provenance:
                for name_ in list(expected):
                    if name_.endswith('/provenance.json'):
                        metadata=json.loads((target/name_).read_bytes())
                        if metadata.get('source_commit') != revision or metadata.get('source_dirty') is not False:
                            raise ValueError('Invalid generated client provenance')
                        expected.pop(name_)
            if any(actual.get(name) != value for name, value in expected.items()):
                raise ValueError('Existing immutable source differs: '+str(target))
        else:
            stage.rename(target)
    return target


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def bootstrap(args):
    os.umask(0o077)
    server_environment = ROOT/'.venv'
    if server_environment.is_symlink() or not (server_environment/'pyvenv.cfg').is_file():
        raise ValueError('Provision the dedicated server environment at '+str(server_environment))
    base_python = Path(run(PYTHON, '-c', 'import sys; print(sys._base_executable)')).resolve(strict=True)
    if base_python.is_relative_to('/home/jeremy') or PYTHON.resolve(strict=True).is_relative_to('/home/jeremy'):
        raise ValueError('Server Python must resolve outside /home/jeremy')
    if args.client_python:
        client_environment = Path.home()/'Python3.13Env'
        if args.client_python != client_environment/'bin/python':
            raise ValueError('Use the existing client interpreter at '+str(client_environment/'bin/python'))
        version, prefix, base_prefix = json.loads(run(args.client_python, '-c',
            'import json, sys; print(json.dumps([sys.version_info[:2], sys.prefix, sys.base_prefix]))'))
        if (version != [3, 13] or prefix == base_prefix
                or Path(prefix).resolve() != client_environment.resolve()
                or not (client_environment/'pyvenv.cfg').is_file()):
            raise ValueError('Client interpreter must use the existing Python 3.13 virtual environment')
    credentials_file = args.credentials_file or Path('/etc/autoscribe/credentials.env')
    if not credentials_file.is_absolute() or any(ord(char) < 32 for char in str(credentials_file)):
        raise ValueError('Credential environment file path must be absolute and contain no control characters')
    for root in (ROOT, AGENTS, STATE):
        if not root.is_dir() or not os.access(root, os.W_OK):
            raise ValueError('Operator-owned deployment directory required: '+str(root))
    run('/usr/bin/redis-cli', 'PING')
    if ACTIVATE:
        import sqlite3
        ledger=STATE/'ledger.sqlite'
        if ledger.exists():
            with sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True) as db:
                if db.execute("SELECT count(*) FROM ssh_jobs WHERE state NOT IN ('completed','failed','cleaned','applied')").fetchone()[0]:
                    raise ValueError('Active AutoScribe jobs block activation')
        if run('/usr/bin/redis-cli','LLEN','post:v1:jeremyallan.com:pending') != '0':
            raise ValueError('Pending Post jobs block activation')
    names = ('autoscribe-server', 'autoscribe-control', 'autoscribe-services', 'biznet-common',
             'biznet-agent', 'extensions', 'templates', 'post', 'publish', 'autoscribe-pipeline',
             'biznet-client-common','autoscribe-client','post-client','publish-client','biznet-client','model-management-client','documentation-index')
    refs = {}
    for name in names:
        repo = args.sources/name
        if git(repo, 'status', '--porcelain'): raise ValueError('Uncommitted source: '+name)
        refs[name] = git(repo, 'rev-parse', 'HEAD')
        if git(repo, 'rev-parse', 'origin/main') != refs[name]:
            raise ValueError('Source must be pushed to authoritative main: '+name)
    deployment = ROOT/'deployment.json'
    if deployment.exists():
        value = json.loads(deployment.read_bytes())
        if 'legacy_server_id' not in value:
            value['legacy_server_id']='biznet'
            write(deployment,value)
        if value.get('server_id') != args.server_id or value.get('production_writes') is not False:
            raise ValueError('Existing deployment authority requires explicit reconciliation')
    else:
        write(deployment, dict(schema='autoscribe.deployment.v1', server_id=args.server_id,
              production_writes=False, legacy_server_id='biznet', services_policy=str(ROOT/'services.toml'),
              reason='Credential rotation and competing-writer fencing not yet established'))
    rclone=Path.home()/'.local/bin/rclone'
    if not rclone.exists(): point(rclone,Path('/usr/bin/rclone'))
    os.environ['AUTOSCRIBE_DEPLOYMENT'] = str(deployment)
    services = export(args.sources/'autoscribe-services', refs['autoscribe-services'],
                      ROOT/'services/releases'/refs['autoscribe-services'])
    point(ROOT/'model-management/current', services/'scripts')
    (ROOT/'model-management/data').mkdir(exist_ok=True)
    common = export(args.sources/'biznet-common', refs['biznet-common'],
                    ROOT/'common/releases'/refs['biznet-common'])
    for name in ('extensions', 'templates', 'autoscribe-pipeline'):
        export(args.sources/name, refs[name], ROOT/name/'releases'/refs[name])
    # Install the shared server library from the immutable, committed release.
    run(PYTHON, '-m', 'pip', 'install', '--no-deps', str(common))
    native_target = args.build_root
    run(args.cargo, 'build', '--release', '--locked', '--manifest-path',
        services/'Cargo.toml', '--target-dir', native_target,
        *[item for name in NATIVE for item in ('--bin', name)])
    engine_name = 'qualified-'+refs['autoscribe-server'][:12]+'-'+sha256(json.dumps(refs,sort_keys=True).encode()).hexdigest()[:20]
    engine = ROOT/'services/releases'/engine_name
    if engine.exists(): raise ValueError('Engine already prepared; inspect existing manifest before activating')
    engine.mkdir()
    source = export(args.sources/'autoscribe-server', refs['autoscribe-server'],
                    ROOT/'engine/releases'/refs['autoscribe-server'])
    shutil.copytree(source/'app', engine/'app')
    shutil.copytree(common/'python/biznet_common', engine/'app/biznet_common')
    shutil.copytree(args.sources/'extensions/scripts', engine/'extensions/scripts')
    for name in ('registry.json', 'capabilities.json'):
        shutil.copy2(args.sources/'extensions'/name, engine/'extensions'/name)
    builder = load('engine_release', source/'release.py')
    builder.relocate_registry(engine, engine)
    (engine/'bin').mkdir()
    for name in NATIVE: shutil.copy2(native_target/'release'/name, engine/'bin'/name)
    policy = ROOT/'services.toml'
    if not policy.exists():
        policy.write_text('[paths]\nrepo_roots=['+json.dumps(str(ROOT))+']\n'+
            'effect_key_file='+json.dumps(str(STATE/'effect.key'))+'\n'+
            'effects_db='+json.dumps(str(STATE/'effects.sqlite'))+'\n'+
            'control_db='+json.dumps(str(STATE/'control.sqlite'))+'\n'+
            'ledger_db='+json.dumps(str(STATE/'ledger.sqlite'))+'\n'+
            '[git]\ndefault_branch="main"\nuser_name="AutoScribe"\nuser_email="autoscribe@localhost"\n')
    # Only the compiler's checkout is a Git repository, and it is disposable.
    import tomllib
    settings=tomllib.loads(policy.read_text())
    with tempfile.TemporaryDirectory(prefix='control-bootstrap-') as work:
        checkout=Path(work)/'source'
        run(sys.executable,GIT,'clone','--quiet',args.sources/'autoscribe-control',checkout)
        temporary_policy=Path(work)/'services.toml'
        body='[paths]\nrepo_roots=['+json.dumps(str(checkout))+']\n'
        body+='effect_key_file='+json.dumps(settings['paths']['effect_key_file'])+'\n'
        body+='control_db='+json.dumps(str(STATE/'control.sqlite'))+'\n'
        temporary_policy.write_text(body)
        run(engine/'bin/srv-control-ingest','--policy',temporary_policy,'--repo',checkout/'.git',
            '--commit',refs['autoscribe-control'],'--db',STATE/'control.sqlite')
        source_module=load('source_materializer',common/'python/biznet_common/source_release.py')
        source_module.materialize(checkout,refs['autoscribe-control'],ROOT/'control/releases')
    selected = dict(AUTOSCRIBE_CONTROL_DB=str(STATE/'control.sqlite'),
        AUTOSCRIBE_RELEASE_ROOT=str(engine), AUTOSCRIBE_EXTENSION_REGISTRY=str(engine/'extensions/registry.json'),
        AUTOSCRIBE_REDIS_HOST='127.0.0.1', AUTOSCRIBE_REDIS_PORT='6379',
        AUTOSCRIBE_RUNTIME_RETENTION_SECONDS='259200',
        EXTENSIONS_ROOT=str(ROOT/'extensions/releases'/refs['extensions']),
        TEMPLATES_ROOT=str(ROOT/'templates/releases'/refs['templates']),
        AUTOSCRIBE_PANDOC='/usr/bin/pandoc', AUTOSCRIBE_RCLONE='/usr/bin/rclone')
    revisions = dict(autoscribe=refs['autoscribe-server'], common=refs['biznet-common'],
        control=refs['autoscribe-control'], services=refs['autoscribe-services'],
        extensions=refs['extensions'], templates=refs['templates'])
    (engine/'bin/asc').write_text(builder.launcher(engine, selected, revisions)); (engine/'bin/asc').chmod(0o755)
    sys.path.insert(0, str(engine/'app'))
    from asc.ssh_jobs import initialize
    initialize(STATE/'ledger.sqlite')
    from asc.submission_intake import initialize as initialize_intake
    initialize_intake(STATE/'ledger.sqlite')
    common_models = runpy.run_path(str(common/'python/biznet_common/llm.py'))['MODELS']
    write(engine/'manifest.json', dict(schema='autoscribe.qualified-release.v1', release_id=engine_name,
        revisions=revisions, installed_engine=str(engine), selected_environment=selected,
        model_catalogue=dict(common_models), native_binaries=list(NATIVE),
        runtime_configuration=dict(file=str(policy), ledger_parameter='paths.ledger_db'),
        files={engine_name+'/'+name: value for name,value in files(engine).items()}, resource_files={}))
    point(ROOT/'app', engine/'app'); point(ROOT/'services/current', engine)
    point(Path.home()/'.local/bin/asc', engine/'bin/asc')
    agent_name='workbench-'+refs['biznet-agent'][:12]+'-'+refs['biznet-common'][:12]+'-'+engine_name[-20:]
    agent = export(args.sources/'biznet-agent', refs['biznet-agent'], AGENTS/'releases'/agent_name)
    shutil.copytree(common/'python/biznet_common', agent/'biznet_common')
    config = json.loads((agent/'plan-manager.json').read_bytes())
    if config['common_commit'] != refs['biznet-common']: raise ValueError('Agent Common pin differs')
    write(agent/'manifest.json', dict(schema='biznet.workbench.release.v1', agent=refs['biznet-agent'],
        common=refs['biznet-common'], runtime_release=engine_name, files=files(agent)))
    run(PYTHON, '-B', agent/'describe-runtime.py', agent/'capability-contracts.json', '--runtime', engine/'app')
    manifest = json.loads((agent/'manifest.json').read_bytes())
    manifest['files']['capability-contracts.json'] = digest(agent/'capability-contracts.json')
    write(agent/'manifest.json', manifest)
    point(AGENTS/'current', agent)
    for name in ('post', 'publish'):
        target = export(args.sources/name, refs[name], ROOT/name/'releases'/refs[name])
        if (target/'release-manifest.json').exists():
            if name == 'publish':
                load('existing_publish',target/'typst/destination-guide/composition_worker.py').verify_release(target)
            else:
                load('existing_post',target/'release.py').verify(target)
            point(ROOT/name/'current',target)
            continue
        if name == 'publish':
            worker = load('publication_worker', target/'typst/destination-guide/composition_worker.py')
            ext = ROOT/'extensions/releases'/worker.EXTENSIONS_RELEASE
            export(args.sources/'extensions', worker.EXTENSIONS_RELEASE, ext)
            write(target/'release-manifest.json', dict(schema='publish.release.v2', candidate_commit=refs[name],
                extensions_commit=worker.EXTENSIONS_RELEASE, extensions_root=str(ext),
                previous_release=None, publish_files=files(target), extensions_files=files(ext)))
        else:
            post_target = args.build_root/'post'
            run(args.cargo, 'build', '--release', '--locked', '--manifest-path', target/'Cargo.toml', '--target-dir', post_target)
            binary = target/'bin/post'; binary.parent.mkdir(exist_ok=True)
            shutil.copy2(post_target/'release/post', binary)
            # One immutable npm graph per exact lock file, shared only by equal pins.
            npm_root = ROOT/'post/dependencies'/digest(target/'package-lock.json')
            npm_root.mkdir(parents=True, exist_ok=True)
            for name_ in ('package.json','package-lock.json'):
                package_file=npm_root/name_
                if package_file.exists() and package_file.read_bytes()!=(target/name_).read_bytes():
                    raise ValueError('Existing pinned Node package differs')
                if not package_file.exists(): shutil.copy2(target/name_,package_file)
            if not (npm_root/'node_modules/wrangler/bin/wrangler.js').exists():
                run('/usr/bin/npm', 'ci', '--prefix', npm_root)
            release = load('post_release', target/'release.py')
            deps = dict(post=binary, python=PYTHON, hugo=Path('/usr/local/bin/hugo'), node=Path('/usr/bin/node'),
                npm=Path('/usr/bin/npm').resolve(), wrangler=npm_root/'node_modules/wrangler/bin/wrangler.js',
                presentation=target/'site')
            write(target/'release-manifest.json', release.create(target, refs[name], deps, recovery_releases=[]))
        point(ROOT/name/'current', target)
    publish = ROOT/'publish/current'
    (ROOT/'publish/fonts').mkdir(exist_ok=True)
    run(PYTHON, publish/'platforms/deploy-configuration', args.configuration)
    import yaml
    font_spec=yaml.safe_load((ROOT/'publish/configuration/current/Print/fonts.yaml').read_text())
    template_root=ROOT/'templates/releases'/refs['templates']/'typst/narrative-book'
    for name, expected in font_spec['files'].items():
        source_font=template_root/name
        if digest(source_font)!=expected: raise ValueError('Canonical font fingerprint differs: '+name)
        target_font=ROOT/'publish/fonts'/name
        if target_font.exists() and digest(target_font)!=expected: raise ValueError('Preserving conflicting font: '+name)
        if not target_font.exists(): shutil.copy2(source_font,target_font)
    point(Path.home()/'.local/bin/publish-submit', publish/'platforms/publish-submit')
    ledger_entry=services/'scripts/publication-ledger.py'
    ledger_entry.chmod(0o755)
    point(Path.home()/'.local/bin/publication-ledger', ledger_entry)
    (STATE/'publish/incoming').mkdir(mode=0o700, parents=True, exist_ok=True)
    (STATE/'post'/'projection').mkdir(mode=0o700, parents=True, exist_ok=True)
    (STATE/'incoming').mkdir(mode=0o700, parents=True, exist_ok=True)
    (STATE/'workbench').mkdir(mode=0o700, parents=True, exist_ok=True)
    documentation=export(args.sources/'documentation-index',refs['documentation-index'],ROOT/'documentation-index/releases'/refs['documentation-index'])
    point(ROOT/'documentation-index/current',documentation)
    for command,module in (('documentation-index','nuc_cli.py'),('documentation-index-retrieve','retrieve_corpus.py')):
        entry=Path.home()/'.local/bin'/command
        wrapper='#!'+str(PYTHON)+'\nimport sys,runpy\nsys.path.insert(0,'+repr(str(documentation))+')\nrunpy.run_path('+repr(str(documentation/module))+',run_name="__main__")\n'
        with tempfile.NamedTemporaryFile('w',dir=entry.parent,delete=False) as stream:
            staged=Path(stream.name);stream.write(wrapper);stream.flush();os.fsync(stream.fileno())
        staged.chmod(0o755);staged.replace(entry)
    # Existing user services are the execution infrastructure; recovery timers stay retired.
    config_dir = Path.home()/'.config/autoscribe'; config_dir.mkdir(exist_ok=True)
    unit_dir = Path.home()/'.config/systemd/user'; unit_dir.mkdir(parents=True, exist_ok=True)
    unit = unit_dir/'biznet-workbench.service'
    if unit.exists() and (not ACTIVATE or 'Description=Local execution Workbench' not in unit.read_text()):
        raise ValueError('Preserving existing Workbench service; guarded managed activation required')
    unit.write_text('[Unit]\nDescription=Local execution Workbench\nAfter=network-online.target\n[Service]\n'+
        'WorkingDirectory='+str(agent)+'\nEnvironmentFile='+str(credentials_file)+'\n'+
        'Environment=AUTOSCRIBE_CONTROL_RELEASES='+str(ROOT/'control/releases')+'\n'+
        'Environment=AUTOSCRIBE_DEPLOYMENT='+str(deployment)+'\nEnvironment=PYTHONDONTWRITEBYTECODE=1\n'+
        'ExecStart='+str(PYTHON)+' -B '+str(agent/'workbench.py')+'\nUMask=0077\nNoNewPrivileges=yes\n'+
        'Restart=on-failure\nRestartSec=5\n[Install]\nWantedBy=default.target\n')
    clients={}
    client_names = ('biznet-client-common','autoscribe-client','post-client','publish-client','biznet-client','model-management-client')
    for name in client_names if args.client_python else ():
        client=export(args.sources/name,refs[name],ROOT/'clients/releases'/(name+'-'+refs[name]),generated_provenance=True)
        package=client/name.replace('-','_')
        provenance=package/'provenance.json'
        metadata=json.loads(provenance.read_bytes()) if provenance.exists() else {}
        import tomllib
        version=tomllib.loads((client/'pyproject.toml').read_text())['project']['version']
        metadata.update(source_repository='https://github.com/jallanxjallan/'+name,
            source_commit=refs[name],source_dirty=False,version=version,
            implementation='python',build_provenance='generated from committed source archive')
        write(provenance,metadata)
        run(args.client_python,'-m','pip','install',client)
        clients[name]=dict(commit=refs[name],version=version,artifact_files=files(client))
    if args.client_python:
        client_links = Path.home()/'.local/bin'
        for name in CLIENT_COMMANDS:
            target = args.client_python.parent/name
            with target.open('rb') as stream:
                shebang = stream.readline().decode().split()
            if not shebang or shebang[0] != '#!'+str(args.client_python) or not os.access(target, os.X_OK):
                raise ValueError('Client entry point has the wrong interpreter or mode: '+str(target))
            link = client_links/name
            if link.is_file() and not link.is_symlink():
                with link.open('rb') as stream:
                    current = stream.readline().decode().split()
                if current and current[0] == shebang[0] and os.access(link, os.X_OK):
                    continue
            point(link, target)
    servers=config_dir/'servers.json'
    if not servers.exists():
        write(servers,dict(schema='autoscribe.servers.v1',selected=args.server_id,legacy_job_server='biznet',
            servers={args.server_id:dict(label='Local',transport='local',workbench_url='http://127.0.0.1:8765'),
                     'biznet':dict(label='Biznet',transport='ssh',endpoint='biznet',availability='unavailable')},job_authorities={}))
    registry=json.loads(servers.read_bytes())
    if 'biznet' in registry['servers']:
        registry['servers']['biznet'].setdefault('commands',{})['/opt/autoscribe/documentation-index/current/server_launcher.py']=['/home/jeremy/.local/bin/documentation-index']
        write(servers,registry)
    for name in names:
        if git(args.sources/name, 'rev-parse', 'HEAD') != refs[name] or git(args.sources/name, 'status', '--porcelain'):
            raise ValueError('Source changed during installation: '+name)
    write(ROOT/'installation-manifest.json', dict(schema='autoscribe.installation.v1', server_id=args.server_id,
        revisions=refs, publishing_configuration=args.configuration, python=str(PYTHON),
        python_version=run(PYTHON, '--version'), base_python=str(base_python),
        client_python=str(args.client_python) if args.client_python else None, cargo=run(args.cargo, '--version'),
        workbench=str(agent), engine=str(engine), production_writes=False, clients=clients, fonts=font_spec['files'],
        recovery_timers_installed=False, bootstrap_source=refs['autoscribe-services']))
    print('Immutable server releases installed; production writes remain disabled. Start Workbench only after credentials are restored.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--activate', action='store_true', help='Activate new selections only after checking existing jobs are quiescent')
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--credentials-file', type=Path, help='Pre-provisioned Workbench credential environment file')
    parser.add_argument('--client-python', type=Path, help='Existing Python3.13Env/bin/python for client installation')
    parser.add_argument('--cargo', type=Path, required=True)
    parser.add_argument('--build-root', type=Path, required=True)
    parser.add_argument('--server-id', required=True)
    parser.add_argument('--configuration', required=True)
    args = parser.parse_args()
    args.build_root.mkdir(parents=True, exist_ok=True)
    ACTIVATE = args.activate
    bootstrap(args)
