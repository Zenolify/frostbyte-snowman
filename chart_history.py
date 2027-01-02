"""Chart queries and bounded caches. All calls run under the station lock."""
import time

import insights

DAY = 86400
HOUR = 3600
RANGES = {'5m': (300, 1), '15m': (900, 1), '1h': (3600, 15),
          1: (DAY, 300), 7: (7 * DAY, 2100), 30: (30 * DAY, 9000)}


def availability(db, start):
    rows = db.execute("""SELECT name,round(avg(ok)*100,2),count(*),round(avg(ms))
        FROM checks WHERE t>=? GROUP BY name""", (start,))
    return _services(rows)


def _services(rows):
    return {n: dict(percent=p, count=c, latency=m) for n, p, c, m in rows}


class History:
    """Keep one set of completed hours, shared across chart refreshes."""

    def __init__(self):
        self._responses = {}
        self._hour = None
        self._disk = None
        self._checks = {}

    def invalidate(self, stamp, *, pruned=False):
        self._responses.clear()
        # An ordinary append changes only the live edge. Expiry, a backdated
        # sample or a clock adjustment can also change completed hours.
        if pruned or (self._hour is not None and stamp < self._hour):
            self._reset(None)

    def _reset(self, hour):
        self._hour = hour
        self._disk = None
        self._checks.clear()

    def _disk_hours(self, db, end):
        start = end - 7 * DAY
        first = self._hour - 7 * DAY + HOUR
        if self._disk is None:
            self._disk = insights.disk_hours(db, first, self._hour)
        return (insights.disk_hours(db, start, first) + self._disk
                + insights.disk_hours(db, self._hour, end + 1))

    def _availability(self, db, start, seconds):
        if seconds < DAY:
            return availability(db, start)
        first = self._hour - seconds + HOUR
        if seconds not in self._checks:
            # Bound the cache even if the service list has changed many times.
            rows = db.execute("""SELECT name,total(ok),count(ok),count(*),total(ms),count(ms)
                FROM checks WHERE t>=? AND t<? GROUP BY name LIMIT 101""",
                              (first, self._hour)).fetchall()
            self._checks[seconds] = rows if len(rows) <= 100 else None
        completed = self._checks[seconds]
        if not completed:
            return availability(db, start)

        # Preserve SQLite rounding, including NULL latency, and weight by
        # individual checks rather than averaging percentages across hours.
        placeholders = ','.join(['(?,?,?,?,?,?)'] * len(completed))
        params = [value for row in completed for value in row]
        rows = db.execute(f"""WITH parts(name,passed,known,n,elapsed,timed) AS (
            VALUES {placeholders}
            UNION ALL SELECT name,total(ok),count(ok),count(*),total(ms),count(ms)
                FROM checks WHERE t>=? AND t<? GROUP BY name
            UNION ALL SELECT name,total(ok),count(ok),count(*),total(ms),count(ms)
                FROM checks WHERE t>=? GROUP BY name)
            SELECT name,round(total(passed)/sum(known)*100,2),sum(n),round(total(elapsed)/sum(timed))
            FROM parts GROUP BY name""", (*params, start, first, self._hour))
        return _services(rows)

    def read(self, db, days, interval, sensors):
        if days not in RANGES:
            raise ValueError('Invalid history range')
        seconds, bucket = RANGES[days]
        end = int(time.time())
        start = end - seconds
        cached = self._responses.get(days)
        if cached and 0 <= end - cached[0] < 15:
            return cached[1]
        hour = end // HOUR * HOUR
        if hour != self._hour:
            self._reset(hour)
        points = db.execute("""SELECT min(t),avg(cpu),avg(ram),avg(disk),avg(rx),avg(tx)
            FROM samples WHERE t>=? GROUP BY CAST(t/? AS INTEGER) ORDER BY min(t)""",
                            (start, bucket)).fetchall()
        max_gap = max(45, interval * 1.5)
        result = dict(points=points, availability=self._availability(db, start, seconds), maxGap=max_gap,
                      insights=insights.summary(db, start, seconds, max_gap, hours=self._disk_hours(db, end)))
        if sensors:
            result['driveHistory'] = db.execute("""
                SELECT disk,max(temp),avg(temp),sum(predicted),count(predicted),count(*)
                FROM drive_history WHERE t>=? GROUP BY disk ORDER BY disk LIMIT 32""", (start,)).fetchall()
        self._responses[days] = (end, result)
        return result
