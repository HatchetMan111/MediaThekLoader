"""SQLite-Zugriff für MediathekLoader.

Eine Datei, ein Writer, WAL-Mode. Kein Serverdienst – Backup ist `vzdump` bzw.
eine Datei-Kopie.

Zwei Tabellen:
  * `jobs`      – jeder Download (Film oder Serienfolge) mit Status + Fortschritt
  * `settings`  – Konfiguration, von der Oberfläche überschreibbar

Der Status einer Datei (`file_path`, `size_bytes`) ist der Anker für die
"erneut herunterladen"-Funktion: die Oberfläche liefert die Datei unter
`/api/file/<id>` aus, sobald `status='done'` ist.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  title        TEXT NOT NULL,
  url          TEXT NOT NULL,
  source       TEXT NOT NULL DEFAULT 'link',   -- 'search' | 'link'
  channel      TEXT,
  duration     INTEGER,                         -- Sekunden, wenn bekannt
  is_playlist  INTEGER NOT NULL DEFAULT 0,      -- 1 = ganze Playlist/Serie laden
  priority     INTEGER NOT NULL DEFAULT 0,      -- höhere Zahl = weiter vorn
  status       TEXT NOT NULL DEFAULT 'queued',  -- queued|downloading|done|error
  progress     REAL NOT NULL DEFAULT 0,         -- 0..100
  speed        TEXT,
  eta          TEXT,
  file_path    TEXT,
  poster_path  TEXT,                            -- Vorschaubild (poster.jpg)
  library_path TEXT,                            -- Jellyfin-Ordner der Datei
  year         INTEGER,                          -- Erscheinungs-/Produktionsjahr
  size_bytes   INTEGER NOT NULL DEFAULT 0,
  error        TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);

CREATE TABLE IF NOT EXISTS watchlist (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  query       TEXT NOT NULL,
  active      INTEGER NOT NULL DEFAULT 1,
  last_check  TEXT,
  last_added  INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_seen (
  watch_id INTEGER NOT NULL,
  url      TEXT NOT NULL,
  PRIMARY KEY (watch_id, url)
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Dünner SQLite-Wrapper. Ein Thread, ein Connection-Objekt mit Lock."""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(SCHEMA)
            self.conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            self._migrate()
            self.conn.commit()

    def _migrate(self) -> None:
        """Spalten nachziehen, die eine ältere DB noch nicht hat (Bestand)."""
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(jobs)")}
        for col, decl in (
            ("poster_path", "TEXT"),
            ("library_path", "TEXT"),
            ("year", "INTEGER"),
            ("is_playlist", "INTEGER NOT NULL DEFAULT 0"),
            ("priority", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col not in have:
                self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {decl}")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    # -------------------------------------------------------------- Jobs

    def add_job(self, title: str, url: str, source: str = "link",
                channel: str | None = None, duration: int | None = None,
                is_playlist: bool = False, priority: int = 0) -> int:
        now = now_iso()
        with self.transaction() as con:
            cur = con.execute(
                """INSERT INTO jobs(title, url, source, channel, duration,
                                    is_playlist, priority, status, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?, 'queued', ?, ?)""",
                (title, url, source, channel, duration,
                 1 if is_playlist else 0, priority, now, now),
            )
            return int(cur.lastrowid)

    def bump_priority(self, job_id: int) -> int:
        """Job auf höchste Priorität heben. Rückgabe: neue Priorität."""
        with self.transaction() as con:
            top = con.execute(
                "SELECT COALESCE(MAX(priority),0) FROM jobs WHERE status='queued'"
            ).fetchone()[0]
            newp = int(top) + 1
            con.execute("UPDATE jobs SET priority=?, updated_at=? WHERE id=?",
                        (newp, now_iso(), job_id))
            return newp

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, status: str | None = None,
                  limit: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM jobs WHERE status=? ORDER BY created_at DESC, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def queued_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY priority DESC, id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # -------------------------------------------------------------- Watchlist

    def add_watch(self, query: str) -> int:
        now = now_iso()
        with self.transaction() as con:
            cur = con.execute(
                "INSERT INTO watchlist(query, active, created_at) VALUES(?,1,?)",
                (query, now),
            )
            return int(cur.lastrowid)

    def find_watch_by_query(self, query: str) -> dict[str, Any] | None:
        """Bestehendes Abo mit gleichem Suchbegriff (case-insensitiv)."""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM watchlist WHERE lower(query)=lower(?) ORDER BY id ASC LIMIT 1",
                (query,),
            ).fetchone()
        return dict(row) if row else None

    def list_watches(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM watchlist ORDER BY id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_watch(self, watch_id: int) -> None:
        with self.transaction() as con:
            con.execute("DELETE FROM watch_seen WHERE watch_id=?", (watch_id,))
            con.execute("DELETE FROM watchlist WHERE id=?", (watch_id,))

    def mark_seen(self, watch_id: int, url: str) -> None:
        with self.transaction() as con:
            con.execute(
                "INSERT OR IGNORE INTO watch_seen(watch_id, url) VALUES(?,?)",
                (watch_id, url),
            )

    def seen_urls(self, watch_id: int) -> set[str]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT url FROM watch_seen WHERE watch_id=?", (watch_id,)
            ).fetchall()
        return {r["url"] for r in rows}

    def touch_watch(self, watch_id: int, added: int) -> None:
        with self.transaction() as con:
            con.execute(
                "UPDATE watchlist SET last_check=?, last_added=? WHERE id=?",
                (now_iso(), added, watch_id),
            )

    def update_job(self, job_id: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.transaction() as con:
            con.execute(f"UPDATE jobs SET {cols} WHERE id=?",
                        (*fields.values(), job_id))

    def delete_job(self, job_id: int) -> None:
        with self.transaction() as con:
            con.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    def reset_running_to_queued(self) -> int:
        """Nach einem Neustart: hängende 'downloading' wieder einreihen."""
        with self.transaction() as con:
            cur = con.execute(
                "UPDATE jobs SET status='queued', progress=0, speed=NULL, eta=NULL "
                "WHERE status='downloading'"
            )
            return cur.rowcount

    def claim_job(self, job_id: int) -> bool:
        """Job atomar von 'queued' nach 'downloading' übernehmen.

        Verhindert, dass zwei Worker-Threads denselben Job starten (Race).
        Rückgabe True, wenn dieser Aufruf den Job erfolgreich beansprucht hat.
        """
        with self.transaction() as con:
            cur = con.execute(
                "UPDATE jobs SET status='downloading', updated_at=? "
                "WHERE id=? AND status='queued'",
                (now_iso(), job_id),
            )
            return cur.rowcount == 1

    def find_active_by_url(self, url: str) -> dict[str, Any] | None:
        """Existierender Job (queued/downloading/done) mit dieser URL?"""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM jobs WHERE url=? AND status IN ('queued','downloading','done') "
                "ORDER BY id DESC LIMIT 1", (url,),
            ).fetchone()
        return dict(row) if row else None

    def clear_jobs(self, statuses: list[str]) -> int:
        """Jobs mit gegebenen Status löschen (z. B. queued+error). Rückgabe: Anzahl."""
        statuses = [s for s in statuses if s in ("queued", "error", "done")]
        if not statuses:
            return 0
        with self.transaction() as con:
            ph = ",".join("?" * len(statuses))
            cur = con.execute(f"DELETE FROM jobs WHERE status IN ({ph})", statuses)
            return cur.rowcount

    def get_settings(self) -> list[tuple[str, str]]:
        """Alle Einstellungen als (key, value)-Paare – threadsicher unter Lock."""
        with self._lock:
            rows = self.conn.execute("SELECT key, value FROM settings").fetchall()
        return [(r["key"], r["value"]) for r in rows]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) c, COALESCE(SUM(size_bytes),0) b "
                "FROM jobs GROUP BY status"
            ).fetchall()
        out = {"queued": 0, "downloading": 0, "done": 0, "error": 0, "bytes": 0}
        for r in rows:
            out[r["status"]] = r["c"]
            if r["status"] == "done":
                out["bytes"] = r["b"]
        out["total"] = sum(out[s] for s in ("queued", "downloading", "done", "error"))
        return out