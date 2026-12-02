"""Smoke-Test für MediathekLoader – ohne Netz, ohne yt-dlp-Download.

Prüft DB, Config und die API-Routen mit einem Test-Client. Der echte Download
(yt-dlp) wird bewusst nicht ausgeführt; er würde die Mediathek treffen.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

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
        # Plausibilität: nie 0
        config_mod.save(db, {"max_parallel": "0"})
        assert config_mod.load(db, env={})["max_parallel"] == 1
        print("✓ config layers")


def test_api_routes():
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ TestClient nicht verfügbar ({exc}) – API-Test übersprungen")
        return
    from mediathekloader.api import create_app

    with tempfile.TemporaryDirectory() as d:
        app = create_app(db_path=os.path.join(d, "t.db"))
        client = TestClient(app)
        assert client.get("/api/health").json()["status"] == "ok"
        # Job anlegen + Liste
        r = client.post("/api/jobs", json={"url": "http://example/y", "title": "Y"})
        assert r.json()["created"]
        jobs = client.get("/api/jobs").json()
        assert len(jobs) == 1
        # Datei gibt's noch nicht -> 409
        jid = jobs[0]["id"]
        assert client.get(f"/api/file/{jid}").status_code == 409
        # Config lesen (neue Form: {config, jellyfin})
        r = client.get("/api/config").json()
        assert "config" in r and "jellyfin" in r
        assert r["config"]["library_mode"] == "jellyfin"
        assert r["jellyfin"]["download_dir"].endswith("downloads")
        # Library + Poster ohne Datei -> leere Liste bzw. 404
        lib = client.get("/api/library").json()
        assert lib["count"] == 0
        assert client.get(f"/api/poster/{jid}").status_code == 404
        print("✓ api routes")


if __name__ == "__main__":
    test_db_roundtrip()
    test_config_layers()
    test_api_routes()
    print("Alle Smoke-Tests grün.")