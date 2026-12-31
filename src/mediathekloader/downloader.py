"""Download-Worker für MediathekLoader.

Läuft als Hintergrund-Thread in der API. Nimmt Aufträge aus der `jobs`-Tabelle
(Status `queued`) und lädt sie mit **yt-dlp** herunter. Fortschritt, Tempo und
ETA werden aus der `--progress-template`-Ausgabe geparst und in die DB
geschrieben, damit die Oberfläche live mitlesen kann.

Warum yt-dlp und kein eigener HTTP-Client: die Mediathek liefert HLS-Streams
(m3u8), keine simplen MP4-Dateien. yt-dlp (mit ffmpeg) bündelt die Segmente,
erkennt Titel/Qualität und ist der de-facto-Standard dafür.

Reboot-Verhalten: beim Start ruft die API `reset_running_to_queued()` auf –
ein Download, der beim Herunterfahren halb fertig war, wird neu eingereiht
(`--continue` setzt an der Teildatei an).

Sicherheit: URLs kommen aus der Suche oder vom Nutzer. yt-dlp wird *ohne*
Shell ausgeführt (Argumentliste), es findet also keine Shell-Interpretation
statt. Ein Allowlist-Check ist bewusst nicht eingebaut – MediathekLoader ist
ein lokales Werkzeug im LAN ohne Authentifizierung; der Installer warnt davor,
es nach außen zu öffnen.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
import json
from pathlib import Path
from typing import Any, Optional, Tuple

from . import config as config_mod
from .db import Database, now_iso

log = logging.getLogger("mediathekloader.downloader")

# Zeilen wie: [download]  12.3% of 00:01:23 at 1.20MiB/s ETA 00:00:40
_PROGRESS_RE = re.compile(
    r"\[download\]\s+([\d.]+)%.*?(?:at\s+([\d.]+\w+/s))?(?:\s+ETA\s+([\d:]+))?"
)

# TMDb API
_TMDB_BASE = "https://api.themoviedb.org/3"
_TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w500"

# TVDb API (v4)
_TVDB_BASE = "https://api4.thetvdb.com/v4"

# Serien-Erkennung: gängige Patterns für SxxExx, Staffel X Folge Y, etc.
_SERIES_PATTERNS = [
    # S01E02, s01e02, S1E2
    (re.compile(r"\b[Ss](\d{1,2})[Ee](\d{1,2})\b"), lambda m: (int(m.group(1)), int(m.group(2)))),
    # Staffel 1 Folge 2, Staffel 01 Folge 02
    (re.compile(r"\b[Ss]taffel\s+(\d{1,2})\s+[Ff]olge\s+(\d{1,2})\b"), lambda m: (int(m.group(1)), int(m.group(2)))),
    # 1x02, 01x02
    (re.compile(r"\b(\d{1,2})x(\d{1,2})\b"), lambda m: (int(m.group(1)), int(m.group(2)))),
    # Episode 2 (Staffel 1 implizit)
    (re.compile(r"\b[Ee]pisode\s+(\d{1,2})\b"), lambda m: (1, int(m.group(1)))),
    # Folge 2
    (re.compile(r"\b[Ff]olge\s+(\d{1,2})\b"), lambda m: (1, int(m.group(1)))),
]

# Patterns um Serientitel zu extrahieren (alles vor SxxExx/Staffel/Folge)


def _safe_name(title: str) -> str:
    """Dateiname ohne Pfad-Trenner und Steuerzeichen."""
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", title).strip()
    name = name.strip(". ") or "mediathek"
    return name[:180]


def _extract_series_info(title: str) -> Optional[Tuple[str, int, int, Optional[str]]]:
    """
    Extrahiert Serien-Info aus Titel (Roh-Titel, nicht dateisystem-bereinigt).

    Returns:
        (serientitel, staffel, episode, episodentitel) oder None wenn keine Serie erkannt
    """
    if not title:
        return None

    title_clean = title.strip()

    for pattern, extractor in _SERIES_PATTERNS:
        match = pattern.search(title_clean)
        if match:
            season, episode = extractor(match)
            # Serientitel = alles vor dem Pattern
            series_title = title_clean[:match.start()]
            series_title = series_title.strip(" -:_.")
            if not series_title:
                series_title = "Unbekannte Serie"

            # Episodentitel = alles nach dem Pattern (SxxExx - Titel oder SxxExx Titel)
            after = title_clean[match.end():].lstrip(" -:_.").strip()
            episode_title = after if after else None

            return (series_title, season, episode, episode_title)

    return None


def _path_size(path: str) -> int:
    """Größe einer Datei oder Summe eines Ordners (Playlist)."""
    p = Path(path)
    try:
        if p.is_dir():
            return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        if p.exists():
            return p.stat().st_size
    except Exception:  # noqa: BLE001
        pass
    return 0


def _free_mb(path: Path) -> int | None:
    """Freier Speicher (MB) des Dateisystems, auf dem `path` liegt."""
    try:
        import shutil
        return int(shutil.disk_usage(str(path)).free / (1024 * 1024))
    except Exception:  # noqa: BLE001
        return None


def _friendly_error(msg: str) -> str:
    """Übersetzt häufige yt-dlp-Fehler in einen verständlichen Hinweis."""
    low = msg.lower()
    if "http 500" in low or "http 502" in low or "http 503" in low:
        return ("Quelle antwortet mit HTTP 5xx. Bei YouTube hilft meist ein "
                "aktuelleres yt-dlp oder ein späterer Versuch; ÖR-Mediathek-Links "
                "funktionieren in der Regel. Rohmeldung: " + msg[:300])
    if "sign in to confirm" in low or "not a bot" in low:
        return ("YouTube verlangt eine Bestätigung (Bot-Schutz). Bitte später "
                "erneut versuchen oder einen ÖR-Mediathek-Link nutzen. Rohmeldung: "
                + msg[:300])
    if "unsupported url" in low:
        return ("URL wird nicht unterstützt. Bitte einen direkten Video-Link "
                "(mp4/m3u8) oder eine Mediathek-/YouTube-Seite einfügen. Rohmeldung: "
                + msg[:300])
    return msg[:500]


class DownloadWorker:
    """Hintergrund-Pool, der queued Jobs abarbeitet."""

    def __init__(self, db: Database):
        self.db = db
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._pool_threads: list[threading.Thread] = []
        self._pids: dict[int, subprocess.Popen] = {}
        self._lock = threading.Lock()
        self._active = 0
        self._watch_running = False
        self._settings = config_mod.load(db)
        # Fortschritts-Throttle: job_id -> (zuletzt geschriebener %, Zeitstempel)
        self._progress_last: dict[int, tuple[float, float]] = {}
        # TVDb-Token-Cache (Auth nur einmal, Token ~24h gültig)
        self._tvdb_token: Optional[str] = None
        self._tvdb_token_at: float = 0.0

    # ----------------------------------------------------------- Lifecycle

    def start(self) -> None:
        # Halbfertige Downloads nach einem Neustart wieder einreihen.
        requeued = self.db.reset_running_to_queued()
        if requeued:
            log.info("%d unterbrochene Downloads neu eingereiht", requeued)
        self._stop.clear()
        self._ensure_pool_size()
        # Watchlist-Prüfer (Serien-Abos) im Hintergrund.
        wt = threading.Thread(target=self._watch_loop, name="watch", daemon=True)
        wt.start()
        self._threads.append(wt)
        log.info("Download-Worker gestartet (%d Threads)", len(self._threads))

    def _ensure_pool_size(self) -> None:
        """Thread-Pool an `max_parallel` anpassen (greift ohne Neustart)."""
        want = max(1, int(self._settings.get("max_parallel", 2)))
        while sum(1 for t in self._pool_threads if t.is_alive()) < want:
            idx = len(self._pool_threads)
            t = threading.Thread(target=self._loop, name=f"dl-{idx}", daemon=True)
            t.start()
            self._pool_threads.append(t)
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            procs = list(self._pids.values())
        for p in procs:
            try:
                p.terminate()
            except Exception:  # noqa: BLE001
                pass

    def refresh_settings(self) -> None:
        self._settings = config_mod.load(self.db)
        self._ensure_pool_size()

    def cancel(self, job_id: int) -> None:
        """Laufenden yt-dlp-Prozess eines Jobs abbrechen (fürs Löschen)."""
        with self._lock:
            proc = self._pids.get(job_id)
        if proc is not None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            claimed = None
            try:
                self.refresh_settings()
                if self._settings.get("paused"):
                    self._stop.wait(2.0)   # pausiert: keine neuen Downloads
                    continue
                # Thread-Anzahl + laufende Jobs unter demselben Lock prüfen,
                # damit zwei Threads bei max_parallel=1 nicht gleichzeitig starten.
                with self._lock:
                    max_par = max(1, int(self._settings.get("max_parallel", 2)))
                    if self._active < max_par:
                        for cand in self.db.queued_jobs():
                            if self.db.claim_job(cand["id"]):
                                claimed = cand
                                claimed["status"] = "downloading"
                                self._active += 1
                                break
            except Exception as exc:  # noqa: BLE001 – DB kurz weg? Thread am Leben halten
                log.exception("Worker-Schleife: %s", exc)
                self._stop.wait(2.0)
                continue
            if claimed is None:
                self._stop.wait(1.0)
                continue
            try:
                self._run_job(claimed)
            except Exception as exc:  # noqa: BLE001 – ein Job killt nie den Thread
                log.exception("Worker-Fehler bei Job %s: %s", claimed["id"], exc)
                try:
                    if self.db.get_job(claimed["id"]) is not None:
                        self.db.update_job(claimed["id"], status="error",
                                           error=f"{type(exc).__name__}: {exc}")
                except Exception:  # noqa: BLE001
                    pass
            finally:
                with self._lock:
                    self._active = max(0, self._active - 1)
                self._progress_last.pop(claimed["id"], None)

    # ----------------------------------------------------------- Watchlist

    def _watch_loop(self) -> None:
        while not self._stop.is_set():
            self.refresh_settings()
            interval = max(1, int(self._settings.get("watch_interval_min", 60))) * 60
            # In kleinen Stücken schlafen, damit Config-Änderungen schneller greifen
            for _ in range(interval // 10):
                if self._stop.is_set():
                    return
                self._stop.wait(10)
            try:
                self.run_watches()
            except Exception as exc:  # noqa: BLE001
                log.exception("Watchlist-Lauf fehlgeschlagen: %s", exc)

    def run_watches(self) -> int:
        """Alle aktiven Abos prüfen, neue (ungesehene) Treffer einreihen."""
        from . import search as search_mod

        with self._lock:
            if self._watch_running:
                return 0
            self._watch_running = True
        try:
            self.refresh_settings()
            total = 0
            settings = self._settings
            for w in self.db.list_watches():
                if not w.get("active"):
                    continue
                try:
                    res = search_mod.search(w["query"],
                                            limit=int(settings.get("search_limit", 100)),
                                            age_days=int(settings.get("search_age_days", 200)))
                except Exception as exc:  # noqa: BLE001
                    log.exception("Watchlist-Suche fehlgeschlagen: %s", exc)
                    self.db.touch_watch(w["id"], 0)
                    continue
                if not res.get("ok"):
                    log.warning("Abo '%s': Suche fehlgeschlagen: %s", w["query"], res.get("error"))
                    self.db.touch_watch(w["id"], 0)
                    continue
                seen = self.db.seen_urls(w["id"])
                added = 0
                for it in res["results"]:
                    url = it.get("url")
                    if not url or url in seen:
                        continue
                    q = (it.get("qualities") or [{}])[0]
                    job_url = q.get("url") or url
                    if self.db.find_active_by_url(job_url):
                        self.db.mark_seen(w["id"], url)
                        seen.add(url)
                        continue
                    self.db.add_job(
                        title=f"{it['title']} · {q.get('label', '')}".strip(" ·"),
                        url=job_url, source="watch",
                        channel=it.get("channel"), duration=it.get("duration"))
                    self.db.mark_seen(w["id"], url)
                    seen.add(url)
                    added += 1
                self.db.touch_watch(w["id"], added)
                total += added
                if added:
                    log.info("Abo '%s': %d neue Folge(n) eingereiht", w["query"], added)
            return total
        finally:
            with self._lock:
                self._watch_running = False

    # ----------------------------------------------------------- Poster (TMDb/TVDb)

    def _fetch_tmdb_poster(self, title: str, year: Optional[int], is_series: bool,
                           series_title: Optional[str], season: Optional[int]) -> Optional[bytes]:
        """Poster von TMDb laden. Returns Bilddaten (bytes) oder None."""
        api_key = self._settings.get("tmdb_api_key", "")
        if not api_key:
            return None
        
        try:
            # API-Key per Authorization-Header (nicht in URL → keine Leak in Logs)
            headers = {
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            if is_series and series_title:
                # TV Series suchen
                search_url = f"{_TMDB_BASE}/search/tv?query={urllib.parse.quote(series_title)}&language=de-DE"
            else:
                # Film suchen
                search_url = f"{_TMDB_BASE}/search/movie?query={urllib.parse.quote(title)}&language=de-DE"
                if year:
                    search_url += f"&year={year}"
            
            req = urllib.request.Request(search_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            
            results = data.get("results", [])
            if not results:
                return None
            
            # Bestes Ergebnis nehmen (erstes)
            item = results[0]
            poster_path = item.get("poster_path")
            if not poster_path:
                return None
            
            # Poster herunterladen
            img_url = f"{_TMDB_IMAGE_BASE}{poster_path}"
            req = urllib.request.Request(img_url, headers={"User-Agent": "MediathekLoader/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                img_data = resp.read()
            
            return img_data
        except Exception as e:  # noqa: BLE001
            log.debug("TMDb Poster-Fehler: %s", e)
            return None

    def _fetch_tvdb_poster(self, title: str, year: Optional[int], is_series: bool,
                           series_title: Optional[str], season: Optional[int]) -> Optional[bytes]:
        """Poster von TVDb laden (v4 API). Returns Bilddaten (bytes) oder None."""
        api_key = self._settings.get("tvdb_api_key", "")
        pin = self._settings.get("tvdb_pin", "")
        if not api_key:
            return None
        
        try:
            # Token aus Cache (20h gültig), sonst neu holen
            now = time.time()
            token = self._tvdb_token
            if not token or (now - self._tvdb_token_at) > 20 * 3600:
                auth_url = f"{_TVDB_BASE}/login"
                payload = {"apikey": self._settings.get("tvdb_api_key")}
                if pin:
                    payload["pin"] = pin
                auth_data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(auth_url, data=auth_data,
                                           headers={"Content-Type": "application/json", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    auth_data = json.loads(resp.read().decode("utf-8"))
                token = auth_data.get("data", {}).get("token")
                if not token:
                    return None
                self._tvdb_token = token
                self._tvdb_token_at = now
            
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            
            if is_series and series_title:
                # Serie suchen
                search_url = f"{_TVDB_BASE}/search?query={urllib.parse.quote(series_title)}&type=series"
            else:
                # Film suchen (TVDb ist primär für Serien)
                return None
            
            req = urllib.request.Request(search_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            
            results = data.get("data", [])
            if not results:
                return None
            
            # Erste Serie nehmen
            series = results[0]
            series_id = series.get("tvdb_id")
            if not series_id:
                return None
            
            # Poster holen
            artwork_url = f"{_TVDB_BASE}/series/{series_id}/artworks?type=poster"
            req = urllib.request.Request(artwork_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            
            artworks = data.get("data", [])
            if not artworks:
                return None
            
            # Bestes Poster (erstes)
            poster_url = artworks[0].get("image")
            if not poster_url:
                return None
            
            # Poster herunterladen
            req = urllib.request.Request(poster_url, headers={"User-Agent": "MediathekLoader/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                img_data = resp.read()
            
            return img_data
        except Exception as e:  # noqa: BLE001
            log.debug("TVDb Poster-Fehler: %s", e)
            return None

    def _fetch_poster(self, title: str, year: Optional[int], is_series: bool,
                      series_title: Optional[str], season: Optional[int]) -> Optional[bytes]:
        """Poster basierend auf Config laden (TMDb > TVDb > MVW)."""
        provider = self._settings.get("poster_provider", "auto")
        
        # TMDb versuchen
        if provider in ("auto", "tmdb"):
            img = self._fetch_tmdb_poster(title, year, is_series, series_title, season)
            if img:
                return img
        
        # TVDb versuchen
        if provider in ("auto", "tvdb"):
            img = self._fetch_tvdb_poster(title, year, is_series, series_title, season)
            if img:
                return img
        
        return None

    # ----------------------------------------------------------- Ein Download

    def _run_job(self, job: dict[str, Any]) -> None:
        self.refresh_settings()
        settings = self._settings
        job_id = job["id"]
        download_dir = Path(settings["download_dir"])
        download_dir.mkdir(parents=True, exist_ok=True)

        # Platten-Wächter: vor dem Start prüfen, ob genug frei ist.
        min_mb = int(settings.get("min_free_mb", 0))
        if min_mb > 0:
            free_mb = _free_mb(download_dir)
            if free_mb is not None and free_mb < min_mb:
                msg = (f"Zu wenig freier Speicher: {free_mb} MB frei, "
                       f"{min_mb} MB nötig. Download nicht gestartet.")
                log.warning("Job %s: %s", job_id, msg)
                self.db.update_job(job_id, status="error", error=msg)
                return

        self.db.update_job(job_id, status="downloading", progress=0.0,
                           error=None, speed=None, eta=None)

        # Roh-Dateien landen erst in einem JEWEILS EIGENEN staging-Ordner pro
        # Job (staging/<id>/). So ist die fertige Datei eindeutig auffindbar –
        # ohne --print (das --quiet impliziert und den Fortschritt verschluckt).
        staging = download_dir / ".staging" / str(job_id)
        staging.mkdir(parents=True, exist_ok=True)
        is_pl = bool(job.get("is_playlist"))
        if is_pl:
            # Playlist: pro Video eine Datei mit fortlaufendem Index.
            outtmpl = str(staging / "%(playlist_index)02d - %(title)s.%(ext)s")
        else:
            outtmpl = str(staging / ("%(_title)s [%(id)s].%(ext)s"))

        # yt-dlp über DASSELBE Python aufrufen (venv), nicht als nacktes
        # "yt-dlp" – der systemd-Service hat die venv nicht im PATH
        # (ProtectSystem=full), wodurch "yt-dlp" nicht gefunden wird.
        # KEIN --print: das impliziert --quiet und unterdrückt die
        # --progress-template-Ausgabe → UI bliebe bei 0 %.
        # Format: "best" ist bei YouTube problematisch (kein Merge möglich) →
        # "bestvideo*+bestaudio/best" nimmt getrennte Streams und fällt auf best
        # zurück, wenn kein Merge geht. Für die Mediathek liefert das ebenfalls
        # die beste verfügbare Qualität.
        fmt = settings["format"]
        if fmt in ("best", "", None):
            fmt = "bestvideo*+bestaudio/best"

        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--no-warnings",
            "--newline",
            "--continue",
            # Playlist oder Einzelvideo: --no-playlist würde die Liste abschneiden.
            "--yes-playlist" if is_pl else "--no-playlist",
            "--socket-timeout", "30",   # gegen endloses Hängen bei totem Stream
            "--fragment-retries", "3",
            "--concurrent-fragments", "2",  # HLS bündeln (2 = ruhigere Fortschrittsanzeige)
            "--retries", str(settings["retries"]),
            "-f", fmt,
            "--merge-output-format", "mp4",
            "-o", outtmpl,
            "--write-info-json",
            "--progress-template",
            "download:PROG %(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
        ]
        if settings.get("write_thumbnails"):
            cmd += ["--write-thumbnail", "--convert-thumbnails", "jpg"]
        if settings.get("embed_metadata"):
            # Nur Metadaten einbetten, KEIN --embed-thumbnail: das schlägt bei
            # manchen Quellen als "Postprocessing: Conversion failed!" fehl.
            # poster.jpg + nfo übernehmen das Cover für Jellyfin ohnehin.
            cmd += ["--embed-metadata"]
        cmd.append(job["url"])

        attempts = 0
        max_attempts = max(1, int(settings["retries"]))
        last_err = ""
        while attempts < max_attempts and not self._stop.is_set():
            # Gelöschter Job: nicht weiter versuchen (Download wurde abgebrochen)
            if self.db.get_job(job_id) is None:
                log.info("Job %s wurde gelöscht – Abbruch", job_id)
                self._cleanup_staging(staging)
                return
            attempts += 1
            self.db.update_job(job_id, attempts=attempts)
            try:
                raw_path = self._execute(cmd, job_id, staging, is_pl)
            except _Stopped:
                # Beim Herunterfahren angehalten: Teildatei behalten, damit
                # --continue nach dem Neustart weiterläuft.
                self.db.update_job(job_id, status="queued", progress=0.0)
                return
            except subprocess.CalledProcessError as exc:
                last_err = (exc.stderr or "").strip() or f"yt-dlp Exit {exc.returncode}"
                last_err = _friendly_error(last_err)
                log.warning("Job %s Versuch %d fehlgeschlagen: %s",
                            job_id, attempts, last_err[:200])
                if self.db.get_job(job_id) is None:
                    self._cleanup_staging(staging)
                    return
                self.db.update_job(job_id, error=last_err[:500])
                # staging NICHT vor jedem Versuch löschen: --continue setzt an
                # der Teildatei an. Erst nach dem letzten Fehlversuch aufräumen.
                if attempts < max_attempts:
                    time.sleep(2)
                continue
            # Erfolg → in die Bibliothek einsortieren (Playlist = ganzer Ordner)
            try:
                if is_pl:
                    final_path, poster_path, year, library_path = self._finalize_playlist(
                        staging, job, download_dir)
                else:
                    final_path, poster_path, year, library_path = self._organize(
                        raw_path, job, settings, download_dir)
            except Exception as exc:  # noqa: BLE001 – Layout-Fehler killt Job nicht
                log.exception("Einsortieren fehlgeschlagen (Job %s): %s", job_id, exc)
                final_path, poster_path, year, library_path = raw_path, None, None, None
            if not is_pl:
                self._cleanup_staging(staging)  # leeren staging-Ordner entfernen
            size = _path_size(final_path)
            self.db.update_job(
                job_id, status="done", progress=100.0, speed=None, eta=None,
                file_path=final_path, poster_path=poster_path, year=year,
                library_path=library_path, size_bytes=size, error=None,
                finished_at=now_iso(),
            )
            log.info("Job %s fertig: %s (%d Bytes)", job_id, final_path, size)
            return

        # Alle Versuche fehlgeschlagen (oder Worker gestoppt)
        self._cleanup_staging(staging)
        if self._stop.is_set() and not last_err:
            self.db.update_job(job_id, status="queued", progress=0.0)
            return
        self.db.update_job(job_id, status="error", error=(last_err or "Unbekannter Fehler")[:500])

    def _finalize_playlist(self, staging: Path, job: dict[str, Any],
                           download_dir: Path) -> tuple[str, None, int | None, str]:
        """Playlist-Staging-Ordner in die Bibliothek verschieben.

        Rückgabe: (pfad-zum-Ordner, None, jahr, ordner). Der Ordner enthält
        alle Folgen; /api/file zippt ihn beim Download.
        """
        name = _safe_name(job.get("title") or "Playlist")
        dest = download_dir / name
        if dest.exists():
            dest = download_dir / f"{name} [{job['id']}]"
        dest.mkdir(parents=True, exist_ok=True)
        year: int | None = None
        for p in sorted(staging.iterdir()):
            if not p.is_file():
                continue
            if p.name.endswith(".info.json") and year is None:
                try:
                    import json
                    info = json.loads(p.read_text(encoding="utf-8"))
                    year = self._extract_year(info, job)
                except Exception:  # noqa: BLE001
                    pass
            p.replace(dest / p.name)
        try:
            staging.rmdir()
        except Exception:  # noqa: BLE001
            pass
        return str(dest), None, year, str(dest)

    @staticmethod
    def _cleanup_staging(staging: Path) -> None:
        """job-eigenen staging-Ordner leeren (Dateien + .part) und entfernen."""
        import shutil
        try:
            if staging.is_dir():
                shutil.rmtree(staging, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------- Einsortieren / Cover

    def _organize(self, raw_path: str, job: dict[str, Any], settings: dict[str, Any],
                  download_dir: Path) -> tuple[str, str | None, int | None, str | None]:
        """Datei aus dem staging in die Bibliothek räumen.

        Liest die von yt-dlp geschriebene `.info.json` (Titel, Jahr), prüft auf
        Serien-Pattern (SxxExx, Staffel X Folge Y), legt bei library_mode='jellyfin'
        einen Ordner `<Serientitel>/Staffel XX/` an, benennt Datei nach `SxxExx - Titel`
        und schreibt Poster + NFO. Rückgabe: (final_path, poster_path, year, library_path).
        """
        src = Path(raw_path)
        info = self._read_info(src)
        # Roh-Titel für Metadaten-Suche (TMDb/TVDb) behalten; erst für Pfade
        # und Dateinamen bereinigen.
        raw_title = (info.get("title") or job.get("title") or src.stem).strip()
        year = self._extract_year(info, job)
        safe_title = _safe_name(raw_title)

        # Serien-Erkennung (über die Einstellung abschaltbar)
        series_info = None
        if settings.get("series_detection"):
            series_info = _extract_series_info(raw_title)
        if series_info:
            series_title_raw, season, episode, episode_title_raw = series_info
            is_series = True
        else:
            series_title_raw = None
            season = episode = None
            episode_title_raw = None
            is_series = False

        suffix = src.suffix or ".mp4"
        jellyfin = settings.get("library_mode") == "jellyfin"
        poster_dir: Path | None = None
        series_root: Path | None = None
        ep_title_for_nfo: str | None = None
        if jellyfin:
            if is_series and series_title_raw:
                series_name = _safe_name(series_title_raw)
                ep_title = _safe_name(episode_title_raw or raw_title)
                ep_title_for_nfo = episode_title_raw or raw_title
                series_root = download_dir / series_name
                if settings.get("series_format", "jellyfin") == "flat":
                    # Flach: alle Folgen direkt im Serienordner
                    lib_dir = series_root
                    lib_dir.mkdir(parents=True, exist_ok=True)
                    final = lib_dir / f"S{season:02d}E{episode:02d} - {ep_title}{suffix}"
                    library_path = str(lib_dir)
                else:
                    # Jellyfin: <Serientitel>/Staffel XX/
                    lib_dir = series_root / f"Staffel {season:02d}"
                    lib_dir.mkdir(parents=True, exist_ok=True)
                    final = lib_dir / f"S{season:02d}E{episode:02d} - {ep_title}{suffix}"
                    library_path = str(lib_dir)
                poster_dir = series_root
            else:
                # Film: <Titel> (<Jahr>)/
                folder_name = f"{safe_title} ({year})" if year else safe_title
                lib_dir = download_dir / folder_name
                lib_dir.mkdir(parents=True, exist_ok=True)
                final = lib_dir / f"{folder_name}{suffix}"
                library_path = str(lib_dir)
                poster_dir = lib_dir
        else:
            final = self._unique_path(download_dir / src.name, job.get("id"))
            library_path = None
            poster_dir = None

        # Thumbnail aus staging sichern (bevor MP4 verschoben wird)
        staged_thumb = None
        if settings.get("write_thumbnails"):
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                cand = src.with_suffix(ext)
                if cand.exists():
                    staged_thumb = cand
                    break

        # MP4 verschieben (staging → Ziel)
        if src.resolve() != final.resolve():
            if final.exists():
                final = self._unique_path(final, job.get("id"))
            src.replace(final)

        # Poster: TMDb/TVDb bevorzugt, Fallback MVW-Thumbnail
        poster_path = None
        if settings.get("write_thumbnails"):
            img_data = self._fetch_poster(raw_title, year, is_series,
                                          series_title_raw, season)
            if is_series and poster_dir is not None:
                # Jellyfin: Serien-Cover im Serienordner, Episodenbild daneben
                if staged_thumb is not None:
                    try:
                        ep_thumb = final.with_name(final.stem + "-thumb.jpg")
                        staged_thumb.replace(ep_thumb)
                        poster_path = str(ep_thumb)
                    except Exception:  # noqa: BLE001
                        pass
                if img_data:
                    poster = poster_dir / "poster.jpg"
                    try:
                        poster.write_bytes(img_data)
                        poster_path = poster_path or str(poster)
                    except Exception:  # noqa: BLE001
                        pass
            else:
                # Flaches Layout: Poster neben der Datei (<name>.jpg), damit
                # nicht alle Filme dieselbe poster.jpg überschreiben.
                poster_target = (poster_dir / "poster.jpg") if poster_dir is not None \
                    else final.with_suffix(".jpg")
                if img_data:
                    try:
                        poster_target.write_bytes(img_data)
                        poster_path = str(poster_target)
                    except Exception:  # noqa: BLE001
                        pass
                if not poster_path and staged_thumb:
                    try:
                        staged_thumb.replace(poster_target)
                        poster_path = str(poster_target)
                    except Exception:  # noqa: BLE001
                        pass

        # .nfo schreiben (Titel/Jahr/Staffel/Episode) – Jellyfin liest das ohne TMDb
        if jellyfin:
            nfo_title = ep_title_for_nfo if is_series else raw_title
            self._write_nfo(final, nfo_title or safe_title, year, info,
                            is_series, series_title_raw, season, episode)

        # info-json aufräumen (bleibt nur im staging, stört Jellyfin nicht)
        self._cleanup_sidecars(src, final)
        return str(final), poster_path, year, library_path

    @staticmethod
    def _unique_path(path: Path, job_id: Any = None) -> Path:
        """Freien Dateinamen finden (bestehende Dateien nicht überschreiben)."""
        if not path.exists():
            return path
        stem, suffix = path.stem, path.suffix
        candidate = path.with_name(f"{stem} [{job_id}]{suffix}" if job_id else f"{stem} (2){suffix}")
        idx = 2
        while candidate.exists():
            candidate = path.with_name(f"{stem} ({idx}){suffix}")
            idx += 1
        return candidate

    def _read_info(self, src: Path) -> dict[str, Any]:
        import json

        for cand in (src.with_suffix(".info.json"), Path(str(src) + ".info.json")):
            if cand.exists():
                try:
                    return json.loads(cand.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    return {}
        return {}

    @staticmethod
    def _extract_year(info: dict[str, Any], job: dict[str, Any]) -> int | None:
        # upload_date = YYYYMMDD; release_year kommt teils direkt
        for key in ("release_year", "year"):
            val = info.get(key)
            if val:
                try:
                    return int(val)
                except (TypeError, ValueError):
                    pass
        up = str(info.get("upload_date") or "")
        if len(up) >= 4 and up[:4].isdigit():
            return int(up[:4])
        return None

    def _write_nfo(self, final: Path, title: str, year: int | None, info: dict[str, Any],
                   is_series: bool = False, series_title: Optional[str] = None,
                   season: Optional[int] = None, episode: Optional[int] = None) -> None:
        import html

        nfo = final.with_suffix(".nfo")
        y = f"<year>{year}</year>" if year else ""
        plot = info.get("description") or ""
        plot = html.escape(str(plot))[:2000]
        
        if is_series:
            # TV Show NFO
            se = f"<season>{season}</season>\n  <episode>{episode}</episode>" if season and episode else ""
            show_title = html.escape(series_title)
            ep_title = html.escape(title)
            nfo.write_text(
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                "<episodedetails>\n"
                f"  <title>{ep_title}</title>\n"
                f"  <showtitle>{html.escape(series_title)}</showtitle>\n"
                f"  {se}\n"
                f"  {y}\n"
                f"  <plot>{plot}</plot>\n"
                "</episodedetails>\n",
                encoding="utf-8",
            )
        else:
            # Movie NFO
            nfo.write_text(
                "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                "<movie>\n"
                f"  <title>{html.escape(title)}</title>\n"
                f"  {y}\n"
                f"  <plot>{plot}</plot>\n"
                "</movie>\n",
                encoding="utf-8",
            )

    @staticmethod
    def _cleanup_sidecars(src: Path, final: Path) -> None:
        # Bewusst per startswith statt glob: der Dateiname kann Klammern
        # enthalten ([abc123]), die glob als Zeichenklasse deuten würde.
        prefix = src.stem
        for p in src.parent.iterdir():
            if not p.name.startswith(prefix):
                continue
            if p == src or p == final:
                continue
            if p.suffix in (".json", ".jpg", ".jpeg", ".png", ".webp"):
                try:
                    p.unlink()
                except Exception:  # noqa: BLE001
                    pass

    def _execute(self, cmd: list[str], job_id: int, staging: Path,
                 is_playlist: bool = False) -> str:
        """yt-dlp ausführen, Fortschritt parsen, finalen Pfad zurückgeben.

        Einzelvideo: größte Video-Datei im staging-Ordner.
        Playlist: der staging-Ordner selbst (enthält alle Folgen).
        """
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        with self._lock:
            self._pids[job_id] = proc

        # stderr parallel entleeren (sonst Deadlock bei vollem Pipe-Puffer).
        # Nur die letzten Zeilen für die Fehlerausgabe behalten.
        from collections import deque
        err_lines: deque[str] = deque(maxlen=30)

        def _drain_stderr():
            if proc.stderr is None:
                return
            for ln in proc.stderr:
                err_lines.append(ln.rstrip())

        drain = threading.Thread(target=_drain_stderr, name=f"err-{job_id}", daemon=True)
        drain.start()

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._stop.is_set():
                    raise _Stopped()
                line = line.rstrip("\n")
                if line.startswith("PROG "):
                    self._handle_progress(job_id, line[5:])
            proc.wait()
        except _Stopped:
            self._terminate(proc)
            raise
        except Exception:
            self._terminate(proc)
            raise
        finally:
            if proc.poll() is None:
                self._terminate(proc)
            with self._lock:
                self._pids.pop(job_id, None)
            drain.join(timeout=2)

        if proc.returncode != 0:
            err = "\n".join(err_lines).strip()
            raise subprocess.CalledProcessError(proc.returncode, cmd, stderr=err)

        if is_playlist:
            return str(staging)
        final_path = self._find_media(staging)
        if not final_path:
            raise subprocess.CalledProcessError(
                1, cmd, stderr="Download meldete Erfolg, aber keine Datei gefunden.")
        return final_path

    @staticmethod
    def _terminate(proc: subprocess.Popen) -> None:
        """Prozess sauber beenden; notfalls nach 5 s killen."""
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _find_media(staging: Path) -> str:
        """Größte fertige Video-Datei im job-eigenen staging-Ordner."""
        vids = (".mp4", ".mkv", ".webm", ".m4v")
        try:
            files = [p for p in staging.iterdir()
                     if p.is_file() and p.suffix.lower() in vids]
        except FileNotFoundError:
            return ""
        if not files:
            return ""
        return str(max(files, key=lambda p: p.stat().st_size))

    def _handle_progress(self, job_id: int, payload: str) -> None:
        parts = payload.split("|")
        pct = 0.0
        speed = None
        eta = None
        if parts and parts[0].strip().endswith("%"):
            try:
                pct = float(parts[0].strip().rstrip("%"))
            except ValueError:
                pct = 0.0
        if len(parts) > 1 and parts[1].strip():
            speed = parts[1].strip()
        if len(parts) > 2 and parts[2].strip():
            eta = parts[2].strip()
        # Throttle: DB-Schreiben kostet – nur bei ≥1% Änderung oder ≥1s Abstand
        now = time.time()
        last = self._progress_last.get(job_id, (0.0, 0.0))
        if pct - last[0] < 1.0 and (now - last[1]) < 1.0 and pct < 100:
            return
        self._progress_last[job_id] = (pct, now)
        self.db.update_job(job_id, progress=round(pct, 1), speed=speed, eta=eta)


class _Stopped(Exception):
    """Wird intern geworfen, wenn der Worker beim Herunterfahren abbricht."""


# Für die API: ein globaler Worker, lazy gestartet.
_worker: DownloadWorker | None = None
_worker_lock = threading.Lock()


def get_worker(db: Database) -> DownloadWorker:
    global _worker
    with _worker_lock:
        if _worker is not None and _worker.db.path != db.path:
            # Andere Datenbank (z. B. Test-Client): alten Worker sauber ersetzen.
            _worker.stop()
            _worker = None
        if _worker is None:
            _worker = DownloadWorker(db)
            _worker.start()
        return _worker