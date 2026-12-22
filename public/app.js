import { renderSlots, renderSteps } from '/demo-view.js';

const byId = (id) => document.getElementById(id);
const globe = byId('globe');
const snowman = byId('snowman');
const poke = byId('poke');
const demo = byId('demo');
const demoResults = byId('demo-results');
const demoSteps = byId('demo-steps');
const notes = byId('notes');
const clock = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
const moods = {
  cozy: ['Cozy', 'All quiet in the snow globe.'],
  busy: ['Busy', 'My little snow brain is working hard.'],
  melting: ['Overheating', 'My brain is melting! Time for a breather.'],
  hungry: ['Crowded', 'The snowbank is getting full. I could use some free space.'],
};
let liveState;
let startingDemo = false;
let demoError = '';
let latestNote;
let connected = false;
let pokeReply = '';
let pokeUntil = 0;

function ageLabel(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return `${seconds}s`;
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h ${minutes % 60}m` : `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

function setGauge(id, percent, label) {
  const element = byId(id);
  element.textContent = label;
  element.style.setProperty('--v', percent === null ? '0%' : `${Math.max(0, Math.min(100, percent))}%`);
}

function setConnection(isConnected) {
  const element = byId('connection');
  element.textContent = isConnected ? (liveState?.guest ? 'Guest demo' : 'Live from the server') : 'Reconnecting';
  element.dataset.state = isConnected ? 'live' : 'retry';
}

function render() {
  if (!liveState) return;
  const { vitals, recovery, demo: run } = liveState;
  const mood = run.active && run.cpuPercent >= 80 ? 'melting' : vitals.mood;
  const [title, speech] = moods[mood];
  globe.dataset.mood = mood;
  byId('measured').dataset.mood = vitals.mood;
  setConnection(connected);
  if (liveState.guest) {
    byId('vitals').textContent = 'Sample server';
    byId('vitals-hint').textContent = 'These readings are for the guest demo.';
  }
  byId('mood').textContent = mood !== vitals.mood ? `${title} (simulated)` : title;
  byId('speech').textContent = Date.now() < pokeUntil ? pokeReply : speech;
  setGauge('cpu', vitals.cpuPercent, vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`);
  setGauge('disk', vitals.diskPercent, `${vitals.diskPercent}%`);
  const ageLabels = { server: 'Server age', app: 'App age', sample: 'Sample uptime' };
  byId('age-label').textContent = ageLabels[vitals.uptimeSource] ?? 'App age';
  byId('age').textContent = ageLabel(vitals.uptimeSeconds);
  byId('recovery').textContent = recovery.message;
  poke.disabled = !connected;
  renderDemo(run);

  if (liveState.notes[0]?.time === latestNote) return;
  latestNote = liveState.notes[0]?.time;
  notes.replaceChildren(...liveState.notes.map((entry) => {
    const item = document.createElement('li');
    const time = document.createElement('time');
    time.dateTime = entry.time;
    time.textContent = clock.format(new Date(entry.time));
    item.append(time, entry.text);
    return item;
  }));
}

function renderDemo(run) {
  const messages = {
    ready: 'Ready to queue three reports.',
    queued: 'Three reports queued.',
    paused: 'Simulated CPU is high. Worker paused, reports still queued.',
    running: 'Simulated CPU cooled down. Worker resumed.',
    finished: 'All three reports finished.',
  };
  demo.disabled = startingDemo || run.active || !connected;
  setGauge('demo-cpu', run.cpuPercent, run.cpuPercent === null ? '—' : `${run.cpuPercent}%`);
  byId('demo-queued').textContent = run.queued;
  byId('demo-completed').textContent = run.completed.length;
  const status = byId('demo-status');
  const message = demoError || messages[run.status] || '';
  if (status.textContent !== message) status.textContent = message;
  renderSteps(demoSteps, run.status);
  renderSlots(demoResults, run);
}

async function statePoll() {
  try {
    const response = await fetch('/api/state', { signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error('Could not refresh the snow globe');
    liveState = await response.json();
    connected = true;
  } catch {
    connected = false;
    setConnection(false);
  } finally {
    render();
    setTimeout(statePoll, 1500);
  }
}

poke.addEventListener('click', async () => {
  try {
    const response = await fetch('/api/poke', { method: 'POST', signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error('Could not record poke');
    const { pokes } = await response.json();
    pokeReply = `Brr! You rang? ${pokes} ${pokes === 1 ? 'poke' : 'pokes'} so far.`;
    snowman.classList.remove('poked');
    void snowman.offsetWidth;
    snowman.classList.add('poked');
  } catch {
    pokeReply = 'Frostbyte didn’t feel that. Try again in a moment.';
  }
  pokeUntil = Date.now() + 2400;
  render();
});

demo.addEventListener('click', async () => {
  startingDemo = true;
  demoError = '';
  render();
  try {
    const response = await fetch('/api/demo', { method: 'POST', signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error('Could not start the recovery demo');
    liveState.demo = await response.json();
  } catch {
    demoError = 'Could not start the recovery demo. Try again.';
  } finally {
    startingDemo = false;
    render();
  }
});

statePoll();
