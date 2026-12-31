import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

function draftFrom(config, specs) {
  const draft = {};
  for (const f of specs || []) {
    if (f.secret) {
      draft[f.key] = "";
    } else if (f.type === "bool") {
      const v = config[f.key];
      draft[f.key] = v === 1 || v === "1" || v === true ? 1 : 0;
    } else {
      draft[f.key] = config[f.key] ?? "";
    }
  }
  return draft;
}

async function copyToClipboard(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback unten versuchen
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function SettingsPanel() {
  const [cfg, setCfg] = useState(null);
  const [fields, setFields] = useState([]);
  const [jellyfin, setJellyfin] = useState(null);
  const [draft, setDraft] = useState({});
  const [baseline, setBaseline] = useState("{}");
  const [msg, setMsg] = useState(null);
  const [loadErr, setLoadErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(null);

  const applyResponse = useCallback((r) => {
    const config = r.config || r;
    const specs = r.fields || [];
    const d = draftFrom(config, specs);
    setCfg(config);
    setFields(specs);
    setDraft(d);
    setBaseline(JSON.stringify(d));
    setJellyfin(r.jellyfin || null);
  }, []);

  const load = useCallback(async () => {
    setLoadErr(null);
    try {
      const r = await api.getConfig();
      applyResponse(r);
    } catch (e) {
      setLoadErr(e.message);
    }
  }, [applyResponse]);

  useEffect(() => { load(); }, [load]);

  const dirty = useMemo(() => JSON.stringify(draft) !== baseline, [draft, baseline]);

  useEffect(() => {
    if (!dirty) return undefined;
    const handler = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  function setField(key, value) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function save(e) {
    e?.preventDefault();
    if (busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const payload = {};
      for (const f of fields) {
        const raw = draft[f.key];
        if (f.secret) {
          if (raw) payload[f.key] = raw;
          continue;
        }
        if (f.type === "number") {
          payload[f.key] = raw === "" ? "" : Number(raw);
        } else {
          payload[f.key] = raw;
        }
      }
      const r = await api.saveConfig(payload);
      const config = r.config || r;
      const specs = r.fields || fields;
      const d = draftFrom(config, specs);
      const labelFor = Object.fromEntries(fields.map((f) => [f.key, f.label]));
      const changed = (r.changed || []).map((k) => labelFor[k] || k);
      setCfg(config);
      setFields(specs);
      setDraft(d);
      setBaseline(JSON.stringify(d));
      setJellyfin(r.jellyfin || jellyfin);
      setMsg({
        kind: "ok",
        text: changed.length
          ? `Gespeichert: ${changed.join(", ")}`
          : "Keine Änderungen.",
      });
    } catch (err) {
      setMsg({ kind: "error", text: `Speichern fehlgeschlagen: ${err.message}` });
    } finally {
      setBusy(false);
    }
  }

  function resetDraft() {
    const d = draftFrom(cfg || {}, fields);
    setDraft(d);
    setMsg(null);
  }

  async function handleCopy(text, key) {
    const ok = await copyToClipboard(text);
    if (ok) {
      setCopied(key);
      setTimeout(() => setCopied((c) => (c === key ? null : c)), 2000);
    } else {
      setMsg({ kind: "error", text: "Kopieren nicht möglich – bitte Text manuell markieren." });
    }
  }

  const groups = useMemo(() => {
    const map = new Map();
    for (const f of fields) {
      if (!map.has(f.group)) map.set(f.group, []);
      map.get(f.group).push(f);
    }
    return [...map.entries()];
  }, [fields]);

  if (loadErr && !cfg) {
    return (
      <div className="panel settings">
        <h2>Einstellungen</h2>
        <div className="warnbox" role="alert">
          <p>Einstellungen konnten nicht geladen werden: {loadErr}</p>
          <button type="button" className="btn tiny" onClick={load}>Erneut versuchen</button>
        </div>
      </div>
    );
  }
  if (!cfg) {
    return (
      <div className="panel settings">
        <h2>Einstellungen</h2>
        <div className="loading-block" aria-label="Lade Einstellungen">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      </div>
    );
  }

  return (
    <div className="panel settings">
      <h2>Einstellungen</h2>
      {msg && (
        <div className={`notice inline ${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          <span>{msg.text}</span>
          <button type="button" className="notice-close" aria-label="Hinweis schließen"
                  onClick={() => setMsg(null)}>×</button>
        </div>
      )}

      {jellyfin && (
        <div className="jellyfin">
          <h3>Jellyfin einbinden</h3>
          <p className="muted small">{jellyfin.hint}</p>
          <div className="pathbox">
            <span className="label">Medienordner im LXC</span>
            <div className="copyrow">
              <code>{jellyfin.download_dir}</code>
              <button type="button" className="btn tiny"
                      onClick={() => handleCopy(jellyfin.download_dir, "dir")}>
                {copied === "dir" ? "✓ Kopiert" : "Kopieren"}
              </button>
            </div>
          </div>
          <div className="pathbox">
            <span className="label">Mount-Pfad im Jellyfin-Container</span>
            <div className="copyrow">
              <code>{jellyfin.mount_path || "/media/mediathek"}</code>
              <button type="button" className="btn tiny"
                      onClick={() => handleCopy(jellyfin.mount_path || "/media/mediathek", "mount")}>
                {copied === "mount" ? "✓ Kopiert" : "Kopieren"}
              </button>
            </div>
          </div>
          <p className="small">
            Layout: <b>{jellyfin.library_mode === "jellyfin"
              ? "Film-Ordner mit poster.jpg + nfo"
              : "flach"}</b>. In Jellyfin diesen Ordner als
            Medienbibliothek vom Typ „Filme“ hinzufügen.
          </p>
          <details className="small">
            <summary>Bind-Mount in Jellyfin-Container (Beispiel)</summary>
            {(() => {
              const mount = jellyfin.mount_path || "/media/mediathek";
              const cmd = `pct set <jellyfin-id> -mp0 ${jellyfin.download_dir},mp=${mount}`;
              return (
                <>
                  <pre>{cmd}</pre>
                  <button type="button" className="btn tiny"
                          onClick={() => handleCopy(cmd, "cmd")}>
                    {copied === "cmd" ? "✓ Kopiert" : "Befehl kopieren"}
                  </button>
                  <p className="muted">
                    In Jellyfin dann <code>{mount}</code> als Ordner wählen.
                    Bei einer Jellyfin-VM stattdessen NFS/SMB des LXC-Ordners nutzen.
                  </p>
                </>
              );
            })()}
          </details>
        </div>
      )}

      <form onSubmit={save}>
        {groups.map(([group, groupFields]) => (
          <fieldset key={group}>
            <legend>{group}</legend>
            {groupFields.map((f) => {
              const id = `cfg-${f.key}`;
              const hintId = `hint-${f.key}`;
              const hint = f.hint;
              const secretInfo = f.secret ? cfg[f.key] : null;
              if (f.type === "bool") {
                return (
                  <label key={f.key} className="field check-field">
                    <span className="check-row">
                      <input id={id} type="checkbox"
                             checked={draft[f.key] === 1 || draft[f.key] === "1" || draft[f.key] === true}
                             onChange={(e) => setField(f.key, e.target.checked ? 1 : 0)} />
                      <span className="label">{f.label}</span>
                    </span>
                    {hint && <span className="hint" id={hintId}>{hint}</span>}
                  </label>
                );
              }
              return (
                <label key={f.key} className="field" htmlFor={id}>
                  <span className="label">
                    {f.label}
                    {f.secret && <span className="tag secretTag">geheim</span>}
                  </span>
                  {f.type === "select" ? (
                    <select id={id} value={draft[f.key] ?? ""} aria-describedby={hintId}
                            onChange={(e) => setField(f.key, e.target.value)}>
                      {(f.options || []).map(([val, text]) => (
                        <option key={val} value={val}>{text}</option>
                      ))}
                    </select>
                  ) : f.type === "number" ? (
                    <input id={id} type="number" inputMode="numeric"
                           min={f.min} max={f.max} step="1" required
                           value={draft[f.key] ?? ""} aria-describedby={hintId}
                           onChange={(e) => setField(f.key, e.target.value)} />
                  ) : f.secret ? (
                    <input id={id} type="password" autoComplete="new-password"
                           value={draft[f.key] ?? ""}
                           placeholder={secretInfo?.is_set
                             ? `gesetzt (${secretInfo.preview}) – leer lassen zum Behalten`
                             : "nicht gesetzt"}
                           aria-describedby={hintId}
                           onChange={(e) => setField(f.key, e.target.value)} />
                  ) : (
                    <input id={id} type="text" value={draft[f.key] ?? ""}
                           required={f.key === "download_dir" || f.key === "jellyfin_mount_path"}
                           aria-describedby={hintId}
                           onChange={(e) => setField(f.key, e.target.value)} />
                  )}
                  {hint && (
                    <span className="hint" id={hintId}>
                      {hint}
                      {f.secret && secretInfo?.is_set ? " Ein gesetzter Wert wird nur beim Ausfüllen ersetzt." : ""}
                    </span>
                  )}
                </label>
              );
            })}
          </fieldset>
        ))}

        <div className="settings-actions">
          <button type="submit" className="btn primary" disabled={busy || !dirty}>
            {busy ? "Speichere …" : "Speichern"}
          </button>
          {dirty && (
            <>
              <span className="dirtyhint" role="status">Ungespeicherte Änderungen</span>
              <button type="button" className="btn" disabled={busy} onClick={resetDraft}>
                Verwerfen
              </button>
            </>
          )}
        </div>
        <p className="muted small">
          Änderungen an Zieldatei und Parallelität greifen ohne Neustart.
        </p>
      </form>
    </div>
  );
}
