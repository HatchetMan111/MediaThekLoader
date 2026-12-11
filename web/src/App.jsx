import React, { useEffect, useState, useCallback, useRef } from "react";
import { api } from "./api.js";
import { SearchPanel, LinkPanel } from "./Panels.jsx";
import { JobList } from "./JobList.jsx";
import { SettingsPanel } from "./SettingsPanel.jsx";
import { FileManager } from "./FileManager.jsx";
import { Watchlist } from "./Watchlist.jsx";
import { Gallery } from "./Gallery.jsx";
import { TopList } from "./TopList.jsx";

// ── kleine Helfer ──────────────────────────────────────────────────────────
function fmtDuration(sec) {
  if (!sec || sec < 0) return "";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtBytes(b) {
  if (!b) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = b;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
}

const STATUS_LABEL = {
  queued: "Warteschlange",
  downloading: "Lädt",
  done: "Fertig",
  error: "Fehler",
};

// ── App ────────────────────────────────────────────────────────────────────
export default function App() {
  // Deep-Link: ?tab=top|gallery|files|watch|settings startet direkt auf dem Tab
  const initialTab = (() => {
    const t = new URLSearchParams(window.location.search).get("tab");
    return ["downloads", "top", "gallery", "files", "watch", "settings"].includes(t) ? t : "downloads";
  })();
  const [tab, setTab] = useState(initialTab); // downloads | top | gallery | files | watch | settings
  const [jobs, setJobs] = useState([]);
  const [stats, setStats] = useState(null);
  const [disk, setDisk] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState(null);

  const refresh = useCallback(async () => {
    try {
      const [j, s, d] = await Promise.all([api.listJobs(), api.stats(), api.disk()]);
      setJobs(j);
      setStats(s);
      setDisk(d);
    } catch (e) {
      setNotice({ kind: "error", text: `Laden fehlgeschlagen: ${e.message}` });
    } finally {
      setLoading(false);
    }
  }, []);

  // Poll: solange etwas in Arbeit ist, alle 1.5 s, sonst alle 6 s.
  const jobsRef = useRef(jobs);
  useEffect(() => { jobsRef.current = jobs; }, [jobs]);
  
  useEffect(() => {
    let alive = true;
    let timer;
    const tick = async () => {
      await refresh();
      if (!alive) return;
      const busy = jobsRef.current.some((j) => j.status === "downloading" || j.status === "queued");
      timer = setTimeout(tick, busy ? 1500 : 6000);
    };
    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [refresh]);

  const onCreated = () => {
    setNotice({ kind: "ok", text: "Zur Warteschlange hinzugefügt." });
    refresh();
  };

  const togglePause = async () => {
    try {
      if (stats?.paused) await api.resume();
      else await api.pause();
      await refresh();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">▶</span>
          <div>
            <h1>MediathekLoader</h1>
            <p className="sub">Lokaler Downloader für die öffentliche Mediathek</p>
          </div>
        </div>
        <nav className="tabs">
          <button className={tab === "downloads" ? "tab active" : "tab"}
                  onClick={() => setTab("downloads")}>Downloads</button>
          <button className={tab === "top" ? "tab active" : "tab"}
                  onClick={() => setTab("top")}>Top Aktuell</button>
          <button className={tab === "gallery" ? "tab active" : "tab"}
                  onClick={() => setTab("gallery")}>Vorschauliste</button>
          <button className={tab === "files" ? "tab active" : "tab"}
                  onClick={() => setTab("files")}>Dateien</button>
          <button className={tab === "watch" ? "tab active" : "tab"}
                  onClick={() => setTab("watch")}>Abos</button>
          <button className={tab === "settings" ? "tab active" : "tab"}
                  onClick={() => setTab("settings")}>Einstellungen</button>
        </nav>
        {stats && (
          <div className="statline">
            <button className={stats.paused ? "btn tiny resume" : "btn tiny"}
                    onClick={togglePause}>
              {stats.paused ? "▶ Fortsetzen" : "⏸ Pause"}
            </button>
            <span className="pill">{stats.done} fertig</span>
            <span className="pill">{stats.queued + stats.downloading} offen</span>
            {stats.error > 0 && <span className="pill err">{stats.error} Fehler</span>}
            <span className="pill">{fmtBytes(stats.bytes)}</span>
            {disk && (
              <span className={disk.free_mb < disk.min_free_mb ? "pill err" : "pill"}
                    title="Freier Speicher im Zielordner">
                💽 {disk.free_mb >= 1024 ? `${(disk.free_mb / 1024).toFixed(1)} GB` : `${disk.free_mb} MB`} frei
              </span>
            )}
          </div>
        )}
      </header>

      {notice && (
        <div className={`notice ${notice.kind}`} onClick={() => setNotice(null)}>
          {notice.text} <span className="dismiss">×</span>
        </div>
      )}

      {tab === "downloads" ? (
        <div className="columns">
          <section className="col left">
            <SearchPanel onCreated={onCreated} />
            <LinkPanel onCreated={onCreated} />
          </section>
          <section className="col right">
            <JobList jobs={jobs} loading={loading} onChanged={refresh} />
          </section>
        </div>
      ) : tab === "files" ? (
        <div className="columns">
          <section className="col right" style={{ gridColumn: "1 / -1" }}>
            <FileManager />
          </section>
        </div>
      ) : tab === "top" ? (
        <div className="columns">
          <section className="col right" style={{ gridColumn: "1 / -1" }}>
            <TopList onCreated={refresh} />
          </section>
        </div>
      ) : tab === "gallery" ? (
        <div className="columns">
          <section className="col right" style={{ gridColumn: "1 / -1" }}>
            <Gallery jobs={jobs} loading={loading} onChanged={refresh} />
          </section>
        </div>
      ) : tab === "watch" ? (
        <div className="columns">
          <section className="col left">
            <Watchlist onChanged={refresh} />
          </section>
          <section className="col right">
            <JobList jobs={jobs} loading={loading} onChanged={refresh} />
          </section>
        </div>
      ) : (
        <SettingsPanel />
      )}
    </div>
  );
}