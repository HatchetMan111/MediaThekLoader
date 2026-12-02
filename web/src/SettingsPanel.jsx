import React, { useEffect, useState } from "react";
import { api } from "./api.js";

// Reihenfolge + Gruppen kommen aus der API (config.FIELD_META), damit die
// Oberfläche keine Feldliste doppelt pflegt.
const GROUP_ORDER = ["Ablage", "Worker", "Suche"];

export function SettingsPanel() {
  const [cfg, setCfg] = useState(null);
  const [draft, setDraft] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.getConfig().then((c) => {
      setCfg(c);
      setDraft({ ...c });
    }).catch((e) => setMsg({ kind: "error", text: e.message }));
  }, []);

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.saveConfig(draft);
      setCfg(r.config);
      setDraft({ ...r.config });
      setMsg({
        kind: "ok",
        text: r.changed.length
          ? `Gespeichert: ${r.changed.join(", ")}`
          : "Keine Änderungen.",
      });
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  if (!cfg) return <div className="panel"><p className="muted">Lade Einstellungen …</p></div>;

  // Gruppiere die Felder, die ein Label in FIELD_META haben.
  const groups = GROUP_ORDER.map((g) => ({
    name: g,
    keys: Object.keys(cfg).filter((k) => META[k]?.group === g),
  })).filter((g) => g.keys.length > 0);

  return (
    <div className="panel settings">
      <h2>Einstellungen</h2>
      {msg && <div className={`notice ${msg.kind}`}>{msg.text}</div>}
      {groups.map((g) => (
        <fieldset key={g.name}>
          <legend>{g.name}</legend>
          {g.keys.map((k) => (
            <label key={k} className="field">
              <span className="label">{META[k].label}</span>
              <input
                type="text"
                value={draft[k] ?? ""}
                onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))}
              />
              <span className="hint">{META[k].hint}</span>
            </label>
          ))}
        </fieldset>
      ))}
      <button className="btn primary" disabled={busy} onClick={save}>
        {busy ? "Speichere …" : "Speichern"}
      </button>
      <p className="muted small">
        Änderungen an Zieldatei und Parallelität greifen ohne Neustart.
      </p>
    </div>
  );
}

// Wird aus dem geladenen Config-Objekt abgeleitet – die API liefert die
// Labels/Hints pro Feld unter einem Convention-Key. Da /api/config nur Werte
// liefert, halten wir die Feld-Metadaten hier als Fallback-Spiegel.
const META = {
  download_dir: { label: "Zielordner", group: "Ablage",
    hint: "Absoluter Pfad im Container. Dateien sind über die UI erneut herunterladbar." },
  max_parallel: { label: "Parallele Downloads", group: "Worker",
    hint: "Wie viele Dateien gleichzeitig geladen werden (1–4)." },
  format: { label: "Qualität (yt-dlp -f)", group: "Worker",
    hint: "'best' = beste verfügbare. Für die Mediathek meist 'best'." },
  retries: { label: "Wiederholungen", group: "Worker",
    hint: "Wie oft ein fehlgeschlagener Download erneut versucht wird." },
  search_limit: { label: "Treffer pro Suche", group: "Suche",
    hint: "Obergrenze der angezeigten Suchtreffer." },
  search_age_days: { label: "Such-Zeitraum (Tage)", group: "Suche",
    hint: "Wie weit zurück die Mediathek durchsucht wird." },
};