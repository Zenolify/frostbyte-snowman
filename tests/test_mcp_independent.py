"""End-to-end FrostByte MCP checks over the official SDK and disposable loopback."""
import importlib.util
import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import Station


HAS_MCP = all(importlib.util.find_spec(name) is not None
              for name in ('mcp', 'httpx', 'uvicorn', 'jsonschema'))
PRIVATE = 'private-fixture-7a0c'
ACCEPT = 'application/json, text/event-stream'
INITIALIZE = {
    'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
    'params': {'protocolVersion': '2025-06-18', 'capabilities': {},
               'clientInfo': {'name': 'independent-test', 'version': '1'}},
}


@unittest.skipUnless(HAS_MCP, 'Optional MCP SDK and server dependencies are unavailable')
class McpLoopbackTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn
        from mcp_server import build_app

        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.cache = cls.root / 'mcp-health.json'
        cls.token = secrets.token_urlsafe(32)
        environment = patch.dict('os.environ', {
            'FROSTBYTE_DATA_DIR': folder.name,
            'FROSTBYTE_MCP_TOKEN': cls.token,
        })
        environment.start()
        cls.addClassCleanup(environment.stop)

        listener = socket.socket()
        cls.addClassCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        cls.url = f'http://127.0.0.1:{port}/mcp'
        app = build_app(cls.token, port=port)
        server = uvicorn.Server(uvicorn.Config(app, log_level='critical', access_log=False,
                                              proxy_headers=False))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)

        def stop_server():
            server.should_exit = True
            thread.join(5)
            if thread.is_alive():
                raise RuntimeError('Disposable MCP server did not stop')

        thread.start()
        cls.addClassCleanup(stop_server)
        until = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < until:
            time.sleep(0.02)
        if not server.started:
            raise RuntimeError('Disposable MCP server did not start')

    def setUp(self):
        self.cache.unlink(missing_ok=True)

    def populate_cache(self):
        service = 'Private service ' + PRIVATE
        station = Station(SimpleNamespace(data_dir=self.root), {
            'exportMcpHealth': True,
            'services': {service: {'kind': 'http', 'port': 8001, 'path': '/' + PRIVATE}},
        })
        try:
            stamp = int(time.time())
            vitals = dict(cpuPercent=12.5, memoryPercent=23.5, memoryTotal=12_000,
                          diskPercent=20, diskTotal=256_000, diskFree=200_000,
                          uptimeSeconds=42, secret=PRIVATE)
            readings = {service: dict(ok=False, detail=PRIVATE, ms=5, activity={'secret': PRIVATE})}
            volumes = {
                'C:': dict(disk=9, total=256_000, free=200_000, readBps=1, writeBps=2,
                           failurePredicted=True, temperatureC=42, serial=PRIVATE),
                'D:': dict(disk=2, total=1_000_000, free=800_000, readBps=60, writeBps=90,
                           temperatureC=None),
            }
            station.sample(vitals, readings, stamp - 15, volumes)
            station.sample(vitals, readings, stamp, volumes)
            return stamp
        finally:
            station.db.close()

    @asynccontextmanager
    async def sdk(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + self.token},
                                     timeout=5, trust_env=False) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

    async def test_lists_only_read_only_health_and_returns_allowlisted_schema(self):
        import jsonschema

        stamp = self.populate_cache()
        async with self.sdk() as session:
            tools = (await session.list_tools()).tools
            self.assertEqual([tool.name for tool in tools], ['get_health'])
            tool = tools[0]
            self.assertIs(tool.annotations.readOnlyHint, True)
            self.assertEqual(tool.inputSchema.get('properties', {}), {})
            self.assertEqual((await session.list_resources()).resources, [])
            self.assertEqual((await session.list_resource_templates()).resourceTemplates, [])
            self.assertEqual((await session.list_prompts()).prompts, [])
            result = await session.call_tool('get_health', {})
            self.assertFalse(result.isError)
            data = result.structuredContent
            self.assertIsInstance(tool.outputSchema, dict)
            jsonschema.validate(data, tool.outputSchema)
            self.assertEqual(data['state'], 'ok')
            self.assertEqual(data['sampledAt'], stamp)
            self.assertEqual((data['cpuPercent'], data['memoryPercent'], data['memoryTotal']),
                             (12.5, 23.5, 12_000))
            self.assertEqual((data['diskTotal'], data['diskFree'], data['uptimeSeconds']),
                             (256_000, 200_000, 42))
            disks = {volume['letter']: volume for volume in data['drives']}
            self.assertEqual(set(disks), {'C:', 'D:'})
            self.assertEqual(disks['C:'], dict(letter='C:', disk=9, total=256_000, free=200_000,
                                              readBps=1, writeBps=2))
            self.assertEqual(disks['D:'], dict(letter='D:', disk=2, total=1_000_000, free=800_000,
                                              readBps=60, writeBps=90))
            self.assertEqual(len(data['services']), 1)
            service = data['services'][0]
            self.assertEqual(set(service), {'id', 'kind', 'ok', 'maintenance', 'ms',
                                            'outageSeconds', 'lastOutageSeconds'})
            self.assertEqual((service['kind'], service['ok'], service['outageSeconds']), ('http', False, 15))
            self.assertIsNone(data['backup'])
            self.assertIsNone(data['sync'])
            public = result.model_dump_json()
            self.assertNotIn(PRIVATE, public)
            self.assertNotIn(self.token, public)
            self.assertNotIn(PRIVATE, self.cache.read_text())
            tampered = json.loads(self.cache.read_bytes())
            tampered['services'][0]['name'] = PRIVATE
            self.cache.write_text(json.dumps(tampered))
            result = await session.call_tool('get_health', {})
            self.assertFalse(result.isError)
            self.assertEqual(result.structuredContent['state'], 'invalid')
            self.assertNotIn(PRIVATE, result.model_dump_json())

    async def test_rejects_extra_arguments_and_unlisted_actions(self):
        self.populate_cache()
        async with self.sdk() as session:
            for name, args in (
                ('get_health', {'path': '/' + PRIVATE}),
                ('get_health', {'command': PRIVATE}),
                ('recover_service', {}),
            ):
                with self.subTest(name=name, args=tuple(args)):
                    result = await session.call_tool(name, args)
                    self.assertTrue(result.isError)
                    self.assertIsNone(result.structuredContent)

    async def test_missing_invalid_and_stale_cache_do_not_serve_old_data(self):
        async with self.sdk() as session:
            cases = (
                ('missing', None),
                ('invalid', b'{"secret":"' + PRIVATE.encode()),
                ('stale', None),
            )
            for state, raw in cases:
                with self.subTest(state=state):
                    if state == 'stale':
                        self.populate_cache()
                        candidate = json.loads(self.cache.read_bytes())
                        candidate['sampledAt'] = int(time.time()) - 86400
                        raw = json.dumps(candidate).encode()
                    if raw is not None:
                        self.cache.write_bytes(raw)
                    result = await session.call_tool('get_health', {})
                    self.assertFalse(result.isError)
                    data = result.structuredContent
                    self.assertEqual(data['state'], state)
                    self.assertIsNone(data.get('cpuPercent'))
                    self.assertFalse(data.get('drives'))
                    self.assertFalse(data.get('services'))
                    self.assertNotIn(PRIVATE, result.model_dump_json())

    async def test_get_and_post_reject_missing_wrong_and_malformed_bearer(self):
        import httpx

        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            for method in ('GET', 'POST'):
                for authorization in (None, 'Basic ' + self.token, 'Bearer ' + secrets.token_urlsafe(32)):
                    with self.subTest(method=method, mode=None if authorization is None else authorization[:6]):
                        headers = {'Accept': ACCEPT}
                        if authorization is not None:
                            headers['Authorization'] = authorization
                        async with client.stream(method, self.url, headers=headers,
                                                 json=INITIALIZE if method == 'POST' else None) as response:
                            self.assertEqual(response.status_code, 401)
                            self.assertEqual(response.headers['www-authenticate'], 'Bearer')
                            self.assertNotIn(self.token.encode(), await response.aread())

    async def test_get_and_post_deny_unexpected_host_origin_and_forwarding(self):
        import httpx

        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            for method in ('GET', 'POST'):
                for name, value in (
                    ('Host', 'unexpected.invalid'),
                    ('Origin', 'https://unexpected.invalid'),
                    ('Forwarded', 'for=192.0.2.1'),
                    ('X-Forwarded-For', '192.0.2.1'),
                    ('X-Real-IP', '192.0.2.1'),
                    ('X-Forwarded-Host', 'unexpected.invalid'),
                    ('X-Forwarded-Proto', 'https'),
                ):
                    with self.subTest(method=method, header=name):
                        headers = {name: value, 'Authorization': 'Bearer ' + self.token, 'Accept': ACCEPT}
                        async with client.stream(method, self.url, headers=headers,
                                                 json=INITIALIZE if method == 'POST' else None) as response:
                            self.assertIn(response.status_code, (400, 403, 421))
                            self.assertNotIn(self.token.encode(), await response.aread())

    async def test_malformed_request_and_non_mcp_route_do_not_echo_private_input(self):
        import httpx

        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            headers = {'Authorization': 'Bearer ' + self.token, 'Accept': ACCEPT,
                       'Content-Type': 'application/json'}
            response = await client.post(self.url, headers=headers, content=b'{' + PRIVATE.encode())
            self.assertEqual(response.status_code, 400)
            self.assertNotIn(PRIVATE, response.text)
            self.assertNotIn(self.token, response.text)
            for method in ('GET', 'POST'):
                dashboard = self.url.removesuffix('/mcp') + '/api/recover'
                response = await client.request(method, dashboard, headers=headers)
                self.assertEqual(response.status_code, 404)
