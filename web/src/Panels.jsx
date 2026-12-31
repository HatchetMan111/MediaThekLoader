import React, { useState } from "react";
import { api } from "./api.js";
import { fmtBytes, fmtDuration } from "./format.js";

// ── Suche ──────────────────────────────────────────────────────────────────
export function SearchPanel({ onCreated }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null); // {ok, results, error, query}
  const [selected, setSelected] = useState({}); // index -> true
  const [adding, setAdding] = useState(false);
  const [addingOne, setAddingOne] = useState(null); // key "i-qi" des aktiven Chips
  const [addedKeys, setAddedKeys] = useState({});
  const [actionErr, setActionErr] = useState(null);

  async function runSearch(e) {
    e?.preventDefault();
    if (!q.trim() || busy) return;
    setBusy(true);
    setSelected({});
    setAddedKeys({});
    setActionErr(null);
    try {
      const r = await api.search(q.trim());
      setResult(r);
    } catch (e) {
      setResult({ ok: false, results: [], error: e.message });
    } finally {
      setBusy(false);
    }
  }

  function toggle(i) {
    setSelected((s) => ({ ...s, [i]: !s[i] }));
  }

  async function addSelected() {
    const items = (result?.results || []).filter((_, i) => selected[i]);
    if (items.length === 0) return;
    setAdding(true);
    setActionErr(null);
    try {
      const urls = items.map((it) => {
        const best = it.qualities?.[0]; // beste verfügbare Qualität
        return {
          url: best?.url || it.url,
          title: best?.label ? `${it.title} · ${best.label}` : it.title,
          channel: it.channel,
          duration: it.duration,
          source: "search",
          playlist: (best?.url || it.url || "").includes("list=") || (best?.url || it.url || "").includes("/playlist"),
        };
      });
      const res = await api.addJobs({ urls });
      onCreated?.(res);
      setSelected({});
    } catch (e) {
      setActionErr(e.message);
    } finally {
      setAdding(false);
    }
  }

  const results = result?.results || [];
  const selCount = Object.values(selected).filter(Boolean).length;

  return (
    <div className="panel">
      <h2>Mediathek durchsuchen</h2>
      <form className="searchform" onSubmit={runSearch}>
        <label className="field-label" htmlFor="search-q">Suchbegriff</label>
        <div className="searchrow">
          <input
            id="search-q"
            type="search"
            value={q}
            placeholder="z. B. Tatort, Terra X, James Bond …"
            onChange={(e) => setQ(e.target.value)}
          />
          <button className="btn" disabled={busy || !q.trim()}>
            {busy ? "Suche …" : "Suchen"}
          </button>
        </div>
      </form>

      {busy && <p className="muted small" aria-live="polite">Durchsuche die Mediathek …</p>}

      {result && !result.ok && (
        <div className="warnbox" role="alert">
          <p>
            Suche gerade nicht verfügbar: {result.error}. Du kannst rechts eine
            direkte URL einfügen – das funktioniert unabhängig.
          </p>
          <button type="button" className="btn tiny" onClick={runSearch}>Erneut suchen</button>
        </div>
      )}
      {actionErr && <p className="warn" role="alert">Hinzufügen fehlgeschlagen: {actionErr}</p>}

      {result?.ok && results.length === 0 && (
        <p className="muted">Keine Treffer für „{result.query}“.</p>
      )}

      {results.length > 0 && (
        <>
          <div className="resultbar">
            <span>{results.length} Treffer</span>
            <button type="button" className="btn primary" disabled={adding || selCount === 0}
                    onClick={addSelected}>
              {adding ? "Füge hinzu …" : `Auswahl laden (${selCount})`}
            </button>
          </div>
          <p className="muted small">
            ★ = höchste Qualität (wird standardmäßig geladen). Die anderen Chips
            sind geringere Auflösungen zum Umschalten.
          </p>
          <ul className="results">
            {results.map((r, i) => (
              <li key={i} className={selected[i] ? "sel" : ""}>
                <label className="result-check" title="Auswählen">
                  <input type="checkbox" checked={!!selected[i]}
                         aria-label={`${r.title} auswählen`}
                         onChange={() => toggle(i)} />
                </label>
                <div className="meta">
                  <span className="title" title={r.title}>{r.title}</span>
                  <span className="tags">
                    {r.channel && <span className="tag">{r.channel}</span>}
                    {r.duration ? <span className="tag">{fmtDuration(r.duration)}</span> : null}
                    {r.subtitle && <span className="tag ut">UT</span>}
                  </span>
                  {r.qualities?.length > 0 && (
                    <span className="quals">
                      {r.qualities.map((qual, qi) => {
                        const key = `${i}-${qi}`;
                        const isAdded = !!addedKeys[key];
                        const isBusy = addingOne === key;
                        return (
                          <button key={qi} type="button"
                                  className={qi === 0 ? "qual best" : "qual"}
                                  disabled={isBusy || isAdded}
                                  title={isAdded ? "Bereits in der Warteschlange"
                                    : qi === 0 ? "Höchste Qualität (Standard) laden"
                                      : "Diese (niedrigere) Qualität laden"}
                                  aria-label={isAdded ? `${qual.label} bereits hinzugefügt` : `${qual.label} laden`}
                                  onClick={() => addOne(r, qual, key)}>
                            {isBusy ? "…" : isAdded ? "✓" : qual.label}
                            {qi === 0 && !isAdded && !isBusy && <span className="qbest">★</span>}
                            {qual.size ? <span className="qsize">{fmtBytes(qual.size)}</span> : null}
                          </button>
                        );
                      })}
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );

  async function addOne(r, qual, key) {
    // Ohne explizite Qualität: beste verfügbare (qualities[0]) laden.
    const best = qual || r.qualities?.[0];
    const url = best?.url || r.url;
    const title = best?.label ? `${r.title} · ${best.label}` : r.title;
    setAddingOne(key);
    setActionErr(null);
    try {
      const res = await api.addJobs({ urls: [{
        url, title, channel: r.channel, duration: r.duration, source: "search",
        playlist: (url || "").includes("list=") || (url || "").includes("/playlist"),
      }] });
      setAddedKeys((a) => ({ ...a, [key]: true }));
      onCreated?.(res);
    } catch (e) {
      setActionErr(e.message);
    } finally {
      setAddingOne(null);
    }
  }
}

// ── URL einfügen ───────────────────────────────────────────────────────────
export function LinkPanel({ onCreated }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  async function add(e) {
    e?.preventDefault();
    if (busy) return;
    const tokens = text.split(/\s+/).map((u) => u.trim()).filter(Boolean);
    const urls = tokens.filter((u) => /^https?:\/\//i.test(u));
    if (urls.length === 0) {
      setErr("Bitte eine oder mehrere http(s)-URLs einfügen.");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const res = await api.addJobs({
        urls: urls.map((u) => ({
          url: u,
          source: "link",
          playlist: u.includes("list=") || u.includes("/playlist"),
        })),
      });
      setText("");
      onCreated?.(res);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <h2>URL(s) einfügen</h2>
      <p className="muted small">
        Direkte Video-Links (enden auf <code>.mp4</code> oder <code>.m3u8</code>)
        aus MediathekViewWeb oder den ÖR-Mediatheken. Ein Link pro Zeile.
      </p>
      <form onSubmit={add} className="linkform">
        <label className="field-label" htmlFor="link-urls">Video-URLs (eine pro Zeile)</label>
        <textarea
          id="link-urls"
          value={text}
          rows={3}
          placeholder="https://…/video.mp4&#10;https://…/stream.m3u8"
          onChange={(e) => setText(e.target.value)}
        />
        {err && <p className="warn" role="alert">{err}</p>}
        <button className="btn primary" disabled={busy || !text.trim()}>
          {busy ? "Füge hinzu …" : "Zur Warteschlange"}
        </button>
      </form>

      <details className="help">
        <summary>Wo finde ich solche Links?</summary>
        <ul>
          <li>
            <b>MediathekViewWeb</b> (mediathekviewweb.de): suchen → bei einem
            Treffer den <b>Film-Link</b> kopieren (Rechtsklick auf den
            Download-/Link-Eintrag → „Link kopieren“).
          </li>
          <li>
            <b>ARD Mediathek</b> / <b>ZDF</b> / <b>Arte</b> / <b>3sat</b>:
            Video abspielen → Rechtsklick ins Video → „Video-URL kopieren“
            (bzw. aus den Entwickler-Tools die <code>.m3u8</code>-Datei).
          </li>
          <li>
            <b>YouTube</b> &amp; andere Seiten: die <b>Seiten-URL</b> des Videos
            genügt – yt-dlp erkennt die direkte Mediendatei selbst.
          </li>
          <li>
            <b>YouTube-Playlist / Serie:</b> die <b>Playlist-URL</b> einfügen
            (sie enthält <code>list=…</code>). Die App lädt dann
            <b>alle Videos der Liste</b> in einen Ordner; über
            „Playlist (ZIP)“ bekommst du alles als eine Datei auf den PC.
          </li>
        </ul>
        <p className="muted">
          Tipp: Für die Mediathek am einfachsten die <b>Suche links</b> nutzen –
          dort liefert jeder Treffer die passenden Links samt Qualität.
        </p>
      </details>
    </div>
  );
}
