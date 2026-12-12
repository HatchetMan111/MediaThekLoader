// Schlanker API-Client für MediathekLoader. Alle Rufe gehen gegen /api/*,
// im Dev-Modus per Vite-Proxy auf die FastAPI.
async function req(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail = body && body.detail ? body.detail : `HTTP ${res.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return body;
}

export const api = {
  health: () => req("/api/health"),
  stats: () => req("/api/stats"),
  getConfig: () => req("/api/config"),
  saveConfig: (values) =>
    req("/api/config", { method: "POST", body: JSON.stringify(values) }),
  search: (query) =>
    req("/api/search", { method: "POST", body: JSON.stringify({ query }) }),
  addJobs: (payload) =>
    req("/api/jobs", { method: "POST", body: JSON.stringify(payload) }),
  listJobs: (status) =>
    req("/api/jobs" + (status ? `?status=${encodeURIComponent(status)}` : "")),
  deleteJob: (id) => req(`/api/jobs/${id}`, { method: "DELETE" }),
  clearJobs: () =>
    req("/api/jobs/clear", { method: "POST", body: JSON.stringify({ statuses: ["queued", "error"] }) }),
  fileUrl: (id) => `/api/file/${id}`,
  posterUrl: (id) => `/api/poster/${id}`,
  disk: () => req("/api/disk"),
  listFiles: (path = "") =>
    req("/api/files" + (path ? `?path=${encodeURIComponent(path)}` : "")),
  fileDownloadUrl: (path) =>
    `/api/files/download?path=${encodeURIComponent(path)}`,
  deleteFile: (path) =>
    req("/api/files/delete", { method: "POST", body: JSON.stringify({ path }) }),
  // Queue-Steuerung
  pause: () => req("/api/queue/pause", { method: "POST" }),
  resume: () => req("/api/queue/resume", { method: "POST" }),
  bump: (id) => req(`/api/jobs/${id}/bump`, { method: "POST" }),
  // Watchlist
  listWatch: () => req("/api/watch"),
  addWatch: (query) =>
    req("/api/watch", { method: "POST", body: JSON.stringify({ query }) }),
  deleteWatch: (id) => req(`/api/watch/${id}`, { method: "DELETE" }),
  runWatch: () => req("/api/watch/run", { method: "POST" }),
  // Top Aktuell (mediathekkino.de)
  getTop: (sort = "new", limit = 120) =>
    req(`/api/top?sort=${encodeURIComponent(sort)}&limit=${limit}`),
};