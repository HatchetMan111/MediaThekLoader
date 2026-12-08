"""MediathekLoader – Konfiguration aus Datenbank und Umgebung.

Drei Quellen, eine Reihenfolge:

    1. Was in der Oberfläche gespeichert wurde  (`settings`-Tabelle)  ← gewinnt
    2. Was in der `.env` steht                       (Umgebung)
    3. Der eingebaute Default

Das ist Absicht: die Oberfläche ist der bequeme Weg, die `.env` der Notausgang.
Einmal in der Oberfläche gespeicherte Werte überstimmen also die Datei.

Der Download-Worker liest pro Lauf neu, deshalb greifen Änderungen an Zieldatei
und Parallelität ohne Neustart der API.
"""

from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger("mediathekloader.config")

# ---------------------------------------------------------------- Defaults

DEFAULTS: dict[str, Any] = {
    # Ablage
    "download_dir": "/opt/mediathekloader/data/downloads",
    "library_mode": "jellyfin",   # 'jellyfin' = <Titel> (<Jahr>)/… + poster.jpg + nfo
    "write_thumbnails": 1,        # Vorschaubild laden + poster.jpg ablegen
    "embed_metadata": 1,          # Titel/Poster in die MP4 einbetten
    "series_detection": 1,        # Serien automatisch erkennen (Staffel/Staffel)
    "series_format": "jellyfin",  # 'jellyfin' = Staffel XX/ SxxExx, 'flat' = alles flach
    "jellyfin_mount_path": "/media/mediathek",  # Pfad im Jellyfin-Container für Bind-Mount
    # Worker
    "max_parallel": 2,            # gleichzeitige yt-dlp-Prozesse
    "min_free_mb": 1024,          # Platten-Wächter: Download stoppen unter X MB frei
    "paused": 0,                  # 1 = Warteschlange pausiert (keine neuen Downloads)
    "watch_interval_min": 30,     # Abo-Prüfintervall in Minuten
    "format": "best",            # yt-dlp -f, "best" = beste verfügbare Qualität
    "retries": 3,                # Wiederholungen pro Download bei Fehler
    # Suche
    "search_limit": 100,         # Treffer-Menge pro Suche (API-Limit)
    "search_age_days": 200,      # wie weit zurück gesucht wird
    # Poster / Metadaten
    "poster_provider": "auto",    # 'auto' = TMDb > TVDb > MVW, 'tmdb', 'tvdb', 'mvweb'
    "tmdb_api_key": "",           # TMDb API Key (optional)
    "tvdb_api_key": "",           # TVDb API Key (optional)
    "tvdb_pin": "",               # TVDb PIN (optional, für v4 API)
}

# Werte, die niemand zurückgeschrieben bekommt (hier aktuell keine).
SECRET_KEYS: frozenset[str] = frozenset()

INT_KEYS = frozenset({"max_parallel", "retries", "search_limit", "search_age_days",
                      "min_free_mb", "watch_interval_min"})
BOOL_KEYS = frozenset({"write_thumbnails", "embed_metadata", "paused", "series_detection"})

FIELD_META: dict[str, dict[str, str]] = {
    "download_dir": {
        "label": "Zielordner",
        "hint": "Absoluter Pfad im Container. Dateien landen hier und sind über die UI erneut herunterladbar.",
        "group": "Ablage",
    },
    "library_mode": {
        "label": "Bibliotheks-Layout",
        "hint": "'jellyfin' = pro Film ein Ordner <Titel> (<Jahr>) mit poster.jpg + nfo. 'flach' = alles in einen Ordner.",
        "group": "Ablage",
    },
    "jellyfin_mount_path": {
        "label": "Jellyfin Mount-Pfad",
        "hint": "Pfad IM Jellyfin-Container für den Bind-Mount (z. B. /media/mediathek). In Jellyfin als Medienordner eintragen.",
        "group": "Ablage",
    },
    "write_thumbnails": {
        "label": "Vorschaubild laden",
        "hint": "1 = poster.jpg neben der Datei ablegen (Jellyfin zeigt sie als Cover).",
        "group": "Ablage",
    },
    "embed_metadata": {
        "label": "Metadaten einbetten",
        "hint": "1 = Titel und Poster zusätzlich in die MP4 schreiben (für Player ohne nfo).",
        "group": "Ablage",
    },
    "max_parallel": {
        "label": "Parallele Downloads",
        "hint": "Wie viele Dateien gleichzeitig geladen werden (1–4).",
        "group": "Worker",
    },
    "min_free_mb": {
        "label": "Platten-Wächter (MB frei)",
        "hint": "Unter diesem freien Speicher wird kein Download gestartet (verhindert volllaufende Platte). 0 = aus.",
        "group": "Worker",
    },
    "format": {
        "label": "Qualität (yt-dlp -f)",
        "hint": "'best' = beste verfügbare. Für die Mediathek meist 'best'.",
        "group": "Worker",
    },
    "retries": {
        "label": "Wiederholungen",
        "hint": "Wie oft ein fehlgeschlagener Download erneut versucht wird.",
        "group": "Worker",
    },
    "search_limit": {
        "label": "Treffer pro Suche",
        "hint": "Obergrenze der angezeigten Suchtreffer.",
        "group": "Suche",
    },
    "search_age_days": {
        "label": "Such-Zeitraum (Tage)",
        "hint": "Wie weit zurück die Mediathek durchsucht wird.",
        "group": "Suche",
    },
    "series_detection": {
        "label": "Serien-Erkennung",
        "hint": "1 = Serien automatisch erkennen (Staffel/Episode aus Titel), 0 = alles als Film behandeln.",
        "group": "Serien",
    },
    "series_format": {
        "label": "Serien-Format",
        "hint": "'jellyfin' = Staffel XX/ SxxExx, 'flat' = alle Dateien flach in einen Ordner.",
        "group": "Serien",
    },
    "poster_provider": {
        "label": "Poster-Quelle",
        "hint": "'auto' = TMDb > TVDb > MVW, 'tmdb', 'tvdb', 'mvweb' = nur diese Quelle.",
        "group": "Poster",
    },
    "tmdb_api_key": {
        "label": "TMDb API Key",
        "hint": "API Key von themoviedb.org (optional, für bessere Poster/Metadaten).",
        "group": "Poster",
    },
    "tvdb_api_key": {
        "label": "TVDb API Key",
        "hint": "API Key von thetvdb.com (optional, für Serien-Poster).",
        "group": "Poster",
    },
    "tvdb_pin": {
        "label": "TVDb PIN",
        "hint": "PIN für TVDb v4 API (optional, falls v4 genutzt wird).",
        "group": "Poster",
    },
}

GROUP_ORDER = ["Ablage", "Worker", "Suche", "Serien", "Poster"]

_TRUE = ("1", "true", "ja", "yes", "on")
_FALSE = ("0", "false", "nein", "no", "off")


def _coerce(key: str, raw: Any) -> Any:
    """Rohwert in den deklarierten Typ zwingen, mit Fallback auf den Default."""
    default = DEFAULTS.get(key)
    if isinstance(raw, bool):
        return raw
    if key in BOOL_KEYS:
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in _TRUE:
                return 1
            if low in _FALSE:
                return 0
        try:
            return 1 if int(raw) else 0
        except (TypeError, ValueError):
            return default
    if key in INT_KEYS:
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return default
    return "" if raw is None else str(raw)


ENV_MAP = {
    "MEDIATHEKLOADER_DOWNLOAD_DIR": "download_dir",
    "MEDIATHEKLOADER_LIBRARY_MODE": "library_mode",
    "MEDIATHEKLOADER_WRITE_THUMBNAILS": "write_thumbnails",
    "MEDIATHEKLOADER_EMBED_METADATA": "embed_metadata",
    "MEDIATHEKLOADER_SERIES_DETECTION": "series_detection",
    "MEDIATHEKLOADER_SERIES_FORMAT": "series_format",
    "MEDIATHEKLOADER_POSTER_PROVIDER": "poster_provider",
    "MEDIATHEKLOADER_TMDB_API_KEY": "tmdb_api_key",
    "MEDIATHEKLOADER_TVDB_API_KEY": "tvdb_api_key",
    "MEDIATHEKLOADER_TVDB_PIN": "tvdb_pin",
    "MEDIATHEKLOADER_JELLYFIN_MOUNT_PATH": "jellyfin_mount_path",
    "MEDIATHEKLOADER_MAX_PARALLEL": "max_parallel",
    "MEDIATHEKLOADER_FORMAT": "format",
    "MEDIATHEKLOADER_RETRIES": "retries",
    "MEDIATHEKLOADER_SEARCH_LIMIT": "search_limit",
    "MEDIATHEKLOADER_SEARCH_AGE": "search_age_days",
    "MEDIATHEKLOADER_MIN_FREE_MB": "min_free_mb",
    "MEDIATHEKLOADER_WATCH_INTERVAL_MIN": "watch_interval_min",
    "MEDIATHEKLOADER_PAUSED": "paused",
}


def load(db=None, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Wirksame Konfiguration liefern (DB > Umgebung > Default)."""
    env = env if env is not None else dict(os.environ)
    result: dict[str, Any] = dict(DEFAULTS)

    for env_name, key in ENV_MAP.items():
        if env.get(env_name):
            result[key] = _coerce(key, env[env_name])

    if db is not None:
        try:
            rows = db.conn.execute("SELECT key, value FROM settings").fetchall()
        except Exception as exc:  # noqa: BLE001 – Tabelle kann vor v1 fehlen
            log.debug("settings nicht lesbar: %s", exc)
            rows = []
        for row in rows:
            key = row["key"]
            if key in DEFAULTS:
                result[key] = _coerce(key, row["value"])

    # Plausibilität: nie 0 parallele Worker
    if result["max_parallel"] < 1:
        result["max_parallel"] = 1
    return result


def public_view(settings: dict[str, Any]) -> dict[str, Any]:
    """Konfiguration für die Oberfläche – Geheimnisse maskiert."""
    out: dict[str, Any] = {}
    for key, value in settings.items():
        if key in SECRET_KEYS:
            secret = str(value or "")
            out[key] = {"is_set": bool(secret), "preview": _mask(secret)}
        else:
            out[key] = value
    return out


def _mask(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "*" * len(secret)
    return secret[:2] + "*" * (len(secret) - 6) + secret[-4:]


def save(db, values: dict[str, Any]) -> list[str]:
    """Werte speichern. Rückgabe: Liste der tatsächlich veränderten Schlüssel."""
    changed: list[str] = []
    with db.transaction() as con:
        for key, raw in values.items():
            if key not in DEFAULTS:
                continue
            if key in SECRET_KEYS and (raw is None or str(raw) == ""):
                continue
            if raw is None:
                continue
            text = str(raw)
            old = con.execute(
                "SELECT value FROM settings WHERE key=?", (key,)
            ).fetchone()
            old_value = old["value"] if old is not None else None
            if old_value is not None and str(old_value) == text:
                continue
            con.execute(
                """INSERT INTO settings(key, value, updated_at) VALUES(?,?,?)
                   ON CONFLICT(key) DO UPDATE SET
                     value=excluded.value, updated_at=excluded.updated_at""",
                (key, text, _now()),
            )
            changed.append(key)
    return changed


def _now() -> str:
    from .db import now_iso

    return now_iso()