import React, { useState } from "react";
import { api } from "./api.js";

// ── Suche ──────────────────────────────────────────────────────────────────
export function SearchPanel({ onCreated }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null); // {ok, results, error}
  const [selected, setSelected] = useState({}); // index -> true
  const [adding, setAdding] = useState(false);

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
      await api.addJobs({ urls: items.map((it) => ({ ...it, source: "search" })) });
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
          <ul className="results">
            {results.map((r, i) => (
              <li key={i} className={selected[i] ? "sel" : ""}>
                <input type="checkbox" checked={!!selected[i]} onChange={() => toggle(i)} />
                <div className="meta">
                  <span className="title">{r.title}</span>
                  <span className="tags">
                    {r.channel && <span className="tag">{r.channel}</span>}
                    {r.duration ? <span className="tag">{fmtDur(r.duration)}</span> : null}
                  </span>
                </div>
                <button className="btn tiny" onClick={() => addOne(r)}>＋</button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );

  async function addOne(r) {
    try {
      await api.addJobs({ urls: [{ ...r, source: "search" }] });
      onCreated();
    } catch (e) {
      setResult((prev) => ({ ...prev, error: e.message }));
    }
  }
}

function fmtDur(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")} h`;
  return `${m} min`;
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
      await api.addJobs({ urls: urls.map((u) => ({ url: u, source: "link" })) });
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
      <form onSubmit={add}>
        <textarea
          value={text}
          rows={3}
          placeholder="Direkte Video-URLs, eine pro Zeile …"
          onChange={(e) => setText(e.target.value)}
        />
        {err && <p className="warn">{err}</p>}
        <button className="btn primary" disabled={busy || !text.trim()}>
          {busy ? "Füge hinzu …" : "Zur Warteschlange"}
        </button>
      </form>
    </div>
  );
}