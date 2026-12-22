"""Windows and Linux counters. No shell, administrator rights or packages required."""
import ctypes as c
import sys
from pathlib import Path


# ctypes caches pointers by type. Reuse each Windows layout for the process lifetime.
if sys.platform == 'win32':
    class Status(c.Structure):
        _fields_ = [('length', c.c_uint32), ('load', c.c_uint32),
                    ('total', c.c_uint64), ('available', c.c_uint64),
                    ('other', c.c_uint64 * 5)]

    class Row(c.Structure):
        _fields_ = [('luid', c.c_uint64), ('index', c.c_uint32), ('guid', c.c_byte * 16),
                    ('alias', c.c_wchar * 257), ('description', c.c_wchar * 257),
                    ('length', c.c_uint32), ('addresses', c.c_byte * 64),
                    ('mtu', c.c_uint32), ('type', c.c_uint32), ('media', c.c_uint32 * 5),
                    ('flags', c.c_uint8), ('status', c.c_uint32), ('admin', c.c_uint32),
                    ('connection', c.c_uint32), ('network', c.c_byte * 16),
                    ('kind', c.c_uint32), ('speeds', c.c_uint64 * 2),
                    ('counts', c.c_uint64 * 18)]
    class Table(c.Structure):
        _fields_ = [('size', c.c_uint32), ('rows', Row * 1)]


def cpu():
    idle, kernel, user = c.c_ulonglong(), c.c_ulonglong(), c.c_ulonglong()
    if c.windll.kernel32.GetSystemTimes(c.byref(idle), c.byref(kernel), c.byref(user)):
        return kernel.value + user.value, idle.value


def uptime():
    ticks = c.windll.kernel32.GetTickCount64
    ticks.restype = c.c_ulonglong
    return ticks() // 1000


def memory():
    try:
        if sys.platform == 'win32':
            info = Status()
            info.length = c.sizeof(info)
            if not c.windll.kernel32.GlobalMemoryStatusEx(c.byref(info)):
                return None, None
            total, free = info.total, info.available
        else:
            fields = {}
            with Path('/proc/meminfo').open() as stream:
                for line in stream:
                    if line.startswith(('MemTotal:', 'MemAvailable:')):
                        key, value = line.split(':', 1)
                        fields[key] = int(value.split()[0]) * 1024
                        if len(fields) == 2:
                            break
            total, free = fields['MemTotal'], fields['MemAvailable']
        return round(100 * (1 - free / total), 1), total
    except (OSError, IndexError, ValueError, KeyError, ZeroDivisionError):
        return None, None


def network():
    """Cumulative bytes excluding loopback. Windows uses 64-bit MIB_IF_ROW2 counters."""
    try:
        if sys.platform != 'win32':
            rows = [s.split(':', 1)[1].split() for s in Path('/proc/net/dev').read_text().splitlines()[2:]
                    if s.split(':', 1)[0].strip() != 'lo']
            return tuple(sum(int(row[i]) for row in rows) for i in (0, 8))
        api = c.windll.iphlpapi
        ptr = c.POINTER(Table)()
        if api.GetIfTable2(c.byref(ptr)):
            return None
        try:
            rows = c.cast(ptr.contents.rows, c.POINTER(Row))
            totals = [0, 0]
            for i in range(ptr.contents.size):
                row = rows[i]
                if row.type != 24 and row.status == 1:
                    totals[0] += row.counts[0]
                    totals[1] += row.counts[9]
            return tuple(totals)
        finally:
            api.FreeMibTable(ptr)
    except (OSError, ValueError, IndexError, AttributeError):
        return None
