import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from diagnostics import REPORT_LIFETIME
from pet import Pet, Recovery, cpu_load, mood_for


class PetTests(unittest.TestCase):
    def test_cpu_and_mood(self):
        self.assertIsNone(cpu_load(None, (100, 80)))
        self.assertEqual(cpu_load((100, 80), (200, 100)), 80)
        self.assertEqual(mood_for(80, 90), 'melting')
        self.assertEqual(mood_for(10, 85), 'hungry')
        self.assertEqual(mood_for(45, 10), 'busy')
        self.assertEqual(mood_for(10, 10), 'cozy')

    def test_recovery_requires_consecutive_samples(self):
        recovery = Recovery()
        for reading in (85, 60, 90):
            recovery.update(reading)
        self.assertFalse(recovery.resting)
        recovery.update(80)
        self.assertTrue(recovery.resting)
        for reading in (45, 41, 57, 30, 55):
            recovery.update(reading)
        self.assertTrue(recovery.resting)
        recovery.update(50)
        self.assertFalse(recovery.resting)
        self.assertIn('resumed', recovery.snapshot()['message'])

    def test_pet_state_includes_notes_and_pokes(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            self.assertTrue(pet.snapshot()['notes'])
            self.assertEqual(pet.poke(), 1)
            self.assertEqual(pet.snapshot()['pokes'], 1)

    def test_guest_uses_sample_data_and_ignores_owner_credentials(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            'TRIGGER_SECRET_KEY': 'owner-key', 'FROSTBYTE_DIAGNOSIS': '1',
            'FROSTBYTE_TRIGGER_DEMO': '1',
        }):
            data_dir = Path(directory)
            (data_dir / 'notes.json').write_text('[{"time":"now","text":"private diary"}]', encoding='utf-8')
            with patch('pet.sample_vitals', side_effect=AssertionError('Guest must not sample the VM')):
                pet = Pet(data_dir, guest=True)
            state = pet.snapshot()
            self.assertTrue(state['guest'])
            self.assertEqual(state['vitals']['uptimeSource'], 'sample')
            self.assertNotIn('private diary', str(state['notes']))
            self.assertFalse(pet.trigger.key)
            self.assertNotIn('diagnosis', pet.diagnostics())
            self.assertNotIn('trigger', pet.diagnostics())
            pet.start_demo()
            for _ in range(10):
                pet.advance_demo(pet.vitals)
            self.assertEqual([report['job'] for report in pet.latest_report()['reports']], [
                'Peak simulated CPU', 'Sample disk usage', 'Sample uptime',
            ])
            self.assertTrue(pet.trigger.work.empty())

    def test_demo_pauses_then_completes_the_same_three_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            self.assertEqual(pet.start_demo()['queued'], 3)
            for _ in range(2):
                pet.demo.advance(pet.vitals)
            paused = pet.snapshot()
            self.assertEqual(paused['demo']['status'], 'paused')
            self.assertEqual(paused['demo']['queued'], 3)
            self.assertEqual(paused['demo']['completed'], [])
            self.assertFalse(paused['recovery']['resting'])
            self.assertEqual(pet.start_demo(), paused['demo'])

            for _ in range(5):
                pet.demo.advance(pet.vitals)
            self.assertEqual(pet.snapshot()['demo']['status'], 'paused')
            pet.demo.advance(pet.vitals)
            self.assertEqual(pet.snapshot()['demo']['status'], 'running')
            self.assertEqual(pet.snapshot()['demo']['completed'][0]['result'], '94%')
            for _ in range(2):
                pet.demo.advance(pet.vitals)
            finished = pet.snapshot()['demo']
            self.assertEqual(finished['status'], 'finished')
            self.assertEqual(finished['queued'], 0)
            self.assertEqual(len(finished['completed']), 3)
            self.assertEqual(pet.start_demo()['completed'], [])

    def test_dashboard_records_demo_and_offers_the_report(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            pet.start_demo()
            for _ in range(10):
                pet.advance_demo(pet.vitals)
            state = pet.diagnostics()
            self.assertEqual([event['title'] for event in reversed(state['events'])], [
                'Three reports queued', 'Report worker paused', 'Report worker resumed', 'All three reports finished',
            ])
            self.assertTrue(all(event['source'] == 'demo' for event in state['events']))
            if pet.vitals['diskPercent'] < 90:
                self.assertTrue(state['reportAvailable'])
                self.assertEqual(len(pet.latest_report()['reports']), 3)

    def test_trigger_recap_survives_a_poll_error_and_appears_in_the_timeline(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            'TRIGGER_SECRET_KEY': 'test-key', 'FROSTBYTE_TRIGGER_DEMO': '1',
        }):
            pet = Pet(Path(directory))
            pet.start_demo()
            for _ in range(10):
                pet.advance_demo(pet.vitals)
            self.assertEqual(pet.diagnostics()['trigger']['status'], 'queued')

            responses = iter([
                {'id': 'run_example'},
                HTTPError('https://api.trigger.dev', 503, 'Unavailable', None, None),
                {'status': 'COMPLETED', 'output': {'summary': 'All three reports finished.'}},
            ])

            def request(*args, **kwargs):
                response = next(responses)
                if isinstance(response, HTTPError):
                    raise response
                if response.get('status') == 'COMPLETED':
                    pet.stop.set()
                return response

            with patch.object(pet.trigger, 'request', side_effect=request) as remote, \
                    patch.object(pet.stop, 'wait', return_value=False):
                pet.trigger.run_loop()

            submission, first_poll, second_poll = remote.call_args_list
            self.assertEqual(submission.args[0], '/api/v1/tasks/frostbyte-recovery-report/trigger')
            self.assertTrue(submission.args[1]['options']['idempotencyKey'])
            self.assertEqual(len(submission.args[1]['payload']['reports']), 3)
            self.assertEqual(first_poll.args, ('/api/v3/runs/run_example',))
            self.assertEqual(first_poll, second_poll)
            state = pet.diagnostics()
            self.assertEqual(state['trigger']['status'], 'completed')
            self.assertEqual(state['trigger']['runId'], 'run_example')
            self.assertEqual(state['events'][0]['source'], 'Trigger.dev')
            self.assertEqual(state['events'][0]['title'], 'Recovery recap completed')
            self.assertIn('All three reports finished.', state['events'][0]['detail'])

    def test_storage_recovery_only_removes_expired_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            pet.cache.save({'reports': []})
            expired = next(pet.cache.path.iterdir())
            old = time.time() - REPORT_LIFETIME - 60
            os.utime(expired, (old, old))
            unrelated = pet.cache.path / 'other.txt'
            unrelated.write_text('keep', encoding='utf-8')
            os.utime(unrelated, (old, old))
            # Add a fresh report without invoking the normal retention cleanup.
            fresh = pet.cache.path / ('recovery-' + 'f' * 32 + '.json')
            fresh.write_text('{"reports": []}', encoding='utf-8')
            pet.vitals['diskPercent'] = 95
            pet.check_storage()
            self.assertFalse(expired.exists())
            self.assertTrue(fresh.exists())
            self.assertEqual(unrelated.read_text(encoding='utf-8'), 'keep')
            self.assertTrue(any(event['title'] == 'Expired reports removed' for event in pet.diagnostics()['events']))

    def test_diagnosis_uses_a_distinct_state_and_requires_approval_for_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            'TRIGGER_SECRET_KEY': 'test-key', 'FROSTBYTE_DIAGNOSIS': '1',
        }):
            pet = Pet(Path(directory))
            pet.vitals['diskPercent'] = 93
            self.assertTrue(pet.cache.save({'reports': []}))
            expired = next(pet.cache.path.iterdir())
            old = time.time() - REPORT_LIFETIME - 60
            os.utime(expired, (old, old))
            self.assertTrue(pet.cache.save({'reports': []}))
            # Saving also purges old reports, so add an expired file after that.
            expired.write_text('{"reports": []}', encoding='utf-8')
            os.utime(expired, (old, old))
            self.assertEqual(len(pet.cache.reports()), 2)

            diagnosis, code = pet.start_diagnosis()
            self.assertEqual((diagnosis['status'], code), ('queued', 202))
            self.assertEqual(pet.start_diagnosis(), (diagnosis, code))
            self.assertEqual(pet.apply_diagnosis_cleanup('run_agent')[1], 409)

            def request(path, data=None):
                if data:
                    self.assertEqual(data['payload']['source'], 'diagnosis')
                    self.assertEqual(data['payload']['evidence']['expiredReportCount'], 1)
                    simulation = data['payload']['evidence']['simulation']
                    self.assertIn('lastCpuPercent', simulation)
                    self.assertNotIn('cpuPercent', simulation)
                    return {'id': 'run_agent'}
                pet.stop.set()
                return {'status': 'COMPLETED', 'output': {
                    'engine': 'ai', 'summary': 'Disk usage is high.', 'action': 'clean_expired_reports',
                }}

            with patch.object(pet.trigger, 'request', side_effect=request), \
                    patch.object(pet.stop, 'wait', return_value=False), patch('pet.top_cpu_processes', return_value=[]):
                pet.trigger.run_loop()

            state = pet.diagnostics()
            self.assertEqual(state['trigger']['status'], 'ready')
            self.assertEqual(state['diagnosis']['engine'], 'ai')
            self.assertEqual(state['diagnosis']['runId'], 'run_agent')
            self.assertTrue(expired.exists())
            self.assertEqual(pet.apply_diagnosis_cleanup('wrong-run')[1], 409)
            self.assertEqual(pet.apply_diagnosis_cleanup('run_agent')[1], 200)
            self.assertEqual(pet.apply_diagnosis_cleanup('run_agent')[1], 409)
            self.assertFalse(expired.exists())
            self.assertEqual(len(pet.cache.reports()), 1)

    def test_diary_failure_writes_a_fallback_note_and_records_it(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            settings = {'FROSTBYTE_LLM_BASE_URL': 'https://example.invalid', 'FROSTBYTE_LLM_MODEL': 'test'}
            with patch.dict(os.environ, settings), patch('pet.urlopen', side_effect=OSError), \
                    patch.object(pet.stop, 'wait', side_effect=[False, True]):
                pet.note_loop(1)
            state = pet.diagnostics()
            self.assertEqual(state['diarySource'], 'fallback')
            self.assertEqual(state['events'][0]['title'], 'Built-in note used')
            self.assertTrue(pet.notes_path.exists())
