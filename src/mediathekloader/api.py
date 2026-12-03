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

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config as config_mod
from . import search as search_mod
from .db import Database
from .downloader import get_worker

log = logging.getLogger("mediathekloader.api")

DB_PATH = os.environ.get("MEDIATHEKLOADER_DB", "/opt/mediathekloader/data/mediathekloader.db")
WEB_DIST = Path(os.environ.get("MEDIATHEKLOADER_WEB", "/opt/mediathekloader/web/dist"))
HOST = os.environ.get("MEDIATHEKLOADER_HOST", "0.0.0.0")
PORT = int(os.environ.get("MEDIATHEKLOADER_PORT", "8780"))


def _is_playlist(url: str, override) -> bool:
    """Playlist erkennen: explizite Angabe gewinnt, sonst an der URL (`list=`)."""
    if override is not None:
        return bool(override)
    u = (url or "").lower()
    return ("list=" in u) or ("/playlist" in u) or ("&index=" in u and "list=" in u)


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
        return db.stats()

    # ----------------------------------------------------------- Konfiguration

    @app.get("/api/config")
    def get_config():
        cfg = config_mod.load(db)
        return {
            "config": config_mod.public_view(cfg),
            "jellyfin": {
                "download_dir": cfg["download_dir"],
                "library_mode": cfg["library_mode"],
                "hint": ("Pfad im LXC. In Jellyfin als Medienordner einbinden – "
                         "den Container-Ordner per pct-Bind-Mount oder NFS "
                         "durchreichen."),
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
                "hint": ("Pfad im LXC. In Jellyfin als Medienordner einbinden – "
                         "den Container-Ordner per pct-Bind-Mount oder NFS "
                         "durchreichen."),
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

    # ----------------------------------------------------------- Jobs

    @app.post("/api/jobs")
    def add_jobs(payload: dict):
        payload = payload or {}
        created: list[int] = []
        # Sammel-Upload (mehrere Treffer / mehrere URLs)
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
                if not url:
                    continue
                created.append(db.add_job(title=title, url=url, source=source,
                                          channel=channel, duration=duration,
                                          is_playlist=_is_playlist(url, playlist)))
        else:
            url = payload.get("url")
            if not url:
                raise HTTPException(400, "Keine URL übergeben.")
            created.append(db.add_job(
                title=payload.get("title") or url,
                url=url,
                source=payload.get("source", "link"),
                channel=payload.get("channel"),
                duration=payload.get("duration"),
                is_playlist=_is_playlist(url, payload.get("playlist")),
            ))
        return {"created": created}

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

    # ----------------------------------------------------------- Datei

    @app.get("/api/file/{job_id}")
    def get_file(job_id: int):
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job nicht gefunden.")
        if job["status"] != "done" or not job.get("file_path"):
            raise HTTPException(409, "Datei noch nicht fertig.")
        path = Path(job["file_path"])
        if not path.exists():
            raise HTTPException(410, "Datei fehlt auf der Platte.")
        if path.is_dir():
            # Playlist = Ordner → als ZIP ausliefern.
            import shutil
            import tempfile

            tmp = Path(tempfile.mkdtemp()) / f"{path.name}.zip"
            shutil.make_archive(str(tmp.with_suffix("")), "zip", root_dir=str(path))
            return FileResponse(str(tmp), filename=f"{path.name}.zip",
                                media_type="application/zip")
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

    # ----------------------------------------------------------- Statisches UI

    if WEB_DIST.exists():
        assets = WEB_DIST / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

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