const byId = (id) => document.getElementById(id);
const globe = byId('globe');
const snowman = byId('snowman');
const poke = byId('poke');
const demo = byId('demo');
const demoResults = byId('demo-results');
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
let displayedResults = '';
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

function render() {
  if (!liveState) return;
  const { vitals, recovery, demo: run } = liveState;
  const mood = run.active && run.cpuPercent >= 80 ? 'melting' : vitals.mood;
  const [title, speech] = moods[mood];
  globe.dataset.mood = mood;
  byId('connection').textContent = connected ? 'Live from the server' : 'Reconnecting';
  byId('mood').textContent = mood !== vitals.mood ? `${title} (demo)` : title;
  byId('speech').textContent = Date.now() < pokeUntil ? pokeReply : speech;
  byId('cpu').textContent = vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`;
  byId('disk').textContent = `${vitals.diskPercent}%`;
  byId('age-label').textContent = vitals.uptimeSource === 'server' ? 'Server age' : 'App age';
  byId('age').textContent = ageLabel(vitals.uptimeSeconds);
  byId('recovery').textContent = recovery.message;
  const { ai, recap } = liveState;
  byId('ai-line').hidden = !ai;
  if (ai) byId('ai-line').textContent = `${ai.title}: ${ai.detail}`;
  byId('recap-line').hidden = recap.status !== 'completed' || !recap.summary;
  if (!byId('recap-line').hidden) byId('recap-line').textContent = `${recap.writer === 'model' ? 'AI recap' : 'Recap'}: ${recap.summary}`;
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
    paused: 'Worker paused. Reports are still queued.',
    running: 'CPU cooled down. Worker resumed.',
    finished: 'All three reports finished.',
  };
  demo.disabled = startingDemo || run.active || !connected;
  byId('demo-cpu').textContent = run.cpuPercent === null ? '—' : `${run.cpuPercent}%`;
  byId('demo-queued').textContent = run.queued;
  byId('demo-completed').textContent = run.completed.length;
  const status = byId('demo-status');
  const message = demoError || messages[run.status];
  if (status.textContent !== message) status.textContent = message;
  const results = JSON.stringify(run.completed);
  if (results === displayedResults) return;
  displayedResults = results;
  demoResults.replaceChildren(...run.completed.map(({ job, result }) => {
    const item = document.createElement('li');
    item.textContent = `${job}: ${result}`;
    return item;
  }));
}

async function statePoll() {
  try {
    const response = await fetch('/api/state', { signal: AbortSignal.timeout(4000) });
    if (!response.ok) throw new Error('Could not refresh the snow globe');
    liveState = await response.json();
    connected = true;
  } catch {
    connected = false;
    byId('connection').textContent = 'Reconnecting';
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
