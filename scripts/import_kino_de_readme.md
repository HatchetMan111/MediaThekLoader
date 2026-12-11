# mediathek.kino.de Import für MediathekLoader

## Was das Script macht

1. **Holt Feeds** von mediathek.kino.de (RSS/JSON):
   - Filme: `https://mediathek.kino.de/rss/filme.xml`
   - Serien: `https://mediathek.kino.de/rss/serien.xml`
   - Dokus: `https://mediathek.kino.de/rss/dokus.xml`
   - Kinder: `https://mediathek.kino.de/rss/kinder.xml`

2. **Parst Einträge**:
   - Titel, URL, Beschreibung
   - Ablaufdatum (falls im Feed enthalten)
   - Kategorisierung (Film/Serie/Doku/Kinder)

3. **Filtert nach Ablaufdatum** (optional: nur bald ablaufende Inhalte)

4. **Importiert in MediathekLoader**:
   - **Watchlist**: Automatisches Nachladen neuer Folgen/Folgen
   - **Download-Queue**: Direkter Download der Filme/Serien

5. **Direkte Download-Links**:
   - Die URLs aus dem Feed sind bereits **direkte Links** zu den Mediatheken
   - MediathekLoader lädt sie via yt-dlp herunter (mit Qualitätsauswahl, Poster, NFO)


## Installation

### 1. Script in Container kopieren
```bash
# Auf Proxmox-Host:
pct push 106 /home/phil/MediathekLoader/scripts/import_kino_de.py /opt/mediathekloader/scripts/import_kino_de.py --perms 0755
pct exec 106 -- chown mediathekloader:mediathekloader /opt/mediathekloader/scripts/import_kino_de.py
```

### 2. Systemd Timer einrichten (automatisch täglich)
```bash
# Service & Timer Dateien kopieren
pct push 106 /home/phil/MediathekLoader/scripts/import_kino_de.service /etc/systemd/system/import_kino_de.service
pct push 106 /home/phil/MediathekLoader/scripts/import_kino_de.timer /etc/systemd/system/import_kino_de.timer

# Im Container aktivieren
pct exec 106 -- systemctl daemon-reload
pct exec 106 -- systemctl enable --now import_kino_de.timer
pct exec 106 -- systemctl status import_kino_de.timer
```

### 2b. Oder: Einmalig manuell ausführen
```bash
# Im Container als User mediathekloader:
pct exec 106 -- sudo -u mediathekloader /opt/mediathekloader/venv/bin/python /opt/mediathekloader/scripts/import_kino_de.py \
    --categories filme serien doku kinder \
    --only-expiring \
    --ml-url http://localhost:8780/api
```

### Optionen
```bash
# Alle Kategorien, nur ablaufende, nur Watchlist (kein Download)
python import_kino_de.py --only-expiring --no-queue

# Alle Kategorien, alles in Queue + Watchlist
python import_kino_de.py --categories filme serien

# Dry-run (nur testen)
python import_kino_de.py --dry-run

# Eigene ML-URL (falls nicht localhost)
python import_kino_de.py --ml-url http://10.120.1.214:8780/api
```

## Was passiert bei "ablaufend"?

Das Script prüft:
1. **Im Feed** vorhandene Ablaufdaten (`verfügbar bis`, `bis`, `ablauf:`)
2. Vergleicht mit heutigem Datum + `EXPIRY_WARNING_DAYS` (Default 14 Tage)
3. Markiert in Log: `⏰ Läuft bald ab: Titel (15.12.2024)`
4. Importiert **nur** diese (mit `--only-expiring`) oder alle (Default)

## Direkte Download-Links

**Ja!** Die URLs aus dem Feed sind **bereits direkte Links** zu den Mediatheken (ARD, ZDF, Arte, 3sat, KiKA, funk, etc.).

Beispiel:
```
Feed-URL: https://mediathek.kino.de/film/tatort-der-tote-im-wald
→ yt-dlp lädt: https://rodlzdf-a.akamaihd.net/.../tatort_xxx.mp4 (direkt von ZDF)
```

Der direkte Download passiert **automatisch** durch yt-dlp im MediathekLoader.

## Automatischer Ablauf (systemd Timer)

Der Timer läuft **täglich** (zufällig verzögert bis 1h), prüft:
1. Feed laden
2. Neue/ablaufende Einträge finden
3. In Watchlist aufnehmen (für automatisches Nachladen)
3. In Queue legen (sofortiger Download)

## Logs prüfen

```bash
# Timer Status
systemctl status import_kino_de.timer

# Letzte Runs
journalctl -u import_kino_de.service -n 50

# Live verfolgen
journalctl -u import_kino_de.service -f
```

## Manuelle Einmal-Importe

```bash
# Nur ablaufende Filme importieren
python import_kino_de.py --only-expiring --categories filme

# Alles importieren (Watchlist + Queue)
python import_kino_de.py --categories filme serien doku kinder

# Test ohne Schreiben
python import_kino_de.py --dry-run --only-expiring
```