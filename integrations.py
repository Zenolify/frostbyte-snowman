"""Only local service connections, except explicitly configured Discord notifications."""
import base64
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import time
from pathlib import Path
from threading import Timer
from urllib.parse import urlsplit

import checks

DEFAULT = {'services': {
    'Immich': {'kind': 'immich', 'port': 2283},
    'Jellyfin': {'kind': 'jellyfin', 'port': 8096}}}
HTTP_CHECK_TIMEOUT = 3
HTTP_CONTENT_LIMIT = 65536


def config():
    path = Path(os.environ.get('FROSTBYTE_CONFIG', Path(__file__).with_name('home.json')))
    cfg = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else DEFAULT
    for option in ('driveHealth', 'exportMcpHealth'):
        if type(cfg.get(option, False)) is not bool:
            raise ValueError(f'{option} must be a boolean')
    names = set()
    for group in ('services', 'peers'):
        for name, spec in cfg.get(group, {}).items():
            if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9 ._-]{0,39}', name):
                raise ValueError('Invalid label')
            if group == 'services':
                checks.validate(spec)
                if spec.get('kind') == 'heartbeat':
                    continue
            port = spec if group == 'peers' else spec['port']
            if type(port) is not int or not 0 < port < 65536:
                raise ValueError('Invalid local port')
            if group == 'peers':
                continue
            policy = spec.get('policy', 'observe')
            container = spec.get('container', '')
            if policy not in ('observe', 'approve', 'auto') or (policy != 'observe' and not container):
                raise ValueError('Recovery requires an explicit container binding')
            if container:
                if container in names or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,120}', container):
                    raise ValueError('Container names must be valid and unique')
                names.add(container)
    return cfg


def request(port, path, headers=None, data=None, timeout=3):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        conn.request('POST' if data else 'GET', path, body=data, headers=headers or {})
        response = conn.getresponse()
        if response.status >= 400:
            raise ValueError('HTTP error')
        return response.read(2_000_000)
    finally:
        conn.close()


def activity(kind, port, spec):
    values = {}
    if kind == 'jellyfin' and os.getenv('JELLYFIN_API_KEY'):
        sessions = json.loads(request(port, '/Sessions', {'X-Emby-Token': os.environ['JELLYFIN_API_KEY']}))
        playing = [s for s in sessions if s.get('NowPlayingItem') and not (s.get('PlayState') or {}).get('IsPaused')]
        values.update(streams=len(playing), transcoding=sum(bool(s.get('TranscodingInfo')) for s in playing))
    if kind == 'immich' and os.getenv('IMMICH_API_KEY'):
        headers = {'x-api-key': os.environ['IMMICH_API_KEY']}
        stats = json.loads(request(port, '/api/server/statistics', headers))
        values.update(assets=int(stats['photos']) + int(stats['videos']), storageBytes=int(stats['usage']))
        if spec.get('jobsPath'):
            try:
                jobs = json.loads(request(port, spec['jobsPath'], headers))
                for tag in ('failed', 'active'):
                    values[tag + 'Jobs'] = sum(int(j['jobCounts'][tag]) for j in jobs.values())
            except Exception:
                values['jobsUnavailable'] = True
    if kind == 'nextcloud':
        if os.getenv('NEXTCLOUD_AUTH'):
            token = base64.b64encode(os.environ['NEXTCLOUD_AUTH'].encode()).decode()
            obj = json.loads(request(port, '/ocs/v2.php/cloud/user?format=json',
                                     {'Authorization': 'Basic ' + token, 'OCS-APIRequest': 'true'}))
            values['storageBytes'] = int(obj['ocs']['data']['quota']['used'])
        if spec.get('syncStatusFile'):
            data = json.loads(Path(spec['syncStatusFile']).read_text(encoding='utf-8-sig'))
            values.update(lastSync=int(data['updated']), syncFailures=int(data['failures']))
    return values


def http_check(port, path, spec):
    deadline = time.monotonic() + HTTP_CHECK_TIMEOUT
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=HTTP_CHECK_TIMEOUT)
    try:
        conn.connect()
        sock = conn.sock
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False, 'HTTP check timed out'

        # A socket timeout applies per read. Shut down the socket when the total
        # deadline expires, including while http.client is parsing headers.
        def expire():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = Timer(remaining, expire)
        timer.daemon = True
        timer.start()
        try:
            conn.request('GET', path, headers={'Connection': 'close'})
            with conn.getresponse() as response:
                result = _http_check_result(response, spec, deadline)
            return (False, 'HTTP check timed out') if time.monotonic() >= deadline else result
        except (OSError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                return False, 'HTTP check timed out'
            raise
        finally:
            timer.cancel()
    finally:
        conn.close()


def _http_check_result(response, spec, deadline):
    status = response.status
    if not 200 <= status < 400 or spec.get('status', status) != status:
        return False, f'Unexpected HTTP {status}'
    if 'contains' not in spec:
        return True, f'HTTP {status}'
    marker = spec['contains'].encode()
    data = bytearray()
    while len(data) < HTTP_CONTENT_LIMIT and time.monotonic() < deadline:
        chunk = response.read1(HTTP_CONTENT_LIMIT - len(data))
        if not chunk:
            break
        search_from = max(0, len(data) - len(marker) + 1)
        data.extend(chunk)
        if data.find(marker, search_from) >= 0:
            return True, 'Content matched'
    return False, 'Expected content missing'


def check(spec):
    if checks.scheduled(spec, time.time()):
        return checks.paused()
    kind, port = spec.get('kind', 'http'), spec.get('port')
    paths = {'jellyfin': '/health', 'immich': '/api/server/ping', 'nextcloud': '/status.php',
             'tinsel': '/api/health'}
    path = spec.get('path', paths.get(kind, '/'))
    started = time.monotonic()
    item = dict(kind=kind, ok=False, ms=None, activity={}, detail='Check failed')
    try:
        if kind == 'heartbeat':
            item['ok'], item['detail'], item['activity'] = checks.heartbeat(spec)
            return item
        if kind in ('tcp', 'http'):
            if kind == 'tcp':
                with socket.create_connection(('127.0.0.1', port), timeout=3):
                    item.update(ok=True, detail='TCP reachable')
            else:
                item['ok'], item['detail'] = http_check(port, path, spec)
            item['ms'] = round(1000 * (time.monotonic() - started))
            return item
        if kind == 'caddy':
            # Connect to the local reverse proxy while validating the actual site name.
            conn = http.client.HTTPSConnection(spec['domain'], port, timeout=4)
            conn._create_connection = lambda *args, **kw: socket.create_connection(('127.0.0.1', port), 4)
            try:
                conn.connect()
                expires = ssl.cert_time_to_seconds(conn.sock.getpeercert()['notAfter'])
                item['activity']['certificateDays'] = int((expires - time.time()) // 86400)
                conn.request('GET', path)
                code = conn.getresponse().status
                if code >= 400:
                    item['detail'] = f'Site returned HTTP {code}'
                    return item
            finally:
                conn.close()
        else:
            raw = request(port, path)
            if kind == 'tinsel':
                data = json.loads(raw)
                if data.get('status') != 'ok':
                    return item
                item['activity']['spotifyConfigured'] = bool(data.get('spotifyConfigured'))
            if kind == 'nextcloud':
                data = json.loads(raw)
                if not data['installed'] or data.get('maintenance') or data.get('needsDbUpgrade'):
                    item['detail'] = 'Maintenance or upgrade required'
                    item['maintenance'] = True
                    return item
            if kind == 'immich' and json.loads(raw).get('res') != 'pong':
                return item
            if kind == 'jellyfin' and raw.strip().lower() != b'healthy':
                return item
        item.update(ok=True, ms=round(1000 * (time.monotonic() - started)), detail='Online')
    except ssl.SSLError:
        item.update(detail='TLS validation failed', maintenance=True)
        return item
    except Exception:
        return item
    try:
        item['activity'].update(activity(kind, port, spec))
    except Exception:
        item['detail'] = 'Online · extra metrics unavailable'
    return item


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, errors='replace',
                            timeout=35 if args[0] in ('start', 'restart') else 8,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise OSError('Docker request failed')
    return result.stdout + (result.stderr if args[0] == 'logs' else '')


def containers():
    fmt = '{{json .}}'
    rows = {s['Names']: dict(status=s['Status'], state=s['State'])
            for s in map(json.loads, docker('ps', '-a', '--format', fmt).splitlines())}
    if not any(item['state'] in ('running', 'paused', 'restarting') for item in rows.values()):
        return rows
    for row in map(json.loads, docker('stats', '--no-stream', '--format', fmt).splitlines()):
        if row['Name'] in rows:
            rows[row['Name']].update(cpu=row['CPUPerc'], memory=row['MemUsage'], network=row['NetIO'])
    return rows


def inspect(name):
    # Never send raw logs, container environment variables or mount paths to the client.
    state = docker('inspect', '--type', 'container', '--format', '{{.State.Status}}', name).strip()
    try:
        lines = docker('logs', '--tail', '60', name).splitlines()
        errors = sum(bool(re.search('error|exception|fatal|failed', line, re.I)) for line in lines)
        detail = f'{errors} error-like lines in last {len(lines)}'
    except Exception:
        detail = 'Logs unavailable'
    return state, detail


def notify(message):
    url = urlsplit(os.environ['FROSTBYTE_DISCORD'])
    if url.scheme != 'https' or url.netloc != 'discord.com' or not url.path.startswith('/api/webhooks/'):
        raise ValueError('Invalid Discord webhook')
    conn = http.client.HTTPSConnection('discord.com', timeout=5)
    try:
        conn.request('POST', url.path, json.dumps({'content': message[:1800], 'allowed_mentions': {'parse': []}}),
                     {'Content-Type': 'application/json'})
        if conn.getresponse().status >= 300:
            raise ValueError('Webhook rejected')
    finally:
        conn.close()


def explain(model, question, summary):
    payload = {'model': model, 'stream': False, 'options': {'num_predict': 220},
               'system': 'Describe the server from the evidence. Flag unknowns. Give advice only. You cannot execute actions.',
               'prompt': summary + '\n' + question}
    return json.loads(request(11434, '/api/generate', {'Content-Type': 'application/json'},
                              json.dumps(payload), timeout=60))['response'][:2000]
