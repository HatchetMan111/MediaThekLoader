# 🎬 MediathekLoader — Proxmox-VE-Installer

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
| Storage | bevorzugt **Thin-Pool** (`local-lvm`), nie die Host-Root-Platte |
| Ressourcen | 2 vCPU · 2048 MB RAM · 512 MB Swap · 8 GB Disk |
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

1. **Suchen** links: Suchbegriff eintippen → Trefferliste mit Kanal + Dauer.
   Einzelne Treffer mit `＋` oder mehrere per Checkbox + „Auswahl laden".
2. **URL einfügen** links: eine oder mehrere direkte Video-URLs (eine pro Zeile).
   Das ist der verlässliche Weg, wenn der MVW-Suchcluster gerade wackelt.
3. **Downloads** rechts: Status (Warteschlange → Lädt → Fertig/Fehler),
   Fortschritt, Tempo, ETA. Fertige Dateien über **Herunterladen** auf den PC.
4. **Einstellungen**: Zielordner, Bibliotheks-Layout, Vorschaubild/Metadaten,
   parallele Downloads, Qualität, Wiederholungen.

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

**Einbinden in einen Jellyfin-Container** (gleicher Proxmox-Host):

```bash
pct set <jellyfin-id> -mp0 /opt/mediathekloader/data/downloads,mp=/media/mediathek
```

In Jellyfin dann `/media/mediathek` als Medienbibliothek vom Typ „Filme"
hinzufügen. Läuft Jellyfin in einer **VM**, stattdessen den Ordner per NFS/SMB
freigeben und dort mounten.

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