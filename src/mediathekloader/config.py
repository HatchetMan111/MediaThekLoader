"""MediathekLoader – Konfiguration aus Datenbank und Umgebung.

Drei Quellen, eine Reihenfolge:

    1. Was in der Oberfläche gespeichert wurde  (`settings`-Tabelle)  ← gewinnt
    2. Was in der `.env` steht                       (Umgebung)
    3. Der eingebaute Default

Das ist Absicht: die Oberfläche ist der bequeme Weg, die `.env` der Notausgang.
Einmal in der Oberfläche gespeicherte Werte überstimmen also die Datei.

Der Download-Worker liest pro Lauf neu, deshalb greifen Änderungen an Zieldatei
und Parallelität ohne Neustart der API.

`FIELD_META` ist die Single Source of Truth für Feldnamen, Labels, Hinweise,
Typen und Grenzen – die API liefert sie an die UI aus, damit diese keine eigene
Kopie pflegen muss.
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
    "series_detection": 1,        # Serien automatisch erkennen (Staffel/Episode)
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

# Schlüssel, die die API nur maskiert zurückgibt. Leer-Lassen beim Speichern
# bedeutet „unverändert lassen“ – so kann die UI den Wert nicht versehentlich
# mit dem Maskierungsstring überschreiben.
SECRET_KEYS: frozenset[str] = frozenset({"tmdb_api_key", "tvdb_api_key", "tvdb_pin"})

INT_KEYS = frozenset({"max_parallel", "retries", "search_limit", "search_age_days",
                      "min_free_mb", "watch_interval_min"})
BOOL_KEYS = frozenset({"write_thumbnails", "embed_metadata", "paused", "series_detection"})
ENUM_KEYS: dict[str, tuple[str, ...]] = {
    "library_mode": ("jellyfin", "flat"),
    "series_format": ("jellyfin", "flat"),
    "poster_provider": ("auto", "tmdb", "tvdb", "mvweb"),
}

# Grenzen für Zahlenfelder (werden beim Laden und Speichern durchgesetzt).
INT_BOUNDS: dict[str, tuple[int, int]] = {
    "max_parallel": (1, 8),
    "retries": (0, 10),
    "search_limit": (1, 500),
    "search_age_days": (1, 3650),
    "min_free_mb": (0, 10_000_000),
    "watch_interval_min": (5, 10_080),
}

# Ein Metadateneintrag pro Feld: Label, Hinweis, Gruppe und Eingabetyp.
FIELD_META: dict[str, dict[str, Any]] = {
    "download_dir": {
        "label": "Zielordner",
        "hint": "Absoluter Pfad im Container. Dateien landen hier und sind über die UI erneut herunterladbar.",
        "group": "Ablage",
        "type": "text",
    },
    "library_mode": {
        "label": "Bibliotheks-Layout",
        "hint": "Jellyfin = pro Film ein Ordner <Titel> (<Jahr>) mit poster.jpg + nfo. Flach = alles in einen Ordner.",
        "group": "Ablage",
        "type": "select",
        "options": [["jellyfin", "Jellyfin (Ordner pro Film)"], ["flat", "Flach (ein Ordner)"]],
    },
    "jellyfin_mount_path": {
        "label": "Jellyfin Mount-Pfad",
        "hint": "Pfad IM Jellyfin-Container für den Bind-Mount (z. B. /media/mediathek). In Jellyfin als Medienordner eintragen.",
        "group": "Ablage",
        "type": "text",
    },
    "write_thumbnails": {
        "label": "Vorschaubild laden",
        "hint": "poster.jpg neben der Datei ablegen (Jellyfin zeigt sie als Cover).",
        "group": "Ablage",
        "type": "bool",
    },
    "embed_metadata": {
        "label": "Metadaten einbetten",
        "hint": "Titel und Poster zusätzlich in die MP4 schreiben (für Player ohne nfo).",
        "group": "Ablage",
        "type": "bool",
    },
    "max_parallel": {
        "label": "Parallele Downloads",
        "hint": "Wie viele Dateien gleichzeitig geladen werden (1–8). Greift ohne Neustart.",
        "group": "Worker",
        "type": "number",
        "min": 1,
        "max": 8,
    },
    "min_free_mb": {
        "label": "Platten-Wächter (MB frei)",
        "hint": "Unter diesem freien Speicher wird kein Download gestartet (verhindert volllaufende Platte). 0 = aus.",
        "group": "Worker",
        "type": "number",
        "min": 0,
        "max": 10_000_000,
    },
    "paused": {
        "label": "Warteschlange pausiert",
        "hint": "1 = keine neuen Downloads (bereits laufende bleiben). Über den Pause-Button oben geht es schneller.",
        "group": "Worker",
        "type": "bool",
    },
    "watch_interval_min": {
        "label": "Abo-Prüfintervall (Minuten)",
        "hint": "Wie oft die Serien-Abos nach neuen Folgen suchen (5–10080).",
        "group": "Worker",
        "type": "number",
        "min": 5,
        "max": 10_080,
    },
    "format": {
        "label": "Qualität (yt-dlp -f)",
        "hint": "'best' = beste verfügbare Qualität. Für die Mediathek meist 'best'.",
        "group": "Worker",
        "type": "text",
    },
    "retries": {
        "label": "Wiederholungen",
        "hint": "Wie oft ein fehlgeschlagener Download erneut versucht wird (0–10).",
        "group": "Worker",
        "type": "number",
        "min": 0,
        "max": 10,
    },
    "search_limit": {
        "label": "Treffer pro Suche",
        "hint": "Obergrenze der angezeigten Suchtreffer (1–500).",
        "group": "Suche",
        "type": "number",
        "min": 1,
        "max": 500,
    },
    "search_age_days": {
        "label": "Such-Zeitraum (Tage)",
        "hint": "Wie weit zurück die Mediathek durchsucht wird (1–3650).",
        "group": "Suche",
        "type": "number",
        "min": 1,
        "max": 3650,
    },
    "series_detection": {
        "label": "Serien-Erkennung",
        "hint": "Serien automatisch erkennen (Staffel/Episode aus Titel). Aus = alles als Film behandeln.",
        "group": "Serien",
        "type": "bool",
    },
    "series_format": {
        "label": "Serien-Format",
        "hint": "Jellyfin = Staffel-Ordner (Staffel XX/SxxExx). Flach = alle Folgen direkt im Serienordner.",
        "group": "Serien",
        "type": "select",
        "options": [["jellyfin", "Jellyfin (Staffel-Ordner)"], ["flat", "Flach (im Serienordner)"]],
    },
    "poster_provider": {
        "label": "Poster-Quelle",
        "hint": "Auto = TMDb, dann TVDb, dann Mediathek-Thumbnail. Oder nur eine bestimmte Quelle.",
        "group": "Poster",
        "type": "select",
        "options": [["auto", "Automatisch"], ["tmdb", "TMDb"], ["tvdb", "TVDb"], ["mvweb", "Mediathek-Thumbnail"]],
    },
    "tmdb_api_key": {
        "label": "TMDb API Key",
        "hint": "API-Key von themoviedb.org (optional, für bessere Poster/Metadaten).",
        "group": "Poster",
        "type": "password",
        "secret": True,
    },
    "tvdb_api_key": {
        "label": "TVDb API Key",
        "hint": "API-Key von thetvdb.com (optional, für Serien-Poster).",
        "group": "Poster",
        "type": "password",
        "secret": True,
    },
    "tvdb_pin": {
        "label": "TVDb PIN",
        "hint": "PIN für die TVDb v4 API (optional).",
        "group": "Poster",
        "type": "password",
        "secret": True,
    },
}

GROUP_ORDER = ["Ablage", "Worker", "Suche", "Serien", "Poster"]

_TRUE = ("1", "true", "ja", "yes", "on")
_FALSE = ("0", "false", "nein", "no", "off")


def _clamp_int(key: str, value: int) -> int:
    lo, hi = INT_BOUNDS.get(key, (-2**31, 2**31))
    return max(lo, min(hi, value))


def _coerce(key: str, raw: Any) -> Any:
    """Rohwert in den deklarierten Typ zwingen, mit Fallback auf den Default."""
    default = DEFAULTS.get(key)
    if isinstance(raw, bool):
        raw = 1 if raw else 0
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
            return _clamp_int(key, int(float(raw)))
        except (TypeError, ValueError):
            return default
    if key in ENUM_KEYS:
        val = str(raw).strip()
        return val if val in ENUM_KEYS[key] else default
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
            # Über die DB-Methode (Lock) lesen – direkte conn-Zugriffe aus
            # mehreren Threads korrumpieren sonst Cursor/Row-Factory.
            pairs = db.get_settings() if hasattr(db, "get_settings") else []
        except Exception as exc:  # noqa: BLE001 – Tabelle kann vor v1 fehlen
            log.debug("settings nicht lesbar: %s", exc)
            pairs = []
        for key, value in pairs:
            if key in DEFAULTS:
                result[key] = _coerce(key, value)

    # Plausibilität: nie 0 parallele Worker (und nie unbegrenzt viele)
    result["max_parallel"] = _clamp_int("max_parallel", int(result["max_parallel"]))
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


def field_specs() -> list[dict[str, Any]]:
    """Feld-Metadaten in stabiler Reihenfolge für die UI."""
    out: list[dict[str, Any]] = []
    for group in GROUP_ORDER:
        for key, meta in FIELD_META.items():
            if meta["group"] != group:
                continue
            spec = {"key": key, **meta}
            spec.setdefault("type", "text")
            spec["secret"] = key in SECRET_KEYS
            out.append(spec)
    return out


def validate(values: dict[str, Any]) -> list[str]:
    """Eingaben vor dem Speichern prüfen. Rückgabe: Liste verständlicher Fehler."""
    errors: list[str] = []
    if not isinstance(values, dict):
        return ["Ungültige Konfigurationsdaten."]
    for key, raw in values.items():
        if key not in DEFAULTS:
            continue
        if key in SECRET_KEYS and (raw is None or str(raw) == ""):
            continue
        if raw is None:
            continue
        label = FIELD_META.get(key, {}).get("label", key)
        if key in SECRET_KEYS:
            # nur maskierte Form {is_set, preview} oder String akzeptieren
            if isinstance(raw, dict):
                continue
            continue
        if key in BOOL_KEYS:
            if isinstance(raw, (bool, int)) or str(raw).strip().lower() in _TRUE + _FALSE:
                continue
            errors.append(f"{label}: bitte Ja/Nein wählen.")
        elif key in INT_KEYS:
            try:
                num = int(float(raw))
            except (TypeError, ValueError):
                errors.append(f"{label}: bitte eine ganze Zahl eingeben.")
                continue
            lo, hi = INT_BOUNDS.get(key, (-2**31, 2**31))
            if num < lo or num > hi:
                errors.append(f"{label}: Wert muss zwischen {lo} und {hi} liegen.")
        elif key in ENUM_KEYS:
            if str(raw) not in ENUM_KEYS[key]:
                errors.append(f"{label}: ungültige Auswahl.")
        elif key == "download_dir":
            if not str(raw).strip().startswith("/"):
                errors.append(f"{label}: bitte einen absoluten Pfad angeben (beginnend mit /).")
        elif key == "jellyfin_mount_path":
            if not str(raw).strip().startswith("/"):
                errors.append(f"{label}: bitte einen absoluten Pfad angeben (beginnend mit /).")
    return errors


def save(db, values: dict[str, Any]) -> list[str]:
    """Werte speichern. Rückgabe: Liste der tatsächlich veränderten Schlüssel."""
    changed: list[str] = []
    with db.transaction() as con:
        for key, raw in values.items():
            if key not in DEFAULTS:
                continue
            if key in SECRET_KEYS and (raw is None or str(raw) == "" or isinstance(raw, dict)):
                continue
            if raw is None:
                continue
            coerced = _coerce(key, raw)
            text = str(coerced)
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
