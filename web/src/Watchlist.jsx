import React, { useEffect, useState, useCallback } from "react";
import { api } from "./api.js";

// ── Serien-Abos / Watchlist ──────────────────────────────────────────────────
export function Watchlist({ onChanged }) {
  const [items, setItems] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [confirmId, setConfirmId] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = useCallback(async () => {
    try {
      setItems(await api.listWatch());
    } catch (e) {
      setMsg({ kind: "error", text: `Abos konnten nicht geladen werden: ${e.message}` });
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function add(e) {
    e?.preventDefault();
    if (!q.trim() || busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await api.addWatch(q.trim());
      setQ("");
      setMsg(res?.existing
        ? { kind: "warn", text: `Abo „${q.trim()}“ existiert bereits.` }
        : { kind: "ok", text: `Abo „${q.trim()}“ angelegt.` });
      await load();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    if (busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.runWatch();
      setMsg({ kind: "ok", text: r.added > 0 ? `${r.added} neue Folge(n) eingereiht.` : "Keine neuen Folgen gefunden." });
      await load();
      onChanged?.();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function del(id) {
    setMsg(null);
    setBusyId(id);
    try {
      await api.deleteWatch(id);
      setConfirmId(null);
      await load();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="panel">
      <h2>Serien-Abos</h2>
      <p className="muted small">
        Suchbegriffe, die regelmäßig neue Folgen automatisch laden. Einmal
        angelegt, prüft die App im Hintergrund und reiht neue Treffer ein.
      </p>
      <form className="searchform" onSubmit={add}>
        <label className="field-label" htmlFor="watch-q">Suchbegriff für neues Abo</label>
        <div className="searchrow">
          <input id="watch-q" type="search" value={q} placeholder="z. B. Tatort, Terra X …"
                 onChange={(e) => setQ(e.target.value)} />
          <button className="btn" disabled={busy || !q.trim()}>Abo hinzufügen</button>
        </div>
      </form>
      {msg && (
        <div className={`notice inline ${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          <span>{msg.text}</span>
          <button type="button" className="notice-close" aria-label="Hinweis schließen"
                  onClick={() => setMsg(null)}>×</button>
        </div>
      )}
      {!loaded && <p className="muted">Lade Abos …</p>}
      {loaded && items.length === 0 && (
        <div className="empty">
          <p className="emptyTitle">Noch keine Abos</p>
          <p className="muted">Oben einen Suchbegriff eingeben – die App prüft dann regelmäßig auf neue Folgen.</p>
        </div>
      )}
      {items.length > 0 && (
        <>
          <ul className="watchlist">
            {items.map((w) => (
              <li key={w.id}>
                <span className="wtitle" title={w.query}>{w.query}</span>
                <span className="tags">
                  {w.last_check
                    ? <span className="tag">geprüft {w.last_check.slice(11, 16)} UTC</span>
                    : <span className="tag">noch nicht geprüft</span>}
                  {w.last_added > 0 && <span className="tag ut">{w.last_added} neu</span>}
                </span>
                {confirmId === w.id ? (
                  <span className="confirm-row" role="group" aria-label="Abo löschen bestätigen">
                    <span>Wirklich löschen?</span>
                    <button type="button" className="btn tiny danger"
                            disabled={busyId === w.id}
                            onClick={() => del(w.id)}>
                      {busyId === w.id ? "…" : "Ja, löschen"}
                    </button>
                    <button type="button" className="btn tiny"
                            onClick={() => setConfirmId(null)}>Abbrechen</button>
                  </span>
                ) : (
                  <button type="button" className="btn tiny danger"
                          aria-label={`Abo ${w.query} löschen`}
                          title="Abo löschen"
                          onClick={() => setConfirmId(w.id)}>🗑</button>
                )}
              </li>
            ))}
          </ul>
          <button type="button" className="btn primary" disabled={busy} onClick={run}>
            {busy ? "Prüfe …" : "Jetzt prüfen"}
          </button>
        </>
      )}
    </div>
  );
}
