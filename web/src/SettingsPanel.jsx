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
  const [jellyfin, setJellyfin] = useState(null);

  useEffect(() => {
    api.getConfig().then((r) => {
      const c = r.config || r; // API liefert {config, jellyfin}
      setCfg(c);
      setDraft({ ...c });
      setJellyfin(r.jellyfin || null);
    }).catch((e) => setMsg({ kind: "error", text: e.message }));
  }, []);

  async function save() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.saveConfig(draft);
      const c = r.config || r;
      setCfg(c);
      setDraft({ ...c });
      setJellyfin(r.jellyfin || jellyfin);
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

          {jellyfin && (
            <div className="jellyfin">
              <h3>Jellyfin einbinden</h3>
              <p className="muted small">{jellyfin.hint}</p>
              <div className="pathbox">
                <span className="label">Medienordner im LXC</span>
                <code>{jellyfin.download_dir}</code>
              </div>
              <div className="pathbox">
                <span className="label">Mount-Pfad im Jellyfin-Container</span>
                <code>{jellyfin.mount_path || "/media/mediathek"}</code>
              </div>
              <p className="small">
                Layout: <b>{jellyfin.library_mode === "jellyfin"
                  ? "Film-Ordner mit poster.jpg + nfo"
                  : "flach"}</b>. In Jellyfin diesen Ordner als
                Medienbibliothek vom Typ „Filme" hinzufügen.
              </p>
              <details className="small">
                <summary>Bind-Mount in Jellyfin-Container (Beispiel)</summary>
                <pre>pct set &lt;jellyfin-id&gt; -mp0 {jellyfin.download_dir},mp={jellyfin.mount_path || "/media/mediathek"}</pre>
                <p className="muted">
                  In Jellyfin dann <code>{jellyfin.mount_path || "/media/mediathek"}</code> als Ordner wählen.
                  Bei einer Jellyfin-VM stattdessen NFS/SMB des LXC-Ordners nutzen.
                </p>
              </details>
            </div>
          )}

      {groups.map((g) => (
        <fieldset key={g.name}>
          <legend>{g.name}</legend>
          {g.keys.map((k) => (
            <label key={k} className="field">
              <span className="label">{META[k].label}</span>
              {META[k].bool ? (
                <input
                  type="checkbox"
                  checked={draft[k] === 1 || draft[k] === "1" || draft[k] === true}
                  onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.checked ? 1 : 0 }))}
                />
              ) : (
                <input
                  type="text"
                  value={draft[k] ?? ""}
                  onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))}
                />
              )}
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
  library_mode: { label: "Bibliotheks-Layout", group: "Ablage",
    hint: "'jellyfin' = pro Film ein Ordner <Titel> (<Jahr>) mit poster.jpg + nfo. 'flach' = ein Ordner." },
  jellyfin_mount_path: { label: "Jellyfin Mount-Pfad", group: "Ablage",
    hint: "Pfad IM Jellyfin-Container für den Bind-Mount (z. B. /media/mediathek). In Jellyfin als Medienordner eintragen." },
  write_thumbnails: { label: "Vorschaubild laden", group: "Ablage", bool: true,
    hint: "poster.jpg neben der Datei ablegen (Jellyfin zeigt sie als Cover)." },
  embed_metadata: { label: "Metadaten einbetten", group: "Ablage", bool: true,
    hint: "Titel und Poster zusätzlich in die MP4 schreiben." },
  max_parallel: { label: "Parallele Downloads", group: "Worker",
    hint: "Wie viele Dateien gleichzeitig geladen werden (1–4)." },
  min_free_mb: { label: "Platten-Wächter (MB frei)", group: "Worker",
    hint: "Unter diesem freien Speicher wird kein Download gestartet. 0 = aus." },
  paused: { label: "Warteschlange pausiert", group: "Worker", bool: true,
    hint: "1 = keine neuen Downloads (bereits laufende bleiben). Über den Pause-Button oben geht's schneller." },
  watch_interval_min: { label: "Abo-Prüfintervall (Min)", group: "Suche",
    hint: "Wie oft die Serien-Abos nach neuen Folgen suchen." },
  format: { label: "Qualität (yt-dlp -f)", group: "Worker",
    hint: "'best' = beste verfügbare. Für die Mediathek meist 'best'." },
  retries: { label: "Wiederholungen", group: "Worker",
    hint: "Wie oft ein fehlgeschlagener Download erneut versucht wird." },
  search_limit: { label: "Treffer pro Suche", group: "Suche",
    hint: "Obergrenze der angezeigten Suchtreffer." },
  search_age_days: { label: "Such-Zeitraum (Tage)", group: "Suche",
    hint: "Wie weit zurück die Mediathek durchsucht wird." },
  series_detection: { label: "Serien-Erkennung", group: "Serien", bool: true,
    hint: "1 = Serien automatisch erkennen (Staffel/Episode aus Titel), 0 = alles als Film behandeln." },
  series_format: { label: "Serien-Format", group: "Serien",
    hint: "'jellyfin' = Staffel XX/ SxxExx, 'flat' = alles flach in einen Ordner." },
  poster_provider: { label: "Poster-Quelle", group: "Poster",
    hint: "'auto' = TMDb > TVDb > MVW, 'tmdb', 'tvdb', 'mvweb' = nur diese Quelle." },
  tmdb_api_key: { label: "TMDb API Key", group: "Poster",
    hint: "API Key von themoviedb.org (optional, für bessere Poster/Metadaten)." },
  tvdb_api_key: { label: "TVDb API Key", group: "Poster",
    hint: "API Key von thetvdb.com (optional, für Serien-Poster)." },
  tvdb_pin: { label: "TVDb PIN", group: "Poster",
    hint: "PIN für TVDb v4 API (optional, falls v4 genutzt wird)." },
};