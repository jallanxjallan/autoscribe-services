#!/opt/autoscribe/.venv/bin/python
"""Stage the execution-only release from the committed server source."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

source = Path(__file__).resolve().parent
server, extensions, services = sys.argv[1:]
if not all(re.fullmatch('[0-9a-f]{40}', value) for value in (server, extensions, services)):
    raise SystemExit('Expected three full source revisions')
base = Path('/opt/autoscribe/services/releases/qualified-b6017be9d5ea-pipeline-1b76a0a15acd')
release = base.parent / f'qualified-{server[:12]}-pipeline-{extensions[:12]}'
application = release / 'production/app'
if release.exists():
    raise SystemExit('Release already exists')
application.mkdir(parents=True)
shutil.copytree(source / 'app/asc', application / 'asc')
(application / 'bin').mkdir()
shutil.copy2(source / 'app/bin/asc', application / 'bin/asc')
common = application / 'biznet_common'
common.mkdir()
for name in ('__init__.py', 'deployment.py', 'llm.py', 'redis.py'):
    shutil.copy2(base / 'production/app/biznet_common' / name, common / name)

registry = json.loads((base / 'extensions/registry.json').read_text())
scripts = release / 'extensions/scripts'
scripts.mkdir(parents=True)
for name in {Path(path).name for path in registry.values()}:
    shutil.copy2(base / 'extensions/scripts' / name, scripts / name)
registry = {name: str(scripts / Path(path).name) for name, path in registry.items()}
(release / 'extensions/registry.json').write_text(json.dumps(registry, sort_keys=True)+'\n')

def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

previous = json.loads((base / 'manifest.json').read_text())
manifest = dict(schema=previous['schema'], release_id=release.name, status='staged',
    revisions=dict(autoscribe=server, extensions=extensions, services=services,
                   common=previous['revisions']['common']),
    rollout=dict(base=base.name, work_order='AUTOSCRIBE-PIPELINE-002'),
    model_catalogue=previous['model_catalogue'],
    protocols=dict(component='raw', runtime='asc.snapshot.v1', step_result='raw'),
    production_worker=dict(source_commit=server, executable=str(application/'bin/asc')),
    script_dependencies=[dict(component=name, packaged_path=str(Path(path).relative_to(release)),
                              sha256=checksum(Path(path))) for name,path in registry.items()],
    files={str(p.relative_to(release)):checksum(p) for p in release.rglob('*') if p.is_file()})
(release / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n')
print(release)
