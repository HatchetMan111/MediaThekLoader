import React, { useEffect, useState, useCallback } from "react";
import { api } from "./api.js";

// ── Serien-Abos / Watchlist ──────────────────────────────────────────────────
export function Watchlist({ onChanged }) {
  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const load = useCallback(async () => {
    try {
      setItems(await api.listWatch());
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function add(e) {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true); setMsg(null);
    try {
      await api.addWatch(q.trim());
      setQ("");
      await load();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    setBusy(true); setMsg(null);
    try {
      const r = await api.runWatch();
      setMsg({ kind: "ok", text: `${r.added} neue Folge(n) eingereiht.` });
      await load();
      onChanged?.();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function del(id) {
    try {
      await api.deleteWatch(id);
      await load();
    } catch (e) {
      setMsg({ kind: "error", text: e.message });
    }
  }

  return (
    <div className="panel">
      <h2>Serien-Abos</h2>
      <p className="muted small">
        Suchbegriffe, die regelmäßig neue Folgen automatisch laden. Einmal
        angelegt, prüft die App im Hintergrund und reiht neue Treffer ein.
      </p>
      <form className="searchrow" onSubmit={add}>
        <input type="text" value={q} placeholder="z. B. Tatort, Terra X …"
               onChange={(e) => setQ(e.target.value)} />
        <button className="btn" disabled={busy || !q.trim()}>Abo hinzufügen</button>
      </form>
      {msg && <div className={`notice ${msg.kind}`} onClick={() => setMsg(null)}>{msg.text}</div>}
      {items.length > 0 && (
        <>
          <ul className="watchlist">
            {items.map((w) => (
              <li key={w.id}>
                <span className="wtitle">{w.query}</span>
                <span className="tags">
                  {w.last_check ? <span className="tag">geprüft {w.last_check.slice(11, 16)}</span>
                                      : <span className="tag">neu</span>}
                  {w.last_added > 0 && <span className="tag ut">{w.last_added} neu</span>}
                </span>
                <button className="btn tiny danger" onClick={() => del(w.id)}>🗑</button>
              </li>
            ))}
          </ul>
          <button className="btn primary" disabled={busy} onClick={run}>
            {busy ? "Prüfe …" : "Jetzt prüfen"}
          </button>
        </>
      )}
    </div>
  );
}