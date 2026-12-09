from pathlib import Path
import hashlib,json,tempfile,unittest
import release_policy as policy

class ReleaseSafety(unittest.TestCase):
 def test_active_verified_rollback_dependency_and_unknown_survive(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'releases';root.mkdir();dependency=Path(temporary)/'deps'/'releases';dependency.mkdir(parents=True)
   def release(parent,name,extra=None):
    p=parent/name;p.mkdir();(p/'engine').write_bytes(b'engine');value={'files':{'engine':hashlib.sha256(b'engine').hexdigest()}}
    if extra:value.update(extra)
    (p/'manifest.json').write_text(json.dumps(value));return p
   old=release(root,'1'*40);active=release(root,'2'*40);pinned=release(dependency,'3'*40);unused=release(dependency,'4'*40)
   (active/'manifest.json').write_text(json.dumps({'files':{'engine':hashlib.sha256(b'engine').hexdigest()},'dependencies':[str(pinned)]}))
   (root.parent/'current').symlink_to(active);(root/'research-corpus').mkdir()
   paths,reasons=policy.plan(dependency,roots=(root,dependency))
   self.assertIn(unused,paths);self.assertNotIn(pinned,paths)
   paths,reasons=policy.plan(root,roots=(root,dependency))
   self.assertNotIn(active,paths);self.assertNotIn(old,paths);self.assertNotIn(root/'research-corpus',paths)
 def test_tampered_release_is_not_accepted_as_verified_rollback(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary);(root/'engine').write_bytes(b'changed');(root/'manifest.json').write_text(json.dumps({'files':{'engine':'0'*64}}))
   self.assertFalse(policy.verified(root))
 def test_arbitrary_root_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'Unrecognized'):policy.plan(Path('/tmp'))
if __name__=='__main__':unittest.main()
