"""Local monitor. Slow probes and outbound messages run outside the database lock."""
from collections import deque
import management_schedule
import insights
from resource_trends import ResourceTrends
from network_insights import NetworkInsights
from service_intelligence import ServiceIntelligence
from intelligent_alerts import IntelligentAlerts
import maintenance
import copy
import os
import json
from settings_env import setting
import platform
import queue
import sqlite3
import web_push
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date

import checks
from chart_history import History, availability
import drives
import health_cache
import host_metrics
import integrations as io
import notifications
from local_files import checked_directory, regular_stat

THEMES = ('winter', 'spring', 'summer', 'autumn', 'city', 'orbit', 'cavern')
HATS = {'none': 0, 'scarf': 5, 'beanie': 10, 'crown': 20, 'headphones': 35, 'halo': 50, 'visor': 75}
UPTIME_MILESTONES = (3600, 86400, 604800, 2592000)
DEFAULTS = dict(serverName='Home server', location='', hardware='', chassis='sff', name='Frost', theme='winter', hat='none', cpu=85, ram=90, disk=85, watts=0, tariff=0)
DAY = 86400
HOST_ALERTS = ('cpu', 'ram', 'disk')
SMART_ALERT = ' drive failure predicted'
SERVICE_ALERTS = (
    ('failedJobs', ' failed jobs', 'immich', 'jobsPath'),
    ('syncFailures', ' sync errors', 'nextcloud', 'syncStatusFile'),
    ('certificateDays', ' certificate expires soon', 'caddy', None),
)


def open_monitor(database):
    # Hold the writer lock across commits, including when a second port is used.
    # Acquire it before reading any persisted incident or retry counter.
    db = sqlite3.connect(database, timeout=0, check_same_thread=False)
    try:
        if db.execute('PRAGMA locking_mode=EXCLUSIVE').fetchone() != ('exclusive',):
            raise sqlite3.OperationalError('Exclusive mode unavailable')
        db.execute('BEGIN EXCLUSIVE')
        db.commit()
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA wal_autocheckpoint=512')
        db.execute('PRAGMA journal_size_limit=4194304')
        return db
    except sqlite3.Error:
        db.close()
        raise sqlite3.OperationalError('Cannot acquire monitor database. Check for another instance or storage errors.') from None


class Station:
    def __init__(self, pet, cfg, docker_warmup=0):
        self.docker_ready_at = time.monotonic() + docker_warmup if docker_warmup else None
        self.pet = pet
        self.cfg = cfg
        self._live = deque(maxlen=32)
        self.specs = cfg.get('services', {})
        self.drive_sampler = drives.Drives(cfg.get('driveHealth', False))
        self.drives = {}
        self.lock = threading.RLock()
        self.children = []
        self.outbox = queue.Queue(maxsize=50)
        self.notifications = notifications.Dispatcher(cfg, self.specs)
        database = checked_directory(pet.data_dir) / 'monitor.sqlite3'
        for suffix in ('', '-wal', '-shm', '-journal'):
            path = database.with_name(database.name + suffix)
            if os.path.lexists(path):
                regular_stat(path)
        self.db = open_monitor(database)
        try:
            self._initialize(pet, cfg)
        except BaseException:
            self.db.close()
            raise

    def _initialize(self, pet, cfg):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS samples(t INTEGER, cpu REAL, ram REAL, disk REAL, rx REAL, tx REAL, free INTEGER);
            CREATE TABLE IF NOT EXISTS checks(t INTEGER, name TEXT, ok INTEGER, ms INTEGER);
            CREATE TABLE IF NOT EXISTS events(t INTEGER, name TEXT, title TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS drive_history(
                t INTEGER, disk INTEGER, temp REAL, predicted INTEGER, PRIMARY KEY(t,disk));
            CREATE INDEX IF NOT EXISTS ts ON samples(t);
            CREATE INDEX IF NOT EXISTS tc ON checks(t);
            CREATE INDEX IF NOT EXISTS te ON events(t);
        """)
        from admin_tools import apply_pending_restore
        apply_pending_restore(self.db, pet.data_dir)
        self.push = web_push.Channel(self.db, self.lock)
        self.settings = {**DEFAULTS, **self.read('settings', {})}
        self.resource_trends = ResourceTrends(cfg)
        self.network_insights = NetworkInsights(cfg, pet.data_dir)
        self.service_intelligence = ServiceIntelligence(cfg)
        self.advisories = IntelligentAlerts()
        self.inventory_at = None
        self.analysis_unavailable = False
        self.insights = insights.SystemStats(cfg, pet.data_dir)
        self.progress = dict(xp=0, streak=0, rescues=0, last=0, uptimeMilestone=0)
        self.progress.update(self.read('progress', {}))
        self.incidents = self.read('incidents', {})
        # Keep the retry budget across restarts, but always require fresh evidence.
        for incident in self.incidents.values():
            incident.update(fails=0, good=0, observedAt=None)
        self.daily = self.read('daily', None)
        self.services, self.peers, self.containers = {}, {}, {}
        self.busy = set()
        self._interrupted = set()
        self._recovery_busy = False
        saved_alerts = self.read('alerts', [])
        configured = {key.upper() for key in HOST_ALERTS}
        if self.drive_sampler.sensors:
            configured.update(letter + SMART_ALERT for letter in ('C:', 'D:'))
        configured.update(name + suffix for name, spec in self.specs.items()
                          for _, suffix, kind, option in SERVICE_ALERTS
                          if spec.get('kind') == kind and (option is None or spec.get(option)))
        self.alerts = [alert for alert in saved_alerts if alert in configured]
        self.unconfirmed_alerts = self.alerts.copy()
        if self.alerts != saved_alerts:
            with self.db:
                self.save('alerts')
        self.network = [None, None]
        self.docker = 'Checking'
        self.persist = True
        self.model = setting('OLLAMA_MODEL', '')
        self.last_check = 0
        self._next_cleanup = 0
        self._next_sensors = 0
        self._next_peers = 0
        self._peer_busy = False
        self.restart_days = self.read('restart_days', {})
        self.last_healthy = {}
        self.scheduled = {n for n,s in self.specs.items() if s.get('restartAt')}
        self._history = History()
        self._uptime_cache = None
        self._inventory_busy = False
        self._next_inventory = 0
        self._network_at = 0
        self._network_previous = None
        from managed_services import ManagedServices
        from managed_docker import ManagedDocker
        self.managed_services = ManagedServices(self)
        self.managed_docker = ManagedDocker(self)
        self.alert_schedule = self.read('alert_schedule', {})
        self.notifications.muted = self.push.muted = self.muted
        self._active_windows = set()
        self._domain_hour = None
        self._watch_until = 0

    @contextmanager
    def _transaction(self):
        # Block recovery before another thread can see a failed commit as fresh evidence.
        with self.lock:
            try:
                with self.db:
                    yield
            except sqlite3.Error:
                self.persist = False
                self._interrupted.update(self.busy)
                raise

    def read(self, key, default):
        row = self.db.execute('SELECT v FROM state WHERE k=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def save(self, key):
        self.db.execute('REPLACE INTO state VALUES (?,?)', (key, json.dumps(getattr(self, key))))

    def configure(self, changes):
        with self._transaction():
            if not changes.keys() <= DEFAULTS.keys():
                raise ValueError('Unknown setting')
            opts = {**self.settings, **changes}
            for field in ('serverName', 'location', 'hardware'):
                value = opts[field]
                if not isinstance(value, str) or len(value) > 48 or not value.isprintable():
                    raise ValueError('Use up to 48 printable characters per server label')
            if not opts['serverName'].strip() or opts['chassis'] not in ('tower', 'sff'):
                raise ValueError('Choose a server name and case')
            if not isinstance(opts['name'], str) or not 1 <= len(opts['name'].strip()) <= 24:
                raise ValueError('Choose a name of 1–24 characters')
            if (opts['theme'] not in THEMES or not isinstance(opts['hat'], str)
                    or HATS.get(opts['hat'], float('inf')) > self.progress['xp']):
                raise ValueError('Unknown theme or locked accessory')
            for key in ('cpu', 'ram', 'disk', 'watts', 'tariff'):
                low, high = (0, 10000) if key in ('watts', 'tariff') else (1, 100)
                if type(opts[key]) not in (int, float) or not low <= opts[key] <= high:
                    raise ValueError('Invalid ' + key)
            self.settings = opts
            self.save('settings')
            return opts

    def muted(self):
        return management_schedule.quiet(self.alert_schedule, time.time())

    def event(self, name, title, detail='', alert=False):
        with self.lock:
            self.db.execute('INSERT INTO events VALUES (?,?,?,?)', (int(time.time()), name, title, detail))
            if alert and self.muted():
                return
            if alert and setting('DISCORD') and not self.outbox.full():
                self.outbox.put_nowait(f'ServerByte · {name} · {title} {detail}')
            if alert:
                self.notifications.enqueue(name, title)
                self.push.notify()

    def observe(self, name, item, now):
        inc = self.incidents.setdefault(name, dict(fails=0, good=0, attempts=0, until=0, since=0))
        previous = inc.get('observedAt')
        gap = previous is not None and not 0 <= now - previous < 90
        if gap:
            inc.update(good=0, fails=0)
        if name in self.busy and (gap or item['ok'] is not False or item.get('maintenance')):
            # Even if three new failures arrive, an older inspection is invalid.
            self._interrupted.add(name)
        if item['ok'] is None or item.get('maintenance'):
            # Pause observation, never reset the incident's action budget.
            inc.update(good=0, fails=0, observedAt=None)
            return
        if not gap and previous is not None and not inc['good'] and now > previous:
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
                    and (manual or not inc.get('blocked')) and not self.busy)

    def recover(self, name, manual=False):
        now = int(time.time())
        started = time.monotonic()
        stop = getattr(self.pet, 'stop', None)
        with self.lock:
            if not self.eligible(name, now, manual) or (stop and stop.is_set()):
                raise ValueError('Recovery unavailable. Check the policy, failures and cooldown.')
            target = self.specs[name]['container']
            inc = self.incidents[name]
            prior_attempts, prior_until = inc['attempts'], inc['until']
            inc.update(review=False, attempts=prior_attempts + 1, until=now + 300)
            with self._transaction():
                self.save('incidents')
            self.busy.add(name)

        def interrupted():
            spec = self.specs[name]
            current = time.time()
            return (name in self._interrupted or not self.persist or (stop and stop.is_set())
                    or time.monotonic() - started >= 90 or not 0 <= current - self.last_check < 90
                    or spec.get('container') != target or checks.scheduled(spec, current)
                    or spec.get('policy') not in (('auto', 'approve') if manual else ('auto',))
                    or not inc['since'] or inc['fails'] < 3
                    or self.services.get(name, {}).get('ok') is not False
                    or self.services[name].get('maintenance'))

        def cancelled():
            # Release only our own reservation, never a later incident.
            if inc['since'] and inc['attempts'] == prior_attempts + 1:
                inc.update(attempts=prior_attempts, until=prior_until)
            self.event(name, 'Action cancelled', 'Check paused or unavailable.')
            return 'Check paused. No action taken.'

        try:
            identity, logs = io.inspect(target)
            status = identity.status
            with self._transaction():
                self.event(name, 'Container ' + status, logs)
                if interrupted():
                    return cancelled()
                if status not in ('exited', 'created') and not (manual and status == 'running'):
                    inc.update(blocked=True, attempts=inc['attempts'] - 1, until=0)
                    self.event(name, 'Automatic action skipped', 'Review the container before intervening.', True)
                    return 'No change. Review the container state.'
            fresh = io.check(self.specs[name])
            with self._transaction():
                if fresh.get('maintenance') and name not in self._interrupted:
                    inc.update(fails=0, good=0, observedAt=None)
                if interrupted() or fresh.get('ok') is None:
                    return cancelled()
                if fresh['ok'] is not False:
                    self.event(name, 'Action cancelled', 'Fresh evidence no longer supports recovery.')
                    return 'Check status changed. No action taken.'
            verified = io.inspect_identity(target)
            with self._transaction():
                if interrupted():
                    return cancelled()
                if verified != identity:
                    self.event(name, 'Action cancelled', 'Container identity or state changed.')
                    return 'Container changed. No action taken.'
            verb = 'restart' if status == 'running' else 'start'
            io.docker(verb, identity.container_id)
            with self._transaction():
                if not inc['since'] or inc['attempts'] != prior_attempts + 1:
                    self.event(name, 'Request completed', 'Original incident already closed.')
                    return 'Original incident already closed.'
                inc['acted'] = True
                self.event(name, 'Requested ' + verb, 'Waiting for two successful checks.', True)
            return 'Waiting for two successful checks.'
        except sqlite3.Error:
            raise
        except Exception:
            with self._transaction():
                self.event(name, 'Recovery failed', 'Check Docker access and the configured name.', True)
            return 'Docker request failed.'
        finally:
            with self._transaction():
                self.busy.discard(name)
                self._interrupted.discard(name)
                self.save('incidents')

    def sample(self, vitals, readings, now, volumes=None):
        health = None
        with self._transaction():
            self.last_check = now
            if volumes is not None:
                self.drives = volumes
            values = [vitals.get(k) for k in ('cpuPercent', 'memoryPercent', 'diskPercent')]
            values = [value if type(value) in (int, float) and 0 <= value <= 100 else None for value in values]
            evidence = {key.upper(): value >= self.settings[key] for key, value in zip(HOST_ALERTS, values)
                        if value is not None}
            for letter, drive in (volumes or {}).items():
                predicted = (drive or {}).get('failurePredicted')
                if type(predicted) is bool:
                    evidence[letter + SMART_ALERT] = predicted
            if self.cfg.get('domainExpiry') and self._domain_hour != now // 3600:
                management_schedule.reminders(self, now)
            for name, item in readings.items():
                paused = checks.scheduled(self.specs[name], now)
                if paused:
                    item = readings[name] = checks.paused()
                if paused != (name in self._active_windows):
                    result = 'Maintenance started' if paused else 'Maintenance ended'
                    if not paused and not item.get('maintenance') and item.get('ok') is not None:
                        result += ' · check passed' if item['ok'] else ' · check failed'
                    self.event(name, result)
                if name in self.scheduled and item.get('ok') is True and not item.get('maintenance'):
                    self.last_healthy[name] = now
                elif name in self.scheduled and not item.get('maintenance'):
                    self.last_healthy.pop(name, None)
                self.observe(name, item, now)
                if item['ok'] is None:
                    continue
                self.db.execute('INSERT INTO checks VALUES (?,?,?,?)', (now, name, item['ok'], item['ms']))
                activity = item.get('activity') or {}
                prior = self.services.get(name, {}).get('activity') or {}
                if 'assets' in activity:
                    activity['newAssets'] = max(0, activity['assets'] - prior.get('assets', activity['assets']))
                if item.get('maintenance'):
                    continue
                for key, suffix, _, _ in SERVICE_ALERTS:
                    value = activity.get(key)
                    if type(value) is not int or (key == 'failedJobs' and activity.get('jobsUnavailable')):
                        continue
                    if key == 'certificateDays':
                        warning = value <= 14
                    elif value >= 0:
                        warning = value > 0
                    else:
                        continue
                    # A certificate may still be expiring when the HTTP request fails.
                    if warning or item['ok'] is True:
                        evidence[name + suffix] = warning
            active = dict.fromkeys(self.alerts)
            for alert, warning in evidence.items():
                if warning and alert not in active:
                    active[alert] = None
                    self.event(alert, 'Needs attention', alert=True)
                elif not warning and alert in active:
                    del active[alert]
                    self.event(alert, 'Cleared', alert=True)
            alerts = list(active)
            if self.alerts != alerts or not self.persist:
                self.alerts = alerts
                self.save('alerts')
            self.unconfirmed_alerts = [alert for alert in alerts if alert not in evidence]
            self.services = readings
            p = self.progress
            elapsed = now - p['last']
            good = (not alerts and None not in values and all(v['ok'] for v in readings.values()))
            old = p['streak'] if 0 < elapsed <= 90 else 0
            p['streak'] = old + elapsed if good and 0 < elapsed <= 90 else 0
            if good:
                p['xp'] += max(0, p['streak'] // 60 - old // 60)
            p['last'] = now
            uptime = vitals.get('uptimeSeconds')
            if (vitals.get('hostFresh') is True and vitals.get('uptimeSource') == 'server'
                    and type(uptime) is int):
                for milestone in UPTIME_MILESTONES:
                    if p['uptimeMilestone'] < milestone <= uptime:
                        p['uptimeMilestone'] = milestone
            if vitals.get('hostFresh') is False:
                self.network = [None, None]
                self._network_previous = None
                self._network_at = 0
            self.db.execute('INSERT INTO samples VALUES (?,?,?,?,?,?,?)', (now, *values, *self.network, vitals['diskFree']))
            self.save('progress')
            self.save('incidents')
            if self.drive_sampler.sensors and volumes and (now >= self._next_sensors or now < self._next_sensors - 300):
                for disk in volumes.values():
                    number = disk.get('disk')
                    if number is not None:
                        self.db.execute('INSERT OR IGNORE INTO drive_history VALUES (?,?,?,?)',
                                        (now, number, disk.get('temperatureC'), disk.get('failurePredicted')))
                self._next_sensors = now + 300
            # Prune once per hour, respecting the configured history window.
            cleanup = now >= self._next_cleanup or now < self._next_cleanup - 3600
            if cleanup:
                for table in ('samples', 'checks', 'events', 'drive_history'):
                    self.db.execute('DELETE FROM ' + table + ' WHERE t < ?', (now - self.cfg.get('retentionDays', 30) * DAY,))
                from incident_timeline import prune
                prune(self.db, now - self.cfg.get('retentionDays', 30) * DAY)
                self.db.execute('PRAGMA optimize')
                self._next_cleanup = now + 3600
            self._history.invalidate(now, pruned=cleanup)
            self.persist = True
            if self.cfg.get('exportMcpHealth') is True:
                try:
                    health = health_cache.snapshot(now, vitals, self.drives, self.specs,
                                                   self.services, self.incidents)
                except (AttributeError, TypeError, ValueError):
                    pass  # Keep monitoring while a previous cache expires.
        self._active_windows = {name for name in readings if checks.scheduled(self.specs[name], now)}
        self._domain_hour = now // 3600
        # Optional analysis runs only after committing the monitoring transaction.
        with self.lock:
            try:
                self.resource_trends.observe(now, vitals, self.insights.snapshot(for_trends=True))
                self.service_intelligence.observe(now, readings, self.docker, self.containers, self.inventory_at)
                self.advisories.observe(now, self.resource_trends.snapshot(now, alerts_only=True),
                                        self.service_intelligence.snapshot(now),
                                        self.network_insights.snapshot(now, compact=True))
                self.analysis_unavailable = False
            except (AttributeError, LookupError, TypeError, ValueError, ArithmeticError):
                self.analysis_unavailable = True
        if health is not None:
            health_cache.write_health(self.pet.data_dir, health)

    def intelligence(self):
        now = int(time.time())
        with self.lock:
            if self.analysis_unavailable:
                return {'unavailable': True}
            return dict(resources=self.resource_trends.snapshot(now, compact=True),
                        services=self.service_intelligence.snapshot(now),
                        network=self.network_insights.snapshot(now, compact=True),
                        alerts=self.advisories.snapshot(now))

    def history(self, days):
        with self.lock:
            return self._history.read(self.db, days, self.cfg.get('serviceIntervalSeconds', 15),
                                      self.drive_sampler.sensors)

    def healthy_count(self):
        with self.lock:
            return sum(item.get('ok') is True for item in self.services.values())

    def _dashboard_uptime(self):
        names = tuple(self.specs)[:32]
        if not names:
            return {}
        now = time.monotonic()
        end = int(time.time())
        cached = self._uptime_cache
        if cached and names == cached[0] and 0 <= now - cached[1] < 300 and end >= cached[2]:
            return cached[3]
        start = end - DAY
        histories = {name: dict(start=start, buckets=[None] * 24) for name in names}
        placeholders = ','.join('?' for _ in names)
        rows = self.db.execute(f"""SELECT name, (t - ?) / 3600 AS bucket, SUM(ok), COUNT(*)
            FROM checks WHERE t >= ? AND t < ? AND name IN ({placeholders}) AND ok IN (0, 1)
            GROUP BY name, bucket""", (start, start, end, *names))
        for name, bucket, passed, total in rows:
            histories[name]['buckets'][bucket] = [passed, total]
        self._uptime_cache = (names, now, end, histories)
        return histories

    def snapshot(self, view='all', *, dashboard_uptime=False):
        with self.lock:
            services = {}
            for name, spec in self.specs.items():
                services[name] = dict(self.services.get(name, dict(ok=None, detail='Checking', activity={})),
                                      policy=spec.get('policy', 'observe'), busy=name in self.busy,
                                      maintenanceWindow=spec.get('maintenance'),
                                      eligible=self.eligible(name, time.time(), True),
                                      incident=self.incidents.get(name, {}))
                services[name]['kind'] = spec.get('kind', 'http')
                if view == 'monitor' and 'immichBackupCheck' in spec:
                    services[name]['immichBackupCheck'] = spec['immichBackupCheck']
                if 'launchUrl' in spec:
                    services[name]['launchUrl'] = spec['launchUrl']
            data = dict(services=services, settings=self.settings, progress=self.progress,
                        alerts=self.alerts, unconfirmedAlerts=self.unconfirmed_alerts,
                        hats=HATS, system=platform.system(),
                        lastCheck=self.last_check, persisted=self.persist)
            if view in ('all', 'pet'):
                self._watch_until = time.monotonic() + 10
                data['network'] = self.network
                data['hotDrive'] = any(type(t) in (float, int) and t >= 60
                                       for drive in self.drives.values()
                                       if (t := drive.get('temperatureC')) is not None)
            if view == 'dashboard':
                data['peers'] = self.peers
                if dashboard_uptime:
                    try:
                        histories = self._dashboard_uptime()
                    except sqlite3.Error:
                        # Keep current readings available if optional history is unreadable.
                        histories = {}
                    for name, history in histories.items():
                        services[name]['uptimeHistory'] = history
            if view in ('all', 'monitor'):
                data.update(drives=self.drives, docker=self.docker, containers=self.containers, peers=self.peers)
            if view == 'monitor':
                data['dockerInventoryAt'] = self.inventory_at
            if view in ('all', 'developer'):
                rows = self.db.execute('SELECT * FROM events ORDER BY rowid DESC LIMIT 80').fetchall()
                data.update(events=rows, daily=self.daily, model=bool(self.model))
            return copy.deepcopy(data)

    def report(self, question=''):
        with self.lock:
            start = int(time.time()) - DAY
            peaks = self.db.execute('SELECT max(cpu),max(ram),max(disk) FROM samples WHERE t>=?', (start,)).fetchone()
            first = self.db.execute('SELECT free FROM samples WHERE t>=? AND free IS NOT NULL ORDER BY t LIMIT 1', (start,)).fetchone()
            recent = self.db.execute('SELECT name,title FROM events WHERE t>=? ORDER BY rowid DESC LIMIT 5',
                                     (start,)).fetchall()
            checks = availability(self.db, start)
        now = self.pet.current_vitals()
        labels = ('CPU', 'RAM', 'disk')
        summary = 'Last 24h peaks · ' + ', '.join(k + ' ' + (f'{v:g}%' if v is not None else 'n/a')
                                                  for k, v in zip(labels, peaks))
        if first and now['diskFree'] is not None:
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
        interval = 2 if now < self._watch_until else self.cfg.get('networkIntervalSeconds', 15)
        if self._network_at and now - self._network_at < interval:
            return
        try:
            totals = host_metrics.network()
        except Exception:
            # A failed optional counter must never stop CPU protection or the demo.
            totals = None
        vitals = self.pet.current_vitals()
        with self.lock:
            if self._network_previous and totals:
                elapsed = now - self._network_at
                self.network = [max(0, round((v - b) / elapsed))
                                for v, b in zip(totals, self._network_previous)]
            else:
                self.network = [None, None]
            self._network_at, self._network_previous = now, totals
            self.network_insights.observe(int(time.time()), self.network)
            self._live.append((now, vitals['cpuPercent'], vitals['memoryPercent'],
                               vitals['diskPercent'], *self.network))

    def live_history(self):
        # Return relative seconds so client and server clocks need not agree.
        with self.lock:
            now = time.monotonic()
            self._watch_until = now + 10
            return dict(points=[[t - now, *values] for t, *values in self._live
                                if 0 <= now - t <= 60])

    def _spawn(self, target, args=()):
        # Retain only live children so shutdown can drain writers before backup.
        with self.lock:
            if self.pet.stop.is_set():
                return
            worker = threading.Thread(target=target, args=args, daemon=True)
            worker.start()
            self.children = [child for child in self.children if child.is_alive()]
            self.children.append(worker)

    def drain(self, workers, timeout=30):
        self.pet.stop.set()
        if self.push.enabled:
            self.push.pending.set()
        with self.notifications.wake:
            self.notifications.wake.notify_all()
        try:
            self.outbox.put_nowait(None)
        except queue.Full:
            pass
        deadline = time.monotonic() + timeout
        def wait(group):
            for worker in group:
                worker.join(max(0, deadline - time.monotonic()))
                if worker.is_alive():
                    raise TimeoutError('A monitor worker is still active')
        wait(workers)
        wait(self.children)
        self.db.close()

    def _service_scheduler(self):
        while not self.pet.stop.is_set():
            try:
                self.managed_services.tick(int(time.time()))
            except (ValueError, RuntimeError, OSError, sqlite3.Error):
                try:
                    with self._transaction():
                        self.event('Windows service management', 'Service check failed')
                except sqlite3.Error:
                    return
            if self.pet.stop.wait(10):
                return

    def background(self):
        if self.cfg.get('managedServices'):
            self._spawn(self._service_scheduler)
        if self.push.enabled:
            self._spawn(self.push.run, (self.pet.stop,))
        if 'watchdog' in self.notifications.channels:
            self._spawn(self.notifications.watchdog,
                        (self.pet.stop, self._watchdog_fresh, self._delivery_failed))
        if self.notifications.channels.keys() & {'ntfy', 'email'}:
            self._spawn(self.notifications.run, (self.pet.stop, self._delivery_failed))
        while not self.pet.stop.is_set():
            try:
                today = str(date.today())
                if self.last_check and (not self.daily or self.daily[0] != today):
                    result = self.report('Write a concise daily health report.')
                    with self._transaction():
                        self.daily = [today, result]
                        self.save('daily')
                        self.event('Daily report', today, result, self.cfg.get('sendDaily') is True)
                try:
                    message = self.outbox.get(timeout=60 if self.daily else 3)
                    if message is None:
                        return
                    if not self.muted():
                        io.notify(message)
                except queue.Empty:
                    continue
                except Exception:
                    with self._transaction():
                        self.event('Discord', 'Delivery failed')
            except sqlite3.Error:
                self.pet.stop.wait(10)

    def _watchdog_fresh(self):
        if not self.pet.host_fresh():
            return False
        with self.lock:
            return self.persist and bool(self.last_check) and 0 <= time.time() - self.last_check < 90

    def _delivery_failed(self, channel):
        try:
            with self._transaction():
                self.event(channel, 'Delivery failed')
        except sqlite3.Error:
            pass

    def request_peers(self):
        # One short-lived worker per refresh, independent of Docker inventory.
        if not self.cfg.get('peers'):
            return
        with self.lock:
            if self._peer_busy or time.monotonic() < self._next_peers:
                return
            self._peer_busy = True
        try:
            self._spawn(self.refresh_peers)
        except RuntimeError:
            with self.lock:
                self._peer_busy = False

    def refresh_peers(self):
        peers = {}
        try:
            for label, port in self.cfg.get('peers', {}).items():
                if self.pet.stop.is_set():
                    return
                try:
                    raw = json.loads(io.request(port, '/api/summary', timeout=2))
                    values = {k: raw[k] for k in ('cpu', 'ram', 'disk')}
                    if any(v is not None and (type(v) not in (int,float) or not 0 <= v <= 100)
                           for v in values.values()) or type(raw['services']) is not int or raw['services'] < 0:
                        raise ValueError('Unexpected peer readings')
                    peers[label] = dict(values, services=raw['services'])
                except Exception:
                    peers[label] = None
        finally:
            with self.lock:
                self.peers = peers
                self._peer_busy = False
                self._next_peers = time.monotonic() + 60

    def request_inventory(self):
        # One shared refresh for all Monitor tabs. Recovery always inspects its target directly.
        with self.lock:
            if self._inventory_busy or time.monotonic() < self._next_inventory:
                return
            self._inventory_busy = True
            self.docker = 'Checking'
        try:
            self._spawn(self.inventory)
        except RuntimeError:
            with self.lock:
                self._inventory_busy = False
                self.docker = 'Unavailable'

    def inventory(self):
        try:
            try:
                if self.warming_up():
                    rows, status = {}, 'Docker warming up'
                else:
                    rows, status = io.containers(), 'Connected'
            except Exception:
                rows, status = {}, 'Unavailable'
            with self.lock:
                self.containers, self.docker = rows, status
                self.inventory_at = int(time.time()) if status == 'Connected' else None
        finally:
            with self.lock:
                self._inventory_busy = False
                self._next_inventory = time.monotonic() + 60

    def request_recovery(self):
        # No idle thread and no queue of stale decisions. A later sample retries.
        with self.lock:
            if self._recovery_busy or self.busy or not self.persist:
                return
            now = time.time()
            pending = [name for name in self.services
                       if self.eligible(name, now, False) or self._needs_review(name, now)]
            pending.extend(name for name in self.scheduled if maintenance.due(self, name, now))
            if not pending:
                return
            self._recovery_busy = True
        try:
            self._spawn(self._recovery_pass, args=(pending,))
        except RuntimeError:
            with self.lock:
                self._recovery_busy = False

    def _recovery_pass(self, pending):
        try:
            for name in pending:
                if self.pet.stop.is_set():
                    return
                with self.lock:
                    restart = name in self.scheduled and maintenance.due(self, name, time.time())
                    auto = self.eligible(name, time.time(), False)
                if restart:
                    maintenance.run(self, name)
                    continue
                if auto:
                    try:
                        self.recover(name)
                    except ValueError:
                        continue  # Another request or a newer sample took precedence.
                else:
                    self.review(name)
        except sqlite3.Error:
            pass  # _transaction disabled actions until the next successful sample.
        finally:
            with self.lock:
                self._recovery_busy = False

    def _needs_review(self, name, now):
        inc = self.incidents[name]
        return (self.specs[name].get('container') and inc.get('review')
                and inc['since'] and inc['fails'] >= 3 and not self.busy
                and 0 <= now - self.last_check < 90 and self.persist
                and not checks.scheduled(self.specs[name], now))

    def review(self, name):
        with self.lock:
            inc = self.incidents[name]
            target = self.specs[name].get('container')
            if not self._needs_review(name, time.time()):
                return
            inc['review'] = False
        try:
            identity, detail = io.inspect(target)
            status = identity.status
        except Exception:
            status, detail = 'unavailable', 'Check Docker access and the configured name.'
        with self._transaction():
            self.event(name, 'Container ' + status, detail)
            self.save('incidents')

    def warming_up(self):
        return self.docker_ready_at is not None and time.monotonic() < self.docker_ready_at

    def probe(self, spec):
        if (spec.get('container') or spec.get('dockerDependent')) and self.warming_up():
            if checks.scheduled(spec, time.time()):
                return checks.paused()
            return dict(ok=None, ms=None, maintenance=False, detail='Docker warming up', activity={})
        try:
            return io.check(spec)
        except Exception:
            # A broken adapter is not evidence that the monitored service is down.
            return dict(ok=None, ms=None, maintenance=False, detail='Probe unavailable', activity={})

    def run(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            while not self.pet.stop.is_set():
                try:
                    volumes = self.drive_sampler.read()
                except Exception:
                    # A missing Windows API or driver must never stop service monitoring.
                    volumes = {}
                readings = dict(zip(self.specs, pool.map(self.probe, self.specs.values())))
                try:
                    self.sample(self.pet.current_vitals(), readings, int(time.time()), volumes)
                    self.request_recovery()
                except sqlite3.Error:
                    pass  # _transaction marks failed samples unavailable for recovery.
                self.insights.poll(self.resource_trends.optional_interval_seconds(int(time.time())))
                self.pet.stop.wait(self.cfg.get('serviceIntervalSeconds', 15))
