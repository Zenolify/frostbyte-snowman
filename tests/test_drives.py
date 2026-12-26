"""Counter joins and read-only device calls, with a native smoke test on Windows."""
import ctypes as c
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import drives


class DriveTests(unittest.TestCase):
    def test_raw_pdh_ignores_total_errors_and_duplicate_numbers(self):
        rows = [('11 D:', 101, 1), ('_Total', 999, 0), ('1 C:', 200, 0),
                ('2', 1, 0), ('2 X:', 2, 0), ('3 E:', 9, 0x800007D5)]
        native = (drives.Item * len(rows))()
        for item, (name, value, status) in zip(native, rows):
            item.name, item.value.first, item.value.status = name, value, status

        def fetch(handle, size, count, buf):
            size._obj.value = c.sizeof(native)
            count._obj.value = len(rows)
            if buf is None:
                return 0x800007D2
            c.memmove(buf, native, c.sizeof(native))
            return 0

        pdh = SimpleNamespace(PdhGetRawCounterArrayW=fetch)
        self.assertEqual(drives.counter_values(pdh, 1), {11: 101, 1: 200, 2: None})

    def test_counter_join_uses_physical_id_and_closes_query(self):
        pdh = Mock()
        pdh.PdhOpenQueryW.return_value = pdh.PdhAddEnglishCounterW.return_value = 0
        pdh.PdhCollectQueryData.return_value = 0
        with patch.object(c, 'windll', SimpleNamespace(pdh=pdh), create=True), \
                patch.object(drives, 'counter_values', side_effect=[{7: 8, 0: 1}, {0: 2, 7: 9, 4: 10}]):
            self.assertEqual(drives.physical_bytes(), {7: (8, 9), 0: (1, 2)})
            pdh.PdhCollectQueryData.return_value = 1
            self.assertEqual(drives.physical_bytes(), {})
        self.assertEqual(pdh.PdhCloseQuery.call_count, 2)

    def test_metadata_only_health_cache_and_failure_prediction(self):
        kernel = Mock()
        kernel.CreateFileW.return_value = 12

        def query(handle, code, data, length, buf, size, returned, _):
            if code == 0x2D1400:
                self.assertEqual(struct.unpack('<III', data), (52, 0, 0))
                struct.pack_into('<IIhhH10xHh', buf, 0, 40, 40, 80, 70, 1, 0, 45)
                returned._obj.value = 40
            else:
                self.assertEqual(code, 0x2D1100)
                struct.pack_into('<I', buf, 0, 1)
                returned._obj.value = 516
            return 1

        kernel.DeviceIoControl.side_effect = query
        sampler = drives.Drives(True)
        with patch.object(c, 'windll', SimpleNamespace(kernel32=kernel), create=True):
            for now in (0, 299, 300):
                self.assertEqual(sampler.sensor_values(3, now), (45, True))
        self.assertEqual(kernel.CloseHandle.call_count, 2)
        self.assertEqual(kernel.CreateFileW.call_args.args[:3], (r'\\.\PhysicalDrive3', 0, 3))

    def test_unmapped_volumes_keep_capacity_without_probing_sensors(self):
        sampler = drives.Drives()
        with patch.object(drives.sys, 'platform', 'win32'), \
                patch.object(drives, 'physical_bytes', side_effect=OSError), \
                patch.object(drives, 'capacity', return_value=SimpleNamespace(total=200, free=100)), \
                patch.object(drives, 'disk_number', side_effect=[None, 2]), \
                patch.object(drives, 'health') as sensors:
            volumes = sampler.read()
            sensors.assert_not_called()
            self.assertEqual(volumes['C:']['total'], 200)
            self.assertIsNone(volumes['C:']['disk'])
            self.assertIsNone(volumes['D:']['readBps'])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows storage APIs')
    def test_windows_native_read_only(self):
        sampler = drives.Drives()
        first = sampler.read()
        self.assertGreater(first['C:']['total'], 0)
        self.assertIn('D:', first)
        time.sleep(0.2)
        second = sampler.read()['C:']
        if second['disk'] is None or second['readBps'] is None:
            self.skipTest('C: volume extents or PhysicalDisk counters unavailable')
        self.assertGreaterEqual(second['readBps'], 0)
        self.assertGreaterEqual(second['writeBps'], 0)
