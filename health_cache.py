"""Bounded, privacy-filtered handoff from the monitor to the optional MCP server."""
import json
import os
from pathlib import Path
import stat
import tempfile
import time

CACHE_NAME = 'mcp-health.json'
MAX_AGE_SECONDS = 90
MAX_CACHE_BYTES = 65536
MAX_SERVICES = 256
_KINDS = ('http', 'tcp', 'heartbeat', 'immich', 'jellyfin', 'nextcloud', 'caddy', 'tinsel', 'other')
_LETTERS = ('C:', 'D:')
_HOST_COUNTS = ('memoryTotal', 'diskTotal', 'diskFree', 'uptimeSeconds')
_DRIVE_COUNTS = ('disk', 'total', 'free', 'readBps', 'writeBps')
_SERVICE_COUNTS = ('ms', 'outageSeconds', 'lastOutageSeconds')


def _count(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def _percent(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= 100 else None


def _bool_or_none(value):
    return value if type(value) is bool else None


def _shape(raw):
    if not isinstance(raw, dict):
        raise ValueError('Invalid cache')
    drives, services = raw.get('drives'), raw.get('services')
    if (not isinstance(drives, list) or len(drives) > len(_LETTERS)
            or not isinstance(services, list) or len(services) > MAX_SERVICES):
        raise ValueError('Invalid cache rows')

    exported_drives = []
    for row in drives:
        if not isinstance(row, dict) or row.get('letter') not in _LETTERS:
            raise ValueError('Invalid drive row')
        drive = dict(letter=row['letter'], **{key: _count(row.get(key)) for key in _DRIVE_COUNTS})
        if drive['disk'] is None:
            drive.update(readBps=None, writeBps=None)
        exported_drives.append(drive)
    if len({row['letter'] for row in exported_drives}) != len(exported_drives):
        raise ValueError('Duplicate drive rows')

    exported_services = []
    for number, row in enumerate(services, 1):
        if not isinstance(row, dict):
            raise ValueError('Invalid service row')
        kind = row.get('kind')
        exported_services.append(dict(id=number, kind=kind if kind in _KINDS else 'other',
                                      ok=_bool_or_none(row.get('ok')), maintenance=row.get('maintenance') is True,
                                      **{key: _count(row.get(key)) for key in _SERVICE_COUNTS}))
    return dict(state='ok', sampledAt=_count(raw.get('sampledAt')), cpuPercent=_percent(raw.get('cpuPercent')),
                memoryPercent=_percent(raw.get('memoryPercent')),
                **{key: _count(raw.get(key)) for key in _HOST_COUNTS},
                drives=exported_drives, services=exported_services, backup=None, sync=None)


def snapshot(now, vitals, drives, specs, services, incidents):
    """Project already sampled readings into a detached, sanitized snapshot."""
    if len(specs) > MAX_SERVICES:
        raise ValueError('Too many services for the health cache')
    rows = []
    for name, spec in specs.items():
        reading = services.get(name, {})
        incident = incidents.get(name, {})
        rows.append(dict(kind=spec.get('kind', 'http'), ok=reading.get('ok'),
                         maintenance=reading.get('maintenance'), ms=reading.get('ms'),
                         outageSeconds=incident.get('outageSeconds'), lastOutageSeconds=incident.get('lastOutageSeconds')))
    uptime = None if vitals.get('uptimeSource') == 'app' else vitals.get('uptimeSeconds')
    return _shape(dict(vitals, sampledAt=now, services=rows, uptimeSeconds=uptime,
                       drives=[dict(drives[letter], letter=letter) for letter in _LETTERS if letter in drives]))


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def write_health(data_dir, payload):
    """Replace the snapshot atomically. A cache error must not stop monitoring."""
    target = data_dir / CACHE_NAME
    temporary = None
    try:
        if _is_link(data_dir.lstat()):
            return
        try:
            info = target.lstat()
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                return
        except FileNotFoundError:
            pass
        data = json.dumps(_shape(payload), allow_nan=False, separators=(',', ':')).encode('utf-8')
        if len(data) > MAX_CACHE_BYTES:
            return
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix='.mcp-health-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(target)
    except (OSError, ValueError):
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def read_health():
    """Read only the fixed cache, withhold malformed or expired snapshots."""
    root = Path(os.environ.get('FROSTBYTE_DATA_DIR', Path(__file__).resolve().parent / '.data'))
    path = root / CACHE_NAME
    try:
        if _is_link(root.lstat()):
            return {'state': 'invalid'}
        info = path.lstat()
        if _is_link(info) or not stat.S_ISREG(info.st_mode):
            return {'state': 'invalid'}
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            current = os.fstat(stream.fileno())
            if not stat.S_ISREG(current.st_mode) or not os.path.samestat(info, current):
                return {'state': 'invalid'}
            data = stream.read(MAX_CACHE_BYTES + 1)
        if len(data) > MAX_CACHE_BYTES:
            return {'state': 'invalid'}
        raw = json.loads(data.decode('utf-8'))
        cleaned = _shape(raw)
        now = int(time.time())
        stamp = cleaned['sampledAt']
        if raw != cleaned or stamp is None or not 0 < stamp <= now:
            return {'state': 'invalid'}
        if any(type(row['id']) is not int or type(row['maintenance']) is not bool for row in raw['services']):
            return {'state': 'invalid'}
        if now - stamp > MAX_AGE_SECONDS:
            return {'state': 'stale'}
        return cleaned
    except FileNotFoundError:
        return {'state': 'missing'}
    except (OSError, ValueError, RecursionError):
        return {'state': 'invalid'}
