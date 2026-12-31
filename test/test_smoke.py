"""Smoke-/Regressionstests für MediathekLoader – ohne Netz, ohne echten Download.

Prüft DB, Config, API-Routen, Downloader-Einsortierung und die PWA-Auslieferung
mit einem FastAPI-TestClient. Der echte Download (yt-dlp) wird bewusst nicht
ausgeführt; er würde die Mediathek treffen.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mediathekloader.db import Database  # noqa: E402
from mediathekloader import config as config_mod  # noqa: E402


def test_db_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        db = Database(os.path.join(d, "t.db"))
        jid = db.add_job("Tatort", "http://example/x", "link", channel="ARD", duration=3600)
        assert jid > 0
        job = db.get_job(jid)
        assert job["status"] == "queued"
        db.update_job(jid, status="done", progress=100.0, size_bytes=1234,
                      poster_path="/x/poster.jpg", year=2020, library_path="/x/T (2020)")
        assert db.get_job(jid)["status"] == "done"
        assert db.get_job(jid)["year"] == 2020
        stats = db.stats()
        assert stats["done"] == 1
        assert stats["bytes"] == 1234
        # reset_running_to_queued
        db.update_job(jid, status="downloading")
        n = db.reset_running_to_queued()
        assert n == 1 and db.get_job(jid)["status"] == "queued"
        db.delete_job(jid)
        assert db.get_job(jid) is None
        print("✓ db roundtrip")


def test_config_layers():
    with tempfile.TemporaryDirectory() as d:
        db = Database(os.path.join(d, "t.db"))
        # Default
        cfg = config_mod.load(db, env={})
        assert cfg["max_parallel"] == 2
        # Umgebung überschreibt Default
        cfg = config_mod.load(db, env={"MEDIATHEKLOADER_MAX_PARALLEL": "4"})
        assert cfg["max_parallel"] == 4
        # DB überschreibt Umgebung
        config_mod.save(db, {"max_parallel": "3"})
        cfg = config_mod.load(db, env={"MEDIATHEKLOADER_MAX_PARALLEL": "4"})
        assert cfg["max_parallel"] == 3
        # Plausibilität: nie 0, nie unbegrenzt
        config_mod.save(db, {"max_parallel": "0"})
        assert config_mod.load(db, env={})["max_parallel"] == 1
        config_mod.save(db, {"max_parallel": "999"})
        assert config_mod.load(db, env={})["max_parallel"] == 8
        print("✓ config layers")


def test_concurrent_db_reads():
    from concurrent.futures import ThreadPoolExecutor

    with tempfile.TemporaryDirectory() as d:
        db = Database(os.path.join(d, "t.db"))
        config_mod.save(db, {"max_parallel": 3, "tmdb_api_key": "secret123456"})
        errors = []

        def reader():
            try:
                for _ in range(100):
                    cfg = config_mod.load(db, env={})
                    assert cfg["max_parallel"] in (2, 3)
                    db.list_jobs()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        def writer():
            try:
                for i in range(100):
                    db.add_job(f"J{i}", f"http://example/{i}")
                    config_mod.save(db, {"retries": i % 5})
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = [ex.submit(reader) for _ in range(6)] + [ex.submit(writer)]
            for f in futures:
                f.result()
        assert not errors, errors[:3]
        print("✓ concurrent db reads")


def test_config_validation_and_secrets():
    with tempfile.TemporaryDirectory() as d:
        db = Database(os.path.join(d, "t.db"))
        config_mod.save(db, {"tmdb_api_key": "supergeheimerkey123"})
        cfg = config_mod.load(db, env={})
        assert cfg["tmdb_api_key"] == "supergeheimerkey123"
        public = config_mod.public_view(cfg)
        assert public["tmdb_api_key"]["is_set"] is True
        assert "supergeheimerkey123" not in str(public)
        # Leer/maskiert überschreibt das Geheimnis nicht
        config_mod.save(db, {"tmdb_api_key": ""})
        config_mod.save(db, {"tmdb_api_key": {"is_set": True, "preview": "su***"}})
        assert config_mod.load(db, env={})["tmdb_api_key"] == "supergeheimerkey123"

        specs = config_mod.field_specs()
        keys = {f["key"] for f in specs}
        assert keys == set(config_mod.DEFAULTS.keys())
        assert all(f.get("label") and f.get("group") for f in specs)

        assert config_mod.validate({"max_parallel": 999})
        assert config_mod.validate({"library_mode": "quatsch"})
        assert config_mod.validate({"download_dir": "relativ/pfad"})
        assert config_mod.validate({"max_parallel": 4, "library_mode": "flat"}) == []
        print("✓ config validation & secrets")


def test_api_routes():
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ TestClient nicht verfügbar ({exc}) – API-Test übersprungen")
        return
    from mediathekloader.api import create_app

    old_paused = os.environ.get("MEDIATHEKLOADER_PAUSED")
    os.environ["MEDIATHEKLOADER_PAUSED"] = "1"  # verhindert echten yt-dlp-Start
    try:
        with tempfile.TemporaryDirectory() as d:
            app = create_app(db_path=os.path.join(d, "t.db"))
            client = TestClient(app)
            assert client.get("/api/health").json()["status"] == "ok"

            # Job anlegen + Liste; ungültige URLs werden abgelehnt
            assert client.post("/api/jobs", json={"url": "ftp://example/y"}).status_code == 400
            r = client.post("/api/jobs", json={"url": "http://example/y", "title": "Y"})
            assert r.json()["created"]
            # Duplikat wird übersprungen, nicht doppelt angelegt
            r2 = client.post("/api/jobs", json={"url": "http://example/y", "title": "Y"})
            assert r2.json()["created"] == [] and r2.json()["skipped"] == ["http://example/y"]
            jobs = client.get("/api/jobs").json()
            assert len(jobs) == 1
            jid = jobs[0]["id"]
            # Datei gibt's noch nicht -> 409
            assert client.get(f"/api/file/{jid}").status_code == 409

            # Regression: /api/jobs/clear darf NICHT von /api/jobs/{job_id} abgefangen werden
            r = client.post("/api/jobs/clear", json={"statuses": ["queued", "error"]})
            assert r.status_code == 200, r.text
            assert r.json()["deleted"] == 1
            assert client.get("/api/jobs").json() == []

            # Config lesen: Felder + maskierte Secrets + Jellyfin
            r = client.get("/api/config").json()
            assert "config" in r and "jellyfin" in r and "fields" in r
            assert r["config"]["library_mode"] == "jellyfin"
            assert r["jellyfin"]["download_dir"].endswith("downloads")
            assert any(f["key"] == "max_parallel" for f in r["fields"])
            # Validierung
            assert client.post("/api/config", json={"max_parallel": 999}).status_code == 400
            # Secret setzen -> maskiert zurück, zweites Speichern ohne Wert behält es
            r = client.post("/api/config", json={"tmdb_api_key": "abcdef123456789"}).json()
            assert r["config"]["tmdb_api_key"]["is_set"] is True
            assert "abcdef123456789" not in str(r)
            r = client.post("/api/config", json={"max_parallel": 3}).json()
            assert r["config"]["tmdb_api_key"]["is_set"] is True

            # Watchlist: Duplikat wird erkannt
            w1 = client.post("/api/watch", json={"query": "Tatort"}).json()
            w2 = client.post("/api/watch", json={"query": "tatort"}).json()
            assert w1["existing"] is False and w2["existing"] is True
            assert w1["id"] == w2["id"]

            # Library + Poster ohne Datei -> leere Liste bzw. 404
            lib = client.get("/api/library").json()
            assert lib["count"] == 0
            assert client.get(f"/api/poster/{jid}").status_code == 404
        print("✓ api routes")
    finally:
        if old_paused is None:
            os.environ.pop("MEDIATHEKLOADER_PAUSED", None)
        else:
            os.environ["MEDIATHEKLOADER_PAUSED"] = old_paused


def test_pwa_routes():
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ TestClient nicht verfügbar ({exc}) – PWA-Test übersprungen")
        return
    dist = ROOT / "web" / "dist"
    if not (dist / "manifest.webmanifest").exists() or not (dist / "sw.js").exists():
        print("⚠ web/dist fehlt (npm run build) – PWA-Test übersprungen")
        return
    from mediathekloader import api as api_mod

    old_web = api_mod.WEB_DIST
    api_mod.WEB_DIST = dist
    try:
        with tempfile.TemporaryDirectory() as d:
            app = api_mod.create_app(db_path=os.path.join(d, "t.db"))
            client = TestClient(app)
            r = client.get("/manifest.webmanifest")
            assert r.status_code == 200
            assert "manifest+json" in r.headers["content-type"]
            manifest = r.json()
            assert manifest["name"] and manifest["display"] == "standalone"
            assert manifest["start_url"] == "/"
            sizes = {i["sizes"] for i in manifest["icons"]}
            assert {"192x192", "512x512"} <= sizes
            assert any(i.get("purpose") == "maskable" for i in manifest["icons"])

            r = client.get("/sw.js")
            assert r.status_code == 200 and "javascript" in r.headers["content-type"]
            for path in ("/icons/icon-192.png", "/icons/icon-512.png",
                         "/icons/icon-512-maskable.png", "/apple-touch-icon.png",
                         "/favicon.svg"):
                r = client.get(path)
                assert r.status_code == 200, path
                assert r.content[:4] == b"\x89PNG" or r.content.startswith(b"<svg"), path

            # SPA-Deep-Link + Safeguards
            r = client.get("/irgendein/deep-link")
            assert r.status_code == 200 and "text/html" in r.headers["content-type"]
            assert client.get("/api/unbekannt").status_code == 404
            assert client.get("/gibts/nicht.js").status_code == 404
            assert client.get("/api/jobs/clear").status_code in (404, 405, 422)
        print("✓ pwa routes")
    finally:
        api_mod.WEB_DIST = old_web


def test_top_image_proxy():
    import time
    from mediathekloader import top as top_mod

    data = {"films": [{
        "title": "Demo", "year": 2024,
        "poster": "/poster123.jpg", "backdrop": "/backdrop456.jpg",
        "offers": [{"channel": "ARD", "until": int(time.time()) + 86400,
                    "videos": [{"url": "http://example/v.mp4", "label": "Deutsch"}]}],
    }]}
    items = top_mod._normalize(data)
    assert items and items[0]["poster_url"] == "/api/top/image/poster/poster123.jpg"
    assert items[0]["backdrop_url"] == "/api/top/image/backdrop/backdrop456.jpg"
    assert "image.tmdb.org" not in str(items[0]["poster_url"])

    try:
        from fastapi.testclient import TestClient
    except Exception:  # noqa: BLE001
        print("✓ top image proxy (ohne API-Test)")
        return
    from mediathekloader.api import create_app
    with tempfile.TemporaryDirectory() as d:
        client = TestClient(create_app(db_path=os.path.join(d, "t.db")))
        assert client.get("/api/top/image/poster/../etc/passwd").status_code == 404
        assert client.get("/api/top/image/other/poster123.jpg").status_code == 404
        assert client.get("/api/top/image/poster/evil.txt").status_code == 404
    print("✓ top image proxy")


def test_series_organize():
    from mediathekloader.downloader import DownloadWorker

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        dl = root / "downloads"
        dl.mkdir()
        db = Database(os.path.join(d, "t.db"))
        worker = DownloadWorker(db)
        settings = config_mod.load(db, env={})
        settings.update({
            "download_dir": str(dl),
            "library_mode": "jellyfin",
            "write_thumbnails": 0,
            "embed_metadata": 0,
            "series_detection": 1,
            "series_format": "jellyfin",
        })
        worker._fetch_poster = lambda *a, **k: None  # kein TMDb/TVDb im Test

        def make_stage(name: str, title: str):
            stage = dl / ".staging" / "t"
            stage.mkdir(parents=True, exist_ok=True)
            src = stage / f"{name}.mp4"
            src.write_bytes(b"fake-video")
            (stage / f"{name}.info.json").write_text(
                '{"title": "%s", "upload_date": "20240102"}' % title, encoding="utf-8")
            return src

        # Serienfolge im Jellyfin-Layout
        src = make_stage("folge1", "Tatort: Der Test S01E02 Die Probe")
        final, poster, year, lib = worker._organize(
            str(src), {"id": 1, "title": "Tatort: Der Test S01E02 Die Probe"}, settings, dl)
        assert Path(final) == dl / "Tatort_ Der Test" / "Staffel 01" / "S01E02 - Die Probe.mp4"
        assert Path(final).exists()
        assert lib == str(dl / "Tatort_ Der Test" / "Staffel 01")
        assert year == 2024
        nfo = Path(final).with_suffix(".nfo").read_text(encoding="utf-8")
        assert "<showtitle>Tatort: Der Test</showtitle>" in nfo
        assert "<episodetitle" not in nfo and "<title>Die Probe</title>" in nfo
        assert "<season>1</season>" in nfo and "<episode>2</episode>" in nfo

        # Serien-Erkennung aus -> Film-Layout
        settings["series_detection"] = 0
        src = make_stage("folge2", "Tatort: Der Test S01E02 Die Probe")
        final2, _, _, lib2 = worker._organize(
            str(src), {"id": 2, "title": "x"}, settings, dl)
        assert Path(final2).parent.name == "Tatort_ Der Test S01E02 Die Probe (2024)"
        assert Path(final2).name == "Tatort_ Der Test S01E02 Die Probe (2024).mp4"

        # Serienformat flach -> kein Staffel-Unterordner
        settings["series_detection"] = 1
        settings["series_format"] = "flat"
        src = make_stage("folge3", "Tatort: Der Test S01E03 Teil Drei")
        final3, _, _, lib3 = worker._organize(
            str(src), {"id": 3, "title": "x"}, settings, dl)
        assert Path(final3) == dl / "Tatort_ Der Test" / "S01E03 - Teil Drei.mp4"
        assert lib3 == str(dl / "Tatort_ Der Test")

        # Playlist-Jahr aus .info.json (Suffix endet auf .info.json, nicht .json)
        stage = dl / ".staging" / "pl"
        stage.mkdir(parents=True)
        (stage / "01 - Folge.mp4").write_bytes(b"x")
        (stage / "01 - Folge.info.json").write_text(
            '{"upload_date": "20200101"}', encoding="utf-8")
        final_pl, _, year_pl, lib_pl = worker._finalize_playlist(
            stage, {"id": 4, "title": "Meine Playlist"}, dl)
        assert Path(final_pl).is_dir() and year_pl == 2020
        assert lib_pl == final_pl
        print("✓ series organize")


def test_purge_files():
    from mediathekloader.api import _purge_job_files

    with tempfile.TemporaryDirectory() as d:
        base = Path(d) / "downloads"
        season1 = base / "Serie" / "Staffel 01"
        season1.mkdir(parents=True)
        ep1 = season1 / "S01E01 - A.mp4"
        ep1.write_bytes(b"a")
        (season1 / "S01E01 - A.nfo").write_text("x", encoding="utf-8")
        ep2 = season1 / "S01E02 - B.mp4"
        ep2.write_bytes(b"b")
        series_poster = base / "Serie" / "poster.jpg"
        series_poster.write_bytes(b"p")

        # Erste Folge löschen: Serie + gemeinsames Poster bleiben für Folge 2.
        job = {"id": 1, "file_path": str(ep1), "poster_path": str(series_poster),
               "library_path": str(season1)}
        _purge_job_files(job, base)
        assert not ep1.exists()
        assert ep2.exists(), "andere Folge darf nicht gelöscht werden"
        assert series_poster.exists(), "gemeinsames Serien-Poster muss bleiben"
        assert season1.is_dir()

        # Letzte Folge löschen: Staffel, Serie und verwaistes Poster werden entfernt.
        job2 = {"id": 2, "file_path": str(ep2), "poster_path": str(series_poster),
                "library_path": str(season1)}
        _purge_job_files(job2, base)
        assert not ep2.exists()
        assert not (base / "Serie").exists(), "leere Serienordner-Kette aufgeräumt"

        # Flat-Poster neben der Datei (library_path=None) wird gelöscht.
        flat_mp4 = base / "Film.mp4"
        flat_mp4.write_bytes(b"v")
        flat_jpg = base / "Film.jpg"
        flat_jpg.write_bytes(b"p")
        _purge_job_files({"id": 3, "file_path": str(flat_mp4),
                          "poster_path": str(flat_jpg), "library_path": None}, base)
        assert not flat_mp4.exists() and not flat_jpg.exists()

        # Film-Ordner mit poster.jpg: Ordner wird komplett entfernt.
        movie_dir = base / "Film (2024)"
        movie_dir.mkdir()
        movie = movie_dir / "Film (2024).mp4"
        movie.write_bytes(b"v")
        poster = movie_dir / "poster.jpg"
        poster.write_bytes(b"p")
        _purge_job_files({"id": 4, "file_path": str(movie),
                          "poster_path": str(poster), "library_path": str(movie_dir)}, base)
        assert not movie_dir.exists()
        print("✓ purge files")


if __name__ == "__main__":
    test_db_roundtrip()
    test_config_layers()
    test_concurrent_db_reads()
    test_config_validation_and_secrets()
    test_api_routes()
    test_pwa_routes()
    test_top_image_proxy()
    test_series_organize()
    test_purge_files()
    print("Alle Smoke-Tests grün.")
