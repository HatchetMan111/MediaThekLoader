import React, { useEffect, useState, useMemo } from "react";
import { api } from "./api.js";

function fmtRuntime(min) {
  if (!min) return "";
  const h = Math.floor(min / 60);
  const m = min % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function fmtVotes(n) {
  if (!n) return "";
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}k`;
  return `${n}`;
}

function expiryBadge(days) {
  if (days === null || days === undefined) return null;
  if (days < 0) return { cls: "gone", text: "abgelaufen" };
  if (days <= 7) return { cls: "soon", text: `⏰ nur noch ${days} Tage` };
  if (days <= 14) return { cls: "warn", text: `⏰ ${days} Tage` };
  return null;
}

const SORTS = [
  ["new", "Neueste"],
  ["rating", "Beste Bewertung"],
  ["expiring", "Bald ablaufend"],
  ["runtime", "Kürzeste Laufzeit"],
];

// ── Top Aktuell ──────────────────────────────────────────────────────────────
// Kuratierte Filme von mediathekkino.de. Klick auf ein Poster öffnet die
// Detailseite mit allen Angeboten (Sender/Sprachspuren) zum Download.
export function TopList({ onCreated }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);

  // Filter-Zustand
  const [query, setQuery] = useState("");
  const [genre, setGenre] = useState("");       // "" = alle
  const [channel, setChannel] = useState("");   // "" = alle
  const [minRating, setMinRating] = useState(0); // IMDb >= Wert
  const [fskMax, setFskMax] = useState(18);      // FSK <= Wert
  const [onlySoon, setOnlySoon] = useState(false);
  const [sort, setSort] = useState("new");
  const [limit, setLimit] = useState(30); // schrittweis laden (Infinite Scroll)
  const sentinelRef = React.useRef(null);

  // Detailseite
  const [selected, setSelected] = useState(null); // item
  const [addingKey, setAddingKey] = useState(null);
  const [addedKeys, setAddedKeys] = useState({});

  useEffect(() => {
    let alive = true;
    (async () => {
      setLoading(true);
      setErr(null);
      try {
        const r = await api.getTop("new", 500);
        if (alive) setItems(r.items || []);
      } catch (e) {
        if (alive) setErr(e.message);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, []);

  // Verfügbare Filter-Werte aus den Daten ableiten
  const genres = useMemo(() => {
    const counts = {};
    items.forEach((it) => (it.genres || []).forEach((g) => { counts[g] = (counts[g] || 0) + 1; }));
    return Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([g]) => g);
  }, [items]);

  const channels = useMemo(() => {
    const set = new Set();
    items.forEach((it) => (it.offers || []).forEach((o) => o.channel && set.add(o.channel)));
    return [...set].sort();
  }, [items]);

  const filtered = useMemo(() => {
    let out = items.filter((it) => {
      if (query) {
        const q = query.toLowerCase();
        const hay = `${it.title} ${it.original_title || ""} ${(it.genres || []).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (genre && !(it.genres || []).includes(genre)) return false;
      if (channel && !(it.offers || []).some((o) => o.channel === channel)) return false;
      if (minRating && (it.imdb_rating || 0) < minRating) return false;
      if (it.fsk != null && it.fsk > fskMax) return false;
      if (onlySoon && !(it.days_left !== null && it.days_left !== undefined && it.days_left <= 14)) return false;
      return true;
    });
    // Sortierung clientseitig (Datenmenge klein)
    out = [...out];
    if (sort === "rating") out.sort((a, b) => (b.imdb_rating || 0) - (a.imdb_rating || 0));
    else if (sort === "expiring") out.sort((a, b) => (a.days_left ?? 9999) - (b.days_left ?? 9999));
    else if (sort === "runtime") out.sort((a, b) => (a.runtime || 999) - (b.runtime || 999));
    else out.sort((a, b) => (b.first_seen || 0) - (a.first_seen || 0));
    return out;
  }, [items, query, genre, channel, minRating, fskMax, onlySoon, sort]);

  const visible = filtered.slice(0, limit);
  const hasMore = filtered.length > limit;
  const loadMore = () => setLimit((l) => l + 30);
  // Bei Filter-/Sortwechsel von vorn laden
  useEffect(() => { setLimit(30); }, [query, genre, channel, minRating, fskMax, onlySoon, sort]);

  // Auto-Load beim Scrollen (Sentinel am Listenende); Button als Fallback,
  // falls IntersectionObserver in der Webview nicht feuert.
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore) return;
    const io = new IntersectionObserver(
      (es) => { if (es.some((e) => e.isIntersecting)) loadMore(); },
      { rootMargin: "600px" }
    );
    io.observe(el);
    return () => io.disconnect();
  }, [hasMore, visible.length]);

  async function addOffer(it, offer, video, key) {
    setAddingKey(key);
    try {
      const title = `${it.title}${it.year ? ` (${it.year})` : ""}${video?.label && video.label !== "Deutsch" ? ` · ${video.label}` : ""}`;
      await api.addJobs({
        urls: [{
          url: video?.url || offer.url,
          title,
          channel: offer.channel,
          duration: it.runtime ? it.runtime * 60 : undefined,
          source: "top",
        }],
      });
      setAddedKeys((a) => ({ ...a, [key]: true }));
      onCreated?.();
    } catch (e) {
      setErr(e.message);
    } finally {
      setAddingKey(null);
    }
  }

  async function addAbo(it) {
    try {
      await api.addWatch(it.title);
      onCreated?.();
    } catch (e) {
      setErr(e.message);
    }
  }

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Top Aktuell ({filtered.length})</h2>
      </div>
      <p className="muted small">
        Sehenswerte Spielfilme aus ARD, ZDF, ARTE &amp; Co. — kuratiert von
        mediathekkino.de. Poster anklicken für Details &amp; alle Angebote.
      </p>

      {/* ── Filterleiste ── */}
      <div className="filtersbar">
        <input type="text" placeholder="🔍 Titel oder Genre suchen …"
               value={query} onChange={(e) => { setQuery(e.target.value) }} />
        <select value={channel} onChange={(e) => { setChannel(e.target.value) }}>
          <option value="">Alle Sender</option>
          {channels.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={minRating} onChange={(e) => { setMinRating(Number(e.target.value)) }}>
          <option value={0}>Alle Bewertungen</option>
          <option value={6}>IMDb ≥ 6,0</option>
          <option value={7}>IMDb ≥ 7,0</option>
          <option value={7.5}>IMDb ≥ 7,5</option>
          <option value={8}>IMDb ≥ 8,0</option>
        </select>
        <select value={fskMax} onChange={(e) => { setFskMax(Number(e.target.value)) }}>
          <option value={18}>FSK egal</option>
          <option value={0}>FSK 0</option>
          <option value={6}>max FSK 6</option>
          <option value={12}>max FSK 12</option>
          <option value={16}>max FSK 16</option>
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value)}>
          {SORTS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <label className="soonToggle">
          <input type="checkbox" checked={onlySoon}
                 onChange={(e) => { setOnlySoon(e.target.checked) }} />
          Nur bald ablaufend (≤14 Tage)
        </label>
      </div>

      <div className="genrochips">
        <button className={genre === "" ? "chip active" : "chip"}
                onClick={() => { setGenre("") }}>Alle Genres</button>
        {genres.slice(0, 14).map((g) => (
          <button key={g} className={genre === g ? "chip active" : "chip"}
                  onClick={() => { setGenre(genre === g ? "" : g) }}>{g}</button>
        ))}
      </div>

      {err && <p className="warn">{err}</p>}
      {loading && <p className="muted">Lade aktuelle Filme …</p>}
      {!loading && filtered.length === 0 && (
        <p className="muted">Keine Filme für diese Filter. Bitte Filter anpassen.</p>
      )}

      <div className="topgrid">
        {visible.map((it, i) => {
          const offer = it.offers?.[0];
          const exp = expiryBadge(it.days_left);
          return (
            <div className="topcard clickable" key={it.tmdb_id || i} onClick={() => setSelected(it)}>
              <div className="posterWrap">
                {it.poster_url ? (
                  <img src={it.poster_url} alt="" loading="lazy" />
                ) : (
                  <div className="noimg">🎬</div>
                )}
              </div>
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
                  {exp && <span className={`tag exp ${exp.cls}`}>{exp.text}</span>}
                </span>
                <span className="toverview">{it.overview}</span>
                <span className="tactions" onClick={(e) => e.stopPropagation()}>
                  <button className="btn tiny primary"
                          disabled={!offer?.url}
                          onClick={() => addOffer(it, offer, null, `c${it.tmdb_id || i}`)}>
                    {addedKeys[`c${it.tmdb_id || i}`] ? "✓ In Queue" : "⭳ Laden"}
                  </button>
                  <span className="detailhint">Details ›</span>
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div ref={sentinelRef} style={{ height: 1 }} />
      {hasMore && (
        <button className="btn" onClick={loadMore}>
          Mehr laden ({visible.length} von {filtered.length})
        </button>
      )}
      {!hasMore && filtered.length > 0 && (
        <p className="muted small">Alle {filtered.length} Filme geladen.</p>
      )}

      {selected && (
        <FilmDetail
          film={selected}
          onClose={() => setSelected(null)}
          onAdd={addOffer}
          onAbo={addAbo}
          addingKey={addingKey}
          addedKeys={addedKeys}
        />
      )}
    </div>
  );
}

// ── Detailseite (Modal) ──────────────────────────────────────────────────────
function FilmDetail({ film, onClose, onAdd, onAbo, addingKey, addedKeys }) {
  const exp = expiryBadge(film.days_left);
  return (
    <div className="modalOverlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <button className="modalClose" onClick={onClose}>×</button>

        {film.backdrop_url && <img className="backdrop" src={film.backdrop_url} alt="" />}

        <div className="detailHead">
          {film.poster_url && <img className="detailPoster" src={film.poster_url} alt="" />}
          <div className="detailTitle">
            <h3>{film.title}{film.year ? ` (${film.year})` : ""}</h3>
            {film.original_title && film.original_title !== film.title && (
              <p className="muted small">Original: {film.original_title}</p>
            )}
            {film.tagline && <p className="tagline">„{film.tagline}“</p>}
            <div className="tags detailTags">
              {(film.genres || []).map((g) => <span key={g} className="tag">{g}</span>)}
              {film.runtime ? <span className="tag">{fmtRuntime(film.runtime)}</span> : null}
              {film.fsk != null && <span className="tag">FSK {film.fsk}</span>}
              {(film.countries || []).map((c) => <span key={c} className="tag ctry">{c}</span>)}
              {exp && <span className={`tag exp ${exp.cls}`}>{exp.text}</span>}
            </div>
            <div className="ratings">
              {film.imdb_rating && <span className="rating imdb">IMDb <b>{String(film.imdb_rating).replace(".", ",")}</b> <small>({fmtVotes(film.imdb_votes)})</small></span>}
              {film.tmdb_rating && <span className="rating tmdb">TMDB <b>{String(film.tmdb_rating).replace(".", ",")}</b> <small>({fmtVotes(film.tmdb_votes)})</small></span>}
              {film.rt && <span className="rating rt">RT <b>{film.rt}%</b></span>}
              {film.mc && <span className="rating mc">Metascore <b>{film.mc}</b></span>}
            </div>
          </div>
        </div>

        {film.overview && <p className="overview">{film.overview}</p>}

        <h4>Verfügbare Angebote</h4>
        <div className="offers">
          {(film.offers || []).map((offer, oi) => (
            <div className="offer" key={oi}>
              <div className="offerHead">
                <span className="ochannel">{offer.channel || "Mediathek"}</span>
                {offer.variants?.length > 0 && (
                  <span className="tag ut">{offer.variants.join("/")}</span>
                )}
                {offer.days_left !== null && offer.days_left !== undefined && (
                  <span className={`tag exp ${offer.days_left <= 7 ? "soon" : offer.days_left <= 14 ? "warn" : ""}`}>
                    bis {offer.until ? offer.until.split("-").reverse().join(".") : ""} ({offer.days_left} Tage)
                  </span>
                )}
              </div>
              <div className="offerBtns">
                {(offer.videos || [{ url: offer.url, label: offer.label }]).map((v, vi) => {
                  const key = `${film.tmdb_id}-${oi}-${vi}`;
                  return (
                    <button key={vi} className="btn primary"
                            disabled={addingKey === key}
                            onClick={() => onAdd(film, offer, v, key)}>
                      {addingKey === key ? "…" : addedKeys[key] ? "✓ In Queue" : `⭳ ${v.label} laden`}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>

        <div className="detailFoot">
          <button className="btn" onClick={() => onAbo(film)}>＋ Als Abo speichern</button>
          <span className="muted small">Abo = neue Folgen dieses Titels automatisch laden</span>
        </div>
      </div>
    </div>
  );
}