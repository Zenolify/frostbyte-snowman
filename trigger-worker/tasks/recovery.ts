import { task } from '@trigger.dev/sdk';

export type RecoveryPayload = {
  source: 'live' | 'simulation';
  reports: { job: string; result: string }[];
  actions?: string[];
};

// Reads LLM_API_KEY, LLM_MODEL and optionally LLM_BASE_URL (any OpenAI-compatible API) from the Trigger.dev environment.
// The VM-only exe.dev gateway is not reachable from Trigger.dev's cloud, so this needs a public endpoint.
async function modelRecap(prompt: string, env = process.env, request = fetch): Promise<string | null> {
  const { LLM_API_KEY: key, LLM_MODEL: model, LLM_BASE_URL: base = 'https://api.openai.com/v1' } = env;
  if (!key || !model) return null;
  try {
    const response = await request(`${base.replace(/\/$/, '')}/chat/completions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
      body: JSON.stringify({
        model,
        messages: [
          { role: 'system', content: 'You write a two-sentence recap of a server recovery for a developer dashboard. Use only the facts given. Plain text.' },
          { role: 'user', content: prompt },
        ],
      }),
      signal: AbortSignal.timeout(15_000),
    });
    if (!response.ok) return null;
    const text = (await response.json())?.choices?.[0]?.message?.content;
    return typeof text === 'string' && text.trim() ? text.trim().slice(0, 400) : null;
  } catch {
    return null;
  }
}

export async function buildRecap(payload: RecoveryPayload, env = process.env, request = fetch) {
  const title = payload.source === 'simulation' ? 'Recovery demo finished.' : 'Live worker recovered.';
  const readings = payload.reports.map(({ job, result }) => `${job}: ${result}`);
  const actions = payload.actions ?? [];
  const facts = [`${title} ${readings.join(' · ')}`, ...actions.map((action) => `AI responder: ${action}`)];
  const summary = await modelRecap(facts.join('\n'), env, request);
  return summary
    ? { summary, writer: 'model' as const }
    : { summary: facts.join(' · '), writer: 'template' as const };
}

export const recoveryReport = task({
  id: 'frostbyte-recovery-report',
  run: (payload: RecoveryPayload) => buildRecap(payload),
});
