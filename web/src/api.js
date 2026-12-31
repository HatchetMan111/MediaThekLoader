// Schlanker API-Client für MediathekLoader. Alle Rufe gehen gegen /api/*,
// im Dev-Modus per Vite-Proxy auf die FastAPI.

const DEFAULT_TIMEOUT_MS = 15000;

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function req(path, opts = {}) {
  const { timeout = DEFAULT_TIMEOUT_MS, ...fetchOpts } = opts;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let res;
  try {
    res = await fetch(path, {
      signal: controller.signal,
      ...fetchOpts,
      headers: {
        ...(fetchOpts.body ? { "Content-Type": "application/json" } : {}),
        ...(fetchOpts.headers || {}),
      },
    });
  } catch (err) {
    if (err && err.name === "AbortError") {
      throw new ApiError("Zeitüberschreitung – der Server antwortet nicht.", 0);
    }
    throw new ApiError("Server nicht erreichbar – läuft die App und ist das Netz da?", 0);
  } finally {
    clearTimeout(timer);
  }

  let body = null;
  try {
    const text = await res.text();
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail = body && body.detail ? body.detail : `HTTP ${res.status}`;
    const message = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new ApiError(message, res.status);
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
    req("/api/search", { method: "POST", body: JSON.stringify({ query }), timeout: 35000 }),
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
  runWatch: () => req("/api/watch/run", { method: "POST", timeout: 30000 }),
  // Top Aktuell (mediathekkino.de)
  getTop: (sort = "new", limit = 120, refresh = false) =>
    req(`/api/top?sort=${encodeURIComponent(sort)}&limit=${limit}${refresh ? "&refresh=true" : ""}`,
        { timeout: 40000 }),
};
