const byId = (id) => document.getElementById(id);
const globe = byId('globe');
const snowman = byId('snowman');
const poke = byId('poke');
const demo = byId('demo');
const notes = byId('notes');
const clock = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
const moods = {
  cozy: ['Cozy', 'All quiet in the snow globe.'],
  busy: ['Busy', 'My little snow brain is working hard.'],
  melting: ['Overheating', 'My brain is melting! Time for a breather.'],
  hungry: ['Crowded', 'The snowbank is getting full. I could use some free space.'],
};
let liveState;
let simulated;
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
  const state = simulated ?? liveState;
  const { vitals, recovery } = state;
  const [title, speech] = moods[vitals.mood];
  globe.dataset.mood = vitals.mood;
  byId('connection').textContent = simulated ? 'Simulation running' : connected ? 'Live from the server' : 'Reconnecting';
  byId('mood').textContent = title;
  byId('speech').textContent = Date.now() < pokeUntil ? pokeReply : speech;
  byId('cpu').textContent = vitals.cpuPercent === null ? 'Unavailable' : `${vitals.cpuPercent}%`;
  byId('disk').textContent = `${vitals.diskPercent}%`;
  byId('age-label').textContent = vitals.uptimeSource === 'server' ? 'Server age' : 'App age';
  byId('age').textContent = ageLabel(vitals.uptimeSeconds);
  byId('recovery').textContent = recovery.message;
  poke.disabled = !connected;
  demo.disabled = Boolean(simulated) || !connected;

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

demo.addEventListener('click', () => {
  const vitals = liveState.vitals;
  const simulate = (mood, cpuPercent, message) => {
    simulated = { vitals: { ...vitals, mood, cpuPercent }, recovery: { message } };
    render();
  };
  simulate('melting', 94, 'Simulation · diary jobs paused.');
  setTimeout(() => simulate('cozy', 24, 'Simulation · cooled down and resumed the diary.'), 3600);
  setTimeout(() => {
    simulated = undefined;
    render();
  }, 6500);
});

statePoll();
