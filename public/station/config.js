// On the VM, ?demo=1 runs a browser-only rehearsal. The static build always sets this to "demo".
export const stationMode = new URLSearchParams(location.search).get("demo") === "1" ? "demo" : "live";

export const hasVM = true;
