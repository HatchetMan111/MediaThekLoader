#!/usr/bin/env python3
"""
Import mediathek.kino.de Feeds in MediathekLoader
- Holt RSS/JSON Feeds (Filme, Serien, Dokus, Kinder)
- Filtert nach Ablaufdatum (bald ablaufend)
- Holt direkte Download-Links
- Importiert in Watchlist + Queue
"""

import argparse
import json
import sys
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

import requests
import feedparser


# ─────────────────────────────────────────────────────────────────────────────
# Konfiguration
# ─────────────────────────────────────────────────────────────────────────────

KINO_FEEDS = {
    "filme": "https://mediathek.kino.de/rss/filme.xml",
    "serien": "https://mediathek.kino.de/rss/serien.xml",
    "dokus": "https://mediathek.kino.de/rss/dokus.xml",
    "kinder": "https://mediathek.kino.de/rss/kinder.xml",
    # JSON-Feeds (falls verfügbar, manchmal blockieren sie)
    "filme_json": "https://mediathek.kino.de/api/v1/filme.json",
    "serien_json": "https://mediathek.kino.de/api/v1/serien.json",
}

# MediathekLoader API
ML_API = "http://localhost:8780/api"

# Wie viele Tage im Voraus "bald ablaufend" gilt
EXPIRY_WARNING_DAYS = 14

# ─────────────────────────────────────────────────────────────────────────────
# Helper
# ─────────────────────────────────────────────────────────────────────────────

def log(msg: str, level: str = "INFO"):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{level}] {msg}")


def fetch_url(url: str, timeout: int = 30) -> str | None:
    try:
        headers = {"User-Agent": "MediathekLoader/1.0 (+kino-import)"}
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        log(f"Fehler beim Laden von {url}: {e}", "ERROR")
        return None


def parse_expiry_date(text: str) -> datetime | None:
    """Versucht Ablaufdatum aus Text zu extrahieren."""
    # Patterns: "verfügbar bis 15.12.2024", "bis 31.12.2024 23:59", "Ablauf: 2024-12-31"
    patterns = [
        r"(?:verfügbar\s+bis|bis|ablauf(?:\s*:)?)\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
        r"(\d{4}-\d{2}-\d{2})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            date_str = m.group(1)
            for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%y"):
                try:
                    return datetime.strptime(date_str, fmt)
                except ValueError:
                    continue
    return None


def is_expiring_soon(expiry: datetime | None, days: int = EXPIRY_WARNING_DAYS) -> bool:
    if not expiry:
        return False
    return expiry <= datetime.now() + timedelta(days=days)


# ─────────────────────────────────────────────────────────────────────────────
# Feed-Parser
# ─────────────────────────────────────────────────────────────────────────────

def parse_rss_feed(xml_text: str, source: str) -> list[dict]:
    """Parst RSS-Feed von mediathek.kino.de"""
    items = []
    try:
        feed = feedparser.parse(xml_text)
        for entry in feed.entries:
            item = {
                "source": source,
                "title": entry.get("title", "").strip(),
                "url": entry.get("link", "").strip(),
                "description": entry.get("summary", entry.get("description", "")).strip(),
                "published": entry.get("published", ""),
                "expiry": None,
            }
            # Ablaufdatum aus Description/Content suchen
            for field in ["description", "summary", "content"]:
                if field in entry:
                    expiry = parse_expiry_date(str(entry[field]))
                    if expiry:
                        item["expiry"] = expiry.isoformat()
                        break
            items.append(item)
    except Exception as e:
        log(f"RSS Parse Fehler: {e}", "ERROR")
    return items


def parse_json_feed(json_text: str, source: str) -> list[dict]:
    """Parst JSON-Feed von mediathek.kino.de"""
    items = []
    try:
        data = json.loads(json_text)
        # Struktur kann variieren: Liste oder {data: [...]} oder {results: [...]}
        if isinstance(data, dict):
            for key in ["data", "results", "items", "filme", "serien"]:
                if key in data and isinstance(data[key], list):
                    data = data[key]
                    break
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                items.append({
                    "source": "kino_json",
                    "title": item.get("title", item.get("titel", "")).strip(),
                    "url": item.get("url", item.get("link", item.get("permalink", ""))).strip(),
                    "description": item.get("description", item.get("beschreibung", "")).strip(),
                    "expiry": item.get("expiry", item.get("ablauf", item.get("verfuegbar_bis", ""))).strip(),
                })
    except Exception as e:
        log(f"JSON Parse Fehler: {e}", "ERROR")
    return items


# ─────────────────────────────────────────────────────────────────────────────
# MediathekLoader API
# ─────────────────────────────────────────────────────────────────────────────

class MLClient:
    def __init__(self, base_url: str = ML_API):
        self.base = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

    def add_watch(self, query: str) -> int | None:
        try:
            r = requests.post(f"{self.base}/watch", json={"query": query}, timeout=10)
            r.raise_for_status()
            return r.json().get("id")
        except Exception as e:
            log(f"Watchlist Add Fehler: {e}", "ERROR")
            return None

    def add_job(self, url: str, title: str, source: str = "kino") -> int | None:
        try:
            r = requests.post(
                f"{ML_API}/jobs",
                json={"url": url, "title": title, "source": source},
                timeout=10
            )
            r.raise_for_status()
            return r.json()["created"][0]
        except Exception as e:
            log(f"Job Add Fehler: {e}", "ERROR")
            return None

    def list_watches(self) -> list[dict]:
        try:
            r = requests.get(f"{ML_API}/watch", timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception:
            return []

    def run_watches(self) -> int:
        try:
            r = requests.post(f"{ML_API}/watch/run", timeout=30)
            r.raise_for_status()
            return r.json().get("added", 0)
        except Exception:
            return 0


# ─────────────────────────────────────────────────────────────────────────────
# Haupt-Import
# ─────────────────────────────────────────────────────────────────────────────

def import_kino_feeds(
    ml: MLClient,
    categories: list[str] = None,
    only_expiring: bool = False,
    add_to_watchlist: bool = True,
    add_to_queue: bool = True,
    dry_run: bool = False,
) -> dict:
    """Hauptfunktion: Feeds holen, parsen, in ML importieren."""
    stats = {"total": 0, "added_watch": 0, "added_queue": 0, "expiring": 0, "errors": 0}
    categories = categories or ["filme", "serien", "dokus", "kinder"]

    for cat in categories:
        feed_url = KINO_FEEDS.get(cat) or KINO_FEEDS.get(f"{cat}_json")
        if not feed_url:
            log(f"Unbekannte Kategorie: {cat}", "WARN")
            continue

        log(f"Lade {cat} von {feed_url}...")
        content = fetch_url(feed_url)
        if not content:
            stats["errors"] += 1
            continue

        # Parse
        items = []
        if feed_url.endswith(".json"):
            items = parse_json_feed(content, cat)
        else:
            items = parse_rss_feed(content, cat)

        log(f"  {len(items)} Einträge gefunden")

        for item in items:
            stats["total"] += 1
            title = item.get("title", "").strip()
            url = item.get("url", "").strip()

            if not title or not url:
                continue

            # Ablaufdatum prüfen
            expiry_str = item.get("expiry", "")
            expiry = None
            if expiry_str:
                try:
                    expiry = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

            is_expiring = is_expiring_soon(expiry) if expiry else False
            if only_expiring and not is_expiring:
                continue
            if is_expiring:
                stats["expiring"] += 1
                log(f"  ⏰ Läuft bald ab: {title} ({expiry.strftime('%d.%m.%Y') if expiry else 'unbekannt'})")

            # In Watchlist aufnehmen (für automatisches Nachladen neuer Folgen)
            if add_to_watchlist and not dry_run:
                # Prüfen ob schon existiert
                existing = ml.list_watches()
                if not any(w["query"] == url for w in existing):
                    wid = ml.add_watch(url)
                    if wid:
                        stats["added_watch"] += 1
                        log(f"  ➕ Watchlist: {title[:50]}...")

            # In Download-Queue (direkter Download)
            if add_to_queue and not dry_run:
                jid = ml.add_job(url, title, source="kino")
                if jid:
                    stats["added_queue"] += 1
                    log(f"  📥 Queue: {title[:50]}...")

    return stats


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Import mediathek.kino.de Feeds in MediathekLoader"
    )
    parser.add_argument(
        "--categories", "-c",
        nargs="+",
        choices=list(KINO_FEEDS.keys()),
        default=["filme", "serien", "dokus", "kinder"],
        help="Kategorien (default: alle)"
    )
    parser.add_argument(
        "--only-expiring",
        action="store_true",
        help="Nur Inhalte importieren, die bald ablaufen"
    )
    parser.add_argument(
        "--no-watchlist",
        action="store_true",
        help="Nicht in Watchlist aufnehmen"
    )
    parser.add_argument(
        "--no-queue",
        action="store_true",
        help="Nicht in Download-Queue legen"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Nur simulieren, nichts schreiben"
    )
    parser.add_argument(
        "--ml-url",
        default=ML_API,
        help="MediathekLoader API URL"
    )
    args = parser.parse_args()

    global ML_API
    ML_API = args.ml_url.rstrip("/")

    ml = MLClient(ML_API)

    # Test Connection
    try:
        r = requests.get(f"{ML_API}/health", timeout=5)
        r.raise_for_status()
        log(f"MediathekLoader erreichbar: {ML_API}")
    except Exception as e:
        log(f"MediathekLoader nicht erreichbar: {e}", "ERROR")
        sys.exit(1)

    stats = import_kino_feeds(
        ml,
        categories=args.categories,
        only_expiring=args.only_expiring,
        add_to_watchlist=not args.no_watchlist,
        add_to_queue=not args.no_queue,
        dry_run=args.dry_run,
    )

    print("\n" + "=" * 50)
    print("IMPORT STATISTIK")
    print("=" * 50)
    for k, v in stats.items():
        print(f"  {k}: {v}")
    if args.dry_run:
        print("\n⚠️  DRY RUN - nichts wurde geschrieben")


if __name__ == "__main__":
    main()