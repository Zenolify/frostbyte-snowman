import json
import os
import shutil
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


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
        elif self.resting and self.cool_samples >= 3:
            self.resting = False
            self.message = 'Cooled down. Diary jobs resumed.'

    def snapshot(self):
        return {'resting': self.resting, 'message': self.message}


class RecoveryDemo:
    """Run a fixed, isolated report queue through the live recovery policy."""

    def __init__(self):
        self.recovery = Recovery()
        self.pending = deque()
        self.completed = []
        self.samples = []

    def start(self):
        if self.pending:
            return
        self.recovery = Recovery()
        self.pending.extend(('Peak simulated CPU', 'Live disk usage', 'Live uptime'))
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
        match job:
            case 'Peak simulated CPU':
                result = f'{max(self.samples)}%'
            case 'Live disk usage':
                result = f"{vitals['diskPercent']}%"
            case 'Live uptime':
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
        return fallback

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
    request = Request(f'{base_url}/chat/completions', data=json.dumps(body).encode(), headers=headers, method='POST')
    try:
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
        message = result['choices'][0]['message']['content']
        if isinstance(message, str) and message.strip():
            return message.strip()[:220]
        return fallback
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return fallback


class Pet:
    def __init__(self, data_dir):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir = data_dir
        self.notes_path = data_dir / 'notes.json'
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.vitals, self.previous_cpu = sample_vitals(data_dir, None)
        self.recovery = Recovery()
        self.demo = RecoveryDemo()
        self.notes = deque(self.load_notes(), maxlen=5)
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
                'vitals': self.vitals.copy(), 'notes': list(self.notes), 'pokes': self.pokes,
                'recovery': self.recovery.snapshot(),
                'demo': self.demo.snapshot(),
            }

    def start_demo(self):
        with self.lock:
            self.demo.start()
            return self.demo.snapshot()

    def poke(self):
        with self.lock:
            self.pokes += 1
            return self.pokes

    def sample_loop(self):
        while not self.stop.wait(1):
            vitals, self.previous_cpu = sample_vitals(self.data_dir, self.previous_cpu)
            with self.lock:
                self.vitals = vitals
                self.recovery.update(vitals['cpuPercent'])
                self.demo.advance(vitals)

    def note_loop(self, interval):
        while not self.stop.wait(interval):
            state = self.snapshot()
            if state['recovery']['resting']:
                continue
            note = self.note_entry(write_note(state['vitals']))
            with self.lock:
                self.notes.appendleft(note)
                notes = list(self.notes)
            temporary = self.notes_path.with_suffix('.tmp')
            try:
                temporary.write_text(json.dumps(notes), encoding='utf-8')
                temporary.replace(self.notes_path)
            except OSError:
                # The in-memory diary keeps working if the disk is full.
                pass
