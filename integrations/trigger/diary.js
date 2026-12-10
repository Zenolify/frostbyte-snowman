// Keep application and proxy credentials restricted to the configured HTTPS VM.
export async function sendDiaryTick(timestamp, env = process.env, request = fetch) {
  const url = new URL(env.FROSTBYTE_URL);
  if (url.protocol !== "https:" || url.username || url.password || !env.FROSTBYTE_DIARY_KEY) {
    throw new Error("Set an HTTPS FROSTBYTE_URL and a FROSTBYTE_DIARY_KEY.");
  }
  const headers = {
    "X-Frostbyte-Key": env.FROSTBYTE_DIARY_KEY,
    "X-Frostbyte-Minute": String(Math.floor(timestamp.getTime() / 60000))
  };
  if (env.EXE_VM_TOKEN) headers["X-Exedev-Authorization"] = "Bearer " + env.EXE_VM_TOKEN;
  const response = await request(new URL("/api/diary", url), {
    method: "POST", headers, redirect: "error", signal: AbortSignal.timeout(8000)
  });
  if (!response.ok) throw new Error("Diary endpoint returned HTTP " + response.status);
  const {message} = await response.json();
  if (message === "Local scheduler owns the diary") throw new Error("Set FROSTBYTE_DIARY=trigger on the VM and restart Frostbyte.");
  if (message === "Waiting for fresh telemetry") throw new Error("Station collector is waiting for fresh telemetry.");
  return {message};
}
