from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import health_cache
import integrations
from pet import sample_vitals
from station import Station


class HealthCacheTests(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        self.data = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.dict(os.environ, {'FROSTBYTE_DATA_DIR': str(self.data)}))
        contexts.enter_context(patch.object(health_cache.time, 'time', return_value=1000))
        self.path = self.data / health_cache.CACHE_NAME
        self.vitals = dict(cpuPercent=5, memoryPercent=33.5, memoryTotal=12000, diskPercent=20,
                           diskTotal=200, diskFree=160, uptimeSeconds=900, token='secret hidden')

    def test_native_host_sample_round_trip(self):
        station = Station(SimpleNamespace(data_dir=self.data), {'exportMcpHealth': True})
        self.addCleanup(station.db.close)
        _, previous = sample_vitals(self.data, None)
        station.drive_sampler.read()
        time.sleep(0.2)
        vitals, _ = sample_vitals(self.data, previous)
        volumes = station.drive_sampler.read()
        station.sample(vitals, {}, 1000, volumes)
        result = health_cache.read_health()
        self.assertEqual(result['state'], 'ok')
        for field in ('cpuPercent', 'memoryPercent', 'memoryTotal', 'diskTotal', 'diskFree'):
            self.assertEqual(result[field], vitals[field])
        if os.name == 'nt':
            self.assertGreater(volumes['C:']['total'], 0)
            self.assertIn('D:', volumes)
        self.assertEqual({row['letter'] for row in result['drives']}, set(volumes))
        for row in result['drives']:
            native = volumes[row['letter']]
            for key in ('disk', 'total', 'free', 'readBps', 'writeBps'):
                self.assertEqual(row[key], native[key])

    def test_projection_filters_secrets_and_keeps_mapped_metrics(self):
        specs = {'Private service name': {'kind': 'tcp', 'port': 1234}}
        services = {'Private service name': {'ok': False, 'ms': 1, 'detail': 'secret hidden'}}
        incidents = {'Private service name': {'outageSeconds': 30, 'lastOutageSeconds': 12}}
        drives = {'D:': {'disk': 1, 'total': 1000, 'free': 800, 'readBps': 1024, 'writeBps': 0,
                         'token': 'secret hidden'}, 'X:': {'disk': 3}}
        payload = health_cache.snapshot(1000, self.vitals, drives, specs, services, incidents)
        health_cache.write_health(self.data, payload)
        raw = self.path.read_bytes()
        self.assertNotIn(b'secret hidden', raw)
        self.assertNotIn(b'Private service name', raw)
        self.assertNotIn(b'1234', raw)
        self.assertEqual(health_cache.read_health(), dict(
            state='ok', sampledAt=1000, cpuPercent=5.0, memoryPercent=33.5, memoryTotal=12000,
            diskTotal=200, diskFree=160, uptimeSeconds=900, backup=None, sync=None,
            drives=[dict(letter='D:', disk=1, total=1000, free=800, readBps=1024, writeBps=0)],
            services=[dict(id=1, kind='tcp', ok=False, maintenance=False, ms=1,
                           outageSeconds=30, lastOutageSeconds=12)]))

    def test_missing_stale_and_invalid_return_only_state(self):
        self.assertEqual(health_cache.read_health(), {'state': 'missing'})
        payload = health_cache.snapshot(909, self.vitals, {}, {}, {}, {})
        health_cache.write_health(self.data, payload)
        self.assertEqual(health_cache.read_health(), {'state': 'stale'})
        payload['sampledAt'] = 1001
        health_cache.write_health(self.data, payload)
        self.assertEqual(health_cache.read_health(), {'state': 'invalid'})
        for data in (b'{', b'\xff', b' ' * (health_cache.MAX_CACHE_BYTES + 1)):
            self.path.write_bytes(data)
            self.assertEqual(health_cache.read_health(), {'state': 'invalid'})

    def test_read_rejects_tampered_types_and_unrecognized_fields(self):
        payload = health_cache.snapshot(1000, self.vitals, {}, {'Home': {}}, {}, {})
        for overrides in (dict(secret='private'), dict(sync='private'), dict(cpuPercent=True),
                          dict(memoryPercent=float('nan')), dict(diskFree=-1),
                          dict(services=[dict(payload['services'][0], kind='private')]),
                          dict(services=[dict(payload['services'][0], id=True)]),
                          dict(services=[dict(payload['services'][0], maintenance=0)])):
            with self.subTest(overrides=overrides):
                self.path.write_text(json.dumps(dict(payload, **overrides)), encoding='utf-8')
                self.assertEqual(health_cache.read_health(), {'state': 'invalid'})

    def test_app_uptime_and_overflow_remain_unavailable(self):
        vitals = dict(self.vitals, uptimeSource='app')
        self.assertIsNone(health_cache.snapshot(1000, vitals, {}, {}, {}, {})['uptimeSeconds'])
        specs = {f'Probe {n}': {'kind': 'tcp'} for n in range(health_cache.MAX_SERVICES + 1)}
        station = Station(SimpleNamespace(data_dir=self.data), {'exportMcpHealth': True, 'services': specs})
        self.addCleanup(station.db.close)
        station.sample(vitals, {}, 1000, {})
        self.assertTrue(station.persist)
        self.assertEqual(health_cache.read_health(), {'state': 'missing'})

    def test_unmapped_drive_capacity_does_not_imply_io_metrics(self):
        drives = {'D:': {'disk': None, 'total': 1000, 'free': 800, 'readBps': 9, 'writeBps': 1}}
        payload = health_cache.snapshot(1000, self.vitals, drives, {}, {}, {})
        self.assertEqual(payload['drives'], [dict(letter='D:', disk=None, total=1000, free=800,
                                                 readBps=None, writeBps=None)])

    def test_read_and_write_ignore_symlink(self):
        original = self.data / 'original.json'
        original.write_text('leave alone', encoding='utf-8')
        try:
            self.path.symlink_to(original)
        except OSError:
            self.skipTest('Symlink creation is unavailable')
        self.assertEqual(health_cache.read_health(), {'state': 'invalid'})
        health_cache.write_health(self.data, health_cache.snapshot(1000, self.vitals, {}, {}, {}, {}))
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(original.read_text(encoding='utf-8'), 'leave alone')

    def test_failed_atomic_replacement_keeps_previous_snapshot(self):
        health_cache.write_health(self.data, health_cache.snapshot(999, self.vitals, {}, {}, {}, {}))
        with patch.object(Path, 'replace', side_effect=PermissionError):
            health_cache.write_health(self.data, health_cache.snapshot(1000, self.vitals, {}, {}, {}, {}))
        self.assertEqual(health_cache.read_health()['sampledAt'], 999)
        self.assertEqual(list(self.data.iterdir()), [self.path])

    def test_station_opt_in_only_writes_outside_database_lock(self):
        station = Station(SimpleNamespace(data_dir=self.data), {})
        self.addCleanup(station.db.close)
        station.sample(self.vitals, {}, 998, {})
        self.assertFalse(self.path.exists())
        station.cfg['exportMcpHealth'] = True
        real_write = health_cache.write_health

        def check_lock(root, payload):
            self.assertFalse(station.lock._is_owned())
            self.assertFalse(station.db.in_transaction)
            real_write(root, payload)

        with patch.object(health_cache, 'write_health', side_effect=check_lock) as write:
            station.sample(self.vitals, {}, 999, {})
            write.assert_called_once()
        self.assertEqual(health_cache.read_health()['sampledAt'], 999)

    def test_config_export_flag_must_be_boolean(self):
        path = self.data / 'home.json'
        path.write_text('{"exportMcpHealth": 1}', encoding='utf-8')
        with patch.dict(os.environ, {'FROSTBYTE_CONFIG': str(path)}), self.assertRaises(ValueError):
            integrations.config()
