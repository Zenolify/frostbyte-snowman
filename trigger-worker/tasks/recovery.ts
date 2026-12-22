import { task } from '@trigger.dev/sdk';
import { diagnose, type DiagnosisEvidence } from './diagnosis';

type RecoveryPayload = {
  source: 'live' | 'simulation';
  reports: { job: string; result: string }[];
};

type DiagnosisPayload = { source: 'diagnosis'; evidence: DiagnosisEvidence };

export const recoveryReport = task({
  id: 'frostbyte-recovery-report',
  run: async (payload: RecoveryPayload | DiagnosisPayload) => {
    if (payload.source === 'diagnosis') return diagnose(payload.evidence);
    const title = payload.source === 'simulation' ? 'Recovery demo finished.' : 'Live worker recovered.';
    const readings = payload.reports.map(({ job, result }) => `${job}: ${result}`);
    return { summary: `${title} ${readings.join(' · ')}` };
  },
});
