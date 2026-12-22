// Shared rendering for the recovery demo. Used by the snowman view and the developer dashboard.
// The server reports `status`, `queued` and `completed`; the three report slots are derived from those.

export const STEPS = ['queued', 'paused', 'running', 'finished'];
export const REPORT_COUNT = 3;

// Progress is monotonic, so a poll that skips a short-lived state still shows earlier steps as done.
export function renderSteps(list, status) {
  const current = STEPS.indexOf(status);
  for (const item of list.children) {
    const position = STEPS.indexOf(item.dataset.step);
    let state = 'todo';
    if (current >= 0 && (status === 'finished' || position < current)) state = 'done';
    else if (position === current) state = 'current';
    if (item.dataset.state !== state) item.dataset.state = state;
    if (state === 'current') item.setAttribute('aria-current', 'step');
    else item.removeAttribute('aria-current');
  }
}

export function reportSlots(run) {
  return Array.from({ length: REPORT_COUNT }, (_, index) => {
    const name = `Report ${index + 1}`;
    const done = run.completed[index];
    if (done) return { state: 'done', name: done.job, value: done.result };
    if (run.status === 'ready') return { state: 'idle', name, value: 'Not started' };
    if (run.status === 'paused') return { state: 'paused', name, value: 'Paused in queue' };
    if (run.status === 'running' && index === run.completed.length) return { state: 'running', name, value: 'Running' };
    return { state: 'queued', name, value: 'Queued' };
  });
}

export function renderSlots(list, run) {
  const slots = reportSlots(run);
  const signature = JSON.stringify(slots);
  if (list.dataset.signature === signature) return;
  list.dataset.signature = signature;
  list.replaceChildren(...slots.map(({ state, name, value }) => {
    const item = document.createElement('li');
    const label = document.createElement('span');
    const result = document.createElement('span');
    item.dataset.state = state;
    label.textContent = name;
    result.textContent = value;
    item.append(label, result);
    return item;
  }));
}
