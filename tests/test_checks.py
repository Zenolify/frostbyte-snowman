import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import checks
import integrations


@contextmanager
def local_listener(reply=None):
    stopped = threading.Event()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            if reply is None:
                return
            self.request.settimeout(2)
            try:
                while self.rfile.readline() not in (b'\r\n', b''):
                    pass
                reply(self.request, stopped)
            except OSError:
                pass

    with socketserver.TCPServer(('127.0.0.1', 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        worker.start()
        try:
            yield server.server_address[1]
        finally:
            stopped.set()
            server.shutdown()
            worker.join()


class NetworkChecks(unittest.TestCase):
    def test_real_tcp_listener(self):
        with local_listener() as port:
            check = integrations.check({'kind': 'tcp', 'port': port})
        self.assertTrue(check['ok'])
        self.assertIsInstance(check['ms'], int)

    def test_real_http_status_and_content(self):
        def reply(client, _):
            body = b'secret body ready'
            client.sendall(b'HTTP/1.1 202 Accepted\r\nConnection: close\r\nContent-Length: 17\r\n\r\n' + body)

        with local_listener(reply) as port:
            spec = {'port': port, 'path': '/health?mode=full'}
            self.assertTrue(integrations.check(spec)['ok'])
            passed = integrations.check(dict(spec, status=202, contains='ready'))
            self.assertTrue(passed['ok'])
            self.assertEqual(passed['detail'], 'Content matched')
            self.assertFalse(integrations.check(dict(spec, status=200))['ok'])
            failed = integrations.check(dict(spec, contains='unavailable'))
            self.assertFalse(failed['ok'])
            self.assertEqual(failed['detail'], 'Expected content missing')

    def test_content_limit_and_redirect(self):
        def reply(client, _):
            body = b'a' * integrations.HTTP_CONTENT_LIMIT + b'ready'
            headers = f'HTTP/1.1 302 Found\r\nContent-Length: {len(body)}\r\nLocation: /other\r\n\r\n'
            client.sendall(headers.encode() + body)

        with local_listener(reply) as port:
            self.assertTrue(integrations.check({'port': port, 'status': 302})['ok'])
            self.assertFalse(integrations.check({'port': port, 'contains': 'ready'})['ok'])

    def test_header_and_body_trickle_stop_at_total_deadline(self):
        for headers, marker in (
                (b'HTTP/1.1 200 OK\r\nX-Trickling: ', {}),
                (b'HTTP/1.1 200 OK\r\nContent-Length: 200\r\nConnection: close\r\n\r\n',
                 {'contains': 'ready'})):
            def reply(client, stopped):
                client.sendall(headers)
                for _ in range(100):
                    if stopped.wait(0.03):
                        break
                    client.sendall(b'a')

            with self.subTest(body=bool(marker)), local_listener(reply) as port:
                with patch.object(integrations, 'HTTP_CHECK_TIMEOUT', 0.2):
                    started = time.monotonic()
                    result = integrations.check(dict(marker, port=port))
                    elapsed = time.monotonic() - started
                self.assertFalse(result['ok'])
                self.assertEqual(result['detail'], 'HTTP check timed out')
                self.assertLess(elapsed, 1.5)


class LocalChecks(unittest.TestCase):
    def test_config_rejects_bad_values(self):
        for service in (
                None, {'kind': 'unknown'}, {'kind': 'http', 'path': '//outside.invalid'},
                {'kind': 'http', 'path': 'http://outside.invalid'}, {'status': True},
                {'contains': ''}, {'kind': 'tcp', 'status': 200}, {'maintenance': None},
                {'maintenance': '12:00-12:00'}, {'maintenance': '12:00-25:00'},
                {'kind': 'heartbeat', 'file': '../backup.json', 'maxAgeSeconds': 60},
                {'kind': 'heartbeat', 'file': 'backup.json', 'maxAgeSeconds': True},
                {'kind': 'heartbeat', 'file': None, 'maxAgeSeconds': 60},
                {'kind': 'heartbeat', 'file': 'backup.json', 'maxAgeSeconds': 60, 'policy': 'auto'}):
            with self.subTest(service=service), self.assertRaises(ValueError):
                checks.validate(service)

    def test_config_loads_supported_checks(self):
        services = {'Job': {'kind': 'heartbeat', 'file': 'job.json', 'maxAgeSeconds': 60},
                    'Local': {'kind': 'tcp', 'port': 1234},
                    'Web': {'port': 2345, 'contains': 'ready', 'status': 202},
                    'Immich': {'kind': 'immich', 'port': 2283},
                    'Jellyfin': {'kind': 'jellyfin', 'port': 8096}}
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'home.json'
            path.write_text(json.dumps({'services': services}), encoding='utf-8')
            with patch.dict(os.environ, {'FROSTBYTE_CONFIG': str(path)}):
                self.assertEqual(integrations.config()['services'], services)

    def test_maintenance_contains_start_and_excludes_end(self):
        for window, wall, result in (('02:00-03:00', '02:00', True), ('02:00-03:00', '03:00', False),
                                     ('23:00-01:00', '00:30', True), ('23:00-01:00', '12:00', False)):
            with self.subTest(window=window, wall=wall), patch.object(checks.time, 'strftime', return_value=wall):
                self.assertEqual(checks.scheduled({'maintenance': window}, 0), result)
        with patch.object(checks, 'scheduled', return_value=True), patch.object(integrations, 'http_check') as probe:
            status = integrations.check({'port': 8096})
            probe.assert_not_called()
        self.assertTrue(status['maintenance'])
        self.assertIsNone(status['ok'])

    def test_heartbeat_reports_allowlisted_fields(self):
        spec = {'kind': 'heartbeat', 'file': 'backup.json', 'maxAgeSeconds': 60}
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / 'status'
            root.mkdir()
            path = root / spec['file']
            with patch.dict(os.environ, {'FROSTBYTE_DATA_DIR': temp_dir}), patch.object(checks.time, 'time', return_value=1000):
                self.assertEqual(checks.heartbeat(spec), (False, 'Heartbeat missing', {}))
                for value, expected in ((940, (True, 'Heartbeat current', {'ageSeconds': 60})),
                                        (939, (False, 'Heartbeat stale', {'ageSeconds': 61})),
                                        (1001, (False, 'Heartbeat invalid', {})),
                                        ('secret', (False, 'Heartbeat invalid', {})),
                                        (True, (False, 'Heartbeat invalid', {}))):
                    path.write_text(json.dumps({'updated': value, 'secret': 'never expose'}), encoding='utf-8')
                    self.assertEqual(checks.heartbeat(spec), expected)
                path.write_bytes(b'x' * 4097)
                self.assertEqual(checks.heartbeat(spec), (False, 'Heartbeat invalid', {}))
