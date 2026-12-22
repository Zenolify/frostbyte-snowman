import { renderSlots, renderSteps } from '/demo-view.js';

const byId = (id) => document.getElementById(id);
const start = byId('start-demo');
const diagnose = byId('start-diagnosis');
const cleanup = byId('apply-cleanup');
const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });
const demoStates = {
  ready: 'Ready',
  queued: 'Three reports queued',
  paused: 'Simulated CPU is high. Worker paused, reports still queued.',
  running: 'Simulated CPU cooled down. Worker resumed.',
  finished: 'All three reports finished',
};
const sourceLabels = { demo: 'Simulation', 'live CPU': 'Live VM', storage: 'Storage', diary: 'Diary' };
const recapStates = {
  disabled: ['Not configured', 'The cloud recap is off. The local demo and recovery run without it.'],
  ready: ['Ready', 'A recap is requested after the next recovery.'],
  queued: ['Queued', 'Waiting to send aggregate results to Trigger.dev.'],
  running: ['Running', 'Trigger.dev is writing the recap.'],
  completed: ['Completed', 'The run finished without a summary.'],
  failed: ['Failed', 'The recap run did not finish. The VM and queue above are unaffected.'],
  unavailable: ['Unavailable', 'The recap could not be confirmed. The VM and queue above are unaffected.'],
};
const recapSources = { live: 'Live VM recovery', simulation: 'Simulation' };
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

function setGauge(id, percent, label) {
  show(id, label);
  byId(id).style.setProperty('--v', percent === null ? '0%' : `${Math.max(0, Math.min(100, percent))}%`);
}

function setConnection(isConnected, guest = false) {
  show('connection', isConnected ? (guest ? 'Guest demo' : 'Live from the server') : 'Reconnecting. Showing the last readings.');
  byId('connection').dataset.state = isConnected ? 'live' : 'retry';
}

function renderTimeline(events) {
  const version = JSON.stringify(events);
  if (version === renderedEvents) return;
  renderedEvents = version;
  byId('empty-timeline').hidden = Boolean(events.length);
  byId('timeline').replaceChildren(...events.map((event) => {
    const item = document.createElement('li');
    const meta = document.createElement('div');
    const time = document.createElement('time');
    const source = document.createElement('span');
    const label = document.createElement('strong');
    const detail = document.createElement('p');
    item.dataset.source = event.source;
    meta.className = 'meta';
    time.dateTime = event.time;
    time.textContent = timeFormat.format(new Date(event.time));
    source.className = 'source';
    source.textContent = sourceLabels[event.source] ?? event.source;
    meta.append(time, source);
    label.textContent = event.title;
    detail.textContent = event.detail;
    item.append(meta, label, detail);
    return item;
  }));
}

// The recap is optional, so the panel stays hidden when an older API does not send `trigger`.
function renderRecap(trigger) {
  const panel = byId('recap');
  panel.hidden = !trigger;
  if (!trigger) return;
  const [label, fallback] = recapStates[trigger.status] ?? ['Unknown', ''];
  panel.dataset.status = trigger.status;
  show('recap-status', label);
  show('recap-source', recapSources[trigger.source] ?? '—');
  show('recap-run', trigger.runId ?? '—');
  const summary = typeof trigger.summary === 'string' && trigger.summary ? trigger.summary : '';
  show('recap-text', summary || trigger.message || fallback);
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
    const { vitals, recovery, demo, events, diagnosis, trigger, guest } = state;
    setConnection(true, guest);
    if (guest) {
      show('live-heading', 'Sample server');
      byId('home-link').href = '/demo/';
    }
    byId('measured').dataset.mood = vitals.mood;
    setGauge('cpu', vitals.cpuPercent, vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`);
    setGauge('disk', vitals.diskPercent, `${vitals.diskPercent}%`);
    show('diary-source', state.diarySource);
    show('live-action', recovery.message);
    setGauge('demo-cpu', demo.cpuPercent, demo.cpuPercent === null ? '—' : `${demo.cpuPercent}%`);
    show('queued', String(demo.queued));
    show('completed', String(demo.completed.length));
    show('demo-state', demoStates[demo.status] ?? '');
    renderSteps(byId('demo-steps'), demo.status);
    renderSlots(byId('demo-results'), demo);
    start.disabled = starting || demo.active;
    byId('download').hidden = !state.reportAvailable;
    renderTimeline(events);
    renderDiagnosis(diagnosis);
    renderRecap(trigger);
  } catch {
    // Keep the last readings on screen while retrying.
    setConnection(false);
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
