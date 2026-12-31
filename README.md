# 🎬 MediathekLoader — Proxmox-VE-Installer

> **English:** Local downloader for the German public broadcasters' media libraries (ARD, ZDF, Arte, 3sat, KiKa) — search or paste a URL and download episodes via yt-dlp + ffmpeg on a Proxmox LXC, with a responsive web UI/PWA.

<p align="center">
  <img src="docs/preview.png" alt="MediathekLoader Web-UI: Tab „Top Aktuell“ mit kuratierten Filmen, Postern, Bewertungen und Ablauf-Hinweisen (Live-Instanz, 1440×900)" width="900">
</p>

<p align="center">
  <a href="docs/preview-mobile.png">📱 Mobile Ansicht (390×844) ansehen</a>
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
inkl. Plakat, IMDb-/TMDB-Bewertung, Sender und Ablauf-Warnung (⏰). Poster werden
über einen eigenen Backend-Proxy lokal gecacht – der Browser lädt keine Bilder
direkt von TMDb.

Mit Filtern (Suche, Genre, Sender, Mindestbewertung, FSK, „nur bald ablaufend“) und
Sortierung (Neueste / Beste Bewertung / Bald ablaufend / Kürzeste Laufzeit).
Poster oder „Details“ öffnet die Detailansicht mit allen Angeboten und
Sprachspuren (Deutsch/OV) zum direkten Download.

---

## 🚀 Installation (Einzeiler, auf dem Proxmox-Host als root)

```bash
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)"
```

Optionen stehen hinter dem schließenden Anführungszeichen (mit `--`):

```bash
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)" \
  -- --id 250 --memory 4096 --cores 2 --rootfs 24 --port 8780
```

Nicht-interaktiv (Automation):

```bash
CTID=250 CPU=2 RAM=2048 DISK=16 STORAGE=local-lvm \
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)" \
  -- --non-interactive
```

### Was passiert

| Schritt | Detail |
|---|---|
| Vorprüfung | Root + Proxmox-Werkzeuge (`pct`, `pveam`, `pvesm`, `pvesh`); bricht auf dem falschen Host/Container mit klarer Meldung ab |
| Abfragen (interaktiv) | Container-ID, CPU, RAM, Disk, unprivileged (Default ja), optionale statische IP + Gateway, Root-Passwort verdeckt (leer = zufällig generieren) |
| CT-ID | nächste freie ID über `pvesh get /cluster/nextid`; Kollisionen mit **CT und VM** werden geprüft, freie ID automatisch gesucht |
| Hostname | `mediathekloader` (bei mehreren Alt-Containern wird der neueste erkannt) |
| Template | Debian 13 (Fallback 12), Architektur-gefiltert über `pveam available --section system`; Template-Storage automatisch (oder `--template-storage`), `pveam update/download` bei Bedarf, Vol-ID ohne doppeltes `vztmpl:` |
| Storage | Menü mit freiem Platz: **Thin-Pools zuerst, aber nur mit 25 %/min. 5 GB Reserve**; sonst `dir`/`lvm`; reicht nirgends genug Platz, bricht das Script **vor** `pct create` ab; Header-basiertes Parsing (KiB/Bytes), inaktive Storages werden übersprungen |
| Ressourcen | Default 2 vCPU · 2048 MB RAM · 512 MB Swap · 16 GB Disk (per Option änderbar) |
| Features | `unprivileged=1`, `nesting=1,keyctl=1`, `onboot=1` (explizit nachgesetzt), DHCP oder statische IP |
| Dienste | `mediathekloader` (systemd, `User=mediathekloader`, `Restart=always`, Autostart); Update baut die UI neu und startet den Dienst per `daemon-reload` + `restart` |
| Web-UI | `http://<CT-IP>:8780` (Port via `--port`) |
| Log/Sicherheit | `/tmp/mediathekloader-install.log`; Fehler-Trap mit Exit-Code, Zeile, Befehl, Phase, CTID + Container-Logs; `--debug` für `bash -x` |
| Update | `--update` erkennt den Container am Hostnamen, erhält Datenbank/Downloads/`.env` und startet gestoppte Container |

### Optionen

| Option | Bedeutung |
|---|---|
| `--id <id>`, `-ctid <id>` | Container-ID (Default: nächste freie) |
| `--hostname`, `--bridge`, `--ip <CIDR>`, `--port` | Hostname, Netzwerk-Bridge, statische IP, Web-Port |
| `--cores`, `--memory`, `--swap`, `--rootfs` | vCPU, RAM (MB), Swap (MB), Disk (GB) |
| `--storage`, `--template-storage` | Rootfs-Storage / Template-Storage explizit |
| `--update`, `--status`, `--uninstall`, `--force` | Bestehende Installation aktualisieren / Status / löschen / bestehenden Container ignorieren |
| `--non-interactive`, `--yes`, `--debug`, `--help` | Automation, Rückfragen automatisch ja, Trace, Hilfe |

### Status / Update / Deinstall

```bash
# Update (Code + UI neu bauen, Daten & Einstellungen bleiben erhalten)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)" -- --update

# Status (Container, Service, IP, HTTP, Log-Kommando)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)" -- --status

# Deinstallieren (Container inkl. Downloads; fragt nach, non-interactive braucht --yes)
bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)" -- --uninstall
```

---

## 🖥️ Bedienung

- **Downloads**: links suchen (Treffer mit Qualitäts-Chips ★ = höchste) oder URLs einfügen
  (auch YouTube-Playlists); rechts die Warteschlange mit Fortschritt, Pause/Resume,
  Priorität (↑), „Erneut versuchen“ bei Fehlern und „Herunterladen“ pro fertiger Datei.
  Filter nach Status und Textsuche; Löschen und Queue-Leeren mit Bestätigung.
- **Top Aktuell**: kuratierte Filme von mediathekkino.de mit Plakaten, Bewertungen
  und Ablauf-Badges — filtern nach Suche/Genre/Sender/Bewertung/FSK, Detailansicht
  (Poster, Synopsis, Bewertungen, alle Angebote/Sprachspuren) mit Tastaturbedienung
  (ESC schließt, Fokus bleibt im Dialog).
- **Vorschauliste**: Poster-Galerie aller fertigen Downloads mit Download/Löschen.
- **Dateien**: Datei-Manager (Download-Box) — Ordner browsen, filtern, einzeln laden,
  als ZIP exportieren oder mit Bestätigung löschen.
- **Abos**: Serien-Watchlist — Suchbegriffe, die automatisch neue Folgen laden;
  doppelte Abos werden erkannt.
- **Einstellungen**: Zielordner & Jellyfin-Mount, Bibliotheks-Layout, Serien-Erkennung,
  Poster-Quelle (TMDb/TVDb/MVW), Platten-Wächter, parallele Downloads (greift ohne
  Neustart), Qualität, Wiederholungen. Formular mit sichtbaren Labels, passenden
  Eingabetypen (Zahl/Auswahl/Passwort), Inline-Hinweisen, „Ungespeicherte Änderungen“
  und Verwerfen. API-Keys werden maskiert übertragen und nur beim Ausfüllen ersetzt.

Alle Tabs sind direkt verlinkbar (`?tab=downloads|top|gallery|files|watch|settings`),
Browser-Zurück/Vor wechselt zwischen Tabs. Oberfläche auf Deutsch, responsive von
320 px bis 1920 px, Touch-Ziele ≥ 40 px, Eingaben ≥ 16 px auf Mobilgeräten.

---

## 📱 PWA & Offline-Verhalten

- **Manifest + Icons**: `/manifest.webmanifest`, Icons 192×192, 512×512 und
  maskable 512×512, `apple-touch-icon` 180×180; „Zum Home-Bildschirm hinzufügen“
  wird unterstützt.
- **Service Worker** (`/sw.js`): cached App-Shell und gehashte Bundles
  (network-first für Navigation/HTML, cache-first für `/assets/*` und Icons).
  `/api/*` und non-GET werden **nie** gecacht; alte Cache-Versionen werden beim
  Aktivieren gelöscht.
- **Offline (online-only App mit App-Shell)**: Nach erstem Online-Besuch lädt die
  App auch ohne Netz (App-Shell + klare Offline-Meldung „Keine Verbindung zum
  Server …“ mit „Erneut versuchen“). Suche, Downloads, Dateien und Einstellungen
  brauchen den Server im Heimnetz; es gibt keine Fake-Daten und keinen endlosen
  Spinner.
- **Secure Context beachten**: Service Worker und der Chrome-Install-Prompt
  brauchen **HTTPS oder localhost**. Im LAN per `http://<CT-IP>:8780` funktionieren
  Manifest, Icons und iOS-Web-Clip; für volle PWA-Installierbarkeit und
  Handy-Offline einen HTTPS-Reverse-Proxy (Caddy/nginx mit interner CA) oder
  Tailscale davor setzen. Test über SSH-Tunnel auf `localhost`:
  `ssh -N -L 8780:<CT-IP>:8780 root@<PVE-HOST>` → `http://localhost:8780`.

---

## 🍿 Jellyfin einbinden

MediathekLoader legt Dateien standardmäßig in einer Jellyfin-tauglichen Struktur ab:

```
downloads/
  Tatort_ Der Test (2023)/
    Tatort_ Der Test (2023).mp4
    poster.jpg                    ← Cover (TMDb/TVDb oder Mediathek-Thumbnail)
    Tatort_ Der Test (2023).nfo   ← Titel + Jahr, ohne TMDb-Key lesbar
  Serienname/
    poster.jpg                    ← gemeinsames Serien-Cover
    Staffel 01/
      S01E01 - Episodentitel.mp4
      S01E01 - Episodentitel.nfo
      S01E01 - Episodentitel-thumb.jpg
```

- `library_mode=jellyfin`: Ordner pro Film/Serie, `poster.jpg`, `.nfo`,
  `SxxExx - Titel`; `series_format=flat` legt Folgen direkt in den Serienordner.
- `library_mode=flat`: alles flach in den Zielordner, Poster als `<Dateiname>.jpg`.
- `series_detection=0`: alles als Film behandeln.
- Poster-Quelle: `auto` = TMDb → TVDb → Mediathek-Thumbnail; API-Keys optional in
  den Einstellungen (maskiert gespeichert). Poster werden beim Laden über
  `/api/top/image/...` lokal gecacht.

**Pfad im LXC:** `/opt/mediathekloader/data/downloads` (UI: Einstellungen → Jellyfin).
**Einbinden in einen Jellyfin-Container** (gleicher Proxmox-Host):

```bash
pct set <jellyfin-id> -mp0 /opt/mediathekloader/data/downloads,mp=/media/mediathek
```

In Jellyfin den Mount-Pfad (Standard `/media/mediathek`) als Medienbibliothek vom
Typ „Filme“ hinzufügen. Bei einer Jellyfin-**VM** stattdessen den Ordner per
NFS/SMB freigeben und dort mounten.

---

## 🔌 API (für Skripte)

| Methode | Pfad | Zweck |
|---|---|---|
| GET  | `/api/health` | Health-Check (`status`, `version`) |
| GET  | `/api/stats` | Zähler (queued/downloading/done/error/bytes, paused) |
| GET  | `/api/config` | wirksame Konfiguration (Secrets maskiert) + Feld-Metadaten + Jellyfin-Infos |
| POST | `/api/config` | Konfiguration speichern (validiert, 400 bei ungültigen Werten) |
| POST | `/api/search` | `{query}` → Treffer |
| GET  | `/api/top?sort=new\|rating\|expiring` | kuratierte Filme (mediathekkino.de), optional `refresh=true` |
| GET  | `/api/top/image/<poster\|backdrop>/<name>` | TMDb-Bild über lokalen Cache-Proxy |
| GET/POST/DELETE | `/api/watch`, `/api/watch/<id>` | Serien-Abos (Duplikat wird erkannt) |
| POST | `/api/watch/run` | Abos jetzt prüfen |
| GET  | `/api/disk` | freier Speicher + Platten-Wächter-Schwelle |
| GET  | `/api/files`, `/api/files/download` | Datei-Manager (Listen/Download/ZIP) |
| POST | `/api/files/delete` | Datei/Ordner löschen (Path-Traversal-Schutz) |
| POST | `/api/jobs` | `{url,title}` oder `{urls:[...]}` → `{created, skipped, invalid}` |
| POST | `/api/jobs/clear` | Warteschlange leeren (`queued`/`error`; fertige Dateien bleiben) |
| GET  | `/api/jobs` | Job-Liste (`?status=`) |
| GET/DELETE | `/api/jobs/<id>` | Einzelner Job / Job + Dateien löschen |
| POST | `/api/jobs/<id>/bump` | Priorität nach vorn |
| POST | `/api/queue/pause`, `/api/queue/resume` | Warteschlange pausieren/fortsetzen |
| GET  | `/api/file/<id>` | fertige Datei herunterladen (Playlist-Ordner als ZIP) |
| GET  | `/api/poster/<id>` | Vorschaubild |
| GET  | `/api/library` | fertige Dateien, nach Jellyfin-Ordner gruppiert |

---

## 🔐 Sicherheit

- Die Web-UI bindet an `0.0.0.0:8780` und hat **keine Authentifizierung** (bewusst
  fürs LAN; kein Login, kein Admin-Passwort). Nicht aus dem Internet erreichbar
  machen. Hinter Firewall belassen oder Reverse-Proxy mit Basic-Auth/TLS davorsetzen.
- Kein CORS: fremde Webseiten können die LAN-API nicht im Browser eines Nutzers
  aufrufen.
- Der Installer erzeugt ein zufälliges Root-Passwort im Container (verdeckte
  Eingabe oder `CT_PASSWORD`, Anzeige einmal in der Summary; nicht in Logs) und
  setzt es per stdin (`chpasswd`).
- API-Keys (TMDb/TVDb) werden nie im Klartext an die UI zurückgegeben; Logs
  enthalten keine Secrets. App läuft als eigener Systemuser `mediathekloader`
  mit gehärteter systemd-Unit (`NoNewPrivileges`, `ProtectSystem`, `PrivateTmp`).
- Keine Telemetrie/Analytics/Tracker, keine externen Schriften oder CDNs; alle
  UI-Assets werden lokal ausgeliefert. Top-Poster werden über das Backend
  geladen und lokal gecacht, statt den Browser direkt zu TMDb zu schicken.
- **Vor Installation/Update:** Backup bzw. Snapshot der PVE-Konfiguration und
  bestehender Container/VM anlegen (z. B. `vzdump <CTID> --mode snapshot`).

---

## 📋 Produktiv nutzen – Schritt für Schritt

1. **Vorbereiten**: Auf dem Proxmox-Host als root einloggen; `pvesm status` und
   freien Platz prüfen; ggf. Snapshot/Backup vorhandener Container/VM anlegen.
2. **Installieren**: One-Liner oben ausführen. Interaktiv ID, CPU, RAM, Disk,
   unprivileged, optionale statische IP und Root-Passwort bestätigen; Storage im
   Menü wählen (Thin-Pool nur mit Reserve, sonst `dir`/`lvm`). Bei Automation
   `--non-interactive` plus Umgebungsvariablen nutzen.
3. **Erster Start / Zugriff**: Im Browser `http://<CT-IP>:8780` öffnen. Es gibt
   **keinen Login**; die App ist nur im LAN erreichbar. Das angezeigte Root-Passwort
   sicher speichern (Konsole: `pct enter <CTID>`, Passwort danach mit `passwd` ändern).
4. **Netzwerk & HTTPS**: Port 8780 nur im LAN freigeben. Für PWA-Installation und
   Handy-Offline HTTPS davor setzen (Caddy/nginx mit interner CA oder Tailscale);
   `http://<CT-IP>:8780` ist kein Secure Context für Service Worker.
5. **App konfigurieren**: Einstellungen → Zielordner (Standard
   `/opt/mediathekloader/data/downloads`), Jellyfin-Mount-Pfad, Bibliotheks-Layout,
   Serien-Format, parallele Downloads, Platten-Wächter (Standard 1024 MB frei) und
   optional TMDb/TVDb-Keys setzen. Änderungen an Zielordner/Parallelität greifen
   ohne Neustart.
6. **Jellyfin einbinden**: Bind-Mount-Befehl aus Einstellungen → Jellyfin kopieren
   (`pct set <jellyfin-id> -mp0 ...`), Ordner in Jellyfin als „Filme“-Bibliothek
   hinzufügen; Testdatei abspielen und Poster/NFO prüfen.
7. **Backup & Restore testen**: Regelmäßig `vzdump <CTID> --mode snapshot
   --compress zstd` ausführen; Restore in einen Test-Container
   (`pct restore <test-id> <backup>.vma.zst`) einmal durchspielen. Enthalten sind
   DB, Einstellungen und Downloads unter `/opt/mediathekloader/data`.
8. **Updates**: One-Liner mit `-- --update` erneut ausführen; Code und UI werden
   neu gebaut, DB/Downloads/`.env` bleiben erhalten, gestoppte Container werden
   gestartet. Danach `--status` und die Web-UI prüfen.
9. **Monitoring & Reboot**: `... --status` zeigt Container-, Service- und HTTP-Zustand.
   `pct reboot <CTID>` testen; `onboot: 1` ist gesetzt, Service startet automatisch.
   Logs: `pct exec <CTID> -- journalctl -u mediathekloader -n 100`.
10. **Aktualisieren der App-Abhängigkeiten / Neuinstallation**: `--update` baut die
    Python-venv inklusive aktuellem yt-dlp neu; bei Problemen Container mit
    `--uninstall` entfernen und neu installieren (Daten vorher sichern).
11. **Sicherheit**: Keine Portfreigabe ins Internet; keine fremden Inhalte
    weiterverbreiten; API-Keys nur in der UI setzen; Zugriff aufs LAN beschränken.
12. **Deinstallation**: `... --uninstall` löscht Container **inklusive Downloads**.
    Vorher Dateien über die Weboberfläche/das Datei-Management herunterladen oder
    per `vzdump`/`pct push` sichern. Leere Storages im PVE mit `pvesm` prüfen.

---

## ⚖️ Rechtliches

- **Lizenz:** MIT — siehe [LICENSE](LICENSE).
- **Drittkomponenten:** Python/FastAPI/uvicorn (MIT/BSD), SQLite (Public Domain),
  React/Vite (MIT), yt-dlp (Unlicense), ffmpeg (LGPL/GPL je nach Build),
  Debian-Pakete (jeweils eigene Lizenzen). Die vollständigen Lizenzen liegen in
  den jeweiligen Paketen/Upstream-Repositories.
- **Datenquellen:** MediathekViewWeb-API (Suche), mediathekkino.de (kuratierte
  Filmliste), optional TMDb/TVDb (Poster/Metadaten); die Top-Poster werden über
  das Backend geladen und lokal gecacht. Keine Verbindung zu diesen Anbietern
  besteht über die App hinaus; keine Gewähr für Verfügbarkeit/Inhalte.
- **Keine Verbindung zu ARD, ZDF, ARTE, 3sat, KiKa, TMDb oder mediathekkino.de.**
  Alle Marken- und Inhaltsrechte liegen bei den jeweiligen Rechteinhabern.
- **Datenschutz:** Keine Telemetrie, kein Tracking, keine externen Schriften/CDNs.
  Einstellungen, Job-Verlauf und Downloads werden ausschließlich lokal im LXC
  gespeichert; Löschung über die UI (`Löschen`) oder `--uninstall`. Poster-URLs
  werden serverseitig geladen; der Browser kontaktiert das Backend.
- **Eigenverantwortung:** Bitte nur Inhalte herunterladen, für die du die nötigen
  Nutzungsrechte besitzt (private Nutzung). Für öffentlichen/gewerblichen Betrieb
  gelten ggf. Impressum-, Datenschutz- und AV-V-Pflichten; dies ist keine
  Rechtsberatung.
- **Haftung:** Nutzung auf eigenes Risiko; keine Haftung für Datenverlust,
  Portfehlkonfigurationen oder Inhalte Dritter.

---

## 🛠️ Aufbau & Erweiterung (Entwickler)

```
├── install/mediathekloader.sh        # Host-Installer (One-Liner-Ziel)
├── install/mediathekloader-inner.sh  # Installation im LXC (apt, venv, UI-Build, systemd)
├── systemd/mediathekloader.service   # systemd-Unit (Quelle der Wahrheit)
├── src/mediathekloader/              # FastAPI-Backend
│   ├── api.py                        # Routen, PWA-Auslieferung, Datei-API
│   ├── config.py                     # DEFAULTS + FIELD_META (Single Source of Truth)
│   ├── db.py                         # SQLite (WAL, Lock, Migrationen)
│   ├── downloader.py                 # Worker, yt-dlp, Serien-/Jellyfin-Layout
│   ├── search.py / top.py            # MVW-Suche / mediathekkino-Liste
├── web/                              # React + Vite Frontend
│   ├── src/App.jsx                   # Tabs, Deep-Links, Polling, Offline-Banner
│   ├── src/SettingsPanel.jsx         # dynamisches Formular aus /api/config fields
│   ├── src/*.jsx, format.js, api.js  # Panels, Listen, API-Client
│   ├── src/styles.css                # Design-Tokens, Mobile/Desktop, A11y
│   ├── public/manifest.webmanifest   # PWA-Manifest
│   ├── public/sw.js                  # Service Worker (App-Shell/Offline)
│   └── public/icons/                 # 192/512/maskable (per scripts/generate_icons.py)
├── scripts/                          # Kino-Import (opt-in), Icon-Generator
├── test/test_smoke.py                # DB/Config/API/Downloader/PWA-Tests
├── test/harness_installer.sh         # Mock-PVE-Harness
└── test/ui_check.py                  # Playwright UI/PWA/Offline-Check
```

**Qualitätsgates:**

```bash
bash -n install/mediathekloader.sh install/mediathekloader-inner.sh
shellcheck -S warning install/mediathekloader.sh install/mediathekloader-inner.sh test/harness_installer.sh
bash test/harness_installer.sh
cd test && python3 test_smoke.py
cd ../web && npm ci && npm run build
python3 test/ui_check.py http://<instanz>:8780   # Playwright + Chromium
```

**Erweitern:**

- **Neue Einstellung:** nur in `config.py` `DEFAULTS` + `FIELD_META` (Label, Hinweis,
  Gruppe, Typ, Grenzen) ergänzen – die UI rendert das Feld automatisch; Validierung
  in `validate()` ergänzen.
- **Neuer Tab:** Eintrag in `TABS` (`App.jsx`) + Komponente; Deep-Link `?tab=...`
  funktioniert automatisch. Gemeinsame Formatierungen in `format.js` nutzen.
- **Neue API-Route:** in `api.py` **vor** dem SPA-Catch-all registrieren; statische
  Dateien nur über `_dist_file()` ausliefern; Validierung an der Grenze.
- **PWA-Assets:** Icons mit `python3 scripts/generate_icons.py` neu erzeugen; bei
  Strategie-Änderungen `VERSION` in `web/public/sw.js` erhöhen und Manifest prüfen.

---

## 🧪 Tests & Live-Nachweis

**Automatisierte Checks (2026-12-31):**

- `python3 test/test_smoke.py`: 9 Gruppen grün — DB-Roundtrip, Config-Layer,
  parallele DB-Reads (Regression), Validierung/Secret-Maskierung, API-Routen
  inkl. `/api/jobs/clear`-Regression, PWA-Auslieferung (Manifest/Icons/Service
  Worker/SPA-Fallback/404), Top-Bild-Proxy, Serien-Organisation (Jellyfin/flat/
  Serie aus) und Datei-Aufräumen (gemeinsame Serien-Poster bleiben erhalten).
- `bash test/harness_installer.sh`: **ALLE CASES GRÜN** (u. a. `--help` auch via
  `bash -c`, Argument-/Wert-Validierung, ID-Kollision mit VM, nächste freie ID,
  Storage-Fallback/Thin-Pool-Reserve/Bytes-Header/inaktive Storages, Template-
  Arch-Filter amd64, One-Liner-Formen mit/ohne `--`/`$0`, Update-Idempotenz
  ohne Storage-Zugriff, Status, Uninstall-Schutz + `--purge`, Summary-RAW-URL).
- `shellcheck -S warning` für Outer-/Inner-Script und Harness: clean;
  `bash -n` clean; Frontend-Build (`vite build`) grün.
- Playwright (`test/ui_check.py`): 11 Viewports (320/360/375/390/414/430 mobil,
  768/1024/1280/1440/1920) × 6 Tabs ohne horizontale Überläufe, Inputs ≥ 16 px,
  Touch-Ziele ≥ 40 px, kein Konsolenfehler; Manifest, Icons (192/512/maskable,
  apple-touch 180) und Service Worker laden; Offline-App-Shell + Offline-Meldung
  funktionieren. Zusätzliche Interaktionstests: Lösch-Bestätigungen, Filter/Suche,
  Settings-Formular (Typen, Dirty-State, Verwerfen), Browser-Zurück, Modal-Fokus/
  ESC, Datei-Manager, Abo-Duplikat, Fokus-Rahmen.

**Real auf Proxmox VE 9.1.1 getestet (2026-12-31, ProxSmartHome 10.120.1.11,
Code-Commit `8063d3d`):**

- Installation über den **veröffentlichten One-Liner** (`raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh`,
  SHA-256 geprüft, HTTP 200): CT **104** `mediathekloader` @ **10.120.1.99:8780**,
  2 vCPU / 2048 MB RAM / 16 GB Disk auf `local`, `unprivileged: 1`,
  `features: nesting=1,keyctl=1`, `onboot: 1`, `hostname: mediathekloader`.
  Transparenzhinweis: Der erste Lauf lief bei hoher Host-Last (Load ~14) mehrere
  Minuten in `apt`; die lokale SSH-Session traf nach 10 min den Client-Timeout,
  während die Container-Installation weiterlief und erfolgreich abschloss
  (Service aktiv, Web-UI HTTP 200). Alle folgenden Aufrufe desselben
  veröffentlichten One-Liners (`--update`, `--status`) endeten mit **EXIT=0**.
- `systemctl is-active` = `active`, `is-enabled` = `enabled`; HTTP `GET /` = 200,
  `/api/health` = `{"status":"ok","version":"1.0.0"}`.
- **PWA per HTTP:** `/manifest.webmanifest` 200 (`application/manifest+json`),
  `/sw.js` 200 (`text/javascript`), Icons 192/512/maskable + `apple-touch-icon`
  200 (`image/png`); Top-Poster-Proxy `/api/top/image/...` 200 (`image/jpeg`,
  Beispiel 51 792 Bytes).
- **Reboot-Test:** `pct reboot 104` → Service wieder `active`, `onboot: 1`,
  HTTP 200, IP unverändert.
- **Update-Test:** derselbe veröffentlichte One-Liner mit `-- --update` →
  EXIT=0; DB-Hash vor/nach identisch (`352a9bb2…`), `.env` erhalten, Test-Abo
  `LiveTestMarker` blieb erhalten, Service + HTTP grün.
- **UI/PWA/Offline:** `test/ui_check.py` gegen die Live-Instanz über SSH-Tunnel
  auf `http://127.0.0.1:8790` → 11 Viewports × 6 Tabs grün, Service Worker aktiv,
  Offline-Reload zeigt App-Shell + Offline-Meldung. Vorschaubilder der Live-UI:
  `docs/preview.png` (1440×900) und `docs/preview-mobile.png` (390×844).
- **Login:** Die App hat bewusst **keine Authentifizierung**; es gibt kein
  Admin-Passwort. Das Root-Passwort des Containers wird beim Install zufällig
  generiert/verdeckt abgefragt und per `chpasswd` gesetzt (nicht geloggt).
- **Hinweis Test-CT:** CT 104 bleibt als Live-Installation bestehen; ein
  Aufräumen ist nach Rücksprache mit `... --uninstall --yes` möglich.

---

## 📄 Lizenz

MIT — siehe [LICENSE](LICENSE).

---

**Weitere Projekte:** [Self-Hosted on Proxmox – Index](https://github.com/HatchetMan111/selfhosted-on-proxmox)
