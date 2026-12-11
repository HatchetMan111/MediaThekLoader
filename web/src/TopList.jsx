import React, { useEffect, useState, useMemo } from "react";
import { api } from "./api.js";

function fmtRuntime(min) {
  if (!min) return "";
  const h = Math.floor(min / 60);
  const m = min % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function expiryBadge(days) {
  if (days === null || days === undefined) return null;
  if (days < 0) return { cls: "gone", text: "abgelaufen" };
  if (days <= 7) return { cls: "soon", text: `nur noch ${days} Tage` };
  if (days <= 14) return { cls: "warn", text: `${days} Tage` };
  return null;
}

// ── Top Aktuell ──────────────────────────────────────────────────────────────
// Kuratierte Filme von mediathekkino.de (mit Bewertungen + direkten Links).
export function TopList({ onCreated }) {
  const [sort, setSort] = useState("new");
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [adding, setAdding] = useState(null); // key des Lade-Buttons
  const [added, setAdded] = useState({}); // key -> true (gerade hinzugefügt)
  const [showAll, setShowAll] = useState(false);

  async function load(s) {
    setLoading(true);
    setErr(null);
    try {
      const r = await api.getTop(s, 300);
      setItems(r.items || []);
    } catch (e) {
      setErr(e.message);
      setItems([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(sort); }, [sort]);

  // "Neu" sortiert nach first_seen desc (bereits serverseitig). Clientseitig
  // nur für die Anzeige begrenzen (erste 60, "Mehr" zeigt Rest).
  const visible = useMemo(
    () => (showAll ? items : items.slice(0, 60)),
    [items, showAll]
  );

  async function addFilm(it, key) {
    const offer = it.offers?.[0];
    if (!offer?.url) return;
    setAdding(key);
    try {
      const title = `${it.title}${it.year ? ` (${it.year})` : ""}`;
      await api.addJobs({
        urls: [{
          url: offer.url,
          title,
          channel: offer.channel,
          duration: it.runtime ? it.runtime * 60 : undefined,
          source: "top",
        }],
      });
      setAdded((a) => ({ ...a, [key]: true }));
      onCreated?.();
    } catch (e) {
      setErr(e.message);
    } finally {
      setAdding(null);
    }
  }

  async function addAbo(it) {
    try {
      await api.addWatch(it.title);
      setErr(null);
      onCreated?.();
    } catch (e) {
      setErr(e.message);
    }
  }

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Top Aktuell ({items.length})</h2>
        <div className="filters">
          {[
            ["new", "Neueste"],
            ["rating", "Beste Bewertung"],
            ["expiring", "Bald ablaufend"],
          ].map(([k, label]) => (
            <button key={k} className={sort === k ? "chip active" : "chip"}
                    onClick={() => setSort(k)}>{label}</button>
          ))}
        </div>
      </div>
      <p className="muted small">
        Sehenswerte Spielfilme aus ARD, ZDF, ARTE &amp; Co. — kuratiert von
        mediathekkino.de, mit direkten Download-Links. Quelle: mediathekkino.de
      </p>

      {err && <p className="warn">{err}</p>}
      {loading && <p className="muted">Lade aktuelle Filme …</p>}
      {!loading && items.length === 0 && !err && (
        <p className="muted">Keine Filme verfügbar. Bitte später erneut versuchen.</p>
      )}

      <div className="topgrid">
        {visible.map((it, i) => {
          const offer = it.offers?.[0];
          const exp = expiryBadge(it.days_left);
          const key = `${it.tmdb_id || i}`;
          return (
            <div className="topcard" key={key}>
              {it.poster_url ? (
                <img src={it.poster_url} alt="" loading="lazy" />
              ) : (
                <div className="noimg">🎬</div>
              )}
              <div className="topbody">
                <span className="ttitle" title={it.title}>
                  {it.title}{it.year ? ` (${it.year})` : ""}
                </span>
                <span className="tmeta">
                  {it.genres?.slice(0, 2).join(" · ")}
                  {it.runtime ? ` · ${fmtRuntime(it.runtime)}` : ""}
                </span>
                <span className="tags">
                  {offer?.channel && <span className="tag">{offer.channel}</span>}
                  {it.imdb_rating ? (
                    <span className="tag rate">IMDb {String(it.imdb_rating).replace(".", ",")}</span>
                  ) : null}
                  {it.tmdb_rating ? (
                    <span className="tag rate t">TMDB {String(it.tmdb_rating).replace(".", ",")}</span>
                  ) : null}
                  {offer?.variants?.length ? (
                    <span className="tag ut">{offer.variants.join("/")}</span>
                  ) : null}
                  {exp && <span className={`tag exp ${exp.cls}`}>⏰ {exp.text}</span>}
                </span>
                <span className="toverview">{it.overview}</span>
                <span className="tactions">
                  <button className="btn tiny primary"
                          disabled={adding === key || !offer?.url}
                          onClick={() => addFilm(it, key)}>
                    {adding === key ? "…" : added[key] ? "✓ In Queue" : "⭳ Laden"}
                  </button>
                  <button className="btn tiny ghost" title="Als Abo speichern (neue Folgen automatisch)"
                          onClick={() => addAbo(it)}>＋ Abo</button>
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {!showAll && items.length > 60 && (
        <button className="btn" onClick={() => setShowAll(true)}>
          Alle {items.length} Filme anzeigen
        </button>
      )}
    </div>
  );
}