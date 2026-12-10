import tempfile
import unittest
from pathlib import Path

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
