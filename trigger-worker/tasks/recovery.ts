import { task } from '@trigger.dev/sdk';

type RecoveryPayload = {
  source: 'live' | 'simulation';
  reports: { job: string; result: string }[];
};

export const recoveryReport = task({
  id: 'frostbyte-recovery-report',
  run: async (payload: RecoveryPayload) => {
    const title = payload.source === 'simulation' ? 'Recovery demo finished.' : 'Live worker recovered.';
    const readings = payload.reports.map(({ job, result }) => `${job}: ${result}`);
    return { summary: `${title} ${readings.join(' · ')}` };
  },
});
