from pathlib import Path
import hashlib,json,tempfile,unittest,sqlite3
from unittest.mock import patch
import release_policy as policy

class ReleaseSafety(unittest.TestCase):
 def test_active_verified_rollback_dependency_and_unknown_survive(self):
  units=patch.object(policy,'transient_unit_references',return_value=[]);units.start();self.addCleanup(units.stop)
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'releases';root.mkdir();dependency=Path(temporary)/'deps'/'releases';dependency.mkdir(parents=True)
   def release(parent,name,extra=None):
    p=parent/name;p.mkdir();(p/'engine').write_bytes(b'engine');value={'files':{'engine':hashlib.sha256(b'engine').hexdigest()}}
    if extra:value.update(extra)
    (p/'manifest.json').write_text(json.dumps(value));return p
   old=release(root,'1'*40);active=release(root,'2'*40);pinned=release(dependency,'3'*40);unused=release(dependency,'4'*40)
   (active/'manifest.json').write_text(json.dumps({'files':{'engine':hashlib.sha256(b'engine').hexdigest()},'dependencies':[str(pinned)]}))
   (active/'runtime.py').write_text('ROOT='+repr(str(pinned))+'\n')
   (root.parent/'current').symlink_to(active);(root/'research-corpus').mkdir()
   paths,reasons=policy.plan(dependency,roots=(root,dependency))
   self.assertIn(unused,paths);self.assertNotIn(pinned,paths)
   paths,reasons=policy.plan(root,roots=(root,dependency))
   self.assertNotIn(active,paths);self.assertNotIn(old,paths);self.assertNotIn(root/'research-corpus',paths)
 def test_relative_release_identity_and_code_paths_are_dependencies(self):
  with tempfile.TemporaryDirectory() as work:
   root=Path(work)/'releases';root.mkdir();active=root/('a'*40);active.mkdir();pinned=root/('b'*40);pinned.mkdir()
   (active/'manifest.json').write_text(json.dumps({'runtime_release':pinned.name}))
   keep,reasons=policy.closure({active},{},roots=(root,))
   self.assertIn(pinned,keep)
   (active/'manifest.json').unlink();(active/'runtime.py').write_text('RUNTIME = '+repr(str(pinned))+'\n')
   keep,reasons=policy.closure({active},{},roots=(root,))
   self.assertIn(pinned,keep)
 def test_tampered_release_is_not_accepted_as_verified_rollback(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary);(root/'engine').write_bytes(b'changed');(root/'manifest.json').write_text(json.dumps({'files':{'engine':'0'*64}}))
   self.assertFalse(policy.verified(root))
 def test_arbitrary_root_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'Unrecognized'):policy.plan(Path('/tmp'))
class JobPins(unittest.TestCase):
 def test_recoverable_job_pins_its_accepting_release_and_resources(self):
  with tempfile.TemporaryDirectory() as work:
   root=Path(work);job=root/'dispatch';job.mkdir()
   selected='/opt/autoscribe/services/releases/qualified-'+'a'*12+'-'+'b'*20
   (job/'execution-release.json').write_text(json.dumps({'executable':selected+'/app/bin/asc','environment':['EXTENSIONS_ROOT=/opt/autoscribe/extensions/releases/'+'c'*40]}))
   refs=list(policy.job_references(root,root/'missing.sqlite'))
   self.assertIn(selected+'/app/bin/asc',refs)
   self.assertIn('/opt/autoscribe/extensions/releases/'+'c'*40,refs)
 def test_missing_accepted_job_binding_blocks_pruning(self):
  with tempfile.TemporaryDirectory() as work:
   root=Path(work);db=root/'ledger.sqlite'
   with sqlite3.connect(db) as c:
    c.execute('create table ssh_jobs(dispatch_id text,state text)');c.execute("insert into ssh_jobs values('accepted','running')")
   with self.assertRaisesRegex(ValueError,'defer pruning'):list(policy.job_references(root,db))
if __name__=='__main__':unittest.main()

class DurableFailures(unittest.TestCase):
 def test_failed_owner_read_defers_pruning(self):
  from types import SimpleNamespace
  with patch.object(policy.os,'geteuid',return_value=0),patch.object(policy.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='',stderr='private diagnostic')):
   with self.assertRaisesRegex(ValueError,'defer pruning'):list(policy.durable_references())
 def test_timeout_defers_without_removal(self):
  import subprocess
  with patch.object(policy,'plan',side_effect=subprocess.TimeoutExpired('durable read',180)),patch.object(policy,'remove_release') as remove,patch('sys.argv',['release_policy.py','--root','/opt/agents/releases','--apply']),patch('builtins.print') as output:
   policy.main();remove.assert_not_called();self.assertIn('release_pruning_deferred',output.call_args.args[0])
