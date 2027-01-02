"""Manual chart benchmark. From the repo root run python tests/bench_history.py.

To compare revisions run this same script with each checkout as the working
directory. Timings are diagnostic only. Matching digests check all responses.
"""
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch


def insert(db, stamp):
    db.execute("INSERT INTO samples VALUES(?,?,?,?,?,?,?)",
               (stamp, stamp % 97, 42, 56, 200, 133, 10**10 - stamp))
    db.executemany("INSERT INTO checks VALUES(?,?,?,?)",
                   ((stamp, name, stamp % 17 != 0, stamp % 80) for name in 'ABCD'))


def benchmark(db):
    sys.path.insert(0, str(Path.cwd()))
    import station
    monitor = station.Station.__new__(station.Station)
    monitor.lock = threading.RLock()
    monitor.cfg = {}
    monitor.drive_sampler = SimpleNamespace(sensors=False)
    monitor.db = db
    if hasattr(station, 'History'):
        monitor._history = station.History()
    else:
        monitor._history_cache = {}
    db.executescript("""
        CREATE TABLE samples(t INTEGER,cpu REAL,ram REAL,disk REAL,rx REAL,tx REAL,free INTEGER);
        CREATE TABLE checks(t INTEGER,name TEXT,ok INTEGER,ms INTEGER);
        CREATE INDEX ts ON samples(t);
        CREATE INDEX tc ON checks(t);
    """)
    now = 1800000600
    for stamp in range(now - 30 * 86400, now, 15):
        insert(db, stamp)
    db.commit()
    print('SQLite', sqlite3.sqlite_version, 'range / median cold ms / median warm ms / digest')
    with patch('station.time.time', side_effect=lambda: now):
        for days in ('5m', '15m', '1h', 1, 7, 30):
            times = []
            digest = hashlib.sha256()
            for i in range(9):
                insert(db, now)
                if hasattr(monitor, '_history'):
                    monitor._history.invalidate(now, pruned=i % 2 == 0)
                else:
                    monitor._history_cache.clear()
                start = time.perf_counter()
                result = monitor.history(days)
                times.append((time.perf_counter() - start) * 1000)
                digest.update(json.dumps(result, sort_keys=True).encode())
                now += 60
            print(days, round(statistics.median(times[::2]), 2),
                  round(statistics.median(times[1::2]), 2), digest.hexdigest()[:14], flush=True)


if __name__ == '__main__':
    from contextlib import closing
    with closing(sqlite3.connect(':memory:')) as connection:
        benchmark(connection)
