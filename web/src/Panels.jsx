import React, { useState } from "react";
import { api } from "./api.js";

// ── Suche ──────────────────────────────────────────────────────────────────
export function SearchPanel({ onCreated }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null); // {ok, results, error}
  const [selected, setSelected] = useState({}); // index -> true
  const [adding, setAdding] = useState(false);
  const [addingOne, setAddingOne] = useState(null); // key "i-qi" des aktiven Chips

  async function runSearch(e) {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setSelected({});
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
    const items = result.results.filter((_, i) => selected[i]);
    if (items.length === 0) return;
    setAdding(true);
    try {
      const urls = items.map((it) => {
        const q = it.qualities?.[0]; // beste verfügbare Qualität
        return {
          url: q?.url || it.url,
          title: q?.label ? `${it.title} · ${q.label}` : it.title,
          channel: it.channel,
          duration: it.duration,
          source: "search",
          playlist: (it.url || "").includes("list=") || (it.url || "").includes("/playlist"),
        };
      });
      await api.addJobs({ urls });
      onCreated();
      setSelected({});
    } catch (e) {
      setResult((r) => ({ ...r, error: e.message }));
    } finally {
      setAdding(false);
    }
  }

  const results = result?.results || [];
  const selCount = Object.values(selected).filter(Boolean).length;

  return (
    <div className="panel">
      <h2>Mediathek durchsuchen</h2>
      <form className="searchrow" onSubmit={runSearch}>
        <input
          type="text"
          value={q}
          placeholder="z. B. Tatort, Terra X, James Bond …"
          onChange={(e) => setQ(e.target.value)}
        />
        <button className="btn" disabled={busy || !q.trim()}>
          {busy ? "Suche …" : "Suchen"}
        </button>
      </form>

      {result && !result.ok && (
        <p className="warn">
          Suche gerade nicht verfügbar: {result.error}. Du kannst rechts eine
          direkte URL einfügen – das funktioniert unabhängig.
        </p>
      )}

      {result?.ok && results.length === 0 && (
        <p className="muted">Keine Treffer für „{result.query}“.</p>
      )}

      {results.length > 0 && (
        <>
          <div className="resultbar">
            <span>{results.length} Treffer</span>
            <button className="btn primary" disabled={adding || selCount === 0}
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
                <input type="checkbox" checked={!!selected[i]} onChange={() => toggle(i)} />
                <div className="meta">
                  <span className="title">{r.title}</span>
                  <span className="tags">
                    {r.channel && <span className="tag">{r.channel}</span>}
                    {r.duration ? <span className="tag">{fmtDur(r.duration)}</span> : null}
                    {r.subtitle && <span className="tag ut">UT</span>}
                  </span>
                  {r.qualities?.length > 0 && (
                    <span className="quals">
                      {r.qualities.map((q, qi) => (
                        <button key={qi}
                                className={qi === 0 ? "qual best" : "qual"}
                                disabled={addingOne === `${i}-${qi}`}
                                title={qi === 0 ? "Höchste Qualität (Standard) laden"
                                                : "Diese (niedrigere) Qualität laden"}
                                onClick={() => addOne(r, q, `${i}-${qi}`)}>
                          {addingOne === `${i}-${qi}` ? "…" : q.label}
                          {qi === 0 && addingOne !== `${i}-${qi}` && <span className="qbest">★</span>}
                          {q.size ? <span className="qsize">{fmtBytes(q.size)}</span> : null}
                        </button>
                      ))}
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
    const q = qual || r.qualities?.[0];
    const url = q?.url || r.url;
    const title = q && q.label ? `${r.title} · ${q.label}` : r.title;
    setAddingOne(key);
    try {
      await api.addJobs({ urls: [{
        url, title, channel: r.channel, duration: r.duration, source: "search",
        playlist: (url || "").includes("list=") || (url || "").includes("/playlist"),
      }] });
      onCreated();
    } catch (e) {
      setResult((prev) => ({ ...prev, error: e.message }));
    } finally {
      setAddingOne(null);
    }
  }
}

function fmtDur(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")} h`;
  return `${m} min`;
}

function fmtBytes(b) {
  if (!b) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0, v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
}

// ── URL einfügen ───────────────────────────────────────────────────────────
export function LinkPanel({ onCreated }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  async function add(e) {
    e?.preventDefault();
    const urls = text
      .split(/\s+/)
      .map((u) => u.trim())
      .filter((u) => /^https?:\/\//i.test(u));
    if (urls.length === 0) {
      setErr("Bitte eine oder mehrere http(s)-URLs einfügen.");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      await api.addJobs({
        urls: urls.map((u) => ({
          url: u,
          source: "link",
          playlist: u.includes("list=") || u.includes("/playlist"),
        })),
      });
      setText("");
      onCreated();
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
      <form onSubmit={add}>
        <textarea
          value={text}
          rows={3}
          placeholder="https://…/video.mp4&#10;https://…/stream.m3u8"
          onChange={(e) => setText(e.target.value)}
        />
        {err && <p className="warn">{err}</p>}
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
            Download-/Link-Eintrag → „Link kopieren").
          </li>
          <li>
            <b>ARD Mediathek</b> / <b>ZDF</b> / <b>Arte</b> / <b>3sat</b>:
            Video abspielen → Rechtsklick ins Video → „Video-URL kopieren"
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
            „Playlist (ZIP)" bekommst du alles als eine Datei auf den PC.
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