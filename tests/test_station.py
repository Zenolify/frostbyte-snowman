import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import host_metrics
import integrations as io
from pet import Pet
from station import Station


class HomeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pet = Pet(Path(folder.name))
        self.spec = {'port': 8096, 'kind': 'jellyfin', 'container': 'player', 'policy': 'auto'}
        self.s = Station(self.pet, {'services': {'TV': self.spec}})
        self.addCleanup(self.s.db.close)
        self.now = int(time.time())

    def sample(self, ok=False, offset=0):
        self.s.sample(dict(self.pet.vitals, cpuPercent=25, memoryPercent=25, diskPercent=10),
                      {'TV': dict(ok=ok, detail='probe', ms=9, activity={})}, self.now + offset)

    def test_native(self):
        self.assertIsNotNone(host_metrics.network())
        self.assertGreater(host_metrics.memory()[1], 0)
        self.assertIsNotNone(self.pet.previous_cpu)

    def test_optional_api_failure_is_not_downtime(self):
        with patch.dict(os.environ, JELLYFIN_API_KEY='test'), patch.object(io, 'request', side_effect=[b'Healthy', OSError()]):
            item = io.check(self.spec)
            self.assertTrue(item['ok'])
            self.assertIn('unavailable', item['detail'])

    def test_policy_and_history(self):
        self.sample()
        self.sample()
        self.assertFalse(self.s.eligible('TV', self.now, True))
        self.sample()
        self.spec['policy'] = 'observe'
        self.assertFalse(self.s.eligible('TV', self.now, True))
        self.spec['policy'] = 'approve'
        self.assertFalse(self.s.eligible('TV', self.now, False))
        self.assertTrue(self.s.eligible('TV', self.now, True))
        self.sample(True)
        self.assertTrue(self.s.incidents['TV']['since'])
        self.sample(True)
        self.assertFalse(self.s.incidents['TV']['since'])
        self.assertEqual(self.s.history(1)['availability']['TV']['percent'], 40)
        with self.assertRaises(ValueError):
            self.s.history(2)

    def test_recovery_bounded_and_verified(self):
        for _ in range(3):
            self.sample()
        with patch.object(io, 'inspect', return_value=('exited', 'summary')), patch.object(io, 'docker') as docker, \
                patch.object(io, 'check', return_value={'ok': False}):
            self.s.recover('TV')
            docker.assert_called_once_with('start', 'player')
            with self.assertRaises(ValueError):
                self.s.recover('TV')
            self.s.incidents['TV']['until'] = 0
            self.s.recover('TV')
            self.s.incidents['TV']['until'] = 0
            self.assertFalse(self.s.eligible('TV', self.now, True))
            self.assertEqual(self.s.progress['rescues'], 0)
            self.sample(True)
            self.sample(True)
            self.assertEqual(self.s.progress['rescues'], 1)

    def test_automatic_recovery_never_restarts_running_container(self):
        for _ in range(3):
            self.sample()
        with patch.object(io, 'inspect', return_value=('running', 'summary')), patch.object(io, 'docker') as docker:
            self.s.recover('TV')
            docker.assert_not_called()
            self.assertTrue(self.s.eligible('TV', self.now, True))

    def test_retention_and_rewards(self):
        self.sample(True, -31 * 86400)
        self.sample(True, -60)
        self.sample(True)
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM samples').fetchone()[0], 2)
        self.assertEqual(self.s.progress['xp'], 1)
        with self.assertRaises(ValueError):
            self.s.configure({'hat': 'crown'})
        self.s.configure({'theme': 'summer'})
        self.assertEqual(self.s.read('settings', {})['theme'], 'summer')

    def test_tinsel_and_immich_metrics(self):
        with patch.object(io, 'request', return_value=b'{"status":"ok","spotifyConfigured":false}'):
            result = io.check({'port': 3000, 'kind': 'tinsel'})
            self.assertTrue(result['ok'])
            self.assertFalse(result['activity']['spotifyConfigured'])
        replies = [b'{"res":"pong"}', b'{"photos":12,"videos":1,"usage":12345}', OSError()]
        with patch.dict(os.environ, IMMICH_API_KEY='test'), patch.object(io, 'request', side_effect=replies):
            result = io.check({'port': 2283, 'kind': 'immich', 'jobsPath': '/api/jobs'})
            self.assertTrue(result['ok'])
            self.assertEqual(result['activity']['assets'], 13)
            self.assertTrue(result['activity']['jobsUnavailable'])

    def test_maintenance_cancels_pending_action(self):
        for _ in range(3):
            self.sample()
        with patch.object(io, 'inspect', return_value=('exited', 'summary')), patch.object(io, 'docker') as docker, \
                patch.object(io, 'check', return_value={'ok': False, 'maintenance': True}):
            self.s.recover('TV')
            docker.assert_not_called()

    def test_observe_only_reviews_once_without_changes(self):
        self.spec['policy'] = 'observe'
        for _ in range(3):
            self.sample()
        with patch.object(io, 'inspect', return_value=('running', '0 errors')) as inspect, \
                patch.object(io, 'docker') as docker:
            self.s.review('TV')
            self.s.review('TV')
            inspect.assert_called_once_with('player')
            docker.assert_not_called()
        self.assertEqual(self.s.snapshot()['events'][0][2], 'Container running')

    def test_report_falls_back_when_ollama_is_offline(self):
        self.sample(True)
        self.s.model = 'example'
        with patch.object(io, 'explain', side_effect=OSError):
            self.assertIn('100.0%', self.s.report('How is the server?'))

    def test_fresh_probes_required_after_restart(self):
        for _ in range(3):
            self.sample()
        other = Station(self.pet, self.s.cfg)
        self.addCleanup(other.db.close)
        other.sample(self.pet.vitals, self.s.services, self.now)
        self.assertFalse(other.eligible('TV', self.now, False))
