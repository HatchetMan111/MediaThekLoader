import React, { useEffect, useState, useCallback, useMemo } from "react";
import { api } from "./api.js";
import { fmtBytes } from "./format.js";

// ── Datei-Manager (Download-Box) ─────────────────────────────────────────────
export function FileManager() {
  const [path, setPath] = useState("");     // aktueller Relativpfad
  const [entries, setEntries] = useState([]);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [confirmPath, setConfirmPath] = useState(null); // Pfad im Lösch-Bestätigungszustand
  const [busyPath, setBusyPath] = useState(null);
  const [filter, setFilter] = useState("");

  const load = useCallback(async (p) => {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.listFiles(p);
      setEntries(r.entries);
      setPath(r.path);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
      setLoaded(true);
    }
  }, []);

  useEffect(() => { load(""); }, [load]);

  async function doDelete(entry) {
    setErr(null);
    setBusyPath(entry.path);
    try {
      await api.deleteFile(entry.path);
      setConfirmPath(null);
      await load(path);
    } catch (e) {
      setErr(e.message);
      setConfirmPath(null);
    } finally {
      setBusyPath(null);
    }
  }

  const crumbs = path ? path.split("/") : [];
  const parent = crumbs.length > 0 ? crumbs.slice(0, -1).join("/") : null;

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter((e) => e.name.toLowerCase().includes(q));
  }, [entries, filter]);

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Dateien</h2>
        <button type="button" className="btn tiny" disabled={busy} onClick={() => load(path)}>
          {busy ? "Lädt …" : "Aktualisieren"}
        </button>
      </div>

      <div className="filetools">
        <nav className="crumbs" aria-label="Ordnerpfad">
          {parent !== null && (
            <button type="button" className="chip" onClick={() => load(parent)}>
              ↑ Übergeordnet
            </button>
          )}
          <button type="button" className="chip" onClick={() => load("")}>Downloads</button>
          {crumbs.map((c, i) => {
            const rel = crumbs.slice(0, i + 1).join("/");
            return (
              <span key={rel} className="crumb">
                <span aria-hidden="true">/</span>
                <button type="button" className="chip" onClick={() => load(rel)}>{c}</button>
              </span>
            );
          })}
        </nav>
        <label className="filterField">
          <span className="fLabel">Filtern</span>
          <input type="search" value={filter} placeholder="Dateiname …"
                 onChange={(e) => setFilter(e.target.value)} />
        </label>
      </div>

      {err && (
        <div className="warnbox" role="alert">
          <p>Dateien konnten nicht geladen werden: {err}</p>
          <button type="button" className="btn tiny" onClick={() => load(path)}>Erneut versuchen</button>
        </div>
      )}
      {busy && entries.length === 0 && (
        <div className="loading-block" aria-label="Lade Dateien">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}
      {loaded && !busy && entries.length === 0 && !err && (
        <div className="empty">
          <p className="emptyTitle">Dieser Ordner ist leer</p>
          <p className="muted">Fertige Downloads landen automatisch hier.</p>
        </div>
      )}
      {loaded && entries.length > 0 && shown.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Kein Eintrag passt zu „{filter}“</p>
          <button type="button" className="btn tiny" onClick={() => setFilter("")}>Filter leeren</button>
        </div>
      )}

      <ul className="filelist">
        {shown.map((e) => (
          <li key={e.path} className={e.is_dir ? "dir" : "file"}>
            <span className="fname" title={e.name}>
              {e.is_dir ? "📁" : "🎬"} {e.name}
            </span>
            <span className="fsize">{e.is_dir ? "" : fmtBytes(e.size)}</span>
            <span className="factions">
              {e.is_dir ? (
                <button type="button" className="btn tiny" onClick={() => { setFilter(""); load(e.path); }}>
                  Öffnen
                </button>
              ) : (
                <a className="btn tiny" href={api.fileDownloadUrl(e.path)} download>Laden</a>
              )}
              {e.is_dir && (
                <a className="btn tiny" href={api.fileDownloadUrl(e.path)} download>ZIP</a>
              )}
              {confirmPath === e.path ? (
                <>
                  <button type="button" className="btn tiny danger"
                          disabled={busyPath === e.path}
                          onClick={() => doDelete(e)}>
                    {busyPath === e.path ? "…" : e.is_dir ? "Ordner löschen" : "Datei löschen"}
                  </button>
                  <button type="button" className="btn tiny"
                          onClick={() => setConfirmPath(null)}>Abbrechen</button>
                </>
              ) : (
                <button type="button" className="btn tiny danger"
                        aria-label={`${e.name} löschen`}
                        title="Löschen"
                        onClick={() => setConfirmPath(e.path)}>🗑</button>
              )}
            </span>
            {confirmPath === e.path && (
              <div className="confirm-inline" role="alert">
                {e.is_dir
                  ? "Der Ordner und alle enthaltenen Dateien werden unwiderruflich gelöscht."
                  : "Die Datei wird unwiderruflich von der Platte gelöscht."}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
