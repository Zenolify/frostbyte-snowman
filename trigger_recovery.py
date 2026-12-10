import json
import os
import queue
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4


API_URL = 'https://api.trigger.dev'
TASK_ID = 'frostbyte-recovery-report'
ACTIVE = {'queued', 'running'}
FAILED = {'CANCELED', 'FAILED', 'CRASHED', 'INTERRUPTED', 'SYSTEM_FAILURE', 'EXPIRED', 'TIMED_OUT'}


class TriggerRecovery:
    def __init__(self, stop):
        self.stop = stop
        self.key = os.environ.get('TRIGGER_SECRET_KEY', '').strip()
        self.allow_demo = os.environ.get('FROSTBYTE_TRIGGER_DEMO') == '1'
        self.demo_sent = False
        self.lock = threading.Lock()
        self.work = queue.Queue(maxsize=1)
        self.state = {'status': 'ready' if self.key else 'disabled', 'source': None,
                      'runId': None, 'summary': None, 'writer': None, 'message': None}

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def enqueue(self, source, reports, actions=()):
        with self.lock:
            if not self.key or self.state['status'] in ACTIVE:
                return
            if source == 'simulation' and (not self.allow_demo or self.demo_sent):
                return
            self.work.put_nowait((str(uuid4()), {'source': source, 'reports': reports, 'actions': list(actions)}))
            if source == 'simulation':
                self.demo_sent = True
            self.state.update(status='queued', source=source, runId=None, summary=None, writer=None, message=None)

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
            try:
                run = self.request(f'/api/v1/tasks/{TASK_ID}/trigger', {
                    'payload': payload, 'options': {'idempotencyKey': report_id},
                })
                run_id = run['id']
                self.update(status='running', runId=run_id)
                self.poll(run_id)
            except (OSError, TypeError, ValueError, KeyError):
                self.update(status='unavailable', message='Could not confirm the Trigger.dev run.')

    def poll(self, run_id):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and not self.stop.wait(2):
            run = self.request('/api/v3/runs/' + quote(run_id, safe=''))
            status = run['status']
            if status == 'COMPLETED':
                output = run.get('output')
                summary = output.get('summary') if isinstance(output, dict) else None
                writer = output.get('writer') if isinstance(output, dict) else None
                self.update(status='completed', summary=summary[:500] if isinstance(summary, str) else None,
                            writer=writer if writer in ('model', 'template') else None)
                return
            if status in FAILED:
                self.update(status='failed', message=f'Trigger.dev run ended with status {status}.')
                return
        self.update(status='unavailable', message='The recap was submitted. Check its run in Trigger.dev.')
