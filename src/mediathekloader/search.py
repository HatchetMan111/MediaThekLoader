"""MediathekViewWeb-Suche für MediathekLoader.

Die öffentliche Mediathek durchsucht man am schnellsten über die
MediathekViewWeb-API (`https://mediathekviewweb.de/api/query`). Das Format hat
sich 2024 geändert: `queries` ist eine Liste von `{fields:[...], query:"..."}`
statt eines flachen Suchstrings.

Wichtig zur Robustheit: der MVW-Suchcluster ist ein Freiwilligen-Dienst und
meldet gelegentlich "Search query failed", obwohl das Format stimmt. Die Suche
behandelt das als *weichen* Fehler (leere Liste + Hinweis) – die URL-Eingabe
funktioniert davon unabhängig immer, weil sie direkt an yt-dlp geht.

Gefundene Treffer werden normalisiert: `title`, `url` (direkte Video-URL),
`channel`, `duration` (Sekunden). Die URL ist das, was yt-dlp herunterlädt.
"""

from __future__ import annotations

import logging
import re
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("mediathekloader.search")

API_URL = "https://mediathekviewweb.de/api/query"
USER_AGENT = "MediathekLoader/1.0 (+local)"


class SearchError(RuntimeError):
    """Suchanfrage konnte nicht beantwortet werden (Netz, MVW-Cluster)."""


def _post(payload: dict[str, Any], timeout: int = 25) -> dict[str, Any]:
    import json

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=data, method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "Origin": "https://mediathekviewweb.de",
            "Referer": "https://mediathekviewweb.de/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(200).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        raise SearchError(f"HTTP {exc.code} {exc.reason} – {detail[:160]}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise SearchError(f"MVW nicht erreichbar ({type(exc).__name__}: {exc})") from exc
    try:
        return json.loads(body)
    except ValueError as exc:
        raise SearchError(f"Ungültige MVW-Antwort ({exc})") from exc


def _parse_duration(raw: Any) -> int | None:
    """MVW liefert Dauer als Sekunden (int) oder String."""
    try:
        val = int(float(raw))
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def search(query: str, limit: int = 100, age_days: int = 200) -> dict[str, Any]:
    """Mediathek durchsuchen.

    Rückgabe:
        {"ok": bool, "results": [...], "error": str|None, "query": str}
    `ok=False` ist ein weicher Fehler (z. B. MVW-Cluster wackelt) – die Oberfläche
    zeigt dann einen Hinweis, stürzt aber nicht ab.
    """
    query = (query or "").strip()
    if not query:
        return {"ok": False, "results": [], "error": "Leere Suchanfrage.", "query": query}

    # fields: ["channel","topic","title"] = Volltext über Kanal/Thema/Titel.
    # Fallstricke des MVW-Clusters (2026-12):
    #  * "description" im Feld-Set → 0 Treffer (Begriff müsste in allen Feldern stehen)
    #  * "sortBy"/"sortOrder" (jeder Wert) → HTTP 500 "Search query failed"
    #  * "duration_min":0/"duration_max":0 → 0 Treffer
    # Sicher sind nur: queries, size, offset, future.
    payload = {
        "queries": [
            {"fields": ["channel", "topic", "title"], "query": query}
        ],
        "future": 0,
        "offset": 0,
        "size": max(1, min(int(limit), 10000)),
    }

    try:
        data = _post(payload)
    except SearchError as exc:
        log.warning("MVW-Suche fehlgeschlagen: %s", exc)
        return {"ok": False, "results": [], "error": str(exc), "query": query}

    if data.get("err"):
        msg = "; ".join(str(e) for e in data["err"]) if isinstance(data["err"], list) else str(data["err"])
        log.warning("MVW meldet Fehler: %s", msg)
        return {"ok": False, "results": [], "error": f"MVW: {msg}", "query": query}

    raw = data.get("result") or []
    # Die API liefert {result:{results:[...], queryInfo:{...}}} – früher auch
    # mal eine flache Liste. Beides unterstützen.
    if isinstance(raw, dict):
        raw = raw.get("results") or []
    results: list[dict[str, Any]] = []
    for item in raw:
        qualities = _build_qualities(item)
        if not qualities:
            continue
        best = qualities[0]  # höchste verfügbare Qualität zuerst
        results.append({
            "title": (item.get("title") or item.get("topic") or "Ohne Titel").strip(),
            "url": best["url"],
            "channel": (item.get("channel") or "").strip() or None,
            "duration": _parse_duration(item.get("duration")),
            "size": item.get("size") or None,
            "subtitle": bool((item.get("url_subtitle") or "").strip()),
            "qualities": qualities,
        })

    return {"ok": True, "results": results, "error": None, "query": query}


# Auflösung steckt in der URL, z. B. "...960x540-50p...". Darüber leiten wir
# ein verständliches Qualitäts-Label ab.
_RES_RE = re.compile(r"(\d{3,4})x(\d{3,4})")


def _res_of(url: str) -> str | None:
    m = _RES_RE.search(url or "")
    return f"{m.group(1)}×{m.group(2)}" if m else None


def _build_qualities(item: dict[str, Any]) -> list[dict[str, Any]]:
    """Qualitätsstufen eines Treffers, höchste zuerst.

    MVW liefert bis zu drei URLs: url_video_hd, url_video (Standard),
    url_video_low. Die Auflösung steckt in der URL; die Größe ist nur für die
    Standard-URL bekannt. Rückgabe: [{label, url, size, res}].
    """
    size = item.get("size")
    candidates = [
        ("url_video_hd", "HD"),
        ("url_video", "Standard"),
        ("url_video_low", "Niedrig"),
    ]
    out: list[dict[str, Any]] = []
    for key, fallback in candidates:
        url = (item.get(key) or "").strip()
        if not url:
            continue
        res = _res_of(url)
        label = res or fallback
        out.append({
            "label": label,
            "url": url,
            "size": size if key == "url_video" else None,
            "res": res,
        })
    return out