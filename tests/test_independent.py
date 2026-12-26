"""Independent regression tests for local monitoring and Windows disk telemetry."""
import ctypes
import json
import struct
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import checks
import drives
import integrations
from station import Station


class DiskTests(unittest.TestCase):
    def test_windows_mapping_tracks_disk_numbers_and_invalidates_disappearing_d(self):
        usage = {
            'C:': SimpleNamespace(total=256_000, free=56_000),
            'D:': SimpleNamespace(total=1_000_000, free=800_000),
        }

        def capacity(letter):
            if letter not in usage:
                raise OSError("missing volume")
            return usage[letter]

        sampler = drives.Drives(sensors=True)
        with (
            patch.object(drives.sys, 'platform', 'win32'),
            patch.object(drives, 'capacity', side_effect=capacity),
            patch.object(drives, 'disk_number', side_effect={'C:': 9, 'D:': 2}.__getitem__),
            patch.object(drives, 'health', side_effect=PermissionError),
            patch.object(drives.time, 'monotonic', side_effect=[10, 20, 30, 40, 50]),
            patch.object(drives, 'physical_bytes', side_effect=[
                {0: (9000, 9000), 2: (500, 900), 9: (90, 40)},
                {0: (9900, 9900), 2: (1100, 1800), 9: (100, 60)},
                {2: (1400, 3000), 9: (160, 110)},
                {2: (1600, 3200), 9: (1, 2)},
                {2: (1700, 3400), 9: (21, 42)},
            ]),
        ):
            first = sampler.read()
            self.assertIsNone(first['C:']['readBps'])
            self.assertIsNone(first['D:']['temperatureC'])
            self.assertIsNone(first['D:']['failurePredicted'])
            second = sampler.read()
            self.assertEqual((second['C:']['total'], second['D:']['free']), (256_000, 800_000))
            self.assertEqual((second['C:']['disk'], second['D:']['disk']), (9, 2))
            self.assertEqual((second['C:']['readBps'], second['C:']['writeBps']), (1, 2))
            self.assertEqual((second['D:']['readBps'], second['D:']['writeBps']), (60, 90))
            d_volume = usage.pop('D:')
            missing = sampler.read()
            self.assertTrue(all(value is None for value in missing['D:'].values()))
            self.assertEqual(missing['C:']['readBps'], 6)
            usage['D:'] = d_volume
            reset = sampler.read()
            self.assertIsNone(reset['D:']['readBps'])
            self.assertIsNone(reset['C:']['readBps'])
            recovered = sampler.read()
            self.assertEqual((recovered['C:']['readBps'], recovered['D:']['readBps']), (2, 10))

    def test_native_volume_mapping_rejects_spanned_volumes(self):
        handle = ctypes.c_void_p(17)
        kernel = Mock()

        def ioctl(received_handle, code, _query, _size, output, output_size, returned, _overlap):
            self.assertEqual(received_handle.value, 17)
            self.assertEqual(code, 0x560000)
            volume = ctypes.cast(output, ctypes.POINTER(drives.Volume)).contents
            volume.count = ioctl.count
            volume.extent.disk = 6
            ctypes.cast(returned, ctypes.POINTER(ctypes.c_uint32)).contents.value = output_size
            return 1

        kernel.DeviceIoControl.side_effect = ioctl
        with (
            patch.object(drives.c, 'windll', Mock(kernel32=kernel), create=True),
            patch.object(drives, 'open_device', return_value=handle),
        ):
            ioctl.count = 1
            self.assertEqual(drives.disk_number('C:'), 6)
            ioctl.count = 2
            self.assertIsNone(drives.disk_number('C:'))
        self.assertEqual(kernel.CloseHandle.call_count, 2)

    def test_native_temperature_filters_malformed_and_unsupported_descriptors(self):
        descriptor = bytearray(40)
        struct.pack_into('<IIhhH', descriptor, 0, 40, 40, 90, 75, 1)
        struct.pack_into('<Hh', descriptor, 24, 0, 36)
        self.assertEqual(drives.temperature(descriptor), 36)
        self.assertIsNone(drives.temperature(descriptor[:25]))
        struct.pack_into('<h', descriptor, 26, -32768)
        self.assertIsNone(drives.temperature(descriptor))


class CheckTests(unittest.TestCase):
    def test_content_is_bounded_and_only_a_sanitized_result_is_returned(self):
        marker = 'readiness-token'

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                bodies = {
                    '/match': (200, b'private response readiness-token'),
                    '/beyond-limit': (200, b'x' * 65536 + b'readiness-token'),
                    '/redirect': (302, b'readiness-token'),
                }
                code, body = bodies[self.path]
                self.send_response(code)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                spec = {'kind': 'http', 'port': server.server_port, 'contains': marker, 'status': 200}
                matched = integrations.check({**spec, 'path': '/match'})
                self.assertTrue(matched['ok'])
                self.assertNotIn('private response', json.dumps(matched))
                self.assertNotIn(marker, json.dumps(matched))
                self.assertFalse(integrations.check({**spec, 'path': '/beyond-limit'})['ok'])
                self.assertFalse(integrations.check({**spec, 'path': '/redirect'})['ok'])
            finally:
                server.shutdown()
                thread.join()

    def test_tcp_checks_only_local_reachability(self):
        spec = {'kind': 'tcp', 'port': 9000}
        with patch.object(integrations.socket, 'create_connection') as connect:
            self.assertTrue(integrations.check(spec)['ok'])
            connect.assert_called_once_with(('127.0.0.1', 9000), timeout=3)
            connect.side_effect = ConnectionRefusedError('sensitive service info')
            result = integrations.check(spec)
            self.assertFalse(result['ok'])
            self.assertNotIn('sensitive', json.dumps(result))

    def test_heartbeat_missing_stale_and_invalid_files_are_distinct_and_sanitized(self):
        spec = {'kind': 'heartbeat', 'file': 'job.json', 'maxAgeSeconds': 15}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status = root / 'status'
            status.mkdir()
            heartbeat = status / 'job.json'
            with patch.dict(checks.os.environ, {'FROSTBYTE_DATA_DIR': directory}):
                checks.validate(spec)
                self.assertEqual(integrations.check(spec)['detail'], 'Heartbeat missing')
                with patch.object(checks.time, 'time', return_value=1000):
                    heartbeat.write_text('{"updated":985,"secret":"private-job-name"}')
                    result = integrations.check(spec)
                    self.assertTrue(result['ok'])
                    self.assertEqual(result['activity'], {'ageSeconds': 15})
                    self.assertNotIn('private-job-name', json.dumps(result))
                    heartbeat.write_text('{"updated":984}')
                    self.assertEqual(integrations.check(spec)['detail'], 'Heartbeat stale')
                    for payload in ('{"updated":1001}', '{"updated":true}', 'null', 'x' * 4097):
                        with self.subTest(payload=payload[:24]):
                            heartbeat.write_text(payload)
                            self.assertEqual(integrations.check(spec)['detail'], 'Heartbeat invalid')
                with self.assertRaises(ValueError):
                    checks.validate({**spec, 'file': '../sensitive.json'})
                with self.assertRaises(ValueError):
                    checks.validate({**spec, 'container': 'job', 'policy': 'auto'})

    def test_midnight_maintenance_boundary_suppresses_probe(self):
        spec = {'kind': 'tcp', 'port': 9001, 'maintenance': '23:45-01:15'}
        checks.validate(spec)
        with patch.object(integrations.socket, 'create_connection') as connect:
            for hour, minute in ((23, 45), (0, 0), (1, 14)):
                stamp = time.mktime((2025, 1, 15, hour, minute, 0, 0, 0, -1))
                with patch.object(checks.time, 'time', return_value=stamp):
                    result = integrations.check(spec)
                self.assertTrue(result['maintenance'])
                self.assertIsNone(result['ok'])
            connect.assert_not_called()
            end = time.mktime((2025, 1, 15, 1, 15, 0, 0, 0, -1))
            with patch.object(checks.time, 'time', return_value=end):
                self.assertTrue(integrations.check(spec)['ok'])
            connect.assert_called_once()


class StationMaintenanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.start = int(time.mktime((2025, 1, 15, 4, 0, 0, 0, 0, -1)))
        self.spec = {'kind': 'tcp', 'port': 9000, 'maintenance': '04:00-04:01',
                     'container': 'test-service', 'policy': 'auto'}
        self.station = Station(SimpleNamespace(data_dir=Path(directory.name)),
                               {'services': {'Test app': self.spec}})
        self.addCleanup(self.station.db.close)

    def sample(self, offset, ok=False):
        vitals = {'cpuPercent': 10, 'memoryPercent': 10, 'diskPercent': 10, 'diskFree': 32}
        self.station.sample(vitals, {'Test app': {'ok': ok, 'detail': 'Probe', 'ms': 5, 'activity': {}}},
                            self.start + offset)

    def test_maintenance_skips_availability_and_observed_outage_time(self):
        for offset in (-45, -30, -15):
            self.sample(offset)
        incident = self.station.incidents['Test app']
        self.assertEqual(incident['fails'], 3)
        self.assertEqual(incident['outageSeconds'], 30)
        incident['attempts'] = 1
        self.sample(0)
        self.sample(40)
        service = self.station.snapshot('monitor')['services']['Test app']
        self.assertTrue(service['maintenance'])
        self.assertIsNone(service['ok'])
        self.assertEqual(incident['fails'], 0)
        self.assertEqual(incident['attempts'], 1)
        self.assertEqual(self.station.db.execute('SELECT count(*) FROM checks').fetchone()[0], 3)
        self.assertFalse(self.station.eligible('Test app', self.start + 40, False))
        self.sample(60)
        self.assertEqual(incident['fails'], 1)
        self.assertEqual(incident['outageSeconds'], 30)
        self.assertFalse(self.station.eligible('Test app', self.start + 60, False))
        self.sample(75, ok=True)
        self.assertEqual(incident['lastOutageSeconds'], 45)
        self.sample(90, ok=True)
        self.assertEqual(incident['outageSeconds'], 0)
        self.assertEqual(incident['attempts'], 0)
        counts = self.station.db.execute('SELECT count(*), sum(ok) FROM checks').fetchone()
        self.assertEqual(counts, (6, 2))

    def test_maintenance_starting_during_fresh_probe_blocks_docker(self):
        for offset in (-35, -20, -5):
            self.sample(offset)

        def finish_probe(_):
            clock.return_value = self.start
            return {'ok': False}

        with (
            patch.object(checks.time, 'time', return_value=self.start - 1) as clock,
            patch.object(integrations, 'inspect', return_value=('exited', '0 errors')) as inspect,
            patch.object(integrations, 'check', side_effect=finish_probe) as probe,
            patch.object(integrations, 'docker') as docker,
        ):
            self.station.recover('Test app')
            inspect.assert_called_once_with('test-service')
            probe.assert_called_once_with(self.spec)
            docker.assert_not_called()
            incident = self.station.incidents['Test app']
            self.assertEqual((incident['attempts'], incident['until']), (0, 0))
            self.assertFalse(self.station.eligible('Test app', self.start, True))

    def test_paused_during_inspection_releases_reservation_and_skips_probe(self):
        for offset in (-35, -20, -5):
            self.sample(offset)

        def paused(_):
            self.sample(0)
            return 'exited', 'summary'

        with (patch.object(checks.time, 'time', return_value=self.start - 1),
              patch.object(integrations, 'inspect', side_effect=paused),
              patch.object(integrations, 'check') as probe,
              patch.object(integrations, 'docker') as docker):
            self.station.recover('Test app')
            docker.assert_not_called()
            probe.assert_not_called()
            incident = self.station.incidents['Test app']
            self.assertEqual((incident['attempts'], incident['until']), (0, 0))

    def test_no_outage_time_for_large_gaps_or_restart(self):
        self.sample(65)
        self.sample(80)
        self.sample(280)
        reopened = Station(self.station.pet, self.station.cfg)
        self.addCleanup(reopened.db.close)
        self.station = reopened
        self.sample(295)
        self.sample(310, ok=True)
        self.assertEqual(self.station.incidents['Test app']['lastOutageSeconds'], 30)
