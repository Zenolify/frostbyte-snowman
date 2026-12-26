"""Local check options, daily maintenance windows and job heartbeats."""
import json
import os
import re
import time
from pathlib import Path


def validate(spec):
    if not isinstance(spec, dict):
        raise ValueError('Expected a service configuration object')
    kind = spec.get('kind', 'http')
    if kind not in ('tcp', 'heartbeat', 'http', 'immich', 'jellyfin', 'nextcloud', 'caddy', 'tinsel'):
        raise ValueError('Unknown check kind')
    if kind == 'heartbeat':
        if spec.get('container') or spec.get('policy', 'observe') != 'observe':
            raise ValueError('Heartbeat is observe-only')
        filename = spec.get('file')
        if not isinstance(filename, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}\.json', filename):
            raise ValueError('Expected a JSON filename in status/')
        age = spec.get('maxAgeSeconds')
        if type(age) is not int or not 1 <= age <= 31_536_000:
            raise ValueError('Set maxAgeSeconds between 1 and 31536000')
    if 'contains' in spec and (kind != 'http' or not isinstance(spec['contains'], str)
                               or not 1 <= len(spec['contains']) <= 512):
        raise ValueError('Use a short, nonempty HTTP content marker')
    if 'status' in spec and (kind != 'http' or type(spec['status']) is not int
                             or not 200 <= spec['status'] < 400):
        raise ValueError('Expected an HTTP status between 200 and 399')
    if kind == 'http':
        path = spec.get('path', '/')
        if not isinstance(path, str) or not re.fullmatch(r'/(?!/)[!-~]*', path) or '\\' in path or '#' in path:
            raise ValueError('Expected a local HTTP path beginning with /')
    if 'maintenance' in spec:
        window = spec['maintenance']
        stamp = r'(?:[01][0-9]|2[0-3]):[0-5][0-9]'
        if (not isinstance(window, str) or not re.fullmatch(f'{stamp}-{stamp}', window)
                or window[:5] == window[-5:]):
            raise ValueError('Expected a daily local HH:MM-HH:MM window')


def scheduled(spec, now):
    if 'maintenance' not in spec:
        return False
    start, end = spec['maintenance'].split('-')
    local = time.strftime('%H:%M', time.localtime(now))
    return start <= local < end if start < end else local >= start or local < end


def paused():
    return dict(ok=None, ms=None, maintenance=True, detail='Scheduled maintenance', activity={})


def heartbeat(spec):
    root = Path(os.environ.get('FROSTBYTE_DATA_DIR', Path(__file__).resolve().parent / '.data')) / 'status'
    path = root / spec['file']
    try:
        if root.is_symlink() or path.is_symlink() or not path.is_file():
            return False, 'Heartbeat missing', {}
        with path.open('rb') as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            raise ValueError
        stamp = json.loads(raw.decode('utf-8-sig'))['updated']
        now = int(time.time())
        if type(stamp) is not int or not 0 < stamp <= now:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return False, 'Heartbeat invalid', {}
    fresh = now - stamp <= spec['maxAgeSeconds']
    return fresh, 'Heartbeat current' if fresh else 'Heartbeat stale', dict(ageSeconds=now - stamp)
