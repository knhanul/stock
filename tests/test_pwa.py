import json
import struct

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from stockapp.api import create_app
from stockapp.settings import load


FILES = {
    "/manifest.webmanifest": "application/manifest+json",
    "/sw.js": "application/javascript",
    "/pwa-192x192.png": "image/png",
    "/pwa-512x512.png": "image/png",
    "/pwa-maskable-512x512.png": "image/png",
    "/apple-touch-icon.png": "image/png",
}


@pytest.mark.parametrize("mode", ["none", "locked", "public"])
def test_pwa_files_are_public(tmp_path, mode):
    e = {}
    if mode != "none":
        e = {
            "STOCKAPP_AUTH_MODE": "nuni_id",
            "NUNI_ID_ISSUER": "https://id.test.invalid",
            "NUNI_ID_CLIENT_ID": "test",
            "NUNI_ID_CLIENT_SECRET": "test-only",
            "NUNI_ID_REDIRECT_URI": "http://testserver/auth/nuni/callback",
            "NUNI_ID_POST_LOGOUT_URI": "http://testserver/",
            "STOCKAPP_ALLOWED_NUNI_SUBS": "0190f5a2-7c1e-7d3a-9b2f-1234567890ab",
            "STOCKAPP_COOKIE_SECURE": "0",
        }
        if mode == "public":
            e["STOCKAPP_PUBLIC_READ"] = "1"
    s = load(env={}, data_dir=str(tmp_path), live_start_hhmm="09:20")
    c = TestClient(create_app(s, wall=lambda: 1_000_000.0, auth_env=e), raise_server_exceptions=False, follow_redirects=False)
    for path, content_type in FILES.items():
        r = c.get(path)
        assert r.status_code == 200, (path, r.status_code)
        assert r.headers["content-type"].split(";")[0] == content_type
        assert r.headers["cache-control"] == "no-cache"
    assert c.get("/sw.js").headers["service-worker-allowed"] == "/"
    manifest = json.loads(c.get("/manifest.webmanifest").content)
    assert manifest["name"] == "이야기가 있는 스톡"
    assert manifest["short_name"] == "이야기 스톡"
    assert manifest["start_url"] == "/" and manifest["display"] == "standalone"
    for path, size in [("/pwa-192x192.png", 192), ("/pwa-512x512.png", 512), ("/pwa-maskable-512x512.png", 512), ("/apple-touch-icon.png", 180)]:
        data = c.get(path).content
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", data[16:24]) == (size, size)
    if mode == "locked":
        assert c.get("/api/market").status_code == 401
        assert c.get("/home").status_code == 303
