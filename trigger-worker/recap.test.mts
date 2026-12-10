import assert from 'node:assert/strict';
import { buildRecap } from './tasks/recovery.ts';

const payload = { source: 'live' as const, reports: [{ job: 'CPU at recovery', result: '30%' }], actions: ['AI chose stop_burn: burner dominated CPU'] };
const ok = (text: string) => async () => new Response(JSON.stringify({ choices: [{ message: { content: text } }] }));

// no key -> template, includes the AI action
let r = await buildRecap(payload, {} as any);
assert.equal(r.writer, 'template');
assert.match(r.summary, /Live worker recovered\. CPU at recovery: 30%/);
assert.match(r.summary, /AI chose stop_burn/);

// model answers -> model summary, and the request is OpenAI-shaped
let seen: any;
r = await buildRecap(payload, { LLM_API_KEY: 'k', LLM_MODEL: 'm' } as any, (async (url: any, init: any) => { seen = { url, init }; return ok('  Recovered fine.  ')(); }) as any);
assert.deepEqual(r, { summary: 'Recovered fine.', writer: 'model' });
assert.equal(seen.url, 'https://api.openai.com/v1/chat/completions');
assert.equal(seen.init.headers.Authorization, 'Bearer k');

// HTTP error and thrown error both fall back to the template
r = await buildRecap(payload, { LLM_API_KEY: 'k', LLM_MODEL: 'm' } as any, (async () => new Response('no', { status: 500 })) as any);
assert.equal(r.writer, 'template');
r = await buildRecap(payload, { LLM_API_KEY: 'k', LLM_MODEL: 'm' } as any, (async () => { throw new Error('down'); }) as any);
assert.equal(r.writer, 'template');
console.log('recap checks passed');
