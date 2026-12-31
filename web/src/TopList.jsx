import React, { useEffect, useRef, useState, useMemo } from "react";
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
  if (days === 0) return { cls: "soon", text: "⏰ läuft heute ab" };
  if (days === 1) return { cls: "soon", text: "⏰ nur noch 1 Tag" };
  if (days <= 7) return { cls: "soon", text: `⏰ nur noch ${days} Tage` };
  if (days <= 14) return { cls: "warn", text: `⏰ ${days} Tage` };
  return null;
}

function untilText(offer) {
  if (offer.days_left === null || offer.days_left === undefined) return "";
  const dayWord = offer.days_left === 1 ? "Tag" : "Tagen";
  const until = offer.until ? ` bis ${offer.until.split("-").reverse().join(".")}` : "";
  if (offer.days_left === 0) return `läuft heute ab${until}`;
  return `${until.trim()} (${offer.days_left} ${dayWord})`;
}

const SORTS = [
  ["new", "Neueste"],
  ["rating", "Beste Bewertung"],
  ["expiring", "Bald ablaufend"],
  ["runtime", "Kürzeste Laufzeit"],
];

// ── Top Aktuell ──────────────────────────────────────────────────────────────
// Kuratierte Filme von mediathekkino.de. Klick auf Poster oder Details öffnet
// die Detailansicht mit allen Angeboten (Sender/Sprachspuren) zum Download.
export function TopList({ onCreated }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState(null);
  const [actionErr, setActionErr] = useState(null);
  const [actionMsg, setActionMsg] = useState(null);

  // Filter-Zustand
  const [query, setQuery] = useState("");
  const [genre, setGenre] = useState("");       // "" = alle
  const [channel, setChannel] = useState("");   // "" = alle
  const [minRating, setMinRating] = useState(0); // IMDb >= Wert
  const [fskMax, setFskMax] = useState(18);      // FSK <= Wert
  const [onlySoon, setOnlySoon] = useState(false);
  const [sort, setSort] = useState("new");
  const [limit, setLimit] = useState(30); // schrittweis laden (Infinite Scroll)
  const sentinelRef = useRef(null);

  // Detailansicht
  const [selected, setSelected] = useState(null); // item
  const [addingKey, setAddingKey] = useState(null);
  const [addedKeys, setAddedKeys] = useState({});
  const [aboAdded, setAboAdded] = useState({});

  async function load(force = false) {
    setLoading(true);
    setLoadErr(null);
    try {
      const r = await api.getTop("new", 500, force);
      setItems(r.items || []);
    } catch (e) {
      setLoadErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(false); }, []);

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
    const q = query.trim().toLowerCase();
    let out = items.filter((it) => {
      if (q) {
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

  // Auto-Load beim Scrollen (Sentinel am Listenende); Button als Fallback.
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore) return undefined;
    const io = new IntersectionObserver(
      (es) => { if (es.some((e) => e.isIntersecting)) setLimit((l) => l + 30); },
      { rootMargin: "600px" }
    );
    io.observe(el);
    return () => io.disconnect();
  }, [hasMore, visible.length]);

  const resetFilters = () => {
    setQuery(""); setGenre(""); setChannel(""); setMinRating(0);
    setFskMax(18); setOnlySoon(false); setSort("new");
  };

  async function addOffer(it, offer, video, key) {
    if (addingKey || addedKeys[key]) return;
    setAddingKey(key);
    setActionErr(null);
    setActionMsg(null);
    try {
      const title = `${it.title}${it.year ? ` (${it.year})` : ""}${video?.label && video.label !== "Deutsch" ? ` · ${video.label}` : ""}`;
      const res = await api.addJobs({
        urls: [{
          url: video?.url || offer.url,
          title,
          channel: offer.channel,
          duration: it.runtime ? it.runtime * 60 : undefined,
          source: "top",
        }],
      });
      setAddedKeys((a) => ({ ...a, [key]: true }));
      onCreated?.(res);
    } catch (e) {
      setActionErr(e.message);
    } finally {
      setAddingKey(null);
    }
  }

  async function addAbo(it) {
    const key = it.tmdb_id || it.title;
    if (aboAdded[key]) return;
    setActionErr(null);
    setActionMsg(null);
    try {
      const res = await api.addWatch(it.title);
      setAboAdded((a) => ({ ...a, [key]: true }));
      setActionMsg(res?.existing
        ? `Abo für „${it.title}“ bestand bereits.`
        : `Abo für „${it.title}“ angelegt – neue Mediathek-Funde werden automatisch eingereiht.`);
    } catch (e) {
      setActionErr(e.message);
    }
  }

  return (
    <div className="panel fill">
      <div className="listhead">
        <h2>Top Aktuell ({filtered.length})</h2>
        <button type="button" className="btn tiny" disabled={loading} onClick={() => load(true)}>
          {loading ? "Lade …" : "Aktualisieren"}
        </button>
      </div>
      <p className="muted small">
        Sehenswerte Spielfilme aus ARD, ZDF, ARTE &amp; Co. — kuratiert von
        mediathekkino.de. Poster oder „Details“ anklicken für alle Angebote.
      </p>

      {/* ── Filterleiste ── */}
      <div className="filtersbar">
        <label className="filterField">
          <span className="fLabel">Suche</span>
          <input type="search" placeholder="Titel oder Genre …" value={query}
                 onChange={(e) => setQuery(e.target.value)} />
        </label>
        <select value={channel} aria-label="Sender filtern"
                onChange={(e) => setChannel(e.target.value)}>
          <option value="">Alle Sender</option>
          {channels.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={minRating} aria-label="Mindestbewertung"
                onChange={(e) => setMinRating(Number(e.target.value))}>
          <option value={0}>Alle Bewertungen</option>
          <option value={6}>IMDb ≥ 6,0</option>
          <option value={7}>IMDb ≥ 7,0</option>
          <option value={7.5}>IMDb ≥ 7,5</option>
          <option value={8}>IMDb ≥ 8,0</option>
        </select>
        <select value={fskMax} aria-label="Altersfreigabe"
                onChange={(e) => setFskMax(Number(e.target.value))}>
          <option value={18}>FSK egal</option>
          <option value={0}>FSK 0</option>
          <option value={6}>max FSK 6</option>
          <option value={12}>max FSK 12</option>
          <option value={16}>max FSK 16</option>
        </select>
        <select value={sort} aria-label="Sortierung"
                onChange={(e) => setSort(e.target.value)}>
          {SORTS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <label className="soonToggle">
          <input type="checkbox" checked={onlySoon}
                 onChange={(e) => setOnlySoon(e.target.checked)} />
          Nur bald ablaufend (≤14 Tage)
        </label>
      </div>

      <div className="genrochips" role="group" aria-label="Genre filtern">
        <button type="button" className={genre === "" ? "chip active" : "chip"}
                aria-pressed={genre === ""}
                onClick={() => setGenre("")}>Alle Genres</button>
        {genres.slice(0, 14).map((g) => (
          <button key={g} type="button"
                  className={genre === g ? "chip active" : "chip"}
                  aria-pressed={genre === g}
                  onClick={() => setGenre(genre === g ? "" : g)}>{g}</button>
        ))}
      </div>

      {actionErr && <p className="warn" role="alert">Aktion fehlgeschlagen: {actionErr}</p>}
      {actionMsg && <p className="okmsg" role="status">{actionMsg}</p>}

      {loading && items.length === 0 && (
        <div className="loading-block" aria-label="Lade Filme">
          <div className="skeleton" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}
      {loadErr && (
        <div className="warnbox" role="alert">
          <p>Top-Liste nicht ladbar: {loadErr}</p>
          <button type="button" className="btn tiny" onClick={() => load(true)}>Erneut versuchen</button>
        </div>
      )}
      {!loading && !loadErr && filtered.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Keine Filme für diese Filter</p>
          <p className="muted">Filter anpassen oder zurücksetzen.</p>
          <button type="button" className="btn tiny" onClick={resetFilters}>Filter zurücksetzen</button>
        </div>
      )}

      <div className="topgrid">
        {visible.map((it, i) => {
          const offer = it.offers?.[0];
          const exp = expiryBadge(it.days_left);
          const cardKey = `c${it.tmdb_id || i}`;
          const added = !!addedKeys[cardKey];
          return (
            <div className="topcard" key={it.tmdb_id || i}>
              <button type="button" className="posterBtn"
                      aria-label={`Details zu ${it.title}${it.year ? ` (${it.year})` : ""} öffnen`}
                      onClick={() => setSelected(it)}>
                {it.poster_url ? (
                  <img src={it.poster_url} alt="" loading="lazy" decoding="async"
                       referrerPolicy="no-referrer" />
                ) : (
                  <div className="noimg" aria-hidden="true">🎬</div>
                )}
              </button>
              <div className="topbody">
                <button type="button" className="ttitleBtn" onClick={() => setSelected(it)}>
                  <span className="ttitle" title={it.title}>
                    {it.title}{it.year ? ` (${it.year})` : ""}
                  </span>
                </button>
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
                <span className="tactions">
                  <button type="button" className="btn tiny primary"
                          disabled={!offer?.url || addingKey === cardKey || added}
                          aria-label={`${it.title} zur Warteschlange hinzufügen`}
                          onClick={() => addOffer(it, offer, null, cardKey)}>
                    {addingKey === cardKey ? "…" : added ? "✓ In Queue" : "⭳ Laden"}
                  </button>
                  <button type="button" className="btn tiny ghost detailsBtn"
                          onClick={() => setSelected(it)}>Details ›</button>
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div ref={sentinelRef} style={{ height: 1 }} />
      {hasMore && (
        <button type="button" className="btn" onClick={loadMore}>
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
          aboAdded={aboAdded}
          actionErr={actionErr}
          actionMsg={actionMsg}
        />
      )}
    </div>
  );
}

// ── Detailansicht (Modal) ────────────────────────────────────────────────────
function FilmDetail({ film, onClose, onAdd, onAbo, addingKey, addedKeys, aboAdded, actionErr, actionMsg }) {
  const exp = expiryBadge(film.days_left);
  const dialogRef = useRef(null);
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const filmKey = film.tmdb_id || film.title;

  useEffect(() => {
    const previous = document.activeElement;
    closeRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") {
        onCloseRef.current?.();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusable = dialogRef.current.querySelectorAll(
          'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (previous && typeof previous.focus === "function") previous.focus();
    };
  }, []);

  return (
    <div className="modalOverlay" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true"
           aria-labelledby="film-detail-title" ref={dialogRef}
           onClick={(e) => e.stopPropagation()}>
        <button type="button" className="modalClose" aria-label="Detailansicht schließen"
                ref={closeRef} onClick={onClose}>×</button>

        {film.backdrop_url && (
          <img className="backdrop" src={film.backdrop_url} alt="" loading="lazy"
               referrerPolicy="no-referrer" />
        )}

        <div className="detailHead">
          {film.poster_url && (
            <img className="detailPoster" src={film.poster_url} alt=""
                 referrerPolicy="no-referrer" />
          )}
          <div className="detailTitle">
            <h3 id="film-detail-title">{film.title}{film.year ? ` (${film.year})` : ""}</h3>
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
                    {untilText(offer)}
                  </span>
                )}
              </div>
              <div className="offerBtns">
                {(offer.videos || [{ url: offer.url, label: offer.label }]).map((v, vi) => {
                  const key = `${film.tmdb_id}-${oi}-${vi}`;
                  const added = !!addedKeys[key];
                  return (
                    <button key={vi} type="button" className="btn primary"
                            disabled={addingKey === key || added}
                            onClick={() => onAdd(film, offer, v, key)}>
                      {addingKey === key ? "…" : added ? "✓ In Queue" : `⭳ ${v.label} laden`}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>

        <div className="detailFoot">
          <button type="button" className="btn"
                  disabled={!!aboAdded[filmKey]}
                  onClick={() => onAbo(film)}>
            {aboAdded[filmKey] ? "✓ Abo angelegt" : "＋ Titel abonnieren"}
          </button>
          <span className="muted small">
            Abo = neue Mediathek-Funde mit diesem Titel automatisch einreihen.
          </span>
        </div>
        {actionMsg && <p className="okmsg detailMsg" role="status">{actionMsg}</p>}
        {actionErr && <p className="warn detailMsg" role="alert">{actionErr}</p>}
      </div>
    </div>
  );
}
