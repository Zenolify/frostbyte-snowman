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
    def __init__(self, stop, record_event, *, enabled=True):
        self.stop = stop
        self.record_event = record_event
        self.key = os.environ.get('TRIGGER_SECRET_KEY', '').strip() if enabled else ''
        self.allow_demo = os.environ.get('FROSTBYTE_TRIGGER_DEMO') == '1'
        self.diagnosis_enabled = bool(self.key) and os.environ.get('FROSTBYTE_DIAGNOSIS') == '1'
        self.demo_sent = False
        self.diagnosis_started = None
        self.lock = threading.Lock()
        self.work = queue.Queue(maxsize=2)
        self.state = {'status': 'ready' if self.key else 'disabled', 'source': None,
                      'runId': None, 'summary': None, 'message': None}
        self.diagnosis = {'status': 'ready' if self.diagnosis_enabled else 'disabled',
                          'runId': None, 'summary': None, 'message': None,
                          'action': None, 'engine': None}

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def diagnosis_snapshot(self):
        with self.lock:
            return self.diagnosis.copy()

    def enqueue(self, source, reports):
        with self.lock:
            if not self.key or self.state['status'] in ACTIVE or self.work.full():
                return
            if source == 'simulation' and (not self.allow_demo or self.demo_sent):
                return
            self.work.put_nowait((str(uuid4()), source, reports))
            if source == 'simulation':
                self.demo_sent = True
            self.state.update(status='queued', source=source, runId=None, summary=None, message=None)

    def enqueue_diagnosis(self, read_evidence):
        with self.lock:
            if not self.diagnosis_enabled:
                return self.diagnosis.copy(), 409
            if self.diagnosis['status'] in ACTIVE:
                return self.diagnosis.copy(), 202
            now = time.monotonic()
            if self.work.full() or (self.diagnosis_started is not None and now - self.diagnosis_started < 45):
                return {**self.diagnosis, 'message': 'A diagnosis can run every 45 seconds. Try again shortly.'}, 429
            self.diagnosis_started = now
            self.diagnosis.update(status='queued', runId=None, summary=None, message=None, action=None, engine=None)
            self.work.put_nowait((str(uuid4()), 'diagnosis', read_evidence))
            return self.diagnosis.copy(), 202

    def claim_cleanup(self, run_id):
        with self.lock:
            if (not self.diagnosis_enabled or not run_id or self.diagnosis['runId'] != run_id
                    or self.diagnosis['action'] != 'clean_expired_reports'):
                return False
            self.diagnosis['action'] = None
            return True

    def update(self, state, **values):
        with self.lock:
            state.update(values)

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
                report_id, source, data = self.work.get(timeout=0.5)
            except queue.Empty:
                continue
            diagnosing = source == 'diagnosis'
            state = self.diagnosis if diagnosing else self.state
            title = 'Diagnosis' if diagnosing else 'Recovery recap'
            run_id = None
            try:
                payload = {'source': source, 'evidence': data()} if diagnosing else {'source': source, 'reports': data}
                run = self.request(f'/api/v1/tasks/{TASK_ID}/trigger', {
                    'payload': payload, 'options': {'idempotencyKey': report_id},
                })
                if not isinstance(run['id'], str) or not run['id']:
                    raise ValueError('Missing run ID')
                run_id = run['id']
                self.update(state, status='running', runId=run_id)
                self.record_event(f'{title} started', run_id)
                self.poll(run_id, state, title)
            except (OSError, TypeError, ValueError, KeyError):
                self.mark_unavailable(run_id, state, title)

    def poll(self, run_id, state, title):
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
                summary = summary[:500] if isinstance(summary, str) and summary.strip() else None
                if state is self.diagnosis:
                    if not summary:
                        self.mark_unavailable(run_id, state, title)
                        return
                    engine = 'ai' if output.get('engine') == 'ai' else 'rules'
                    action = 'clean_expired_reports' if output.get('action') == 'clean_expired_reports' else None
                    self.update(state, status='completed', summary=summary, engine=engine, action=action)
                    self.record_event(f'{title} completed', run_id)
                else:
                    self.update(state, status='completed', summary=summary)
                    self.record_event(f'{title} completed', f'{run_id} · {summary}' if summary else run_id)
                return
            if status in FAILED:
                message = f'Trigger.dev run ended with status {status}.'
                self.update(state, status='failed', message=message)
                self.record_event(f'{title} failed', f'{run_id} · {message}')
                return
        if not self.stop.is_set():
            self.mark_unavailable(run_id, state, title)

    def mark_unavailable(self, run_id, state, title):
        if run_id:
            message = f'Could not retrieve {run_id}. Check the run in Trigger.dev.'
        else:
            message = 'Could not confirm submission. Check the task deployment and API key in Trigger.dev.'
        self.update(state, status='unavailable', message=message)
        self.record_event(f'{title} unavailable', message)
