"""MediathekLoader – FastAPI-Anwendung.

Liefert die gebaute `web/dist` als statisches Frontend aus und darunter die
JSON-API. Bindet an 0.0.0.0 (LAN-erreichbar) – bewusst ohne Authentifizierung;
der Installer und das README weisen darauf hin.

Endpunkte:
  GET    /api/health
  GET    /api/stats
  GET    /api/config            Wirksame Konfiguration (maskiert) + Feld-Metadaten
  POST   /api/config            Konfiguration speichern
  POST   /api/search            Mediathek durchsuchen {query}
  GET    /api/top               kuratierte Filme (mediathekkino.de)
  POST   /api/jobs              Job anlegen {title,url,source,...} oder {urls:[...]}
  POST   /api/jobs/clear        Warteschlange leeren (queued/error)
  GET    /api/jobs              Job-Liste (optional ?status=)
  GET    /api/jobs/<id>         Einzelner Job
  DELETE /api/jobs/<id>         Job + Dateien löschen
  POST   /api/jobs/<id>/bump    Priorität nach vorn
  GET    /api/file/<id>         Datei herunterladen (nur wenn status=done)
  GET    /api/poster/<id>       Vorschaubild
  GET    /api/library           fertige Dateien
  GET    /api/disk              Speicherplatz
  GET    /api/files             Datei-Manager
  GET    /api/files/download    Datei/Ordner (ZIP) herunterladen
  POST   /api/files/delete      Datei/Ordner löschen
  GET    /api/watch             Abos
  POST   /api/watch             Abo anlegen
  DELETE /api/watch/<id>        Abo löschen
  POST   /api/watch/run         Abos jetzt prüfen
"""

from __future__ import annotations

import logging
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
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

MAX_BATCH_URLS = 500
_ICON_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_TMDB_IMAGE_RE = re.compile(r"^[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$")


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
    return ("list=" in u) or ("/playlist" in u)


def _normalize_url(raw: Any) -> str | None:
    """Nur echte http(s)-URLs akzeptieren; gibt den bereinigten String zurück."""
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    if not url or len(url) > 4096 or not _URL_RE.match(url):
        return None
    return url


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


def _jellyfin_info(cfg: dict[str, Any]) -> dict[str, Any]:
    mount = cfg.get("jellyfin_mount_path", "/media/mediathek")
    return {
        "download_dir": cfg["download_dir"],
        "library_mode": cfg["library_mode"],
        "mount_path": mount,
        "hint": ("Pfad im LXC. In Jellyfin als Medienordner einbinden – "
                 "den Container-Ordner per pct-Bind-Mount oder NFS durchreichen. "
                 "Im Jellyfin-Container ist der Pfad: " + mount),
    }


def _config_payload(db: Database) -> dict[str, Any]:
    cfg = config_mod.load(db)
    return {
        "config": config_mod.public_view(cfg),
        "fields": config_mod.field_specs(),
        "jellyfin": _jellyfin_info(cfg),
    }


def _purge_job_files(job: dict[str, Any], download_dir: Path | None = None) -> None:
    """Dateien eines Jobs von der Platte löschen (MP4, Poster, nfo, Ordner).

    Entfernt nur leere Ordner bzw. Ordner, in denen nach dem Löschen nur noch
    Bilder (Poster/Thumbnails) liegen – fremde Folgen derselben Serie bleiben
    unberührt. Gemeinsame Serien-Poster werden erst entfernt, wenn keine Folge
    der Serie mehr vorhanden ist.
    """
    import shutil

    VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".m4v")
    IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
    removed: list[str] = []
    base = download_dir.resolve() if download_dir else None
    fp = job.get("file_path")
    if fp:
        p = Path(fp)
        try:
            if p.is_dir():
                shutil.rmtree(p)          # Playlist-Ordner
                removed.append(str(p))
            else:
                for cand in (p, p.with_suffix(".nfo")):
                    if cand.exists():
                        cand.unlink()
                        removed.append(str(cand))
        except Exception:  # noqa: BLE001
            pass

    pp = job.get("poster_path")
    lib = job.get("library_path")
    if pp and not lib:
        # Flaches Layout: Poster liegt eindeutig neben der Datei (<name>.jpg).
        try:
            p = Path(pp)
            if p.exists():
                p.unlink()
                removed.append(str(p))
        except Exception:  # noqa: BLE001
            pass

    # Leere Jellyfin-Ordner (Staffel, Serie, Film) bis zum Download-Ordner aufräumen.
    starts = [lib] if lib else []
    if fp:
        starts.append(str(Path(fp).parent))
    for start in starts:
        if not start:
            continue
        try:
            d = Path(start)
            while d.is_dir() and base is not None and d.resolve() != base \
                    and base in d.resolve().parents:
                entries = list(d.iterdir())
                if not entries:
                    d.rmdir()
                    d = d.parent
                    continue
                remaining_videos = [
                    e for e in entries
                    if e.is_file() and e.suffix.lower() in VIDEO_EXTS
                ]
                all_images = all(
                    e.is_file() and e.suffix.lower() in IMAGE_EXTS for e in entries
                )
                if not remaining_videos and all_images:
                    # Nur noch Poster/Thumbnails übrig -> mit aufräumen.
                    for e in entries:
                        e.unlink()
                        removed.append(str(e))
                    d.rmdir()
                    d = d.parent
                    continue
                break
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


def _dist_file(rel: str, media_type: str | None = None,
               cache: str = "no-cache") -> FileResponse:
    """Datei aus dem gebauten Frontend ausliefern (nur innerhalb von WEB_DIST)."""
    base = WEB_DIST.resolve()
    candidate = (base / rel).resolve()
    if candidate != base and base not in candidate.parents:
        raise HTTPException(404, "Nicht gefunden.")
    if not candidate.is_file():
        raise HTTPException(404, "Nicht gefunden.")
    headers = {"Cache-Control": cache}
    return FileResponse(str(candidate), media_type=media_type, headers=headers)


def create_app(db_path: str = DB_PATH) -> FastAPI:
    app = FastAPI(
        title="MediathekLoader",
        description="Lokaler Downloader für die öffentliche Mediathek",
        version=__version__,
    )

    # Kein CORS: die UI wird vom selben Origin ausgeliefert. Damit können
    # fremde Webseiten die LAN-API nicht im Browser des Nutzers aufrufen.
    db = Database(db_path)
    # Worker starten (requeuet halbfertige Downloads nach Neustart).
    get_worker(db)

    # ----------------------------------------------------------- Basis

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    @app.get("/api/stats")
    def stats():
        s = db.stats()
        s["paused"] = bool(config_mod.load(db).get("paused"))
        return s

    # ----------------------------------------------------------- Konfiguration

    @app.get("/api/config")
    def get_config():
        return _config_payload(db)

    @app.post("/api/config")
    def set_config(payload: dict):
        payload = payload or {}
        errors = config_mod.validate(payload)
        if errors:
            raise HTTPException(400, " ".join(errors))
        changed = config_mod.save(db, payload)
        get_worker(db).refresh_settings()
        out = _config_payload(db)
        out["changed"] = changed
        return out

    # ----------------------------------------------------------- Suche

    @app.post("/api/search")
    def do_search(payload: dict):
        query = (payload or {}).get("query", "")
        settings = config_mod.load(db)
        return search_mod.search(
            query,
            limit=int(settings["search_limit"]),
            age_days=int(settings["search_age_days"]),
        )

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

    @app.get("/api/top/image/{kind}/{name}")
    def top_image(kind: str, name: str):
        """TMDb-Poster/Backdrop über das Backend ausliefern (lokal gecacht)."""
        if kind not in ("poster", "backdrop") or not _TMDB_IMAGE_RE.match(name):
            raise HTTPException(404, "Bild nicht gefunden.")
        size = "w500" if kind == "poster" else "w780"
        cache_base = Path(config_mod.load(db)["download_dir"]).resolve().parent / "image-cache"
        try:
            cache_base.mkdir(parents=True, exist_ok=True)
        except Exception:  # noqa: BLE001 – z. B. Zielordner außerhalb data nicht beschreibbar
            import tempfile
            cache_base = Path(tempfile.gettempdir()) / "mediathekloader-image-cache"
            cache_base.mkdir(parents=True, exist_ok=True)
        target = cache_base / f"{kind}-{name}"
        if not target.exists():
            url = f"https://image.tmdb.org/t/p/{size}/{name}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MediathekLoader/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read(5 * 1024 * 1024)
                if not data:
                    raise ValueError("leere Antwort")
                tmp = target.with_name(target.name + ".tmp")
                tmp.write_bytes(data)
                tmp.replace(target)
            except Exception as exc:  # noqa: BLE001
                log.debug("Bild-Proxy-Fehler (%s): %s", url, exc)
                raise HTTPException(502, "Bild konnte nicht geladen werden.") from exc
        ext = name.rsplit(".", 1)[-1].lower()
        media = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                 "png": "image/png", "webp": "image/webp"}.get(ext, "application/octet-stream")
        return FileResponse(str(target), media_type=media,
                            headers={"Cache-Control": "public, max-age=86400"})

    # ----------------------------------------------------------- Jobs

    @app.post("/api/jobs")
    def add_jobs(payload: dict):
        payload = payload or {}
        created: list[int] = []
        skipped: list[str] = []  # URLs, die bereits existieren (Dedupe)
        invalid: list[str] = []

        def _add_one(title, url, source, channel, duration, playlist):
            clean = _normalize_url(url)
            if clean is None:
                invalid.append(str(url)[:200])
                return
            if db.find_active_by_url(clean):
                skipped.append(clean)
                return
            created.append(db.add_job(
                title=str(title or clean)[:500], url=clean,
                source=str(source or "link")[:40],
                channel=str(channel)[:200] if channel else None,
                duration=duration if isinstance(duration, int) else None,
                is_playlist=_is_playlist(clean, playlist)))

        urls = payload.get("urls")
        if isinstance(urls, list):
            if not urls:
                raise HTTPException(400, "Keine URLs übergeben.")
            if len(urls) > MAX_BATCH_URLS:
                raise HTTPException(400, f"Zu viele URLs auf einmal (max. {MAX_BATCH_URLS}).")
            for entry in urls:
                if isinstance(entry, dict):
                    url = entry.get("url")
                    title = entry.get("title") or url
                    channel = entry.get("channel")
                    duration = entry.get("duration")
                    source = entry.get("source", "search")
                    playlist = entry.get("playlist")
                else:
                    url = entry
                    title, channel, duration, source, playlist = str(entry), None, None, "link", None
                _add_one(title, url, source, channel, duration, playlist)
            if not created and not skipped and invalid:
                raise HTTPException(400, "Keine gültige http(s)-URL übergeben.")
        else:
            url = payload.get("url")
            if not url:
                raise HTTPException(400, "Keine URL übergeben.")
            _add_one(payload.get("title") or url, url,
                     payload.get("source", "link"), payload.get("channel"),
                     payload.get("duration"), payload.get("playlist"))
            if not created and not skipped and invalid:
                raise HTTPException(400, "Ungültige URL – bitte mit http(s):// angeben.")
        return {"created": created, "skipped": skipped, "invalid": invalid}

    @app.get("/api/jobs")
    def list_jobs(status: str | None = None, limit: int = Query(500, ge=1, le=2000)):
        return db.list_jobs(status=status, limit=limit)

    @app.post("/api/jobs/clear")
    def clear_jobs(payload: dict):
        """Warteschlange leeren (queued+error löschen). Fertige Dateien bleiben."""
        statuses = (payload or {}).get("statuses") or ["queued", "error"]
        statuses = [s for s in statuses if s in ("queued", "error")]
        if not statuses:
            raise HTTPException(400, "Ungültiger Status – nur queued/error erlaubt.")
        n = db.clear_jobs(statuses)
        return {"deleted": n}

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
        base = Path(config_mod.load(db)["download_dir"])
        _purge_job_files(job, base)
        db.delete_job(job_id)
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/bump")
    def bump_job(job_id: int):
        if not db.get_job(job_id):
            raise HTTPException(404, "Job nicht gefunden.")
        return {"priority": db.bump_priority(job_id)}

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
        if len(q) > 200:
            raise HTTPException(400, "Suchbegriff ist zu lang (max. 200 Zeichen).")
        existing = db.find_watch_by_query(q)
        if existing:
            return {"id": existing["id"], "existing": True}
        return {"id": db.add_watch(q), "existing": False}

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
        if ".." in Path(rel or "").parts:
            raise HTTPException(400, "Ungültiger Pfad.")
        target = (base / (rel or "")).resolve()
        if base != target and base not in target.parents:
            raise HTTPException(400, "Ungültiger Pfad.")
        if ".staging" in target.relative_to(base).parts:
            raise HTTPException(400, "Staging-Ordner ist nicht zugänglich.")
        return target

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
        rel_target = str(target.relative_to(base))
        if rel_target == ".":
            rel_target = ""
        return {"path": rel_target, "entries": entries}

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

    # ----------------------------------------------------------- Statisches UI / PWA

    if WEB_DIST.exists():
        assets = WEB_DIST / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/manifest.webmanifest")
        def manifest():
            return _dist_file("manifest.webmanifest", "application/manifest+json")

        @app.get("/sw.js")
        def service_worker():
            # Service Worker muss vom Root-Scope ausgeliefert werden und darf
            # nie gecacht werden, sonst bleiben alte Versionen hängen.
            return _dist_file("sw.js", "text/javascript", cache="no-cache, no-store, must-revalidate")

        @app.get("/icons/{name}")
        def icon(name: str):
            if not _ICON_NAME_RE.match(name):
                raise HTTPException(404, "Nicht gefunden.")
            media = "image/svg+xml" if name.endswith(".svg") else "image/png"
            return _dist_file(f"icons/{name}", media, cache="public, max-age=604800")

        @app.get("/apple-touch-icon.png")
        def apple_touch_icon():
            return _dist_file("apple-touch-icon.png", "image/png", cache="public, max-age=604800")

        @app.get("/favicon.svg")
        @app.get("/favicon.ico")
        def favicon():
            return _dist_file("favicon.svg", "image/svg+xml", cache="public, max-age=86400")

        def _index_response() -> FileResponse:
            # no-cache: der Browser soll die aktuelle UI holen (Assets sind
            # gehasht, dürfen lange cachen – nur das HTML muss frisch sein).
            return _dist_file("index.html", "text/html")

        @app.get("/")
        def index():
            return _index_response()

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            """SPA-Fallback für Deep-Links; API- und Asset-Pfade bleiben 404."""
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(404, "Nicht gefunden.")
            if full_path:
                base = WEB_DIST.resolve()
                candidate = (base / full_path).resolve()
                if base in candidate.parents and candidate.is_file():
                    return FileResponse(str(candidate))
                if "." in Path(full_path).name:
                    raise HTTPException(404, "Nicht gefunden.")
            return _index_response()

    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
