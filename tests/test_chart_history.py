"""Compare cached charts with full scans over a disposable history."""
import sqlite3
import unittest
from unittest.mock import patch

from chart_history import DAY, HOUR, History, availability
import insights


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE samples(t INTEGER,cpu REAL,ram REAL,disk REAL,rx REAL,tx REAL,free INTEGER);
            CREATE INDEX ts ON samples(t);
            CREATE TABLE checks(t INTEGER,name TEXT,ok INTEGER,ms INTEGER);
            CREATE INDEX tc ON checks(t);
        """)
        self.cache = History()
        self.now = 500000 * HOUR + 30
        for age in range(170):
            self.add(self.now - age * HOUR, 'Web', age % 2, None if age % 3 else age)
        self.add(self.now - 80, 'New', 1, None)
        self.add(self.now - DAY, 'Old', 0, 5)
        self.add(self.now - 2 * HOUR, 'Missing', None, None)

    def add(self, stamp, name, ok, ms):
        self.db.execute('INSERT INTO checks VALUES(?,?,?,?)', (stamp, name, ok, ms))
        self.db.execute('INSERT INTO samples VALUES(?,10,20,30,40,50,?)', (stamp, 2**32 - stamp))
        self.cache.invalidate(stamp)

    def read(self, days):
        with patch('chart_history.time.time', return_value=self.now):
            return self.cache.read(self.db, days, 15, False)

    def check(self):
        for days in (1, 7, 30):
            data = self.read(days)
            start = self.now - days * DAY
            self.assertEqual(data['availability'], availability(self.db, start))
            self.assertEqual(data['insights'], insights.summary(self.db, start, days * DAY))

    def test_edges_clock_changes_and_backdated_samples(self):
        self.check()
        self.now += 60
        self.add(self.now, 'Web', 0, 6)
        self.add(self.now, 'Web', 1, 7)
        self.assertNotIn('Old', self.read(1)['availability'])
        self.check()
        self.add(self.now - 3 * HOUR, 'Late', 1, 3)
        self.check()
        self.now += HOUR
        self.check()
        self.now -= 2 * HOUR
        self.check()

    def test_retention_drops_cached_data(self):
        self.check()
        for table in ('samples', 'checks'):
            self.db.execute(f'DELETE FROM {table} WHERE t<?', (self.now - DAY,))
        self.cache.invalidate(self.now, pruned=True)
        self.check()

    def test_skip_repeated_scans_and_refresh_on_next_hour(self):
        queries = []
        self.db.set_trace_callback(queries.append)
        self.read(7)
        self.read('5m')
        self.now += 60
        self.add(self.now, 'New', 1, 15)
        self.read(7)
        self.assertEqual(sum('LIMIT 101' in q for q in queries), 1)
        self.assertEqual(sum('avg(free)' in q and str(self.now - 90 - 7 * DAY + HOUR) in q
                             and str(self.now - 90) in q for q in queries), 1)
        self.now += HOUR
        self.read(7)
        self.assertEqual(sum('LIMIT 101' in q for q in queries), 2)

    def test_more_than_cache_limit_keeps_every_service(self):
        for number in range(105):
            self.add(self.now - 5 * HOUR, str(number), 1, 3)
        self.check()
        self.assertIn('104', self.read(7)['availability'])
