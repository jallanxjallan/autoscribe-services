from pathlib import Path
import importlib.util
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('publication_ledger',Path(__file__).with_name('publication-ledger.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class PublicationLedger(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.states={};self.versions={'server:release':1}
        self.ledger=module.Ledger(Path(self.temp.name)/'ledger.sqlite',lambda app:self.versions,
            lambda bound:self.states.get(bound.get('job_id'), 'manual' if bound['kind']=='manual' else 'absent'))
        self.ledger.initialize()
        self.entry=dict(source='vault::pub_BOOK',destination='review:interior',inputs={'Book.md':10,'Chapter.md':20})
        self.bound=dict(kind='publish',job_id='book-'+'a'*32,package_sha256='b'*64)
    def call(self,operation,entry=None,app='publish',**extra):
        return self.ledger.request(dict(operation=operation,application=app,entries=[entry or self.entry],**extra))
    def accepted(self):
        claim=self.call('begin',binding=dict(kind='preparing'))
        self.call('bind',token=claim['token'],binding=self.bound)
        return claim
    def test_completed_timestamp_vector_and_dependency_changes(self):
        self.assertTrue(self.call('check')['entries'][0]['send']);self.accepted()
        self.states[self.bound['job_id']]='completed'
        self.assertFalse(self.call('check')['entries'][0]['send'])
        changed={**self.entry,'inputs':{'Book.md':10,'Chapter.md':21}}
        self.assertTrue(self.call('check',changed)['entries'][0]['send'])
        older={**self.entry,'inputs':{'Book.md':9,'Chapter.md':20}}
        self.assertTrue(self.call('check',older)['entries'][0]['send'])
        deleted={**self.entry,'inputs':{'Book.md':10}}
        self.assertTrue(self.call('check',deleted)['entries'][0]['send'])
        self.versions['server:release']=2
        self.assertTrue(self.call('check')['entries'][0]['send'])
    def test_pending_claim_excludes_concurrent_submission_and_preserves_original(self):
        first=self.accepted();second=self.call('begin',binding=dict(kind='preparing'))
        self.assertFalse(second['claimed']);self.assertEqual(first['token'],second['entries'][0]['token'])
        changed={**self.entry,'inputs':{'Book.md':100}}
        self.assertFalse(self.call('check',changed)['entries'][0]['send'])
        self.states[self.bound['job_id']]='pending'
        with self.assertRaisesRegex(ValueError,'preserved'):self.call('reset',token=first['token'])
    def test_failure_retries_and_modes_are_independent(self):
        self.accepted();self.states[self.bound['job_id']]='failed'
        self.assertTrue(self.call('check')['entries'][0]['send'])
        final={**self.entry,'destination':'final:interior'}
        self.assertTrue(self.call('check',final)['entries'][0]['send'])
    def test_completed_survives_output_removal_and_restart(self):
        self.accepted();self.states[self.bound['job_id']]='completed';self.call('check')
        self.states.clear()
        self.assertFalse(self.call('check')['entries'][0]['send'])
    def test_manual_exports_need_confirmation_and_retain_new_edits(self):
        entry={**self.entry,'destination':'substack'}
        claim=self.call('begin',entry,app='post',binding=dict(kind='manual'))
        self.call('prepared',entry,app='post',token=claim['token'])
        self.assertEqual(self.call('check',entry,app='post')['entries'][0]['state'],'prepared')
        changed={**entry,'inputs':{'Book.md':11}}
        with self.assertRaisesRegex(ValueError,'timestamps'):self.call('confirm',changed,app='post',token=claim['token'])
        self.call('confirm',entry,app='post',token=claim['token'])
        self.assertFalse(self.call('check',entry,app='post')['entries'][0]['send'])
        self.assertTrue(self.call('check',changed,app='post')['entries'][0]['send'])
    def test_batch_claim_is_all_or_nothing(self):
        self.accepted()
        entry={**self.entry,'source':'vault::other'}
        result=self.ledger.request(dict(application='publish',operation='begin',entries=[entry,self.entry],binding=dict(kind='preparing')))
        self.assertFalse(result['claimed']);self.assertEqual(self.call('check',entry)['entries'][0]['state'],'new')
    def test_uploaded_handoff_is_idempotent_and_does_not_consume_new_source_edits(self):
        entry={**self.entry,'destination':'substack'}
        claim=self.call('begin',entry,app='post',binding=dict(kind='manual'))
        self.call('prepared',entry,app='post',token=claim['token'])
        self.versions['server:release']=2
        first=self.call('uploaded',entry,app='post',token=claim['token'])
        self.assertEqual(first['entries'][0]['state'],'uploaded')
        self.call('uploaded',entry,app='post',token=claim['token'])
        self.versions['server:release']=1
        self.assertFalse(self.call('check',entry,app='post')['entries'][0]['send'])
        changed={**entry,'inputs':{'Book.md':11}}
        self.assertTrue(self.call('check',changed,app='post')['entries'][0]['send'])
        with self.assertRaisesRegex(ValueError,'timestamps'):
            self.call('uploaded',changed,app='post',token=claim['token'])

    def test_uploaded_changes_only_the_selected_entry_even_with_a_shared_token(self):
        first={**self.entry,'destination':'substack'}
        second={**self.entry,'destination':'facebook'}
        claim=self.ledger.request(dict(application='post',operation='begin',entries=[first,second],binding=dict(kind='manual')))
        for entry in [first,second]:self.call('prepared',entry,app='post',token=claim['token'])
        self.call('uploaded',first,app='post',token=claim['token'])
        self.assertEqual(self.call('check',second,app='post')['entries'][0]['state'],'prepared')

    def test_changed_template_release_rejects_claim_without_transport(self):
        with self.assertRaisesRegex(ValueError,'Templates release changed'):
            self.call('begin',binding=dict(kind='preparing'),templates_root='/obsolete/templates')
        self.assertEqual(self.call('check')['entries'][0]['state'],'new')
    def test_job_probe_requires_verified_completion(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        bound=dict(kind='post',job_id='a'*32,source_sha256='b'*64)
        import json
        receipt=dict(bound,state='completed',accepted=True)
        with patch.object(module.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(receipt))):
            self.assertEqual(module.job_state(bound),'pending')
            receipt['public_verified_at']='verified'
        with patch.object(module.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(receipt))):
            self.assertEqual(module.job_state(bound),'completed')

if __name__=='__main__':unittest.main()
