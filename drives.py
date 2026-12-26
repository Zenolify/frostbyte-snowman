"""Read Windows volume capacities and physical PDH counters once per probe round."""
import ctypes as c
import re
import shutil
import struct
import sys
import time


class Extent(c.Structure):
    _fields_ = [('disk', c.c_uint32), ('start', c.c_int64), ('length', c.c_int64)]


class Volume(c.Structure):
    _fields_ = [('count', c.c_uint32), ('extent', Extent)]


class Raw(c.Structure):
    _fields_ = [('status', c.c_uint32), ('timestamp', c.c_uint32 * 2),
                ('first', c.c_int64), ('second', c.c_int64), ('multi', c.c_uint32)]


class Item(c.Structure):
    _fields_ = [('name', c.c_wchar_p), ('value', Raw)]


def open_device(name):
    # Metadata access only. Share with existing readers and writers.
    kernel = c.windll.kernel32
    open_volume = kernel.CreateFileW
    open_volume.restype = c.c_void_p
    handle = c.c_void_p(open_volume('\\\\.\\' + name, 0, 3, None, 3, 0, None))
    if handle.value == c.c_void_p(-1).value:
        raise OSError
    return handle


def disk_number(letter):
    # IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS. Decline spanned or ambiguous mappings.
    kernel = c.windll.kernel32
    handle = open_device(letter)
    try:
        volume, size = Volume(), c.c_uint32()
        if (kernel.DeviceIoControl(handle, 0x560000, None, 0, c.byref(volume),
                                   c.sizeof(volume), c.byref(size), None)
                and size.value >= c.sizeof(volume) and volume.count == 1):
            return volume.extent.disk
    finally:
        kernel.CloseHandle(handle)


def temperature(data):
    # STORAGE_TEMPERATURE_DATA_DESCRIPTOR with at least one 16-byte sensor.
    if len(data) >= 40:
        size, count = struct.unpack_from('<I4xH', data, 4)
        index, degrees = struct.unpack_from('<Hh', data, 24)
        if count and 24 + count * 16 <= size <= len(data) and index == 0 and -100 <= degrees <= 200:
            return degrees


def health(number):
    kernel = c.windll.kernel32
    handle = open_device(f'PhysicalDrive{number}')
    try:
        size, buf = c.c_uint32(), c.create_string_buffer(4096)
        query = struct.pack('<III', 52, 0, 0)  # StorageDeviceTemperatureProperty
        degrees = predicted = None
        if kernel.DeviceIoControl(handle, 0x2D1400, query, len(query), buf, len(buf), c.byref(size), None):
            degrees = temperature(buf.raw[:size.value])
        # IOCTL_STORAGE_PREDICT_FAILURE. Discard all vendor-specific data.
        if (kernel.DeviceIoControl(handle, 0x2D1100, None, 0, buf, 516, c.byref(size), None)
                and size.value == 516):
            predicted = bool(struct.unpack_from('<I', buf)[0])
        return degrees, predicted
    finally:
        kernel.CloseHandle(handle)


def counter_values(pdh, counter):
    size, count = c.c_uint32(), c.c_uint32()
    read = pdh.PdhGetRawCounterArrayW
    read(counter, c.byref(size), c.byref(count), None)
    if not 0 < size.value <= 1_048_576:
        return {}
    buf = c.create_string_buffer(size.value)
    if read(counter, c.byref(size), c.byref(count), buf) or count.value * c.sizeof(Item) > len(buf):
        return {}
    result = {}
    for row in (Item * count.value).from_buffer(buf):
        match = re.fullmatch(r'(\d+)(?:\s+.*)?', row.name or '')
        if match and row.value.status in (0, 1) and row.value.first >= 0:
            number = int(match[1])
            result[number] = None if number in result else row.value.first
    return result


def physical_bytes():
    """PDH rate counters expose cumulative bytes in FirstValue before formatting."""
    pdh = c.windll.pdh
    query = c.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, c.byref(query)):
        return {}
    try:
        counters = []
        for verb in ('Read', 'Write'):
            handle = c.c_void_p()
            path = rf'\PhysicalDisk(*)\Disk {verb} Bytes/sec'
            if pdh.PdhAddEnglishCounterW(query, path, 0, c.byref(handle)):
                return {}
            counters.append(handle)
        if pdh.PdhCollectQueryData(query):
            return {}
        reads, writes = (counter_values(pdh, handle) for handle in counters)
        return {n: (value, writes[n]) for n, value in reads.items()
                if value is not None and writes.get(n) is not None}
    finally:
        pdh.PdhCloseQuery(query)


def capacity(letter):
    root = letter + '\\'
    if c.windll.kernel32.GetDriveTypeW(root) != 3:  # fixed volumes only
        raise OSError
    return shutil.disk_usage(root)


class Drives:
    def __init__(self, sensors=False):
        self.previous = {}
        self.sensors = sensors
        self.cache = {}

    def sensor_values(self, number, now):
        if number not in self.cache or now - self.cache[number][0] >= 300:
            try:
                values = health(number)
            except (AttributeError, OSError, ValueError):
                values = None, None
            self.cache[number] = now, values
        return self.cache[number][1]

    def read(self):
        if sys.platform != 'win32':
            return {}
        try:
            counters = physical_bytes()
        except (AttributeError, OSError, ValueError):
            counters = {}
        now = time.monotonic()
        current, result = {}, {}
        for letter in ('C:', 'D:'):
            row = result[letter] = dict(total=None, free=None, disk=None, readBps=None, writeBps=None)
            try:
                usage = capacity(letter)
                row.update(total=usage.total, free=usage.free)
                number = row['disk'] = disk_number(letter)
            except (AttributeError, OSError, ValueError):
                continue
            if number is not None and self.sensors:
                row['temperatureC'], row['failurePredicted'] = self.sensor_values(number, now)
            if number is None or number not in counters:
                continue
            key = (letter, number)
            read, write = counters[number]
            current[key] = now, read, write
            if key in self.previous:
                before, r, w = self.previous[key]
                if 0 < now - before <= 90 and read >= r and write >= w:
                    row.update(readBps=round((read - r) / (now - before)),
                               writeBps=round((write - w) / (now - before)))
        self.cache = {row['disk']: self.cache[row['disk']] for row in result.values()
                      if row['disk'] in self.cache}
        self.previous = current
        return result
