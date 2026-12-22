const byId = (id) => document.getElementById(id);
const start = byId('start-demo');
const burn = byId('burn');
const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });
const demoStates = {
  ready: 'Ready', queued: 'Three reports queued', paused: 'Worker paused',
  running: 'Worker resumed', finished: 'All three reports finished',
};
const recapStates = {
  disabled: 'Not configured', ready: 'Waiting for an incident', queued: 'Queued', running: 'Running in the cloud',
  completed: 'Completed', failed: 'Failed', unavailable: 'Unconfirmed',
};
let starting = false;
let burning = false;
let renderedEvents = '';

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

function path(values, key) {
  // A gap in the readings (null) starts a new line segment.
  return values.map((point, index) => (point[key] === null ? '' : `${values[index - 1]?.[key] == null ? 'M' : 'L'}${index} ${40 - point[key] * 0.4}`)).join('');
}

async function request(path, method = 'GET') {
  const response = await fetch(path, { method, signal: AbortSignal.timeout(4000) });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

async function refresh() {
  try {
    const state = await request('/api/diagnostics');
    const { vitals, recovery, demo, events, history, burn: burnState, ai, trigger } = state;
    show('connection', 'Live from the server');
    show('cpu', vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`);
    show('disk', `${vitals.diskPercent}%`);
    show('diary-source', state.diarySource);
    show('ai-state', ai.enabled ? 'On' : 'Off (no model configured)');
    show('ai-actions', ai.actions.join(', '));
    show('ai-latest', ai.latest ? `${ai.latest.title}: ${ai.latest.detail}`
      : ai.enabled ? 'Waiting for an incident. Press Burn real CPU to trigger one.' : 'Off. Set FROSTBYTE_LLM_BASE_URL and FROSTBYTE_LLM_MODEL to enable it. Threshold recovery still runs.');
    show('recap-status', recapStates[trigger.status]);
    show('recap-writer', { model: 'A model', template: 'Built-in text' }[trigger.writer] ?? '—');
    show('recap-run', trigger.runId ?? '—');
    show('recap-summary', trigger.summary ?? trigger.message
      ?? (trigger.status === 'disabled' ? 'Set TRIGGER_SECRET_KEY on the server to send recaps to Trigger.dev.' : 'No recap yet. One is sent after the diary resumes from a CPU overload.'));
    byId('history-cpu').setAttribute('d', path(history, 'cpu'));
    byId('history-disk').setAttribute('d', path(history, 'disk'));
    burn.disabled = burning || burnState.active || burnState.retryAfter > 0;
    show('burn-state', burnState.active ? 'Burning…' : burnState.retryAfter ? `Cooling down, ${burnState.retryAfter}s` : '');
    show('live-action', recovery.message);
    show('demo-cpu', demo.cpuPercent === null ? '—' : `${demo.cpuPercent}%`);
    show('queued', String(demo.queued));
    show('completed', String(demo.completed.length));
    show('demo-state', demoStates[demo.status]);
    start.disabled = starting || demo.active;
    byId('download').hidden = !state.reportAvailable;
    renderTimeline(events);
  } catch {
    show('connection', 'Reconnecting');
    start.disabled = true;
    burn.disabled = true;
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

burn.addEventListener('click', async () => {
  burning = true;
  burn.disabled = true;
  try {
    await request('/api/burn', 'POST');
  } catch {
    show('burn-state', 'Could not start the burn. Try again.');
  } finally {
    burning = false;
    await refresh();
  }
});

poll();
