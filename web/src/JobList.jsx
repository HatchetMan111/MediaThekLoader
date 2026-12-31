import React, { useMemo, useState } from "react";
import { api } from "./api.js";
import { fmtBytes, fmtDuration, STATUS_LABEL } from "./format.js";

// ── Download-Liste ─────────────────────────────────────────────────────────
export function JobList({ jobs, loading, onChanged }) {
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [err, setErr] = useState(null);
  const [confirmId, setConfirmId] = useState(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [busyId, setBusyId] = useState(null);

  const clearable = jobs.filter((j) => j.status === "queued" || j.status === "error").length;

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return jobs.filter((j) => {
      if (filter === "open" && !(j.status === "queued" || j.status === "downloading")) return false;
      if (filter !== "all" && filter !== "open" && j.status !== filter) return false;
      if (q) {
        const hay = `${j.title || ""} ${j.channel || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [jobs, filter, query]);

  async function remove(id) {
    setErr(null);
    setBusyId(id);
    try {
      await api.deleteJob(id);
      setConfirmId(null);
      onChanged();
    } catch (e) {
      setErr(`Löschen fehlgeschlagen: ${e.message}`);
    } finally {
      setBusyId(null);
    }
  }

  async function bump(id) {
    setErr(null);
    setBusyId(id);
    try {
      await api.bump(id);
      onChanged();
    } catch (e) {
      setErr(`Priorität ändern fehlgeschlagen: ${e.message}`);
    } finally {
      setBusyId(null);
    }
  }

  async function retry(id) {
    // "Erneut" = Job löschen und als neuen queued anlegen (URL + Playlist behalten).
    const job = jobs.find((x) => x.id === id);
    if (!job) return;
    setErr(null);
    setBusyId(id);
    try {
      await api.deleteJob(id);
      const res = await api.addJobs({
        url: job.url, title: job.title, source: job.source,
        channel: job.channel, duration: job.duration,
        playlist: job.is_playlist,
      });
      if (res && Array.isArray(res.created) && res.created.length === 0) {
        setErr("Job konnte nicht neu angelegt werden (URL bereits vorhanden?).");
      }
      onChanged();
    } catch (e) {
      setErr(`Erneut fehlgeschlagen: ${e.message}`);
    } finally {
      setBusyId(null);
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

  const filterButtons = [
    ["all", "Alle", jobs.length],
    ["open", "Offen", jobs.filter((j) => j.status === "queued" || j.status === "downloading").length],
    ["done", "Fertig", jobs.filter((j) => j.status === "done").length],
    ["error", "Fehler", jobs.filter((j) => j.status === "error").length],
  ];

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Downloads</h2>
        <div className="filters" role="group" aria-label="Nach Status filtern">
          {filterButtons.map(([k, label, count]) => (
            <button key={k} type="button"
                    className={filter === k ? "chip active" : "chip"}
                    aria-pressed={filter === k}
                    onClick={() => setFilter(k)}>
              {label}{count > 0 ? ` (${count})` : ""}
            </button>
          ))}
        </div>
      </div>

      <div className="listtools">
        <label className="filterField">
          <span className="fLabel">Suchen</span>
          <input type="search" value={query} placeholder="Titel oder Sender …"
                 onChange={(e) => setQuery(e.target.value)} />
        </label>
        {clearable > 0 && (
          confirmClear ? (
            <span className="confirm-row" role="group" aria-label="Queue leeren bestätigen">
              <span>
                {clearable} wartende/fehlerhafte Einträge löschen? Fertige Dateien bleiben.
              </span>
              <button type="button" className="btn tiny danger" onClick={clearQueue}>
                Ja, {clearable} löschen
              </button>
              <button type="button" className="btn tiny" onClick={() => setConfirmClear(false)}>
                Abbrechen
              </button>
            </span>
          ) : (
            <button type="button" className="btn tiny danger"
                    title="Alle wartenden und fehlerhaften Jobs löschen"
                    onClick={() => setConfirmClear(true)}>
              🗑 Queue leeren ({clearable})
            </button>
          )
        )}
      </div>

      {err && <p className="warn" role="alert">{err}</p>}

      {loading && jobs.length === 0 && (
        <div className="loading-block" aria-label="Lade Downloads">
          <div className="skeleton" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}
      {!loading && jobs.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Noch keine Downloads</p>
          <p className="muted">Suche links in der Mediathek oder füge eine URL ein – der Download startet dann in der Warteschlange.</p>
        </div>
      )}
      {!loading && jobs.length > 0 && shown.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Keine Treffer in dieser Ansicht</p>
          <p className="muted">Anderen Filter wählen oder die Suche leeren.</p>
          <button type="button" className="btn tiny"
                  onClick={() => { setFilter("all"); setQuery(""); }}>
            Filter zurücksetzen
          </button>
        </div>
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
                  <span className="title" title={j.title}>{j.title}</span>
                  <span className="tags">
                    <span className={`status ${j.status}`}>{STATUS_LABEL[j.status] || j.status}</span>
                    {j.is_playlist ? <span className="tag pl">Playlist</span> : null}
                    {j.channel && <span className="tag">{j.channel}</span>}
                    {j.duration ? <span className="tag">{fmtDuration(j.duration)}</span> : null}
                    {j.size_bytes > 0 && <span className="tag">{fmtBytes(j.size_bytes)}</span>}
                    {j.year ? <span className="tag">{j.year}</span> : null}
                  </span>
                </div>
                <div className="jobactions">
                  {j.status === "queued" && (
                    <>
                      <span className="priority-badge" title="Priorität">{j.priority || 0}</span>
                      <button type="button" className="btn tiny"
                              disabled={busyId === j.id}
                              aria-label={`${j.title} nach vorn holen`}
                              title="Nach vorn (höchste Priorität)"
                              onClick={() => bump(j.id)}>↑</button>
                    </>
                  )}
                  {j.status === "done" && j.file_path && (
                    <a className="btn tiny" href={api.fileUrl(j.id)} download>
                      {j.is_playlist ? "Playlist (ZIP)" : "Herunterladen"}
                    </a>
                  )}
                  {j.status === "error" && (
                    <button type="button" className="btn tiny" disabled={busyId === j.id}
                            onClick={() => retry(j.id)}>
                      {busyId === j.id ? "…" : "Erneut versuchen"}
                    </button>
                  )}
                  {confirmId === j.id ? (
                    <span className="confirm-row" role="group" aria-label="Löschen bestätigen">
                      <span className="confirm-text">
                        {j.status === "downloading"
                          ? "Download abbrechen und löschen?"
                          : j.status === "done"
                            ? "Datei und Eintrag wirklich löschen?"
                            : "Eintrag wirklich löschen?"}
                      </span>
                      <button type="button" className="btn tiny danger"
                              disabled={busyId === j.id}
                              onClick={() => remove(j.id)}>
                        {busyId === j.id ? "…" : "Ja, löschen"}
                      </button>
                      <button type="button" className="btn tiny"
                              onClick={() => setConfirmId(null)}>Abbrechen</button>
                    </span>
                  ) : (
                    <button type="button" className="btn tiny danger"
                            aria-label={`${j.title} löschen`}
                            title="Job und Datei löschen"
                            onClick={() => setConfirmId(j.id)}>🗑 Löschen</button>
                  )}
                </div>
              </div>

              {j.status === "downloading" && (
                <div className="progress" role="progressbar"
                     aria-valuemin={0} aria-valuemax={100}
                     aria-valuenow={Math.round(j.progress || 0)}
                     aria-label={`Fortschritt: ${j.title}`}>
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
}
