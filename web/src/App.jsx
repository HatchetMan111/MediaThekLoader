import React, { useEffect, useState, useCallback, useRef } from "react";
import { api } from "./api.js";
import { fmtBytes } from "./format.js";
import { SearchPanel, LinkPanel } from "./Panels.jsx";
import { JobList } from "./JobList.jsx";
import { SettingsPanel } from "./SettingsPanel.jsx";
import { FileManager } from "./FileManager.jsx";
import { Watchlist } from "./Watchlist.jsx";
import { Gallery } from "./Gallery.jsx";
import { TopList } from "./TopList.jsx";

const TABS = [
  ["downloads", "Downloads"],
  ["top", "Top Aktuell"],
  ["gallery", "Vorschauliste"],
  ["files", "Dateien"],
  ["watch", "Abos"],
  ["settings", "Einstellungen"],
];
const TAB_IDS = TABS.map(([id]) => id);

function tabFromUrl() {
  const t = new URLSearchParams(window.location.search).get("tab");
  return TAB_IDS.includes(t) ? t : "downloads";
}

function createdMessage(result) {
  if (!result || !Array.isArray(result.created)) {
    return "Zur Warteschlange hinzugefügt.";
  }
  const created = result.created.length;
  const skipped = Array.isArray(result.skipped) ? result.skipped.length : 0;
  const invalid = Array.isArray(result.invalid) ? result.invalid.length : 0;
  const parts = [];
  if (created) parts.push(`${created} zur Warteschlange hinzugefügt`);
  if (skipped) parts.push(`${skipped} bereits vorhanden`);
  if (invalid) parts.push(`${invalid} ungültige URL übersprungen`);
  return parts.join(" · ") || "Keine neuen Einträge.";
}

// ── App ────────────────────────────────────────────────────────────────────
export default function App() {
  // Deep-Link: ?tab=top|gallery|files|watch|settings startet direkt auf dem Tab
  const [tab, setTabState] = useState(tabFromUrl);
  const [jobs, setJobs] = useState([]);
  const [stats, setStats] = useState(null);
  const [disk, setDisk] = useState(null);
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);
  const [offlineDetail, setOfflineDetail] = useState("");
  const [notice, setNotice] = useState(null);
  const [pausing, setPausing] = useState(false);

  const selectTab = useCallback((id) => {
    setTabState(id);
    const url = new URL(window.location.href);
    if (id === "downloads") url.searchParams.delete("tab");
    else url.searchParams.set("tab", id);
    window.history.pushState({ tab: id }, "", url);
  }, []);

  // Browser-Zurück/Vor navigiert zwischen Tabs.
  useEffect(() => {
    const onPop = () => setTabState(tabFromUrl());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [j, s, d] = await Promise.all([api.listJobs(), api.stats(), api.disk()]);
      setJobs(j);
      setStats(s);
      setDisk(d);
      setOffline(false);
      setOfflineDetail("");
    } catch (e) {
      setOffline(true);
      setOfflineDetail(e.message || "");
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

  // Hinweis-Meldungen automatisch ausblenden (Fehler bleiben etwas länger).
  useEffect(() => {
    if (!notice) return undefined;
    const ms = notice.kind === "error" ? 10000 : 6000;
    const t = setTimeout(() => setNotice(null), ms);
    return () => clearTimeout(t);
  }, [notice]);

  const onCreated = useCallback((result) => {
    const created = result && Array.isArray(result.created) ? result.created.length : 1;
    const kind = created > 0 ? "ok" : "warn";
    setNotice({ kind, text: createdMessage(result) });
    refresh();
  }, [refresh]);

  const togglePause = async () => {
    if (pausing) return;
    setPausing(true);
    try {
      if (stats?.paused) {
        await api.resume();
        setNotice({ kind: "ok", text: "Warteschlange fortgesetzt." });
      } else {
        await api.pause();
        setNotice({ kind: "ok", text: "Warteschlange pausiert – laufende Downloads beenden noch." });
      }
      await refresh();
    } catch (e) {
      setNotice({ kind: "error", text: `Umschalten fehlgeschlagen: ${e.message}` });
    } finally {
      setPausing(false);
    }
  };

  return (
    <div className="app">
      <a className="skip-link" href="#main">Zum Inhalt springen</a>
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true">▶</span>
          <div>
            <h1>MediathekLoader</h1>
            <p className="sub">Lokaler Downloader für die öffentliche Mediathek</p>
          </div>
        </div>
        <nav className="tabs" aria-label="Hauptnavigation">
          {TABS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={tab === id ? "tab active" : "tab"}
              aria-current={tab === id ? "page" : undefined}
              onClick={() => selectTab(id)}
            >
              {label}
            </button>
          ))}
        </nav>
        {stats && (
          <div className="statline">
            <button
              type="button"
              className={stats.paused ? "btn tiny resume" : "btn tiny"}
              onClick={togglePause}
              disabled={pausing}
              aria-pressed={!!stats.paused}
              title={stats.paused ? "Warteschlange fortsetzen" : "Neue Downloads pausieren"}
            >
              {pausing ? "…" : stats.paused ? "▶ Fortsetzen" : "⏸ Pause"}
            </button>
            <span className="pill" title="Fertige Downloads">{stats.done} fertig</span>
            <span className="pill" title="Wartend oder gerade ladend">{stats.queued + stats.downloading} offen</span>
            {stats.error > 0 && <span className="pill err">{stats.error} Fehler</span>}
            <span className="pill" title="Gesamtgröße fertiger Downloads">{fmtBytes(stats.bytes)}</span>
            {disk && (
              <span className={disk.free_mb < disk.min_free_mb ? "pill err" : "pill"}
                    title="Freier Speicher im Zielordner">
                💽 {disk.free_mb >= 1024 ? `${(disk.free_mb / 1024).toFixed(1)} GB` : `${disk.free_mb} MB`} frei
              </span>
            )}
          </div>
        )}
      </header>

      {offline && (
        <div className="offlinebar" role="alert">
          <span>
            Keine Verbindung zum Server{offlineDetail ? ` (${offlineDetail})` : ""} –
            Anzeige ist möglicherweise veraltet.
          </span>
          <button type="button" className="btn tiny" onClick={refresh}>Erneut versuchen</button>
        </div>
      )}

      {notice && (
        <div className={`notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>
          <span>{notice.text}</span>
          <button type="button" className="notice-close" aria-label="Hinweis schließen"
                  onClick={() => setNotice(null)}>×</button>
        </div>
      )}

      <main id="main" className="main">
        {tab === "downloads" ? (
          <div className="columns">
            <section className="col left" aria-label="Suche und URL-Eingabe">
              <SearchPanel onCreated={onCreated} />
              <LinkPanel onCreated={onCreated} />
            </section>
            <section className="col right" aria-label="Warteschlange">
              <JobList jobs={jobs} loading={loading} onChanged={refresh} />
            </section>
          </div>
        ) : tab === "files" ? (
          <div className="columns single">
            <section className="col right">
              <FileManager />
            </section>
          </div>
        ) : tab === "top" ? (
          <div className="columns single">
            <section className="col right">
              <TopList onCreated={onCreated} />
            </section>
          </div>
        ) : tab === "gallery" ? (
          <div className="columns single">
            <section className="col right">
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
          <div className="columns single">
            <section className="col left">
              <SettingsPanel />
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
