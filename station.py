"""Local monitor. Slow probes and outbound messages run outside the database lock."""
import copy
import json
import os
import platform
import queue
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import checks
import drives
import health_cache
import host_metrics
import integrations as io

THEMES = ('winter', 'spring', 'summer', 'autumn', 'city')
HATS = {'none': 0, 'scarf': 5, 'crown': 20, 'halo': 50}
DEFAULTS = dict(name='Frost', theme='winter', hat='none', cpu=85, ram=90, disk=85, watts=0, tariff=0)
DAY = 86400


class Station:
    def __init__(self, pet, cfg):
        self.pet = pet
        self.cfg = cfg
        self.specs = cfg.get('services', {})
        self.drive_sampler = drives.Drives(cfg.get('driveHealth', False))
        self.drives = {}
        self.lock = threading.RLock()
        self.outbox = queue.Queue(maxsize=50)
        self.db = sqlite3.connect(pet.data_dir / 'monitor.sqlite3', check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS samples(t INTEGER, cpu REAL, ram REAL, disk REAL, rx REAL, tx REAL, free INTEGER);
            CREATE TABLE IF NOT EXISTS checks(t INTEGER, name TEXT, ok INTEGER, ms INTEGER);
            CREATE TABLE IF NOT EXISTS events(t INTEGER, name TEXT, title TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT);
            CREATE INDEX IF NOT EXISTS ts ON samples(t);
            CREATE INDEX IF NOT EXISTS tc ON checks(t);
            CREATE INDEX IF NOT EXISTS te ON events(t);
        """)
        self.settings = self.read('settings', DEFAULTS.copy())
        self.progress = self.read('progress', dict(xp=0, streak=0, rescues=0, last=0))
        self.incidents = self.read('incidents', {})
        # Keep the retry budget across restarts, but always require fresh evidence.
        for incident in self.incidents.values():
            incident.update(fails=0, good=0, observedAt=None)
        self.daily = self.read('daily', None)
        self.services, self.peers, self.containers = {}, {}, {}
        self.busy = set()
        self.alerts = []
        self.network = [None, None]
        self.docker = 'Checking'
        self.persist = True
        self.model = os.getenv('FROSTBYTE_OLLAMA_MODEL', '')
        self.last_check = 0
        self._next_cleanup = 0
        self._history_cache = {}
        self._inventory_busy = False
        self._next_inventory = 0
        self._network_at = 0
        self._network_previous = None
        self._watch_until = 0

    def read(self, key, default):
        row = self.db.execute('SELECT v FROM state WHERE k=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def save(self, key):
        self.db.execute('REPLACE INTO state VALUES (?,?)', (key, json.dumps(getattr(self, key))))

    def configure(self, changes):
        with self.lock, self.db:
            if not changes.keys() <= DEFAULTS.keys():
                raise ValueError('Unknown setting')
            opts = {**self.settings, **changes}
            if not isinstance(opts['name'], str) or not 1 <= len(opts['name'].strip()) <= 24:
                raise ValueError('Choose a name of 1–24 characters')
            if opts['theme'] not in THEMES or HATS.get(opts['hat'], float('inf')) > self.progress['xp']:
                raise ValueError('Unknown theme or locked accessory')
            for key in ('cpu', 'ram', 'disk', 'watts', 'tariff'):
                low, high = (0, 10000) if key in ('watts', 'tariff') else (1, 100)
                if type(opts[key]) not in (int, float) or not low <= opts[key] <= high:
                    raise ValueError('Invalid ' + key)
            self.settings = opts
            self.save('settings')
            return opts

    def event(self, name, title, detail='', alert=False):
        with self.lock:
            self.db.execute('INSERT INTO events VALUES (?,?,?,?)', (int(time.time()), name, title, detail))
            if alert and os.getenv('FROSTBYTE_DISCORD') and not self.outbox.full():
                self.outbox.put_nowait(f'Frostbyte · {name} · {title} {detail}')

    def observe(self, name, item, now):
        inc = self.incidents.setdefault(name, dict(fails=0, good=0, attempts=0, until=0, since=0))
        if item['ok'] is None:
            # Pause observation, never reset the incident's action budget.
            inc.update(good=0, fails=0, observedAt=None)
            return
        previous = inc.get('observedAt')
        if previous is not None and not inc['good'] and 0 < now - previous <= 90:
            inc['outageSeconds'] = inc.get('outageSeconds', 0) + now - previous
        inc.setdefault('outageSeconds', 0)
        inc['observedAt'] = now
        if item['ok'] and (inc['fails'] or inc.get('outageSeconds')):
            inc['lastOutageSeconds'] = inc.get('outageSeconds', 0)
            inc['outageSeconds'] = 0
        inc['good'] = inc['good'] + 1 if item['ok'] else 0
        inc['fails'] = 0 if item['ok'] else inc['fails'] + 1
        if not inc['since'] and inc['fails'] >= 3:
            inc['since'] = now
            self.event(name, 'Three checks failed', item['detail'], True)
            inc['review'] = True
        if inc['since'] and inc['good'] >= 2:
            if inc.get('acted'):
                self.progress['rescues'] += 1
                self.progress['xp'] += 5
            self.event(name, 'Back online', f"Two checks passed · {inc.get('lastOutageSeconds', 0)}s observed outage", True)
            inc.update(since=0, attempts=0, acted=False, blocked=False)

    def eligible(self, name, now, manual):
        spec = self.specs.get(name, {})
        inc = self.incidents.get(name, {})
        return bool(spec.get('container') and spec.get('policy') in (('auto', 'approve') if manual else ('auto',))
                    and not checks.scheduled(spec, now)
                    and self.persist and name in self.services and not self.services[name].get('maintenance')
                    and inc.get('since') and inc['fails'] >= 3 and inc['attempts'] < 2
                    and now >= inc['until'] and 0 <= now - self.last_check < 90
                    and (manual or not inc.get('blocked')) and name not in self.busy)

    def recover(self, name, manual=False):
        now = int(time.time())
        with self.lock, self.db:
            if not self.eligible(name, now, manual):
                raise ValueError('Recovery unavailable. Check the policy, failures and cooldown.')
            target = self.specs[name]['container']
            inc = self.incidents[name]
            prior_attempts, prior_until = inc['attempts'], inc['until']
            inc.update(review=False, attempts=prior_attempts + 1, until=now + 300)
            self.save('incidents')
            self.busy.add(name)

        def cancelled():
            # Called under the station lock if a scheduled pause prevented action.
            if inc['since'] and inc['attempts'] == prior_attempts + 1:
                inc.update(attempts=prior_attempts, until=prior_until)
            self.event(name, 'Action cancelled', 'Check paused or unavailable.')
            return 'Check paused. No action taken.'

        try:
            status, logs = io.inspect(target)
            with self.lock, self.db:
                self.event(name, 'Container ' + status, logs)
                if checks.scheduled(self.specs[name], time.time()) or self.services[name].get('ok') is None:
                    return cancelled()
                if status not in ('exited', 'created') and not (manual and status == 'running'):
                    inc.update(blocked=True, attempts=inc['attempts'] - 1, until=0)
                    self.event(name, 'Automatic action skipped', 'Review the container before intervening.', True)
                    return 'No change. Review the container state.'
                if not inc['since'] or inc['fails'] < 3 or self.services[name].get('maintenance'):
                    return 'Check status changed. No action taken.'
            fresh = io.check(self.specs[name])
            with self.lock, self.db:
                current = time.time()
                if (checks.scheduled(self.specs[name], current) or fresh.get('ok') is None
                        or self.services[name].get('ok') is None):
                    return cancelled()
                if (fresh['ok'] or fresh.get('maintenance') or not self.persist
                        or inc['fails'] < 3 or self.services[name].get('maintenance')
                        or not 0 <= current - self.last_check < 90):
                    self.event(name, 'Action cancelled', 'Fresh evidence no longer supports recovery.')
                    return 'Check status changed. No action taken.'
            verb = 'restart' if status == 'running' else 'start'
            io.docker(verb, target)
            with self.lock, self.db:
                inc['acted'] = True
                self.event(name, 'Requested ' + verb, 'Waiting for two successful checks.', True)
            return 'Waiting for two successful checks.'
        except Exception:
            with self.lock, self.db:
                self.event(name, 'Recovery failed', 'Check Docker access and the configured name.', True)
            return 'Docker request failed.'
        finally:
            with self.lock, self.db:
                self.busy.discard(name)
                self.save('incidents')

    def sample(self, vitals, readings, now, volumes=None):
        health = None
        with self.lock, self.db:
            self.last_check = now
            if volumes is not None:
                self.drives = volumes
            values = [vitals[k] for k in ('cpuPercent', 'memoryPercent', 'diskPercent')]
            alerts = [k.upper() for k, v in zip(('cpu', 'ram', 'disk'), values)
                      if v is not None and v >= self.settings[k]]
            for letter, drive in self.drives.items():
                if drive.get('failurePredicted'):
                    alerts.append(letter + ' drive failure predicted')
            for name, item in readings.items():
                if checks.scheduled(self.specs[name], now):
                    item = readings[name] = checks.paused()
                self.observe(name, item, now)
                if item['ok'] is None:
                    # Skipping an observation cannot establish that a prior warning cleared.
                    for suffix in (' failed jobs', ' sync errors', ' certificate expires soon'):
                        if name + suffix in self.alerts:
                            alerts.append(name + suffix)
                    continue
                self.db.execute('INSERT INTO checks VALUES (?,?,?,?)', (now, name, item['ok'], item['ms']))
                activity = item['activity']
                prior = self.services.get(name, {}).get('activity', {})
                if 'assets' in activity:
                    activity['newAssets'] = max(0, activity['assets'] - prior.get('assets', activity['assets']))
                for key, label in [('failedJobs', 'failed jobs'), ('syncFailures', 'sync errors')]:
                    if activity.get(key):
                        alerts.append(name + ' ' + label)
                if activity.get('certificateDays', 99) <= 14:
                    alerts.append(name + ' certificate expires soon')
            for alert in set(alerts) ^ set(self.alerts):
                self.event(alert, 'Needs attention' if alert in alerts else 'Cleared', alert=True)
            self.services, self.alerts = readings, alerts
            p = self.progress
            elapsed = now - p['last']
            good = (not alerts and None not in values and all(v['ok'] for v in readings.values()))
            old = p['streak'] if 0 < elapsed <= 90 else 0
            p['streak'] = old + elapsed if good and 0 < elapsed <= 90 else 0
            if good:
                p['xp'] += max(0, p['streak'] // 60 - old // 60)
            p['last'] = now
            self.db.execute('INSERT INTO samples VALUES (?,?,?,?,?,?,?)', (now, *values, *self.network, vitals['diskFree']))
            self.save('progress')
            self.save('incidents')
            # Prune once per hour, keeping the 30-day query window exact.
            if now >= self._next_cleanup or now < self._next_cleanup - 3600:
                for table in ('samples', 'checks', 'events'):
                    self.db.execute('DELETE FROM ' + table + ' WHERE t < ?', (now - 30 * DAY,))
                self._next_cleanup = now + 3600
            self._history_cache.clear()
            self.persist = True
            if self.cfg.get('exportMcpHealth') is True:
                try:
                    health = health_cache.snapshot(now, vitals, self.drives, self.specs,
                                                   self.services, self.incidents)
                except (AttributeError, TypeError, ValueError):
                    pass  # Keep monitoring while a previous cache expires.
        if health is not None:
            health_cache.write_health(self.pet.data_dir, health)

    def history(self, days):
        if days not in (1, 7, 30):
            raise ValueError('Invalid history range')
        start = int(time.time()) - days * DAY
        with self.lock:
            cached = self._history_cache.get(days)
            if cached and 0 <= start - cached[0] < 15:
                return cached[1]
            points = self.db.execute("""SELECT min(t),avg(cpu),avg(ram),avg(disk),avg(rx),avg(tx)
                FROM samples WHERE t>=? GROUP BY CAST(t/? AS INTEGER) ORDER BY min(t)""",
                                     (start, days * 300)).fetchall()
            result = dict(points=points, availability=self._availability(start))
            self._history_cache[days] = (start, result)
            return result

    def _availability(self, start):
        checks = self.db.execute("""SELECT name,round(avg(ok)*100,2),count(*),round(avg(ms))
            FROM checks WHERE t>=? GROUP BY name""", (start,))
        return {n: dict(percent=p, count=c, latency=m) for n, p, c, m in checks}

    def healthy_count(self):
        with self.lock:
            return sum(item.get('ok') is True for item in self.services.values())

    def snapshot(self, view='all'):
        with self.lock:
            services = {}
            for name, spec in self.specs.items():
                services[name] = dict(self.services.get(name, dict(ok=None, detail='Checking', activity={})),
                                      policy=spec.get('policy', 'observe'), busy=name in self.busy,
                                      maintenanceWindow=spec.get('maintenance'),
                                      eligible=self.eligible(name, time.time(), True),
                                      incident=self.incidents.get(name, {}))
            data = dict(services=services, settings=self.settings, progress=self.progress,
                        alerts=self.alerts, hats=HATS, system=platform.system(),
                        lastCheck=self.last_check, persisted=self.persist)
            if view in ('all', 'pet'):
                self._watch_until = time.monotonic() + 10
                data['network'] = self.network
            if view in ('all', 'monitor'):
                data.update(drives=self.drives, docker=self.docker, containers=self.containers, peers=self.peers)
            if view in ('all', 'developer'):
                rows = self.db.execute('SELECT * FROM events ORDER BY rowid DESC LIMIT 80').fetchall()
                data.update(events=rows, daily=self.daily, model=bool(self.model))
            return copy.deepcopy(data)

    def report(self, question=''):
        with self.lock:
            start = int(time.time()) - DAY
            peaks = self.db.execute('SELECT max(cpu),max(ram),max(disk) FROM samples WHERE t>=?', (start,)).fetchone()
            first = self.db.execute('SELECT free FROM samples WHERE t>=? ORDER BY t LIMIT 1', (start,)).fetchone()
            recent = self.db.execute('SELECT name,title FROM events WHERE t>=? ORDER BY rowid DESC LIMIT 5',
                                     (start,)).fetchall()
            checks = self._availability(start)
        now = self.pet.current_vitals()
        labels = ('CPU', 'RAM', 'disk')
        summary = 'Last 24h peaks · ' + ', '.join(k + ' ' + (f'{v:g}%' if v is not None else 'n/a')
                                                  for k, v in zip(labels, peaks))
        if first:
            summary += f". Disk usage change {(first[0] - now['diskFree']) / 1e9:+.2f} GB."
        summary += ' ' + ' '.join(f"{k} passed {v['percent']}% of {v['count']} checks." for k, v in checks.items())
        summary += ' ' + ' · '.join(' '.join(row) for row in recent)
        summary += ' Current ' + ', '.join(
            k + ' ' + (str(now[field]) + '%' if now[field] is not None else 'n/a')
            for k, field in zip(labels, ('cpuPercent', 'memoryPercent', 'diskPercent'))) + '.'
        if self.model and question:
            try:
                return io.explain(self.model, question, summary)
            except Exception:
                return 'Local model unavailable. ' + summary
        return summary

    def pulse(self):
        # Piggyback on the existing host tick. Average idle traffic over the history interval.
        now = time.monotonic()
        interval = 2 if now < self._watch_until else 15
        if self._network_at and now - self._network_at < interval:
            return
        try:
            totals = host_metrics.network()
        except Exception:
            # A failed optional counter must never stop CPU protection or the demo.
            totals = None
        with self.lock:
            if self._network_previous and totals:
                elapsed = now - self._network_at
                self.network = [max(0, round((v - b) / elapsed))
                                for v, b in zip(totals, self._network_previous)]
            else:
                self.network = [None, None]
            self._network_at, self._network_previous = now, totals

    def background(self):
        while not self.pet.stop.is_set():
            try:
                today = str(date.today())
                if self.last_check and (not self.daily or self.daily[0] != today):
                    result = self.report('Write a concise daily health report.')
                    with self.lock, self.db:
                        self.daily = [today, result]
                        self.save('daily')
                        self.event('Daily report', today, result, self.cfg.get('sendDaily') is True)
                try:
                    io.notify(self.outbox.get(timeout=60 if self.daily else 3))
                except queue.Empty:
                    continue
                except Exception:
                    with self.lock, self.db:
                        self.event('Discord', 'Delivery failed')
            except sqlite3.Error:
                self.persist = False
                self.pet.stop.wait(10)

    def request_inventory(self):
        # One shared refresh for all Monitor tabs. Recovery always inspects its target directly.
        with self.lock:
            if self._inventory_busy or time.monotonic() < self._next_inventory:
                return
            self._inventory_busy = True
            self.docker = 'Checking'
        try:
            threading.Thread(target=self.inventory, daemon=True).start()
        except RuntimeError:
            with self.lock:
                self._inventory_busy = False
                self.docker = 'Unavailable'

    def inventory(self):
        try:
            try:
                rows, status = io.containers(), 'Connected'
            except Exception:
                rows, status = {}, 'Unavailable'
            peers = {}
            for label, port in self.cfg.get('peers', {}).items():
                try:
                    raw = json.loads(io.request(port, '/api/summary'))
                    peers[label] = {k: raw[k] for k in ('cpu', 'ram', 'disk', 'services')}
                except Exception:
                    peers[label] = None
            with self.lock:
                self.peers, self.containers, self.docker = peers, rows, status
        finally:
            with self.lock:
                self._inventory_busy = False
                self._next_inventory = time.monotonic() + 60

    def review(self, name):
        with self.lock:
            inc = self.incidents[name]
            target = self.specs[name].get('container')
            if (not target or not inc.get('review') or not inc['since'] or inc['fails'] < 3
                    or checks.scheduled(self.specs[name], time.time())):
                return
            inc['review'] = False
        try:
            status, detail = io.inspect(target)
        except Exception:
            status, detail = 'unavailable', 'Check Docker access and the configured name.'
        with self.lock, self.db:
            self.event(name, 'Container ' + status, detail)
            self.save('incidents')

    def run(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            while not self.pet.stop.is_set():
                try:
                    volumes = self.drive_sampler.read()
                except Exception:
                    # A missing Windows API or driver must never stop service monitoring.
                    volumes = {}
                readings = dict(zip(self.specs, pool.map(io.check, self.specs.values())))
                try:
                    self.sample(self.pet.current_vitals(), readings, int(time.time()), volumes)
                    for name in readings:
                        with self.lock:
                            auto = self.eligible(name, time.time(), False)
                        if not auto:
                            self.review(name)
                        if auto:
                            try:
                                self.recover(name)
                            except ValueError:
                                pass
                except sqlite3.Error:
                    self.persist = False
                self.pet.stop.wait(15)
