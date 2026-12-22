import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_diary_failure_writes_a_fallback_note_and_records_it(self):
        with tempfile.TemporaryDirectory() as directory:
            pet = Pet(Path(directory))
            settings = {'FROSTBYTE_LLM_BASE_URL': 'https://example.invalid', 'FROSTBYTE_LLM_MODEL': 'test'}
            with patch.dict(os.environ, settings), patch('llm.urlopen', side_effect=OSError), \
                    patch.object(pet.stop, 'wait', side_effect=[False, True]):
                pet.note_loop(1)
            state = pet.diagnostics()
            self.assertEqual(state['diarySource'], 'fallback')
            self.assertEqual(state['events'][0]['title'], 'Built-in note used')
            self.assertTrue(pet.notes_path.exists())
