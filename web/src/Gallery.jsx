import React from "react";
import { api } from "./api.js";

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
        {done.map((j) => (
          <div className="card" key={j.id}>
            {j.poster_path ? (
              <img src={api.posterUrl(j.id)} alt="" loading="lazy" />
            ) : (
              <div className="noimg">🎬</div>
            )}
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