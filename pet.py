import json
import os
import shutil
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from diagnostics import ReportCache, top_cpu_processes
from trigger_recovery import TriggerRecovery


def read_cpu():
    try:
        with Path('/proc/stat').open() as stats:
            ticks = [int(value) for value in stats.readline().split()[1:9]]
        return sum(ticks), ticks[3] + ticks[4]
    except (OSError, IndexError, ValueError):
        return None


def cpu_load(previous, current):
    if previous is None or current is None:
        return None
    total = current[0] - previous[0]
    idle = current[1] - previous[1]
    return max(0, min(100, round(100 * (total - idle) / total))) if total > 0 else None


def uptime():
    try:
        return int(float(Path('/proc/uptime').read_text().split()[0])), 'server'
    except (OSError, IndexError, ValueError):
        return int(time.monotonic() - PROCESS_STARTED), 'app'


PROCESS_STARTED = time.monotonic()
MOODS = {
    'cozy': 'All quiet in the snow globe.',
    'busy': 'My little snow brain is working hard.',
    'melting': 'My brain is melting! Give me a moment to cool off.',
    'hungry': 'The snowbank is getting full. I could use some free space.',
}


class Recovery:
    def __init__(self):
        self.resting = False
        self.hot_samples = 0
        self.cool_samples = 0
        self.message = 'Diary jobs active.'

    def update(self, cpu):
        self.hot_samples = self.hot_samples + 1 if cpu is not None and cpu >= 80 else 0
        self.cool_samples = self.cool_samples + 1 if cpu is not None and cpu <= 55 else 0
        if not self.resting and self.hot_samples >= 2:
            self.resting = True
            self.message = 'Resting. Diary jobs paused while CPU load is high.'
            return 'paused'
        elif self.resting and self.cool_samples >= 3:
            self.resting = False
            self.message = 'Cooled down. Diary jobs resumed.'
            return 'resumed'
        return None

    def snapshot(self):
        return {'resting': self.resting, 'message': self.message}


class RecoveryDemo:
    """Run a fixed, isolated report queue through the live recovery policy."""

    def __init__(self, *, guest=False):
        self.recovery = Recovery()
        self.pending = deque()
        self.completed = []
        self.samples = []
        self.disk_report = 'Sample disk usage' if guest else 'Live disk usage'
        self.uptime_report = 'Sample uptime' if guest else 'Live uptime'

    def start(self):
        if self.pending:
            return
        self.recovery = Recovery()
        self.pending.extend(('Peak simulated CPU', self.disk_report, self.uptime_report))
        self.completed.clear()
        self.samples.clear()

    def advance(self, vitals):
        if not self.pending:
            return
        cpu = 94 if len(self.samples) < 5 else 25
        self.samples.append(cpu)
        self.recovery.update(cpu)
        # Leave the batch queued long enough for the overload policy to engage.
        if len(self.samples) == 1 or self.recovery.resting:
            return

        job = self.pending.popleft()
        if job == 'Peak simulated CPU':
            result = f'{max(self.samples)}%'
        elif job == self.disk_report:
            result = f"{vitals['diskPercent']}%"
        else:
            result = f"{vitals['uptimeSeconds']} seconds ({vitals['uptimeSource']})"
        self.completed.append({'job': job, 'result': result})

    def snapshot(self):
        if self.recovery.resting:
            status = 'paused'
        elif self.pending:
            status = 'running' if self.completed else 'queued'
        else:
            status = 'finished' if self.completed else 'ready'
        return {
            'active': bool(self.pending),
            'status': status,
            'cpuPercent': self.samples[-1] if self.samples else None,
            'queued': len(self.pending),
            'completed': list(self.completed),
        }


def mood_for(cpu, disk):
    if cpu is not None and cpu >= 80:
        return 'melting'
    if disk >= 85:
        return 'hungry'
    if cpu is not None and cpu >= 45:
        return 'busy'
    return 'cozy'


def sample_vitals(data_dir, previous_cpu):
    current_cpu = read_cpu()
    cpu = cpu_load(previous_cpu, current_cpu)
    disk = shutil.disk_usage(data_dir)
    disk_percent = round(100 * disk.used / disk.total)
    age, age_source = uptime()
    return {
        'cpuPercent': cpu,
        'diskPercent': disk_percent,
        'uptimeSeconds': age,
        'uptimeSource': age_source,
        'mood': mood_for(cpu, disk_percent),
    }, current_cpu


def write_note(vitals):
    fallback = MOODS[vitals['mood']]
    base_url = os.environ.get('FROSTBYTE_LLM_BASE_URL', '').rstrip('/')
    model = os.environ.get('FROSTBYTE_LLM_MODEL')
    if not base_url or not model:
        return fallback, 'built-in'

    body = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': 'You are Frostbyte, a tiny winter snowman on a server. Write one playful diary sentence, at most 20 words, based only on the given vitals. Return plain text.'},
            {'role': 'user', 'content': json.dumps(vitals)},
        ],
    }
    headers = {'Content-Type': 'application/json'}
    key = os.environ.get('FROSTBYTE_LLM_API_KEY')
    if key:
        headers['Authorization'] = f'Bearer {key}'
    try:
        request = Request(f'{base_url}/chat/completions', data=json.dumps(body).encode(), headers=headers, method='POST')
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
        message = result['choices'][0]['message']['content']
        if isinstance(message, str) and message.strip():
            return message.strip()[:220], 'model'
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    return fallback, 'fallback'


class Pet:
    def __init__(self, data_dir, *, guest=False):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir
        self.guest = guest
        self.notes_path = data_dir / 'notes.json'
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.trigger = TriggerRecovery(self.stop, self.record_trigger_event, enabled=not guest)
        if guest:
            self.vitals = {'cpuPercent': 18, 'diskPercent': 32, 'uptimeSeconds': 7200,
                           'uptimeSource': 'sample', 'mood': 'cozy'}
            self.previous_cpu = None
        else:
            self.vitals, self.previous_cpu = sample_vitals(data_dir, None)
        self.recovery = Recovery()
        if guest:
            self.recovery.message = 'The guest demo uses sample readings.'
        self.demo = RecoveryDemo(guest=guest)
        self.events = deque(maxlen=25)
        self.cache = ReportCache(data_dir / 'reports')
        self.last_storage_check = None
        self.diary_source = 'sample' if guest else 'waiting'
        self.notes = deque(() if guest else self.load_notes(), maxlen=5)
        if not self.notes:
            self.notes.appendleft(self.note_entry('I just woke up inside a snow globe. Is this thing on?'))
        self.pokes = 0

    def load_notes(self):
        try:
            notes = json.loads(self.notes_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        if not isinstance(notes, list):
            return []
        return [note for note in notes if isinstance(note, dict) and isinstance(note.get('text'), str) and isinstance(note.get('time'), str)]

    @staticmethod
    def note_entry(text):
        return {'text': text, 'time': datetime.now(timezone.utc).isoformat(timespec='seconds')}

    def snapshot(self):
        with self.lock:
            return {
                'guest': self.guest,
                'vitals': self.vitals.copy(), 'notes': list(self.notes), 'pokes': self.pokes,
                'recovery': self.recovery.snapshot(),
                'demo': self.demo.snapshot(),
            }

    def start_demo(self):
        with self.lock:
            if not self.demo.pending:
                self.record_event('demo', 'Three reports queued', 'The simulated CPU trace will drive this batch.')
            self.demo.start()
            return self.demo.snapshot()

    def record_event(self, source, title, detail):
        self.events.appendleft({
            'time': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
            'source': source, 'title': title, 'detail': detail,
        })

    def record_trigger_event(self, title, detail):
        with self.lock:
            self.record_event('Trigger.dev', title, detail)

    def diagnostics(self):
        with self.lock:
            try:
                report_available = self.cache.latest() is not None
            except OSError:
                report_available = False
            state = {
                'guest': self.guest,
                'vitals': self.vitals.copy(), 'recovery': self.recovery.snapshot(),
                'demo': self.demo.snapshot(), 'events': list(self.events),
                'diarySource': self.diary_source, 'reportAvailable': report_available,
            }
            if not self.guest:
                state['trigger'] = self.trigger.snapshot()
                state['diagnosis'] = self.trigger.diagnosis_snapshot()
            return state

    def start_diagnosis(self):
        return self.trigger.enqueue_diagnosis(self.diagnosis_evidence)

    def diagnosis_evidence(self):
        with self.lock:
            simulation = self.demo.snapshot()
            simulation['lastCpuPercent'] = simulation.pop('cpuPercent')
            try:
                expired = self.cache.count_expired()
            except OSError:
                expired = 0
            evidence = {
                'vitals': self.vitals.copy(),
                'recovery': self.recovery.snapshot(),
                'simulation': simulation,
                'recentEvents': [
                    {key: event[key] for key in ('source', 'title')}
                    for event in list(self.events)[:8]
                ],
                'diarySource': self.diary_source,
                'expiredReportCount': expired,
            }
        evidence['topCpuProcesses'] = top_cpu_processes()
        return evidence

    def apply_diagnosis_cleanup(self, run_id):
        with self.lock:
            if not self.trigger.claim_cleanup(run_id):
                return {'message': 'There is no current cleanup recommendation.'}, 409
            try:
                removed = self.cache.purge_expired()
            except OSError:
                return {'message': 'Could not clean the report cache.'}, 503
            message = f'Removed {removed} expired report files.' if removed else 'No expired report files remained.'
            self.record_event('storage', 'Approved cache cleanup', message)
            return {'message': message}, 200

    def latest_report(self):
        with self.lock:
            try:
                return self.cache.latest()
            except OSError:
                return None

    def advance_demo(self, vitals):
        before = self.demo.snapshot()['status']
        self.demo.advance(vitals)
        after = self.demo.snapshot()
        if before == after['status']:
            return
        if after['status'] == 'paused':
            self.record_event('demo', 'Report worker paused', 'Two high CPU samples. All reports stayed queued.')
        elif after['status'] == 'running':
            self.record_event('demo', 'Report worker resumed', 'Three cool CPU samples. The worker started processing its queue.')
        elif after['status'] == 'finished':
            self.record_event('demo', 'All three reports finished', 'The worker completed the original queue after recovering.')
            self.trigger.enqueue('simulation', after['completed'])
            if vitals['diskPercent'] < 90:
                try:
                    self.cache.save({'source': 'simulation', 'reports': after['completed']})
                except OSError:
                    self.record_event('storage', 'Report cache write failed', 'The report results are still available on the dashboard.')

    def check_storage(self):
        if self.vitals['diskPercent'] < 90:
            self.last_storage_check = None
            return
        now = time.monotonic()
        if self.last_storage_check is not None and now - self.last_storage_check < 60:
            return
        self.last_storage_check = now
        try:
            before = shutil.disk_usage(self.data_dir).free
            removed = self.cache.purge_expired()
            disk = shutil.disk_usage(self.data_dir)
        except OSError:
            self.record_event('storage', 'Cache cleanup failed', 'Check the data directory permissions and available space.')
            return
        if removed:
            self.record_event('storage', 'Expired reports removed',
                              f'{removed} removed. Free space changed from {before:,} to {disk.free:,} bytes.')
        if round(100 * disk.used / disk.total) >= 90:
            self.record_event('storage', 'Storage still needs attention', 'The volume is at least 90% full after checking the report cache.')
        elif removed:
            self.record_event('storage', 'Storage pressure cleared', 'The volume is now below 90% full.')

    def poke(self):
        with self.lock:
            self.pokes += 1
            return self.pokes

    def sample_loop(self):
        if self.guest:
            while not self.stop.wait(1):
                with self.lock:
                    self.advance_demo(self.vitals)
            return
        while not self.stop.wait(1):
            vitals, self.previous_cpu = sample_vitals(self.data_dir, self.previous_cpu)
            with self.lock:
                self.vitals = vitals
                transition = self.recovery.update(vitals['cpuPercent'])
                if transition:
                    self.record_event('live CPU', f'Diary work {transition}', self.recovery.message)
                if transition == 'resumed':
                    self.trigger.enqueue('live', [
                        {'job': 'CPU at recovery', 'result': f"{vitals['cpuPercent']}%"},
                        {'job': 'Disk usage', 'result': f"{vitals['diskPercent']}%"},
                        {'job': 'Diary worker', 'result': 'Resumed after three cool samples'},
                    ])
                self.advance_demo(vitals)
                self.check_storage()

    def note_loop(self, interval):
        while not self.stop.wait(interval):
            state = self.snapshot()
            if state['recovery']['resting']:
                continue
            text, source = write_note(state['vitals'])
            note = self.note_entry(text)
            with self.lock:
                if source == 'fallback' and self.diary_source != source:
                    self.record_event('diary', 'Built-in note used', 'The model request failed. The diary continued with a built-in note.')
                elif source == 'model' and self.diary_source == 'fallback':
                    self.record_event('diary', 'Model response recovered', 'The diary received a model response again.')
                self.diary_source = source
                self.notes.appendleft(note)
                notes = list(self.notes)
            temporary = self.notes_path.with_suffix('.tmp')
            try:
                temporary.write_text(json.dumps(notes), encoding='utf-8')
                temporary.replace(self.notes_path)
            except OSError:
                # The in-memory diary keeps working if the disk is full.
                pass
