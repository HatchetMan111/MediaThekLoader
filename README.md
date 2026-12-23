# 🎬 MediathekLoader — Proxmox-VE-Installer

> **English:** Local downloader for the German public broadcasters' media libraries (ARD, ZDF, Arte, 3sat, KiKa) — search or paste a URL and download episodes via yt-dlp + ffmpeg on a Proxmox LXC, with a web UI.

<p align="center">
  <img src="docs/media/preview.png" alt="MediaThekLoader preview: web UI with curated movies and shows" width="860">
</p>

Lokaler Downloader für die öffentliche Mediathek (ARD, ZDF, Arte, 3sat, KiKa …).
Mediathek durchsuchen **oder** direkte URL einfügen, dann Film für Film / Folge
für Folge herunterladen — per **yt-dlp + ffmpeg**, vollständig lokal auf dem LXC.
Fertige Dateien lassen sich über die Web-UI mit einem Klick erneut auf den
eigenen PC laden.

> **Was das ist:** ein bequemes Werkzeug für die frei zugänglichen
> Öffentlich-Rechtlichen Mediatheken.
> **Was das nicht ist:** ein Kanal für kommerzielle Titel (z. B. James Bond).
> Die laufen nicht in diesen Mediatheken — dafür liefert die Suche 0 Treffer.
> Für den Eigenbedarf: bitte nur herunterladen, was du privat nutzen darfst.

<p align="center">
  <a href="docs/media/promo.mp4">
    <img src="docs/media/promo-post.jpg" alt="MediathekLoader – Kurz-Demo (MP4, 50 s)" width="720">
  </a>
</p>

<p align="center"><b>▶ <a href="docs/media/promo.mp4">Kurz-Demo ansehen</a></b> (50 s, MP4) ·
Screenshot-Animation: <a href="docs/media/promo.gif">promo.gif</a></p>

## 🍿 Top Aktuell

Kuratierte Filme aus ARD, ZDF, ARTE & Co. (Quelle: [mediathekkino.de](https://mediathekkino.de)) –
im Tab **„Top Aktuell“** siehst du auf einen Blick, welche Filme gerade verfügbar sind,
inkl. Plakat, IMDb-/TMDB-Bewertung, Sender und Ablauf-Warnung (⏰):

<p align="center">
  <img src="assets/top-aktuell.jpg" alt="MediathekLoader – Tab «Top Aktuell» mit kuratierten Filmen, Plakaten, Bewertungen (IMDb/TMDB), Sender-Badges und Ablauf-Hinweisen" width="860">
</p>

Mit Filtern (Genre, Sender, Mindestbewertung, FSK, „nur bald ablaufend“) und Sortierung
(Neueste / Beste Bewertung / Bald ablaufend). Poster anklicken öffnet die Detailseite mit
allen Angeboten und Sprachspuren (Deutsch/OV) zum direkten Download.

---

## 🚀 Installation (Einzeiler, auf dem Proxmox-Host als root)

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/MediathekLoader/main/install/mediathekloader.sh)"
```

### Was passiert

| Schritt | Detail |
|---|---|
| CT-ID | automatisch die nächste freie (`pvesh get /cluster/nextid`, überschreibbar via `--id`) |
| Hostname | `mediathekloader` |
| Template | Debian 13, Architektur-gefiltert, bei Bedarf `pveam download` |
| Storage | **Auswahl beim Install**: Menü mit freiem Platz (Empfehlung = größter Thin-Pool), oder `--storage <name>` |
| Ressourcen | 2 vCPU · 2048 MB RAM · 512 MB Swap · 16 GB Disk |
| Features | `unprivileged=1`, `nesting=1,keyctl=1`, `onboot=1`, DHCP |
| Dienste | `mediathekloader` (systemd, `Restart=always`, Autostart) |
| Web-UI | `http://<CT-IP>:8780` |
| Update | `--update` erkennt den Container am Hostnamen |

Optionen hinter dem schließenden Anführungszeichen:

```bash
...mediathekloader.sh --id 250 --memory 4096 --cores 2 --port 8780
```

### Status / Update / Deinstall / Debug

```bash
...mediathekloader.sh --status       # Container + Service-Status + URL
...mediathekloader.sh --update       # aktualisiert App-Code im Container
...mediathekloader.sh --uninstall    # löscht den Container (fragt nach)
...mediathekloader.sh --debug        # voller bash -x-Trace bei Fehlern
```

---

## 🖥️ Bedienung

- **Downloads**: links suchen (Treffer mit Qualitäts-Chips ★ = höchste) oder URLs einfügen
  (auch YouTube-Playlists); rechts die Warteschlange mit Fortschritt, Pause/Resume,
  Priorität (↑) und „Herunterladen“ pro fertiger Datei.
- **Top Aktuell**: kuratierte Filme von mediathekkino.de mit Plakaten, Bewertungen
  und Ablauf-Badges — filtern nach Genre/Sender/Bewertung/FSK, Poster anklicken
  öffnet die Detailseite mit allen Angeboten zum Download.
- **Vorschauliste**: Poster-Galerie aller fertigen Downloads.
- **Dateien**: Datei-Manager (Download-Box) — Ordner browsen, einzeln laden,
  als ZIP exportieren oder löschen.
- **Abos**: Serien-Watchlist — Suchbegriffe, die automatisch neue Folgen laden.
- **Einstellungen**: Zielordner & Jellyfin-Mount, Serien-Erkennung, Poster-Quelle
  (TMDb/TVDb/MVW), Platten-Wächter, parallele Downloads, Qualität, Wiederholungen.

---

## 🍿 Jellyfin einbinden

MediathekLoader legt die Dateien standardmäßig in einer Jellyfin-tauglichen
Struktur ab:

```
downloads/
  Tatort_ Der Test (2023)/
    Tatort_ Der Test (2023).mp4
    poster.jpg          ← Vorschaubild (Cover)
    Tatort_ Der Test (2023).nfo   ← Titel + Jahr, ohne TMDb-Key lesbar
```

So erkennt Jellyfin **richtige Titel und Poster ganz ohne Scraper-Key**.

**Pfad im LXC:** `/opt/mediathekloader/data/downloads`
(Den genauen Wert zeigt die UI unter Einstellungen → Jellyfin.)

**Einbinden in einen Jellyfin-Container** (gleicher Proxmox-Host) – den Zielpfad
im Jellyfin-Container kannst du unter **Einstellungen → Jellyfin Mount-Pfad**
frei wählen (der UI zeigt den fertigen `pct`-Befehl an):

```bash
pct set <jellyfin-id> -mp0 /opt/mediathekloader/data/downloads,mp=/media/mediathek
```

In Jellyfin dann genau diesen Mount-Pfad (Standard `/media/mediathek`) als
Medienbibliothek vom Typ „Filme“ hinzufügen. Läuft Jellyfin in einer **VM**,
stattdessen den Ordner per NFS/SMB freigeben und dort mounten.

> Das Layout lässt sich in den Einstellungen auf „flach" umstellen, wenn du
> lieber einen einzigen Ordner hast (dann ohne poster/nfo pro Film).

---

## 🔌 API (für Skripte)

| Methode | Pfad | Zweck |
|---|---|---|
| GET  | `/api/health` | Health-Check |
| GET  | `/api/stats` | Zähler (queued/downloading/done/error/bytes) |
| GET  | `/api/config` | wirksame Konfiguration |
| POST | `/api/config` | Konfiguration speichern |
| POST | `/api/search` | `{query}` → Treffer |
| GET  | `/api/top?sort=new\|rating\|expiring` | kuratierte Filme (mediathekkino.de) |
| GET  | `/api/watch` / `POST /api/watch/run` | Serien-Abos (Watchlist) |
| GET  | `/api/disk` | freier Speicher + Platten-Wächter-Schwelle |
| GET  | `/api/files` / `/api/files/download` | Datei-Manager (Listen/Download/ZIP) |
| POST | `/api/jobs` | `{url,title}` oder `{urls:[...]}` → Warteschlange |
| GET  | `/api/jobs` | Job-Liste (`?status=`) |
| GET  | `/api/file/<id>` | fertige Datei herunterladen |
| GET  | `/api/poster/<id>` | Vorschaubild (poster.jpg) |
| GET  | `/api/library` | fertige Dateien, nach Jellyfin-Ordner gruppiert |

---

## ⚠️ Sicherheit

Die Web-UI bindet an `0.0.0.0` und hat **keine Authentifizierung**. Wer den
Port aus dem LAN / Internet erreichbar macht, legt eine öffentliche
Download-Schnittstelle frei. Hinter Firewall belassen oder Reverse-Proxy mit
Basic-Auth davorsetzen.

---

## 🛠️ Update / Deinstall

- **Update:** `...mediathekloader.sh --update` (lädt aktuellen Code, baut UI neu,
  startet den Service neu; Container und Downloads bleiben erhalten).
- **Deinstall:** `...mediathekloader.sh --uninstall` löscht den Container
  inklusive aller Downloads. Willst du die Dateien behalten, vorher per
  Web-UI auf den PC laden oder `pct push` herauskopieren.

---

## 🧪 Tests

```bash
cd test && python3 test_smoke.py
```

Prüft DB, Config-Layer und API-Routen ohne Netz und ohne echten Download.

---

## 📄 Lizenz

MIT — siehe [LICENSE](LICENSE).

---

**Weitere Projekte:** [Self-Hosted on Proxmox – Index](https://github.com/HatchetMan111/selfhosted-on-proxmox)
