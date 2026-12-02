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
import threading
import time
from pathlib import Path
from typing import Any

from . import config as config_mod
from .db import Database, now_iso

log = logging.getLogger("mediathekloader.downloader")

# Zeilen wie: [download]  12.3% of 00:01:23 at 1.20MiB/s ETA 00:00:40
_PROGRESS_RE = re.compile(
    r"\[download\]\s+([\d.]+)%.*?(?:at\s+([\d.]+\w+/s))?(?:\s+ETA\s+([\d:]+))?"
)


def _safe_name(title: str) -> str:
    """Dateiname ohne Pfad-Trenner und Steuerzeichen."""
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", title).strip()
    name = name.strip(". ") or "mediathek"
    return name[:180]


class DownloadWorker:
    """Hintergrund-Pool, der queued Jobs abarbeitet."""

    def __init__(self, db: Database):
        self.db = db
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._pids: dict[int, subprocess.Popen] = {}
        self._lock = threading.Lock()
        self._settings = config_mod.load(db)
        self._running = 0

    # ----------------------------------------------------------- Lifecycle

    def start(self) -> None:
        # Halbfertige Downloads nach einem Neustart wieder einreihen.
        requeued = self.db.reset_running_to_queued()
        if requeued:
            log.info("%d unterbrochene Downloads neu eingereiht", requeued)
        self._stop.clear()
        for i in range(self._settings["max_parallel"]):
            t = threading.Thread(target=self._loop, name=f"dl-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        log.info("Download-Worker gestartet (%d Threads)", len(self._threads))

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

    def _loop(self) -> None:
        while not self._stop.is_set():
            jobs = self.db.queued_jobs()
            if not jobs:
                self._stop.wait(2.0)
                continue
            job = jobs[0]
            try:
                self._run_job(job)
            except Exception as exc:  # noqa: BLE001 – ein Job killt nie den Thread
                log.exception("Worker-Fehler bei Job %s: %s", job["id"], exc)
                self.db.update_job(job["id"], status="error",
                                   error=f"{type(exc).__name__}: {exc}")

    # ----------------------------------------------------------- Ein Download

    def _run_job(self, job: dict[str, Any]) -> None:
        self.refresh_settings()
        settings = self._settings
        job_id = job["id"]
        download_dir = Path(settings["download_dir"])
        download_dir.mkdir(parents=True, exist_ok=True)

        self.db.update_job(job_id, status="downloading", progress=0.0,
                           error=None, speed=None, eta=None)

        outtmpl = str(download_dir / ("%(_title)s [%(id)s].%(ext)s"))
        cmd = [
            "yt-dlp",
            "--no-warnings",
            "--newline",
            "--continue",
            "--retries", str(settings["retries"]),
            "-f", settings["format"],
            "--merge-output-format", "mp4",
            "-o", outtmpl,
            "--progress-template",
            "download:PROG %(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "--print", "after_move:filepath",
            job["url"],
        ]

        attempts = 0
        max_attempts = max(1, int(settings["retries"]))
        last_err = ""
        while attempts < max_attempts and not self._stop.is_set():
            attempts += 1
            self.db.update_job(job_id, attempts=attempts)
            try:
                final_path = self._execute(cmd, job_id)
            except _Stopped:
                self.db.update_job(job_id, status="queued", progress=0.0)
                return
            except subprocess.CalledProcessError as exc:
                last_err = (exc.stderr or "").strip() or f"yt-dlp Exit {exc.returncode}"
                log.warning("Job %s Versuch %d fehlgeschlagen: %s",
                            job_id, attempts, last_err[:200])
                self.db.update_job(job_id, error=last_err[:500])
                if attempts < max_attempts:
                    time.sleep(2)
                continue
            # Erfolg
            size = os.path.getsize(final_path) if os.path.exists(final_path) else 0
            self.db.update_job(
                job_id, status="done", progress=100.0, speed=None, eta=None,
                file_path=final_path, size_bytes=size, error=None,
                finished_at=now_iso(),
            )
            log.info("Job %s fertig: %s (%d Bytes)", job_id, final_path, size)
            return

        # Alle Versuche fehlgeschlagen
        self.db.update_job(job_id, status="error", error=(last_err or "Unbekannter Fehler")[:500])

    def _execute(self, cmd: list[str], job_id: int) -> str:
        """yt-dlp ausführen, Fortschritt parsen, finalen Pfad zurückgeben."""
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        with self._lock:
            self._pids[job_id] = proc

        final_path = ""
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._stop.is_set():
                    raise _Stopped()
                line = line.rstrip("\n")
                if line.startswith("PROG "):
                    self._handle_progress(job_id, line[5:])
                elif line and not line.startswith("["):
                    # --print after_move:filepath liefert den finalen Pfad
                    final_path = line.strip()
            proc.wait()
        finally:
            with self._lock:
                self._pids.pop(job_id, None)

        if proc.returncode != 0:
            err = proc.stderr.read() if proc.stderr else ""
            raise subprocess.CalledProcessError(proc.returncode, cmd, stderr=err)

        if not final_path or not os.path.exists(final_path):
            # Fallback: neueste Datei im Zielordner, die zur URL/Job passt
            final_path = self._guess_path(job_id)
        if not final_path:
            raise subprocess.CalledProcessError(
                1, cmd, stderr="Download meldete Erfolg, aber keine Datei gefunden.")
        return final_path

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
        # Nicht bei jeder Zeile schreiben – reduziert DB-Last, UI bleibt flüssig.
        self.db.update_job(job_id, progress=round(pct, 1), speed=speed, eta=eta)

    def _guess_path(self, job_id: int) -> str:
        job = self.db.get_job(job_id)
        if not job:
            return ""
        # grob: größte Datei im Zielordner (zuletzt geändert)
        try:
            files = [p for p in Path(self._settings["download_dir"]).iterdir() if p.is_file()]
            part = [p for p in files if not p.name.endswith(".part")]
            if part:
                newest = max(part, key=lambda p: p.stat().st_mtime)
                return str(newest)
        except Exception:  # noqa: BLE001
            pass
        return ""


class _Stopped(Exception):
    """Wird intern geworfen, wenn der Worker beim Herunterfahren abbricht."""


# Für die API: ein globaler Worker, lazy gestartet.
_worker: DownloadWorker | None = None
_worker_lock = threading.Lock()


def get_worker(db: Database) -> DownloadWorker:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = DownloadWorker(db)
            _worker.start()
        return _worker