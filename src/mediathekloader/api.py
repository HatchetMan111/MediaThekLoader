"""MediathekLoader – FastAPI-Anwendung.

Liefert die gebaute `web/dist` als statisches Frontend aus und darunter die
JSON-API. Bindet an 0.0.0.0 (LAN-erreichbar) – bewusst ohne Authentifizierung;
der Installer weist darauf hin.

Endpunkte:
  GET    /api/health
  GET    /api/stats
  GET    /api/config            Wirksame Konfiguration (maskiert)
  POST   /api/config            Konfiguration speichern
  POST   /api/search            Mediathek durchsuchen {query}
  POST   /api/jobs              Job anlegen {title,url,source,...} oder {urls:[...]}
  GET    /api/jobs              Job-Liste (optional ?status=)
  GET    /api/jobs/<id>         Einzelner Job
  DELETE /api/jobs/<id>         Job löschen
  GET    /api/file/<id>         Datei herunterladen (nur wenn status=done)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config as config_mod
from . import search as search_mod
from . import top as top_mod
from .db import Database
from .downloader import get_worker

log = logging.getLogger("mediathekloader.api")

DB_PATH = os.environ.get("MEDIATHEKLOADER_DB", "/opt/mediathekloader/data/mediathekloader.db")
WEB_DIST = Path(os.environ.get("MEDIATHEKLOADER_WEB", "/opt/mediathekloader/web/dist"))
HOST = os.environ.get("MEDIATHEKLOADER_HOST", "0.0.0.0")
PORT = int(os.environ.get("MEDIATHEKLOADER_PORT", "8780"))


def _dir_size(p: Path) -> int:
    try:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except Exception:  # noqa: BLE001
        return 0


def _is_playlist(url: str, override) -> bool:
    """Playlist erkennen: explizite Angabe gewinnt, sonst an der URL (`list=`)."""
    if override is not None:
        return bool(override)
    u = (url or "").lower()
    return ("list=" in u) or ("/playlist" in u) or ("&index=" in u and "list=" in u)


def _cleanup_temp(path: Path) -> None:
    """Temporäres ZIP-Verzeichnis nach dem Senden entfernen."""
    import shutil
    try:
        shutil.rmtree(path.parent, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass


def _make_zip(folder: Path, background: BackgroundTasks) -> FileResponse:
    """Ordner als ZIP packen; Temp-Dateien werden nach dem Senden gelöscht."""
    import shutil
    import tempfile

    tmpdir = Path(tempfile.mkdtemp())
    tmp = tmpdir / f"{folder.name}.zip"
    shutil.make_archive(str(tmp.with_suffix("")), "zip", root_dir=str(folder))
    background.add_task(_cleanup_temp, tmp)
    return FileResponse(str(tmp), filename=f"{folder.name}.zip",
                        media_type="application/zip")


def _purge_job_files(job: dict) -> None:
    """Dateien eines Jobs von der Platte löschen (MP4, Poster, nfo, Ordner)."""
    import shutil

    removed: list[str] = []
    fp = job.get("file_path")
    if fp:
        p = Path(fp)
        try:
            if p.is_dir():
                shutil.rmtree(p)          # Playlist-Ordner
                removed.append(str(p))
            else:
                for cand in (p, Path(fp).with_suffix(".nfo")):
                    if cand.exists():
                        cand.unlink()
                        removed.append(str(cand))
        except Exception:  # noqa: BLE001
            pass
    pp = job.get("poster_path")
    if pp:
        try:
            p = Path(pp)
            if p.exists():
                p.unlink()
                removed.append(str(p))
        except Exception:  # noqa: BLE001
            pass
    # Jellyfin-Ordner entfernen, wenn er jetzt leer ist
    lp = job.get("library_path")
    if lp:
        try:
            d = Path(lp)
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except Exception:  # noqa: BLE001
            pass
    # job-eigenes staging aufräumen
    if fp:
        try:
            stage = Path(fp).parent
            if stage.name == str(job["id"]) and stage.parent.name == ".staging":
                for p in stage.iterdir():
                    p.unlink()
                stage.rmdir()
        except Exception:  # noqa: BLE001
            pass
    if removed:
        log.info("Job %s: Dateien gelöscht: %s", job["id"], removed)


def create_app(db_path: str = DB_PATH) -> FastAPI:
    app = FastAPI(
        title="MediathekLoader",
        description="Lokaler Downloader für die öffentliche Mediathek",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    db = Database(db_path)
    # Worker starten (requeuet halbfertige Downloads nach Neustart).
    get_worker(db)

    # ----------------------------------------------------------- Basis

    @app.get("/api/health")
    def health():
        return {"status": "ok", "database": db_path}

    @app.get("/api/stats")
    def stats():
        s = db.stats()
        s["paused"] = bool(config_mod.load(db).get("paused"))
        return s

    # ----------------------------------------------------------- Konfiguration

    @app.get("/api/config")
    def get_config():
        cfg = config_mod.load(db)
        return {
            "config": config_mod.public_view(cfg),
            "jellyfin": {
                "download_dir": cfg["download_dir"],
                "library_mode": cfg["library_mode"],
                "mount_path": cfg.get("jellyfin_mount_path", "/media/mediathek"),
                "hint": ("Pfad im LXC. In Jellyfin als Medienordner einbinden – "
                         "den Container-Ordner per pct-Bind-Mount oder NFS "
                         "durchreichen. Im Jellyfin-Container ist der Pfad: " + cfg.get("jellyfin_mount_path", "/media/mediathek")),
            },
        }

    @app.post("/api/config")
    def set_config(payload: dict):
        changed = config_mod.save(db, payload or {})
        get_worker(db).refresh_settings()
        cfg = config_mod.load(db)
        return {
            "changed": changed,
            "config": config_mod.public_view(cfg),
            "jellyfin": {
                "download_dir": cfg["download_dir"],
                "library_mode": cfg["library_mode"],
                "mount_path": cfg.get("jellyfin_mount_path", "/media/mediathek"),
                "hint": ("Pfad im LXC. In Jellyfin als Medienordner einbinden – "
                         "den Container-Ordner per pct-Bind-Mount oder NFS "
                         "durchreichen. Im Jellyfin-Container ist der Pfad: " + cfg.get("jellyfin_mount_path", "/media/mediathek")),
            },
        }

    # ----------------------------------------------------------- Suche

    @app.post("/api/search")
    def do_search(payload: dict):
        query = (payload or {}).get("query", "")
        settings = config_mod.load(db)
        result = search_mod.search(
            query,
            limit=int(settings["search_limit"]),
            age_days=int(settings["search_age_days"]),
        )
        return result

    # ----------------------------------------------------------- Top Aktuell

    @app.get("/api/top")
    def get_top(sort: str = "new", limit: int = Query(120, ge=1, le=500),
                refresh: bool = False):
        """Kuratierte Filme von mediathekkino.de (mit direkten Video-URLs)."""
        try:
            result = top_mod.get_top(sort=sort if sort in ("new", "rating", "expiring") else "new",
                                     force=refresh)
        except top_mod.TopError as exc:
            raise HTTPException(502, f"Top-Liste nicht ladbar: {exc}") from exc
        result["items"] = result["items"][:limit]
        return result

    # ----------------------------------------------------------- Jobs

    @app.post("/api/jobs")
    def add_jobs(payload: dict):
        payload = payload or {}
        created: list[int] = []
        skipped: list[str] = []  # URLs, die bereits existieren (Dedupe)
        # Sammel-Upload (mehrere Treffer / mehrere URLs)
        def _add_one(title, url, source, channel, duration, playlist):
            if not url:
                return
            existing = db.find_active_by_url(url)
            if existing:
                skipped.append(url)
                return
            created.append(db.add_job(title=title, url=url, source=source,
                                      channel=channel, duration=duration,
                                      is_playlist=_is_playlist(url, playlist)))

        urls = payload.get("urls")
        if isinstance(urls, list):
            for entry in urls:
                if isinstance(entry, dict):
                    url = entry.get("url")
                    title = entry.get("title") or url
                    channel = entry.get("channel")
                    duration = entry.get("duration")
                    source = entry.get("source", "search")
                    playlist = entry.get("playlist")
                else:
                    url, title, channel, duration, source = str(entry), str(entry), None, None, "link"
                    playlist = None
                _add_one(title, url, source, channel, duration, playlist)
        else:
            url = payload.get("url")
            if not url:
                raise HTTPException(400, "Keine URL übergeben.")
            _add_one(payload.get("title") or url, url,
                     payload.get("source", "link"), payload.get("channel"),
                     payload.get("duration"), payload.get("playlist"))
        return {"created": created, "skipped": skipped}

    @app.get("/api/jobs")
    def list_jobs(status: str | None = None, limit: int = Query(500, ge=1, le=2000)):
        return db.list_jobs(status=status, limit=limit)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: int):
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job nicht gefunden.")
        return job

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: int):
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job nicht gefunden.")
        # Laufenden Download abbrechen, Zeile löschen UND Dateien von der Platte
        # entfernen (sonst läuft die kleine Root-Disk voll).
        get_worker(db).cancel(job_id)
        _purge_job_files(job)
        db.delete_job(job_id)
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/bump")
    def bump_job(job_id: int):
        if not db.get_job(job_id):
            raise HTTPException(404, "Job nicht gefunden.")
        return {"priority": db.bump_priority(job_id)}

    @app.post("/api/jobs/clear")
    def clear_jobs(payload: dict):
        """Warteschlange leeren (queued+error löschen). Done-Dateien bleiben."""
        statuses = (payload or {}).get("statuses") or ["queued", "error"]
        statuses = [s for s in statuses if s in ("queued", "error")]
        # Laufende Downloads abbrechen, falls betroffen (nur queued/error –
        # downloading wird nicht gelöscht, daher hier kein Cancel nötig)
        n = db.clear_jobs(statuses)
        return {"deleted": n}

    # ----------------------------------------------------------- Queue-Steuerung

    @app.post("/api/queue/pause")
    def queue_pause():
        config_mod.save(db, {"paused": 1})
        get_worker(db).refresh_settings()
        return {"paused": True}

    @app.post("/api/queue/resume")
    def queue_resume():
        config_mod.save(db, {"paused": 0})
        get_worker(db).refresh_settings()
        return {"paused": False}

    # ----------------------------------------------------------- Watchlist (Abos)

    @app.get("/api/watch")
    def list_watch():
        return db.list_watches()

    @app.post("/api/watch")
    def add_watch(payload: dict):
        q = ((payload or {}).get("query") or "").strip()
        if not q:
            raise HTTPException(400, "Leere Anfrage.")
        return {"id": db.add_watch(q)}

    @app.delete("/api/watch/{watch_id}")
    def del_watch(watch_id: int):
        db.delete_watch(watch_id)
        return {"deleted": watch_id}

    @app.post("/api/watch/run")
    def run_watch():
        added = get_worker(db).run_watches()
        return {"added": added}

    # ----------------------------------------------------------- Datei

    @app.get("/api/file/{job_id}")
    def get_file(job_id: int, background: BackgroundTasks):
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job nicht gefunden.")
        if job["status"] != "done" or not job.get("file_path"):
            raise HTTPException(409, "Datei noch nicht fertig.")
        path = Path(job["file_path"])
        if not path.exists():
            raise HTTPException(410, "Datei fehlt auf der Platte.")
        if path.is_dir():
            return _make_zip(path, background)  # Playlist-Ordner als ZIP
        return FileResponse(str(path), filename=path.name,
                            media_type="application/octet-stream")

    @app.get("/api/poster/{job_id}")
    def get_poster(job_id: int):
        job = db.get_job(job_id)
        if not job or not job.get("poster_path"):
            raise HTTPException(404, "Kein Vorschaubild.")
        path = Path(job["poster_path"])
        if not path.exists():
            raise HTTPException(410, "Vorschaubild fehlt.")
        return FileResponse(str(path), media_type="image/jpeg")

    # ----------------------------------------------------------- Bibliothek

    @app.get("/api/library")
    def library():
        """Alle fertigen Dateien, gruppiert nach ihrem Jellyfin-Ordner."""
        jobs = [j for j in db.list_jobs(status="done", limit=2000) if j.get("file_path")]
        items = []
        for j in jobs:
            items.append({
                "id": j["id"],
                "title": j["title"],
                "year": j.get("year"),
                "library_path": j.get("library_path"),
                "file_path": j["file_path"],
                "size_bytes": j["size_bytes"],
                "has_poster": bool(j.get("poster_path")),
            })
        return {"download_dir": config_mod.load(db)["download_dir"],
                "count": len(items), "items": items}

    # ----------------------------------------------------------- Platte / Dateien

    def _safe_path(rel: str) -> Path:
        """rel-Pfad sicher unter download_dir auflösen (kein Path-Traversal)."""
        base = Path(config_mod.load(db)["download_dir"]).resolve()
        # Frühzeitige Prüfung: keine Path-Traversal-Sequenzen
        if ".." in Path(rel).parts:
            raise HTTPException(400, "Ungültiger Pfad (Path Traversal).")
        target = (base / (rel or "")).resolve()
        # Nach resolve(): Ziel muss innerhalb von base liegen
        if base != target and base not in target.parents:
            raise HTTPException(400, "Ungültiger Pfad.")
        return target

    def _dir_size(p: Path) -> int:
        try:
            return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        except Exception:  # noqa: BLE001
            return 0

    @app.get("/api/disk")
    def disk():
        import shutil

        cfg = config_mod.load(db)
        d = Path(cfg["download_dir"])
        d.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(str(d))
        return {
            "download_dir": cfg["download_dir"],
            "min_free_mb": cfg.get("min_free_mb", 0),
            "free_mb": int(usage.free / (1024 * 1024)),
            "total_mb": int(usage.total / (1024 * 1024)),
            "used_mb": int(usage.used / (1024 * 1024)),
        }

    @app.get("/api/files")
    def list_files(path: str = ""):
        target = _safe_path(path)
        if not target.exists():
            raise HTTPException(404, "Ordner nicht gefunden.")
        if not target.is_dir():
            target = target.parent
        base = Path(config_mod.load(db)["download_dir"]).resolve()
        entries = []
        for p in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if p.name == ".staging":
                continue
            rel = str(p.relative_to(base))
            try:
                size = _dir_size(p) if p.is_dir() else p.stat().st_size
                mtime = p.stat().st_mtime
            except Exception:  # noqa: BLE001
                size, mtime = 0, 0
            entries.append({"name": p.name, "path": rel, "is_dir": p.is_dir(),
                            "size": size, "mtime": mtime})
        return {"path": str(target.relative_to(base)), "entries": entries}

    @app.get("/api/files/download")
    def download_file(path: str, background: BackgroundTasks):
        target = _safe_path(path)
        if not target.exists():
            raise HTTPException(404, "Datei nicht gefunden.")
        if target.is_dir():
            return _make_zip(target, background)
        return FileResponse(str(target), filename=target.name,
                            media_type="application/octet-stream")

    @app.post("/api/files/delete")
    def delete_file(payload: dict):
        import shutil

        target = _safe_path((payload or {}).get("path", ""))
        base = Path(config_mod.load(db)["download_dir"]).resolve()
        if target == base:
            raise HTTPException(400, "Basisordner kann nicht gelöscht werden.")
        if not target.exists():
            raise HTTPException(404, "Nicht gefunden.")
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, f"Löschen fehlgeschlagen: {exc}") from exc
        return {"deleted": str(target)}

    # ----------------------------------------------------------- Statisches UI

    if WEB_DIST.exists():
        assets = WEB_DIST / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/favicon.svg")
        @app.get("/favicon.ico")
        def favicon():
            f = WEB_DIST / "favicon.svg"
            if f.exists():
                return FileResponse(str(f), media_type="image/svg+xml",
                                    headers={"Cache-Control": "public, max-age=86400"})
            raise HTTPException(404, "Kein Favicon.")

        @app.get("/")
        def index():
            # no-cache: der Browser soll die aktuelle UI holen (Assets sind
            # gehasht, dürfen lange cachen – nur das HTML muss frisch sein).
            return FileResponse(
                str(WEB_DIST / "index.html"),
                headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
            )

    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()