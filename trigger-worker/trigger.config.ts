import { defineConfig } from '@trigger.dev/sdk';

const project = process.env.TRIGGER_PROJECT_REF;
if (!project) throw new Error('Set TRIGGER_PROJECT_REF to the project reference from Trigger.dev.');

export default defineConfig({ project, runtime: 'node', dirs: ['./tasks'], maxDuration: 30 });
