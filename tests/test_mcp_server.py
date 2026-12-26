"""HTTP edge cases for the optional MCP app without a listening socket."""

import importlib.util
import secrets
import unittest


@unittest.skipUnless(importlib.util.find_spec('mcp'), 'Optional MCP SDK is unavailable')
class McpIngressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import httpx
        from mcp_server import build_app

        self.token = secrets.token_urlsafe(32)
        self.client = httpx.AsyncClient(
            base_url='http://127.0.0.1:8765', transport=httpx.ASGITransport(app=build_app(self.token)),
        )
        self.addAsyncCleanup(self.client.aclose)
        self.auth = ('Authorization', 'Bearer ' + self.token)

    def test_rejects_invalid_startup_token(self):
        from mcp_server import build_app

        for token in (None, '', 'A' * 31, 'A' * 129, 'A' * 31 + ' '):
            with self.subTest(length=len(token or '')), self.assertRaisesRegex(ValueError, 'FROSTBYTE_MCP_TOKEN'):
                build_app(token)

    async def test_rejects_duplicates_and_proxy_origin(self):
        for headers, status in (
            ([self.auth, ('authorization', 'Bearer malformed')], 400),
            ([self.auth, ('Origin', 'http://127.0.0.1:8765'), ('origin', 'http://127.0.0.1:8765')], 400),
            ([self.auth, ('Origin', 'http://localhost:8765')], 403),
            ([self.auth, ('CF-Connecting-IP', '192.0.2.1')], 403),
        ):
            response = await self.client.post('/mcp', headers=headers)
            self.assertEqual(response.status_code, status)
            self.assertNotIn(self.token, response.text)

    async def test_no_get_stream_or_query_string(self):
        response = await self.client.get('/mcp', headers=[self.auth, ('Accept', 'text/event-stream')])
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.headers['Allow'], 'POST')
        response = await self.client.post('/mcp?ignored=private-query', headers=[self.auth])
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('private-query', response.text)
        self.assertNotIn('Access-Control-Allow-Origin', response.headers)

    async def test_body_size_limit_applies_to_fixed_and_chunked_bodies(self):
        async def chunks():
            yield b'x' * 8192
            yield b'x' * 8192
            yield b'x'

        for body in (b'x' * 16_385, chunks()):
            response = await self.client.post('/mcp', headers=[self.auth], content=body)
            self.assertEqual(response.status_code, 413)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
