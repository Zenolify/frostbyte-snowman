import { defineConfig } from "@trigger.dev/sdk";

const project = process.env.TRIGGER_PROJECT_REF;
if (!project) throw new Error("Set TRIGGER_PROJECT_REF to the project ref from Trigger.dev settings.");
export default defineConfig({ project, dirs: ["./tasks"], maxDuration: 30 });
