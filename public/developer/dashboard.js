const byId = (id) => document.getElementById(id);
const start = byId('start-demo');
const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });
const demoStates = {
  ready: 'Ready', queued: 'Three reports queued', paused: 'Worker paused',
  running: 'Worker resumed', finished: 'All three reports finished',
};
let starting = false;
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

async function request(path, method = 'GET') {
  const response = await fetch(path, { method, signal: AbortSignal.timeout(4000) });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

async function refresh() {
  try {
    const state = await request('/api/diagnostics');
    const { vitals, recovery, demo, events } = state;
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
  } catch {
    show('connection', 'Reconnecting');
    start.disabled = true;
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

poll();
