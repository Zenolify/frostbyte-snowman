"""Optional loopback MCP process for FrostByte's cached health summary."""

import argparse
import logging
import os
import re
import secrets
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import PlainTextResponse

import health_cache


HOST = '127.0.0.1'
PORT = 8765
PATH = '/mcp'
TOKEN_ENV = 'FROSTBYTE_MCP_TOKEN'

Count = Annotated[int, Field(ge=0, le=2**63 - 1)]
Percent = Annotated[float, Field(ge=0, le=100)]


class HealthModel(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', allow_inf_nan=False, hide_input_in_errors=True)


class Drive(HealthModel):
    letter: Literal['C:', 'D:']
    disk: Count | None
    total: Count | None
    free: Count | None
    readBps: Count | None
    writeBps: Count | None


class Service(HealthModel):
    id: Annotated[int, Field(ge=1, le=256)]
    kind: Literal['http', 'tcp', 'heartbeat', 'immich', 'jellyfin', 'nextcloud', 'caddy', 'tinsel', 'other']
    ok: bool | None
    maintenance: bool
    ms: Count | None
    outageSeconds: Count | None
    lastOutageSeconds: Count | None


class Health(HealthModel):
    state: Literal['ok', 'missing', 'stale', 'invalid']
    sampledAt: Count | None = None
    cpuPercent: Percent | None = None
    memoryPercent: Percent | None = None
    memoryTotal: Count | None = None
    diskTotal: Count | None = None
    diskFree: Count | None = None
    uptimeSeconds: Count | None = None
    drives: list[Drive] = Field(default_factory=list, max_length=2)
    services: list[Service] = Field(default_factory=list, max_length=256)
    backup: None = None
    sync: None = None


class HealthMCP(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema = {'type': 'object', 'properties': {}, 'additionalProperties': False}
        return tools

    async def call_tool(self, name, arguments):
        if name != 'get_health' or arguments:
            raise ToolError('Only get_health with no arguments is available.')
        return await super().call_tool(name, arguments)

    async def read_resource(self, uri):
        raise ValueError('No resources are available.')

    async def get_prompt(self, name, arguments=None):
        raise ValueError('No prompts are available.')


def build_app(token, port=PORT):
    """Construct the standalone app with an explicit credential."""
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', token):
        raise ValueError(f'Set {TOKEN_ENV} to a randomly generated 32–128 character URL-safe token.')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Choose an MCP port from 1 to 65535.')
    secret = token.encode('ascii')
    hosts = [f'{name}:{port}' for name in (HOST, 'localhost')]
    origins = [f'http://{host}' for host in hosts]
    server = HealthMCP(
        'FrostByte', host=HOST, port=port, streamable_http_path=PATH, stateless_http=True,
        json_response=True, log_level='CRITICAL', max_request_body_size=16_384,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins),
    )

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def get_health() -> Health:
        """Read cached host vitals, disk capacity and I/O, and service outages.

        State ok identifies a recent sample. Check each service separately.
        Ignore absent readings. sampledAt is Unix seconds, storage is in bytes,
        rates are bytes per second and service IDs follow configuration order.
        Backup and sync are unavailable until compatible collectors exist.
        """
        try:
            health = Health.model_validate(health_cache.read_health())
        except Exception:
            return Health(state='invalid')
        return health if health.state == 'ok' else Health(state=health.state)

    sdk_app = server.streamable_http_app()
    allowed_hosts = {host.encode('ascii') for host in hosts}

    async def app(scope, receive, send):
        if scope['type'] == 'lifespan':
            await sdk_app(scope, receive, send)
            return
        if scope['type'] == 'websocket':
            await send({'type': 'websocket.close', 'code': 1008})
            return

        raw = scope['headers']
        headers = {name.lower(): value for name, value in raw}
        status, message, response_headers = 0, '', {}
        if len(headers) != len(raw) or scope.get('query_string'):
            status, message = 400, 'Invalid request'
        elif headers.get(b'host') not in allowed_hosts:
            status, message = 421, 'Invalid Host'
        elif (any(name in headers for name in (b'forwarded', b'x-real-ip', b'cf-connecting-ip'))
              or any(name.startswith(b'x-forwarded-') for name in headers)
              or b'origin' in headers and headers[b'origin'] != b'http://' + headers[b'host']):
            status, message = 403, 'Forbidden'
        else:
            scheme, _, provided = headers.get(b'authorization', b'').partition(b' ')
            if scheme.lower() != b'bearer' or not secrets.compare_digest(provided, secret):
                status, message = 401, 'Unauthorized'
                response_headers = {'WWW-Authenticate': 'Bearer'}
            elif scope['path'] != PATH:
                status, message = 404, 'Not found'
            elif scope['method'] != 'POST':
                status, message = 405, 'Method not allowed'
                response_headers = {'Allow': 'POST'}
        if status:
            response_headers['Cache-Control'] = 'no-store'
            await PlainTextResponse(message, status, response_headers)(scope, receive, send)
            return

        # The SDK includes parser details in some HTTP errors. Keep those details out of responses.
        failed = False

        async def send_response(event):
            nonlocal failed
            if event['type'] == 'http.response.start':
                failed = event['status'] >= 400
                excluded = {b'cache-control'}
                if failed:
                    excluded.update((b'content-length', b'content-type'))
                event['headers'] = [(key, value) for key, value in event['headers'] if key not in excluded]
                event['headers'].append((b'cache-control', b'no-store'))
                if failed:
                    event['headers'].append((b'content-type', b'text/plain; charset=utf-8'))
            elif failed and event['type'] == 'http.response.body':
                event['body'] = b'' if event.get('more_body') else b'MCP request rejected'
            await send(event)

        await sdk_app(scope, receive, send_response)

    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=PORT)
    args = parser.parse_args()
    try:
        app = build_app(os.environ.get(TOKEN_ENV), args.port)
    except ValueError as exc:
        parser.error(str(exc))

    # This is a dedicated process. The SDK may log malformed client request contents.
    logging.disable(logging.CRITICAL)
    print(f'Starting FrostByte MCP at http://{HOST}:{args.port}{PATH}', flush=True)
    try:
        uvicorn.run(
            app, host=HOST, port=args.port, proxy_headers=False, access_log=False, ws='none',
            http='h11', h11_max_incomplete_event_size=16_384, limit_concurrency=16, timeout_keep_alive=5,
        )
    except SystemExit as exc:
        if exc.code:
            raise SystemExit('FrostByte MCP could not start.') from None
        raise


if __name__ == '__main__':
    main()
