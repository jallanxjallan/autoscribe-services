"""Run the pinned client's real parsers against isolated Worker output."""
from contextlib import contextmanager
from pathlib import Path
from subprocess import check_output
from unittest.mock import patch
import json
import sys

root = Path(sys.argv[1])
commit = check_output(
    ['/home/jeremy/Python3.13Env/bin/python', '/home/jeremy/.local/bin/git.py', '-C', str(root), 'rev-parse', 'HEAD'],
    text=True,
).strip()
assert commit == 'a6e0704a5c704a8b4f4bcce368cd8b1fd474b121'
assert check_output(
    ['/home/jeremy/Python3.13Env/bin/python', '/home/jeremy/.local/bin/git.py', '-C', str(root), 'rev-parse', 'HEAD^'],
    text=True,
).strip() == '7439cf9fb78cba2cec85f9b82cd54ce4aa389c60'
assert not check_output(
    ['/home/jeremy/Python3.13Env/bin/python', '/home/jeremy/.local/bin/git.py', '-C', str(root), 'status', '--porcelain'],
    text=True,
)
sys.path.insert(0, str(root))
sys.dont_write_bytecode = True
from autoscribe_client.dispatch_worker import Worker
from autoscribe_client.retrieve_writeback import validate_manifest
from autoscribe_client.worker_jobs import digest, encode, local_jobs, package
from autoscribe_client.worker_wire import records

fixture = json.load(sys.stdin)


class IsolatedResponseWire:
    @contextmanager
    def receive(self, route, request, *, limit=4 * 1024 * 1024):
        payload = fixture['payloads'][route][request.get('cursor', '')].encode()
        yield records((payload[i:i + 11] for i in range(0, len(payload), 11)), limit)


worker = Worker.__new__(Worker)
worker.wire = IsolatedResponseWire()
dispatch = fixture['job']
identity = fixture['identity']
dispatch_manifest = package(
    identity['project_id'], dispatch['manifest']['source_commit_sha'], dispatch['manifest']['plan'],
    dispatch['manifest']['files'], {},
)['manifest']
assert dispatch_manifest == dispatch['manifest'] and 'job_id' not in dispatch_manifest
# Exercise the production tag-to-job construction without writing any Git refs.
with patch('autoscribe_client.worker_jobs.reconstruct',
           return_value=(dict(manifest=dispatch_manifest, package_sha256=dispatch['package_sha256']),
                         [str(root / f'synthetic-{index}.md') for index in range(len(dispatch['slugs']))])):
    local, failed = local_jobs(
        root, identity['project_id'], identity['origin_id'], root, [root],
        {identity['job_id']: ('in-flight', dispatch_manifest['source_commit_sha'])},
    )
assert not failed
job = local[identity['job_id']]
discovery, = [row for row in worker.acceptances(identity['project_id'], identity['origin_id'], [identity['job_id']])
              if row['job_id'] == identity['job_id']]
collected, = worker.collect([{key: identity[key] for key in ('job_id', 'project_id', 'origin_id')}])
job['response'] = discovery['response']
assert collected['state'] == 'ready'
manifest = collected['response_manifest']
validate_manifest(job, manifest)
assert worker.fetch_response(identity, manifest) == fixture['bodies']
wrong = {key: value for key, value in manifest.items() if key != 'response_sha256'}
wrong['job_id'] = 'ffffffff-ffff-4fff-8fff-ffffffffffff'
assert wrong['job_id'] != identity['job_id']
try:
    validate_manifest(job, dict(wrong, response_sha256=digest(encode(wrong))))
except ValueError as error:
    assert 'in-flight tag' in str(error)
else:
    raise AssertionError('A checksummed response for a different tag was accepted')
assert job['manifest'] == dispatch['manifest']
print('Pinned client discovery, collection, tag-bound manifest and digest validation, and fetch readers passed.')
