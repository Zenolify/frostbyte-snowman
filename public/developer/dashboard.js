const byId = (id) => document.getElementById(id);
const start = byId('start-demo');
const diagnose = byId('start-diagnosis');
const cleanup = byId('apply-cleanup');
const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });
const demoStates = {
  ready: 'Ready', queued: 'Three reports queued', paused: 'Worker paused',
  running: 'Worker resumed', finished: 'All three reports finished',
};
let starting = false;
let diagnosisBusy = false;
let renderedEvents = '';
const diagnosisStates = {
  ready: 'Ready', queued: 'Diagnosis queued', running: 'Reading server evidence',
  completed: 'Diagnosis complete', failed: 'Diagnosis failed', unavailable: 'Diagnosis unavailable',
};

function show(id, text) {
  const element = byId(id);
  if (element.textContent !== text) element.textContent = text;
}

function renderTimeline(events) {
  const version = JSON.stringify(events);
  if (version === renderedEvents) return;
  renderedEvents = version;
  byId('empty-timeline').hidden = Boolean(events.length);
  byId('timeline').replaceChildren(...events.map((event) => {
    const item = document.createElement('li');
    const time = document.createElement('time');
    const label = document.createElement('strong');
    const detail = document.createElement('p');
    time.dateTime = event.time;
    time.textContent = `${timeFormat.format(new Date(event.time))} · ${event.source}`;
    label.textContent = event.title;
    detail.textContent = event.detail;
    item.append(time, label, detail);
    return item;
  }));
}

async function request(path, method = 'GET') {
  const headers = method === 'POST' ? { 'X-Frostbyte-Action': '1' } : {};
  const response = await fetch(path, { method, headers, signal: AbortSignal.timeout(4000) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || `Request failed (${response.status})`);
  return data;
}

function renderDiagnosis(diagnosis) {
  const panel = byId('diagnosis-panel');
  panel.hidden = !diagnosis || diagnosis.status === 'disabled';
  if (panel.hidden) return;
  const status = diagnosis.engine === 'rules' ? 'Rules-based diagnosis · AI unavailable' : diagnosisStates[diagnosis.status];
  show('diagnosis-status', diagnosis.message || status);
  byId('diagnosis-summary').hidden = !diagnosis.summary;
  show('diagnosis-summary', diagnosis.summary || '');
  byId('diagnosis-run').hidden = !diagnosis.runId;
  show('diagnosis-run', diagnosis.runId ? `Trigger.dev run ${diagnosis.runId}` : '');
  diagnose.disabled = diagnosisBusy || ['queued', 'running'].includes(diagnosis.status);
  cleanup.hidden = diagnosis.action !== 'clean_expired_reports' || !diagnosis.runId;
  cleanup.disabled = diagnosisBusy;
  cleanup.dataset.runId = diagnosis.runId || '';
}

async function refresh() {
  try {
    const state = await request('/api/diagnostics');
    const { vitals, recovery, demo, events, diagnosis } = state;
    show('connection', 'Live from the server');
    show('cpu', vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`);
    show('disk', `${vitals.diskPercent}%`);
    show('diary-source', state.diarySource);
    show('live-action', recovery.message);
    show('demo-cpu', demo.cpuPercent === null ? '—' : `${demo.cpuPercent}%`);
    show('queued', String(demo.queued));
    show('completed', String(demo.completed.length));
    show('demo-state', demoStates[demo.status]);
    start.disabled = starting || demo.active;
    byId('download').hidden = !state.reportAvailable;
    renderTimeline(events);
    renderDiagnosis(diagnosis);
  } catch {
    show('connection', 'Reconnecting');
    start.disabled = true;
    diagnose.disabled = true;
    cleanup.disabled = true;
  }
}

async function poll() {
  await refresh();
  setTimeout(poll, 1500);
}

start.addEventListener('click', async () => {
  starting = true;
  start.disabled = true;
  try {
    await request('/api/demo', 'POST');
    await refresh();
  } catch {
    show('demo-state', 'Could not start the simulation. Try again.');
  } finally {
    starting = false;
  }
});

async function sendDiagnosisAction(path) {
  diagnosisBusy = true;
  diagnose.disabled = true;
  cleanup.disabled = true;
  const feedback = byId('diagnosis-feedback');
  feedback.hidden = true;
  try {
    const result = await request(path, 'POST');
    if (result.message) {
      show('diagnosis-feedback', result.message);
      feedback.hidden = false;
    }
  } catch (error) {
    show('diagnosis-feedback', error.message);
    feedback.hidden = false;
  } finally {
    diagnosisBusy = false;
    await refresh();
  }
}

diagnose.addEventListener('click', () => sendDiagnosisAction('/api/diagnosis'));
cleanup.addEventListener('click', () => {
  const run = encodeURIComponent(cleanup.dataset.runId);
  sendDiagnosisAction(`/api/diagnosis/apply?run=${run}`);
});

poll();
