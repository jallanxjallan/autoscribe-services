#!/opt/autoscribe/.venv/bin/python
"""Install a matched, versioned worker overlay from the server and extension releases."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import sys

source = Path(__file__).resolve().parent
server, extensions, services = sys.argv[1:]
if not all(re.fullmatch('[0-9a-f]{40}', value) for value in (server, extensions, services)):
    raise SystemExit('Expected three full source revisions')
base = Path('/opt/autoscribe/services/releases/qualified-d63157318380-plan-promotion')
release = base.parent / f'qualified-{server[:12]}-pipeline-{extensions[:12]}'
shutil.copytree(base, release, symlinks=True)
manifest = json.loads((release / 'manifest.json').read_text().replace(str(base), str(release)))
manifest['release_id'] = release.name
manifest['revisions'].update(autoscribe=server, extensions=extensions, services=services)
manifest['production_worker']['source_commit'] = server
manifest['protocols'].update(component='raw', runtime='asc.snapshot.v1', step_result='raw')
manifest['capability_bindings'].pop('control', None)
manifest['capability_bindings']['extensions'] = str(release / 'extensions')
manifest['status'] = 'installed-accessibility-only'
manifest['rollout'] = {'base':base.name,'work_order':'AUTOSCRIBE-PIPELINE-001'}
for name, revision in [('autoscribe',server),('extensions',extensions)]:
    info = manifest['source_provenance'][name]
    info.pop('archive_sha256', None)
    info['commit'] = revision
for folder in ('app','production/app'):
    for file in (source / 'app').glob('*/*'):
        if file.is_file():
            shutil.copyfile(file, release / folder / file.relative_to(source / 'app'))
registry = release / 'extensions/registry.json'
registry.write_text(registry.read_text().replace(str(base),str(release)))
def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
manifest['script_dependencies'] = [
    dict(component=name, packaged_path=str(Path(path).relative_to(release)))
    for name, path in json.loads(registry.read_text()).items()]
for entry in manifest['script_dependencies']:
    target = release / entry['packaged_path']
    shutil.copyfile(source / 'scripts' / target.name, target)
    target.chmod(0o755)
    entry['sha256'] = checksum(target)
manifest['files'] = {str(p.relative_to(release.parent)):checksum(p)
                     for p in release.rglob('*') if p.is_file() and p != release / 'manifest.json'}
(release / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n')
print(release)
