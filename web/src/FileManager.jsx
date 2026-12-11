import React, { useEffect, useState, useCallback } from "react";
import { api } from "./api.js";

function fmtBytes(b) {
  if (!b) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
}

// ── Datei-Manager (Download-Box) ─────────────────────────────────────────────
export function FileManager() {
  const [path, setPath] = useState("");     // aktueller Relativpfad
  const [entries, setEntries] = useState([]);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirmPath, setConfirmPath] = useState(null); // Pfad im Lösch-Bestätigungszustand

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
    }
  }, []);

  useEffect(() => { load(""); }, [load]);

  async function del(entry) {
    setConfirmPath(entry.path);
  }

  async function doDelete(entry) {
    setErr(null);
    try {
      await api.deleteFile(entry.path);
      setConfirmPath(null);
      load(path);
    } catch (e) {
      setErr(e.message);
      setConfirmPath(null);
    }
  }

  const crumbs = path ? path.split("/") : [];

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Dateien</h2>
        <button className="btn tiny" onClick={() => load(path)}>Aktualisieren</button>
      </div>

      <div className="crumbs">
        <button className="chip" onClick={() => load("")}>Downloads</button>
        {crumbs.map((c, i) => {
          const rel = crumbs.slice(0, i + 1).join("/");
          return (
            <span key={i}>
              {" / "}
              <button className="chip" onClick={() => load(rel)}>{c}</button>
            </span>
          );
        })}
      </div>

      {err && <p className="warn">{err}</p>}
      {busy && <p className="muted">Lade …</p>}
      {!busy && entries.length === 0 && !err && (
        <p className="muted">Noch keine Dateien. Starte einen Download.</p>
      )}

      <ul className="filelist">
        {entries.map((e) => (
          <li key={e.path} className={e.is_dir ? "dir" : "file"}>
            <span className="fname">{e.is_dir ? "📁" : "🎬"} {e.name}</span>
            <span className="fsize">{e.is_dir ? "" : fmtBytes(e.size)}</span>
            <span className="factions">
              {e.is_dir ? (
                <button className="btn tiny" onClick={() => load(e.path)}>Öffnen</button>
              ) : (
                <a className="btn tiny" href={api.fileDownloadUrl(e.path)} download>Laden</a>
              )}
              {e.is_dir && (
                <a className="btn tiny" href={api.fileDownloadUrl(e.path)} download>ZIP</a>
              )}
              {confirmPath === e.path ? (
                <>
                  <button className="btn tiny danger" onClick={() => doDelete(e)}>Sicher?</button>
                  <button className="btn tiny" onClick={() => setConfirmPath(null)}>Nein</button>
                </>
              ) : (
                <button className="btn tiny danger" onClick={() => del(e)}>🗑</button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}