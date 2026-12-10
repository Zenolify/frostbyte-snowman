import json
import os
import queue
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4


API_URL = 'https://api.trigger.dev'
TASK_ID = 'frostbyte-recovery-report'
ACTIVE = {'queued', 'running'}
FAILED = {'CANCELED', 'FAILED', 'CRASHED', 'INTERRUPTED', 'SYSTEM_FAILURE', 'EXPIRED', 'TIMED_OUT'}


class TriggerRecovery:
    def __init__(self, stop, record_event):
        self.stop = stop
        self.record_event = record_event
        self.key = os.environ.get('TRIGGER_SECRET_KEY', '').strip()
        self.allow_demo = os.environ.get('FROSTBYTE_TRIGGER_DEMO') == '1'
        self.demo_sent = False
        self.lock = threading.Lock()
        self.work = queue.Queue(maxsize=1)
        self.state = {'status': 'ready' if self.key else 'disabled', 'source': None,
                      'runId': None, 'summary': None, 'message': None}

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def enqueue(self, source, reports):
        with self.lock:
            if not self.key or self.state['status'] in ACTIVE:
                return
            if source == 'simulation' and (not self.allow_demo or self.demo_sent):
                return
            self.work.put_nowait((str(uuid4()), {'source': source, 'reports': reports}))
            if source == 'simulation':
                self.demo_sent = True
            self.state.update(status='queued', source=source, runId=None, summary=None, message=None)

    def update(self, **values):
        with self.lock:
            self.state.update(values)

    def request(self, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = Request(API_URL + path, data=body, headers={
            'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json',
        })
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def run_loop(self):
        while not self.stop.is_set():
            try:
                report_id, payload = self.work.get(timeout=0.5)
            except queue.Empty:
                continue
            run_id = None
            try:
                run = self.request(f'/api/v1/tasks/{TASK_ID}/trigger', {
                    'payload': payload, 'options': {'idempotencyKey': report_id},
                })
                if not isinstance(run['id'], str) or not run['id']:
                    raise ValueError('Missing run ID')
                run_id = run['id']
                self.update(status='running', runId=run_id)
                self.record_event('Recovery recap started', run_id)
                self.poll(run_id)
            except (OSError, TypeError, ValueError, KeyError):
                self.mark_unavailable(run_id)

    def poll(self, run_id):
        deadline = time.monotonic() + 45
        path = '/api/v3/runs/' + quote(run_id, safe='')
        while time.monotonic() < deadline and not self.stop.wait(2):
            try:
                run = self.request(path)
            except HTTPError as error:
                if error.code == 429 or 500 <= error.code < 600:
                    continue
                raise
            except (URLError, TimeoutError):
                continue
            status = run['status']
            if status == 'COMPLETED':
                output = run.get('output')
                summary = output.get('summary') if isinstance(output, dict) else None
                summary = summary[:500] if isinstance(summary, str) else None
                self.update(status='completed', summary=summary)
                self.record_event('Recovery recap completed', f'{run_id} · {summary}' if summary else run_id)
                return
            if status in FAILED:
                message = f'Trigger.dev run ended with status {status}.'
                self.update(status='failed', message=message)
                self.record_event('Recovery recap failed', f'{run_id} · {message}')
                return
        if not self.stop.is_set():
            self.mark_unavailable(run_id)

    def mark_unavailable(self, run_id):
        if run_id:
            message = f'Could not retrieve {run_id}. Check the run in Trigger.dev.'
        else:
            message = 'Could not confirm submission. Check the task deployment and API key in Trigger.dev.'
        self.update(status='unavailable', message=message)
        self.record_event('Recovery recap unavailable', message)
