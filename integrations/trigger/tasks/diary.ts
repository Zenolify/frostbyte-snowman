import { schedules } from "@trigger.dev/sdk";
import { sendDiaryTick } from "../diary.js";

export const diary = schedules.task({
  id: "frostbyte-diary",
  cron: "* * * * *",
  retry: { maxAttempts: 2 },
  run: async ({ timestamp }) => sendDiaryTick(timestamp),
});
