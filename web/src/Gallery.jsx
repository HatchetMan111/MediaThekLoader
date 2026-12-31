import React, { useState, useMemo, useEffect, useRef } from "react";
import { api } from "./api.js";
import { fmtBytes } from "./format.js";

const PAGE_SIZE = 24;

// ── Vorschauliste: Poster-Galerie der fertigen Downloads ─────────────────────
export function Gallery({ jobs, loading, onChanged }) {
  const done = useMemo(() => jobs.filter((j) => j.status === "done"), [jobs]);
  const [page, setPage] = useState(0);
  const [err, setErr] = useState(null);
  const [confirmId, setConfirmId] = useState(null);
  const [busyId, setBusyId] = useState(null);

  // Seite zurücksetzen, wenn sich die Anzahl ändert (z. B. nach Löschen)
  const prevCountRef = useRef(done.length);
  useEffect(() => {
    if (done.length !== prevCountRef.current) {
      setPage(0);
      prevCountRef.current = done.length;
    }
  }, [done.length]);

  const visible = useMemo(() => {
    const start = page * PAGE_SIZE;
    return done.slice(start, start + PAGE_SIZE);
  }, [done, page]);

  const hasMore = (page + 1) * PAGE_SIZE < done.length;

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

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Vorschauliste ({done.length})</h2>
      </div>
      {err && <p className="warn" role="alert">{err}</p>}
      {loading && done.length === 0 && (
        <div className="loading-block" aria-label="Lade Vorschauliste">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}
      {!loading && done.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Noch keine fertigen Downloads</p>
          <p className="muted">Starte im Tab „Downloads“ einen Download – fertige Titel erscheinen hier mit Poster.</p>
        </div>
      )}
      <div className="gallery">
        {visible.map((j) => (
          <div className="card" key={j.id}>
            {j.poster_path ? (
              <img src={api.posterUrl(j.id)} alt="" loading="lazy" />
            ) : (
              <div className="noimg" aria-hidden="true">🎬</div>
            )}
            <div className="cardbody">
              <span className="ctitle" title={j.title}>{j.title}</span>
              <span className="cmeta">
                {j.year ? `${j.year} · ` : ""}{fmtBytes(j.size_bytes)}
              </span>
              <div className="cactions">
                <a className="btn tiny" href={api.fileUrl(j.id)} download aria-label={`${j.title} herunterladen`}>
                  Herunterladen
                </a>
                {confirmId === j.id ? (
                  <span className="confirm-row" role="group" aria-label="Löschen bestätigen">
                    <button type="button" className="btn tiny danger"
                            disabled={busyId === j.id}
                            onClick={() => remove(j.id)}>
                      {busyId === j.id ? "…" : "Ja, löschen"}
                    </button>
                    <button type="button" className="btn tiny"
                            onClick={() => setConfirmId(null)}>Nein</button>
                  </span>
                ) : (
                  <button type="button" className="btn tiny danger"
                          aria-label={`${j.title} löschen`}
                          title="Datei und Eintrag löschen"
                          onClick={() => setConfirmId(j.id)}>🗑</button>
                )}
              </div>
              {confirmId === j.id && (
                <span className="confirm-hint">Datei und Eintrag werden von der Platte gelöscht.</span>
              )}
            </div>
          </div>
        ))}
      </div>
      {hasMore && (
        <button type="button" className="btn" onClick={() => setPage((p) => p + 1)}>
          Mehr laden ({done.length - (page + 1) * PAGE_SIZE} weitere)
        </button>
      )}
    </div>
  );
}
