import React, { useState } from "react";
import { api } from "./api.js";

// ── Download-Liste ─────────────────────────────────────────────────────────
export function JobList({ jobs, loading, onChanged }) {
  const [filter, setFilter] = useState("all");
  const [err, setErr] = useState(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const clearable = jobs.filter((j) => j.status === "queued" || j.status === "error").length;

  const shown = jobs.filter((j) => {
    if (filter === "all") return true;
    if (filter === "open") return j.status === "queued" || j.status === "downloading";
    return j.status === filter;
  });

  async function remove(id) {
    setErr(null);
    try {
      await api.deleteJob(id);
      onChanged();
    } catch (e) {
      setErr(`Löschen fehlgeschlagen: ${e.message}`);
    }
  }

  async function bump(id) {
    try {
      await api.bump(id);
      onChanged();
    } catch (e) {
      setErr(`Priorität ändern fehlgeschlagen: ${e.message}`);
    }
  }

  async function clearQueue() {
    setErr(null);
    try {
      await api.clearJobs();
      setConfirmClear(false);
      onChanged();
    } catch (e) {
      setErr(`Leeren fehlgeschlagen: ${e.message}`);
      setConfirmClear(false);
    }
  }

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Downloads</h2>
        <div className="filters">
          {[
            ["all", "Alle"],
            ["open", "Offen"],
            ["done", "Fertig"],
            ["error", "Fehler"],
          ].map(([k, label]) => (
            <button key={k} className={filter === k ? "chip active" : "chip"}
                    onClick={() => setFilter(k)}>{label}</button>
          ))}
          {clearable > 0 && (
            confirmClear ? (
              <>
                <button className="btn tiny danger" onClick={clearQueue}>
                  Wirklich {clearable} löschen?
                </button>
                <button className="btn tiny" onClick={() => setConfirmClear(false)}>Nein</button>
              </>
            ) : (
              <button className="btn tiny danger" title="Alle wartenden + fehlerhaften Jobs löschen"
                      onClick={() => setConfirmClear(true)}>
                🗑 Queue leeren ({clearable})
              </button>
            )
          )}
        </div>
      </div>
      {err && <p className="warn">{err}</p>}

      {loading && <p className="muted">Lade …</p>}
      {!loading && shown.length === 0 && (
        <p className="muted">Noch keine Downloads. Suche links oder füge eine URL ein.</p>
      )}

      <ul className="joblist">
        {shown.map((j) => (
          <li key={j.id} className={`job ${j.status}`}>
            {j.status === "done" && j.poster_path && (
              <img className="poster" src={api.posterUrl(j.id)} alt="" loading="lazy" />
            )}
            <div className="jobbody">
            <div className="jobtop">
              <div className="jobmeta">
                <span className="title">{j.title}</span>
                <span className="tags">
                  <span className={`status ${j.status}`}>{STATUS[j.status] || j.status}</span>
                  {j.is_playlist ? <span className="tag pl">Playlist</span> : null}
                  {j.channel && <span className="tag">{j.channel}</span>}
                  {j.size_bytes > 0 && <span className="tag">{fmtBytes(j.size_bytes)}</span>}
                  {j.year ? <span className="tag">{j.year}</span> : null}
                </span>
              </div>
              <div className="jobactions">
                {j.status === "queued" && (
                  <>
                    <span className="priority-badge" title="Priorität">{j.priority || 0}</span>
                    <button className="btn tiny" title="Nach vorn (höchste Priorität)"
                            onClick={() => bump(j.id)}>↑</button>
                  </>
                )}
                {j.status === "done" && j.file_path && (
                  <a className="btn tiny" href={api.fileUrl(j.id)} download>
                    {j.is_playlist ? "Playlist (ZIP)" : "Herunterladen"}
                  </a>
                )}
                {j.status === "error" && (
                  <button className="btn tiny" onClick={() => retry(j.id)}>Erneut</button>
                )}
                <button className="btn tiny danger" title="Datei und Job löschen"
                        onClick={() => remove(j.id)}>🗑 Löschen</button>
              </div>
            </div>

            {j.status === "downloading" && (
              <div className="progress">
                <div className="bar" style={{ width: `${j.progress || 0}%` }} />
                <span className="ptext">
                  {Math.round(j.progress || 0)}% {j.speed ? `· ${j.speed}` : ""}
                  {j.eta ? ` · ETA ${j.eta}` : ""}
                </span>
              </div>
            )}
            {j.status === "error" && j.error && (
              <p className="errtext">{j.error}</p>
            )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );

  async function retry(id) {
    // "Erneut" = Job löschen und als neuen queued anlegen (URL + Playlist behalten).
    const job = jobs.find((x) => x.id === id);
    if (!job) return;
    setErr(null);
    try {
      await api.deleteJob(id);
      await api.addJobs({
        url: job.url, title: job.title, source: job.source,
        channel: job.channel, duration: job.duration,
        playlist: job.is_playlist,
      });
      onChanged();
    } catch (e) {
      setErr(`Erneut fehlgeschlagen: ${e.message}`);
    }
  }
}

const STATUS = {
  queued: "Warteschlange",
  downloading: "Lädt",
  done: "Fertig",
  error: "Fehler",
};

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