"""Top-Aktuell-Liste von mediathekkino.de.

Die Site (mediathekkino.de) kuratiert sehenswerte Spielfilme aus den
Öffentlich-Rechtlichen Mediatheken und veröffentlicht alle Daten als
öffentliche JSON-Datei (`data/films.json`, ~740 Filme, 1,1 MB), inkl.
TMDB-Poster, Bewertungen (IMDb/TMDB/RT) und — wichtig — **direkten
Video-URLs** der Sender (MP4 auf Akamai-CDNs) plus Ablaufdatum pro Angebot.

Dieses Modul lädt die Datei (mit 30-min-Cache im Speicher), normalisiert
sie zu einer schlanken Liste für die UI und liefert sie über `/api/top` aus.
Nur Filme mit mindestens einem verfügbaren Angebot (nicht `page_gone`,
Video-URL vorhanden) werden zurückgegeben.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger("mediathekloader.top")

FILMS_URL = "https://mediathekkino.de/data/films.json"
CACHE_TTL = 30 * 60  # Sekunden

_cache: dict[str, Any] = {"at": 0.0, "data": None}


class TopError(RuntimeError):
    """Liste konnte nicht geladen werden."""


def _fetch() -> dict[str, Any]:
    req = urllib.request.Request(
        FILMS_URL,
        headers={"User-Agent": "MediathekLoader/1.0 (+top-list)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise TopError(f"HTTP {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise TopError(f"Nicht erreichbar ({type(exc).__name__}: {exc})") from exc


def _norm_offer(offer: dict[str, Any], now_ts: int) -> dict[str, Any] | None:
    """Ein Angebot normalisieren (nur wenn ladbar). Alle Video-Spuren bleiben erhalten."""
    if offer.get("page_gone"):
        return None
    videos_raw = offer.get("videos") or []
    videos = []
    for v in videos_raw:
        vurl = (v.get("url") or "").strip()
        if vurl:
            videos.append({"url": vurl, "label": v.get("label") or "Deutsch"})
    if not videos:
        return None
    until = offer.get("until")
    days_left = None
    until_iso = None
    if isinstance(until, (int, float)) and until > 0:
        until_iso = datetime.fromtimestamp(int(until), tz=timezone.utc).strftime("%Y-%m-%d")
        days_left = int((int(until) - now_ts) // 86400)
        if days_left < 0:
            return None  # bereits abgelaufen
    return {
        "channel": (offer.get("channel") or "").strip() or None,
        "url": videos[0]["url"],
        "label": videos[0]["label"],
        "videos": videos,
        "variants": offer.get("variants") or [],
        "until": until_iso,
        "days_left": days_left,
    }


def _normalize(data: dict[str, Any]) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    out: list[dict[str, Any]] = []
    for f in data.get("films") or []:
        offers = []
        for o in f.get("offers") or []:
            n = _norm_offer(o, now_ts)
            if n:
                offers.append(n)
        if not offers:
            continue
        # Nächstes Ablaufdatum (min) bestimmt die Dringlichkeit
        untils = [o["days_left"] for o in offers if o["days_left"] is not None]
        offers.sort(key=lambda o: (o["days_left"] is None, o["days_left"] or 9999))
        poster = str(f.get("poster") or "").strip().lstrip("/")
        backdrop = str(f.get("backdrop") or "").strip().lstrip("/")
        out.append({
            "title": (f.get("title") or "").strip(),
            "original_title": (f.get("original_title") or "").strip() or None,
            "year": f.get("year"),
            "runtime": f.get("runtime"),
            "genres": f.get("genres") or [],
            "countries": f.get("countries") or [],
            "fsk": f.get("fsk"),
            "overview": (f.get("overview") or "")[:1200],
            "tagline": (f.get("tagline") or "").strip() or None,
            # Same-origin-Proxy: Browser lädt keine TMDb-Bilder direkt (Datenschutz,
            # keine externe CDN-Abhängigkeit); das Backend cached sie lokal.
            "poster_url": f"/api/top/image/poster/{poster}" if poster else None,
            "backdrop_url": f"/api/top/image/backdrop/{backdrop}" if backdrop else None,
            "imdb_rating": f.get("imdb_rating"),
            "imdb_votes": f.get("imdb_votes"),
            "tmdb_rating": f.get("tmdb_rating"),
            "tmdb_votes": f.get("tmdb_votes"),
            "rt": f.get("rt"),
            "mc": f.get("mc"),
            "tmdb_id": f.get("tmdb_id"),
            "imdb_id": f.get("imdb_id"),
            "offers": offers,
            "days_left": min(untils) if untils else None,
            "first_seen": f.get("first_seen") or 0,
        })
    return out


def get_top(sort: str = "new", force: bool = False) -> dict[str, Any]:
    """Top-Liste liefern (mit Cache). Sort: new | rating | expiring."""
    now = time.time()
    if force or not _cache["data"] or (now - _cache["at"]) > CACHE_TTL:
        data = _fetch()
        _cache["data"] = _normalize(data)
        _cache["at"] = now
        _cache["generated"] = data.get("generated")
    items = list(_cache["data"] or [])
    if sort == "rating":
        items.sort(key=lambda x: (-(x.get("imdb_rating") or 0), -(x.get("tmdb_rating") or 0)))
    elif sort == "expiring":
        items.sort(key=lambda x: (x["days_left"] is None, x["days_left"] if x["days_left"] is not None else 9999))
    else:  # new
        items.sort(key=lambda x: -(x.get("first_seen") or 0))
    return {
        "ok": True,
        "sort": sort,
        "generated": _cache.get("generated"),
        "count": len(items),
        "items": items,
    }
