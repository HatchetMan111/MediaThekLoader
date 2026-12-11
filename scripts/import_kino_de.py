#!/usr/bin/env python3
"""
Importiert aktuelle Filme von mediathekkino.de in MediathekLoader.

Quelle: https://mediathekkino.de/data/films.json (öffentlich, ~740 kuratierte
Spielfilme aus ARD/ZDF/ARTE/3sat etc. inkl. TMDB-Postern, Bewertungen und
**direkten Video-URLs** der Sender).

Das Script:
  1. Lädt films.json
  2. Filtert verfügbare Angebote (nicht `page_gone`, Video vorhanden)
  3. Optional: nur bald ablaufende (`until`-Timestamp, < N Tage)
  4. Legt Titel als Watchlist-Abo an (automatisch neue Folgen) und/oder
     lädt die direkte Video-URL in die Download-Queue.

Nutzung:
  python import_kino_de.py                    # alles importieren
  python import_kino_de.py --only-expiring    # nur bald ablaufende
  python import_kino_de.py --no-queue         # nur Watchlist
  python import_kino_de.py --dry-run          # nur anzeigen
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

FILMS_URL = "https://mediathekkino.de/data/films.json"


def log(msg: str, level: str = "INFO") -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [{level}] {msg}")


def fetch_films() -> list[dict]:
    req = urllib.request.Request(
        FILMS_URL,
        headers={"User-Agent": "MediathekLoader/1.0 (+kino-import)"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data.get("films") or []


def norm_offer(offer: dict, now_ts: int) -> dict | None:
    if offer.get("page_gone"):
        return None
    videos = offer.get("videos") or []
    if not videos:
        return None
    v = videos[0]
    url = (v.get("url") or "").strip()
    if not url:
        return None
    until = offer.get("until")
    days_left = None
    if isinstance(until, (int, float)) and until > 0:
        days_left = int((int(until) - now_ts) // 86400)
    return {
        "channel": (offer.get("channel") or "").strip() or None,
        "url": url,
        "label": v.get("label") or "Deutsch",
        "days_left": days_left,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="mediathekkino.de → MediathekLoader")
    ap.add_argument("--ml-url", default="http://localhost:8780/api",
                    help="MediathekLoader API-Basis (default localhost:8780)")
    ap.add_argument("--only-expiring", action="store_true",
                    help="Nur Filme importieren, die in N Tagen ablaufen")
    ap.add_argument("--days", type=int, default=14,
                    help="Ablauf-Warnfenster in Tagen (default 14)")
    ap.add_argument("--no-queue", action="store_true",
                    help="Nicht direkt in die Download-Queue legen")
    ap.add_argument("--no-watchlist", action="store_true",
                    help="Nicht in die Watchlist aufnehmen")
    ap.add_argument("--limit", type=int, default=0,
                    help="Max. Anzahl (0 = alle)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Nur anzeigen, nichts schreiben")
    args = ap.parse_args()

    base = args.ml_url.rstrip("/")

    # Verbindung testen
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=5) as resp:
            resp.read()
    except Exception as e:
        log(f"MediathekLoader nicht erreichbar ({base}): {e}", "ERROR")
        return 1

    log("Lade films.json von mediathekkino.de …")
    try:
        films = fetch_films()
    except Exception as e:
        log(f"Feed nicht ladbar: {e}", "ERROR")
        return 1
    log(f"{len(films)} Filme im Feed")

    now_ts = int(time.time())
    stats = {"total": 0, "watch": 0, "queue": 0, "expiring": 0}
    existing_watches = set()
    try:
        req = urllib.request.Request(f"{base}/watch")
        with urllib.request.urlopen(req, timeout=10) as resp:
            existing_watches = {w.get("query") for w in json.loads(resp.read().decode())}
    except Exception:
        pass

    def api_post(path: str, payload: dict):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{base}{path}", data=data, method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    for f in films:
        offers = [o for o in (norm_offer(o, now_ts) for o in (f.get("offers") or [])) if o]
        if not offers:
            continue
        offers.sort(key=lambda o: (o["days_left"] is None, o["days_left"] if o["days_left"] is not None else 9999))
        best = offers[0]
        expiring = best["days_left"] is not None and best["days_left"] <= args.days
        if args.only_expiring and not expiring:
            continue
        stats["total"] += 1
        title = f.get("title") or "?"
        year = f.get("year")
        full_title = f"{title} ({year})" if year else title
        if expiring:
            stats["expiring"] += 1
            log(f"⏰ Läuft in {best['days_left']} Tagen ab: {full_title} ({best['channel']})")

        if args.limit and stats["total"] > args.limit:
            break

        if args.dry_run:
            log(f"  [dry-run] {full_title} → {best['channel']} {best['url'][:60]}…")
            continue

        # Watchlist (Titel als Abo)
        if not args.no_watchlist and title not in existing_watches:
            try:
                api_post("/watch", {"query": title})
                existing_watches.add(title)
                stats["watch"] += 1
            except Exception as e:
                log(f"  Watchlist-Fehler ({title}): {e}", "WARN")

        # Queue (direkter Download)
        if not args.no_queue:
            try:
                api_post("/jobs", {"urls": [{
                    "url": best["url"],
                    "title": full_title,
                    "channel": best["channel"],
                    "duration": (f.get("runtime") or 0) * 60 or None,
                    "source": "kino",
                }]})
                stats["queue"] += 1
            except Exception as e:
                log(f"  Queue-Fehler ({title}): {e}", "WARN")

    print("\n" + "=" * 50)
    print("IMPORT STATISTIK")
    print("=" * 50)
    for k, v in stats.items():
        print(f"  {k}: {v}")
    if args.dry_run:
        print("\n⚠️ DRY RUN – nichts wurde geschrieben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
