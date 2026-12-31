// Gemeinsame Formatierungen/Labels für die UI (Single Source of Truth).

export function fmtBytes(b) {
  if (!b || b < 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = b;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

export function fmtDuration(sec) {
  if (!sec || sec < 0) return "";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export const STATUS_LABEL = {
  queued: "Warteschlange",
  downloading: "Lädt",
  done: "Fertig",
  error: "Fehler",
};

export function plural(n, singular, pluralForm = `${singular}en`) {
  return `${n} ${n === 1 ? singular : pluralForm}`;
}
