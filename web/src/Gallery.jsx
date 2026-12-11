import React, { useState, useMemo } from "react";
import { api } from "./api.js";

const PAGE_SIZE = 24;

function fmtBytes(b) {
  if (!b) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0, v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
}

// ── Top-Vorschauliste: Poster-Galerie der fertigen Downloads ─────────────────
export function Gallery({ jobs, loading, onChanged }) {
  const done = jobs.filter((j) => j.status === "done");
  const [page, setPage] = useState(0);

  // Seite zurücksetzen, wenn sich die Anzahl ändert (z. B. nach Löschen)
  const prevCountRef = React.useRef(done.length);
  React.useEffect(() => {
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

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Vorschauliste ({done.length})</h2>
      </div>
      {loading && <p className="muted">Lade …</p>}
      {!loading && done.length === 0 && (
        <p className="muted">Noch keine fertigen Downloads. Starte einen Download.</p>
      )}
      <div className="gallery">
        {visible.map((j) => (
          <div className="card" key={j.id}>
            <div className="posterWrap">
              {j.poster_path ? (
                <img src={api.posterUrl(j.id)} alt="" loading="lazy" />
              ) : (
                <div className="noimg">🎬</div>
              )}
            </div>
            <div className="cardbody">
              <span className="ctitle" title={j.title}>{j.title}</span>
              <span className="cmeta">
                {j.year ? `${j.year} · ` : ""}{fmtBytes(j.size_bytes)}
              </span>
              <div className="cactions">
                <a className="btn tiny" href={api.fileUrl(j.id)} download>Herunterladen</a>
                <button className="btn tiny danger" onClick={() => remove(j.id)}>🗑</button>
              </div>
            </div>
          </div>
        ))}
      </div>
      {hasMore && (
        <button className="btn" onClick={() => setPage(p => p + 1)}>
          Mehr laden ({done.length - (page + 1) * PAGE_SIZE} weitere)
        </button>
      )}
    </div>
  );

  async function remove(id) {
    try {
      await api.deleteJob(id);
      onChanged();
    } catch {
      /* ignorieren */
    }
  }
}