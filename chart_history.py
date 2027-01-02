"""Chart queries and bounded caches. All calls run under the station lock."""
import time

import insights

DAY = 86400
HOUR = 3600
RESPONSE_TTL = 15
UPTIME_TTL = 300
MAX_CACHED_SERVICES = 100

# API range -> (lookback seconds, seconds per plotted point)
RANGES = {
    '5m': (300, 1),
    '15m': (900, 1),
    '1h': (HOUR, 15),
    1: (DAY, 300),
    7: (7 * DAY, 2100),
    30: (30 * DAY, 9000),
}


def availability(db, start):
    rows = db.execute("""SELECT name,round(avg(ok)*100,2),count(*),round(avg(ms))
        FROM checks WHERE t>=? GROUP BY name""", (start,))
    return _services(rows)


def _services(rows):
    return {name: dict(percent=percent, count=count, latency=latency)
            for name, percent, count, latency in rows}


def _combine_checks(db, completed, start, first_full_hour, current_hour):
    """Combine totals before rounding. Some checks have no latency or outcome."""
    # Only placeholders enter the SQL. All stored service names stay bound parameters.
    placeholders = ','.join(['(?,?,?,?,?,?)'] * len(completed))
    values = [value for row in completed for value in row]
    rows = db.execute(f"""
        WITH parts(name, passed, known, readings, elapsed, timed) AS (
            VALUES {placeholders}
            UNION ALL
            SELECT name, total(ok), count(ok), count(*), total(ms), count(ms)
            FROM checks WHERE t >= ? AND t < ? GROUP BY name
            UNION ALL
            SELECT name, total(ok), count(ok), count(*), total(ms), count(ms)
            FROM checks WHERE t >= ? GROUP BY name
        )
        SELECT name, round(total(passed) / sum(known) * 100, 2),
               sum(readings), round(total(elapsed) / sum(timed))
        FROM parts GROUP BY name
    """, (*values, start, first_full_hour, current_hour))
    return _services(rows)


class History:
    """Keep one set of completed hours, shared across chart refreshes."""

    def __init__(self):
        self._responses = {}
        self._uptime_cache = None
        self._hour_start = None
        self._completed_disk_hours = None
        self._completed_checks = {}

    def invalidate(self, stamp, *, pruned=False):
        self._responses.clear()
        # An ordinary append changes only the live edge. Expiry, a backdated
        # sample or a clock adjustment can also change completed hours.
        if pruned or (self._hour_start is not None and stamp < self._hour_start):
            self._reset_completed_hours(None)

    def _reset_completed_hours(self, hour):
        self._hour_start = hour
        self._completed_disk_hours = None
        self._completed_checks.clear()

    def _disk_hours(self, db, end):
        """Only the oldest and newest hours change while the seven-day window slides."""
        start = end - 7 * DAY
        first = self._hour_start - 7 * DAY + HOUR
        if self._completed_disk_hours is None:
            self._completed_disk_hours = insights.disk_hours(db, first, self._hour_start)
        oldest = insights.disk_hours(db, start, first)
        newest = insights.disk_hours(db, self._hour_start, end + 1)
        return oldest + self._completed_disk_hours + newest

    def _availability(self, db, start, seconds):
        if seconds < DAY:
            return availability(db, start)
        first = self._hour_start - seconds + HOUR
        if seconds not in self._completed_checks:
            # Bound the cache even if the service list has changed many times.
            rows = db.execute("""SELECT name,total(ok),count(ok),count(*),total(ms),count(ms)
                FROM checks WHERE t>=? AND t<? GROUP BY name LIMIT ?""",
                              (first, self._hour_start, MAX_CACHED_SERVICES + 1)).fetchall()
            self._completed_checks[seconds] = rows if len(rows) <= MAX_CACHED_SERVICES else None
        completed = self._completed_checks[seconds]
        if not completed:
            return availability(db, start)

        return _combine_checks(db, completed, start, first, self._hour_start)

    def dashboard_uptime(self, db, services):
        """Return 24 hourly pass counts. This cache has its own five-minute lifetime."""
        names = tuple(services)[:32]
        if not names:
            return {}
        now = time.monotonic()
        end = int(time.time())
        if self._uptime_cache:
            cached_names, created, last_end, histories = self._uptime_cache
            if names == cached_names and 0 <= now - created < UPTIME_TTL and end >= last_end:
                return histories
        start = end - DAY
        histories = {name: dict(start=start, buckets=[None] * 24) for name in names}
        placeholders = ','.join('?' for _ in names)
        rows = db.execute(f"""SELECT name, (t - ?) / 3600 AS bucket, SUM(ok), COUNT(*)
            FROM checks WHERE t >= ? AND t < ? AND name IN ({placeholders}) AND ok IN (0, 1)
            GROUP BY name, bucket""", (start, start, end, *names))
        for name, bucket, passed, total in rows:
            histories[name]['buckets'][bucket] = [passed, total]
        self._uptime_cache = (names, now, end, histories)
        return histories

    def read(self, db, days, interval, sensors):
        if days not in RANGES:
            raise ValueError('Invalid history range')
        seconds, bucket = RANGES[days]
        end = int(time.time())
        start = end - seconds
        if days in self._responses:
            created, response = self._responses[days]
            if 0 <= end - created < RESPONSE_TTL:
                return response
        hour = end // HOUR * HOUR
        if hour != self._hour_start:
            self._reset_completed_hours(hour)
        points = db.execute("""SELECT min(t),avg(cpu),avg(ram),avg(disk),avg(rx),avg(tx)
            FROM samples WHERE t>=? GROUP BY CAST(t/? AS INTEGER) ORDER BY min(t)""",
                            (start, bucket)).fetchall()
        max_gap = max(45, interval * 1.5)
        result = {
            'points': points,
            'availability': self._availability(db, start, seconds),
            'maxGap': max_gap,
            'insights': insights.summary(db, start, seconds, max_gap, hours=self._disk_hours(db, end)),
        }
        if sensors:
            result['driveHistory'] = db.execute("""
                SELECT disk,max(temp),avg(temp),sum(predicted),count(predicted),count(*)
                FROM drive_history WHERE t>=? GROUP BY disk ORDER BY disk LIMIT 32""", (start,)).fetchall()
        self._responses[days] = (end, result)
        return result
