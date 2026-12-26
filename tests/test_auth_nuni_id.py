"""누니 ID(카카오) 로그인 잠금: 기본 none 은 기존과 같고, nuni_id 면 화면은 로그인으로·API 는 401, /api/health 는 항상 열림.
가짜 누니 ID(디스커버리·JWKS·토큰)를 쓰며 외부 통신은 없다. 서명 키는 시험 중에 만든다(저장소에 키 없음)."""

import base64
import hashlib
import json
import random
import time
import urllib.parse

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from stockapp import auth  # noqa: E402
from stockapp.api import create_app  # noqa: E402
from stockapp.settings import load  # noqa: E402

ISS = "https://id.test.invalid"
SUB = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"
OTHER = "0190f5a2-7c1e-7d3a-9b2f-ffffffffffff"


# ---------------------------------------------------------------- 시험용 RSA 키(표준 라이브러리로 즉석 생성)
def _is_prime(n, rng):
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, s = n - 1, 0
    while d % 2 == 0:
        d, s = d // 2, s + 1
    for _ in range(16):
        x = pow(rng.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits, rng):
    while True:
        c = rng.getrandbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if _is_prime(c, rng):
            return c


@pytest.fixture(scope="module")
def rsa_key():
    rng = random.Random(20261217)
    e = 65537
    while True:
        p, q = _prime(1024, rng), _prime(1024, rng)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            n = p * q
            if n.bit_length() == 2048:
                return n, e, pow(e, -1, phi)


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def sign(key, claims, kid="k1", alg="RS256"):
    n, e, d = key
    h = b64u(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    p = b64u(json.dumps(claims).encode())
    k = (n.bit_length() + 7) // 8
    t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(f"{h}.{p}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return f"{h}.{p}." + b64u(pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big"))


class FakeNuni:
    """디스커버리·JWKS·토큰 엔드포인트 흉내. 다음 토큰 응답의 클레임을 바꿀 수 있다."""

    def __init__(self, key):
        self.key = key
        self.claims_patch = {}
        self.calls = []
        self.last_nonce = None

    def __call__(self, url, data=None, headers=None, timeout=10):
        self.calls.append(url)
        n, e, _ = self.key
        if url.endswith("/.well-known/openid-configuration"):
            return 200, {"issuer": ISS, "authorization_endpoint": ISS + "/oauth/authorize", "token_endpoint": ISS + "/oauth/token",
                         "jwks_uri": ISS + "/jwks", "end_session_endpoint": ISS + "/oauth/logout", "revocation_endpoint": ISS + "/oauth/revoke"}
        if url == ISS + "/jwks":
            return 200, {"keys": [{"kty": "RSA", "kid": "k1", "alg": "RS256", "n": b64u(n.to_bytes(256, "big")), "e": b64u(e.to_bytes(3, "big"))}]}
        if url == ISS + "/oauth/token":
            assert headers and headers["Authorization"].startswith("Basic ")
            form = urllib.parse.parse_qs(data.decode())
            assert form["grant_type"] == ["authorization_code"] and form["code_verifier"]
            now = int(time.time())
            c = {"iss": ISS, "aud": "nuni-stock-web", "sub": SUB, "brand_id": "nuni", "exp": now + 900, "iat": now,
                 "nonce": self.last_nonce, "nickname": "승희"}
            c.update(self.claims_patch)
            return 200, {"id_token": sign(self.key, c), "access_token": "at", "token_type": "Bearer"}
        if url == ISS + "/oauth/revoke":
            return 200, {}
        return 404, {}


def env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": ISS, "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "NUNI_ID_REDIRECT_URI": "http://testserver/auth/nuni/callback",
         "NUNI_ID_POST_LOGOUT_URI": "http://testserver/", "STOCKAPP_ALLOWED_NUNI_SUBS": SUB, "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


def make(tmp_path_factory, name, e, fake=None):
    s = load(env={}, data_dir=str(tmp_path_factory.mktemp(name)), live_start_hhmm="09:20")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0, auth_env=e, auth_fetch=fake), raise_server_exceptions=False, follow_redirects=False)


def login(c, fake):
    r = c.get("/auth/nuni/login?next=/watch")
    assert r.status_code == 303
    q = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)
    fake.last_nonce = q["nonce"][0]
    return c.get(f"/auth/nuni/callback?code=abc&state={q['state'][0]}")


# ---------------------------------------------------------------- 기본값(none): 기존과 동일
def test_default_mode_is_open(tmp_path_factory):
    c = make(tmp_path_factory, "authnone", {})
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/market").status_code == 200
    me = c.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["mode"] == "none"


# ---------------------------------------------------------------- 잠금(nuni_id)
@pytest.fixture(scope="module")
def locked(tmp_path_factory, rsa_key):
    fake = FakeNuni(rsa_key)
    c = make(tmp_path_factory, "authon", env(), fake)
    c.fake = fake
    return c


def test_health_open_api_401_page_redirect(locked):
    locked.cookies.clear()
    assert locked.get("/api/health").status_code == 200
    r = locked.get("/api/market")
    assert r.status_code == 401 and r.json()["login_url"] == "/auth/nuni/login"
    assert locked.post("/api/watchlist", json={}).status_code == 401
    assert locked.get("/openapi.json").status_code == 401
    assert locked.get("/api/ops/macro/catalog").status_code == 401 and locked.post("/api/ops/macro/run", json={"ids": ["us_dji"], "days": 7}).status_code == 401
    r = locked.get("/watch?date=2026-12-17")
    assert r.status_code == 303 and r.headers["location"].startswith("/auth/nuni/login?next=")
    assert urllib.parse.parse_qs(r.headers["location"].split("?", 1)[1])["next"] == ["/watch"]
    assert locked.get("/api/auth/me").status_code == 401


def test_login_redirects_with_pkce(locked):
    r = locked.get("/auth/nuni/login")
    assert r.status_code == 303
    u = urllib.parse.urlparse(r.headers["location"])
    q = urllib.parse.parse_qs(u.query)
    assert f"{u.scheme}://{u.netloc}{u.path}" == ISS + "/oauth/authorize"
    assert q["client_id"] == ["nuni-stock-web"] and q["code_challenge_method"] == ["S256"] and q["idp_hint"] == ["kakao"]
    assert q["state"][0] and q["nonce"][0] and q["code_challenge"][0]
    assert "stock_oidc=" in r.headers["set-cookie"]


def test_full_login_then_access_and_logout(locked):
    locked.cookies.clear()
    r = login(locked, locked.fake)
    assert r.status_code == 303 and r.headers["location"] == "/watch"
    assert locked.get("/api/market").status_code == 200
    me = locked.get("/api/auth/me").json()
    assert me["authenticated"] and me["user"] == {"sub": SUB, "nickname": "승희"}
    assert locked.get("/").status_code == 200
    out = locked.post("/api/auth/logout")
    assert out.status_code == 200 and out.json()["redirect"].startswith(ISS + "/oauth/logout?")
    locked.cookies.clear()  # 브라우저는 삭제 쿠키를 반영한다
    assert locked.get("/api/market").status_code == 401


def test_bad_state_and_missing_flow(locked):
    locked.cookies.clear()
    locked.get("/auth/nuni/login")
    assert locked.get("/auth/nuni/callback?code=abc&state=wrong").status_code == 400
    locked.cookies.clear()
    assert locked.get("/auth/nuni/callback?code=abc&state=x").status_code == 400
    assert locked.get("/auth/nuni/callback?error=access_denied").status_code == 400


def test_not_allowed_member_refused(locked):
    locked.cookies.clear()
    locked.fake.claims_patch = {"sub": OTHER}
    try:
        r = login(locked, locked.fake)
    finally:
        locked.fake.claims_patch = {}
    assert r.status_code == 403 and OTHER in r.text and "stock_session=" not in r.headers.get("set-cookie", "")
    assert locked.get("/api/market").status_code == 401


@pytest.mark.parametrize("patch", [{"brand_id": "other"}, {"aud": "someone-else"}, {"iss": "https://evil.invalid"},
                                   {"nonce": "wrong"}, {"exp": 1000}])
def test_bad_tokens_refused(locked, patch):
    locked.cookies.clear()
    locked.fake.claims_patch = patch
    try:
        r = login(locked, locked.fake)
    finally:
        locked.fake.claims_patch = {}
    assert r.status_code == 400
    assert locked.get("/api/market").status_code == 401


def test_forged_or_tampered_session_refused(locked):
    cfg = auth.config(env())
    good = auth.new_session(SUB, "x", cfg)
    p, s = good.split(".")
    locked.cookies.clear()
    locked.cookies.set("stock_session", p + "." + s[:-2] + ("AA" if s[-2:] != "AA" else "BB"))
    assert locked.get("/api/market").status_code == 401
    forged = auth.new_session(SUB, "x", auth.config(env(NUNI_ID_CLIENT_SECRET="another-secret")))
    locked.cookies.set("stock_session", forged)
    assert locked.get("/api/market").status_code == 401
    locked.cookies.set("stock_session", good)
    assert locked.get("/api/market").status_code == 200
    # 허용 목록에서 빠지면 기존 세션도 무효
    assert auth.session_user(good, auth.config(env(STOCKAPP_ALLOWED_NUNI_SUBS=OTHER))) is None
    locked.cookies.clear()


def test_signature_check(rsa_key):
    n, e, _ = rsa_key
    tok = sign(rsa_key, {"a": 1})
    h, p, s = tok.split(".")
    msg = f"{h}.{p}".encode()
    sig = auth.unb64u(s)
    assert auth.rsa_verify_sha256(n, e, msg, sig)
    assert not auth.rsa_verify_sha256(n, e, msg + b"x", sig)
    assert not auth.rsa_verify_sha256(n, e, msg, sig[:-1] + bytes([sig[-1] ^ 1]))


def test_locked_but_not_configured_stays_closed(tmp_path_factory):
    c = make(tmp_path_factory, "authcfg", env(NUNI_ID_CLIENT_SECRET="", STOCKAPP_ALLOWED_NUNI_SUBS=""))
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/market").status_code == 503
    assert c.get("/").status_code == 503


def test_unknown_mode_locks():
    assert auth.config({"STOCKAPP_AUTH_MODE": "nuni-id"})["mode"] == "nuni_id"
    assert auth.config({"STOCKAPP_AUTH_MODE": "typo"})["mode"] == "nuni_id"
    assert auth.config({})["mode"] == "none"


def test_safe_next():
    assert auth.safe_next("/watch?x=1") == "/watch?x=1"
    for bad in ("//evil.com", "https://evil.com", "/\\evil.com", "evil", "/auth/nuni/login", None):
        assert auth.safe_next(bad) == "/"


# ---------------------------------------------------------------- 로그인 없이 보기(STOCKAPP_PUBLIC_READ=1)
@pytest.fixture(scope="module")
def public(tmp_path_factory, rsa_key):
    fake = FakeNuni(rsa_key)
    c = make(tmp_path_factory, "authpublic", env(STOCKAPP_PUBLIC_READ="1"), fake)
    c.fake = fake
    return c


def test_public_read_guest_can_view(public):
    public.cookies.clear()
    me = public.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["guest"] is True and me.json()["authenticated"] is False
    for u in ("/", "/theme", "/symbol", "/lab", "/trend-lab", "/experiment", "/watch", "/api/market", "/api/strategies", "/api/indicators",
              "/api/lab/trend-bt/days", "/api/discovery", "/api/context", "/api/meta"):
        assert public.get(u).status_code == 200, u
    secret = "test-client-secret-not-real"
    for u in ("/api/market", "/api/meta", "/api/context", "/api/strategies", "/api/auth/me"):
        assert secret not in public.get(u).text


def test_public_read_guest_blocked_from_writes_and_admin(public):
    public.cookies.clear()
    for u in ("/api/settings", "/api/ops/status", "/api/ops/quality", "/api/ops/macro/catalog", "/api/ai/logs", "/openapi.json", "/docs"):
        r = public.get(u)
        assert r.status_code == 403 and r.json()["error"] == "읽기 전용", u
    for m, u in (("post", "/api/watch"), ("delete", "/api/watch/1"), ("post", "/api/strategy"), ("post", "/api/ops/backup"),
                 ("post", "/api/clock"), ("post", "/api/experiments"), ("post", "/api/discovery/snapshot"), ("post", "/api/batch")):
        r = getattr(public, m)(u, **({"json": {}} if m == "post" else {}))
        assert r.status_code == 403, (m, u)
    # 저장하지 않는 검사는 허용, 추세 백테스트는 쿨다운
    assert public.post("/api/lab/check", json={}).status_code not in (401, 403)
    assert public.post("/api/story/900402", json={}).status_code not in (401, 403)  # 초안 미리보기(저장 안 함)
    assert public.post("/api/lab/trend-bt", json={}).status_code not in (401, 403, 429)
    r = public.post("/api/lab/trend-bt", json={})
    assert r.status_code == 429 and r.headers["retry-after"] == "20"


def test_public_read_logged_in_user_unchanged(public):
    public.cookies.clear()
    r = login(public, public.fake)
    assert r.status_code == 303
    assert public.get("/api/settings").status_code == 200
    assert public.get("/api/ops/macro/catalog").status_code == 200   # 매크로 진단은 로그인 사용자만
    assert public.post("/api/watch", json={}).status_code not in (401, 403)
    assert public.get("/api/auth/me").json()["guest"] is False
    public.cookies.clear()


def test_public_read_every_write_route_blocked(public):
    """앱에 있는 모든 쓰기 경로(허용 목록 제외)를 게스트로 찔러 본다: 새 API가 생겨도 빠짐없이 403."""
    import re
    from stockapp.auth import GUEST_POST_ALLOW, GUEST_POST_ALLOW_PREFIX
    public.cookies.clear()
    seen = 0
    for r in public.app.routes:
        methods = getattr(r, "methods", None) or set()
        path = re.sub(r"\{[^}]+\}", "x", getattr(r, "path", ""))
        for m in methods - {"GET", "HEAD", "OPTIONS"}:
            if path in GUEST_POST_ALLOW or path.startswith(GUEST_POST_ALLOW_PREFIX) or path.startswith(("/api/auth/", "/auth/")):  # 로그인 흐름 자체
                continue
            res = public.request(m, path, json={})
            if path.startswith("/api/internal/"):  # n8n 내부 배치: 로그인 대신 자체 토큰으로 보호
                assert res.status_code in (401, 503), (m, path, res.status_code)
                continue
            assert res.status_code == 403, (m, path, res.status_code)
            seen += 1
    assert seen >= 10


def test_ai_market_off_does_not_write(public):
    """AI 꺼짐이면 5초마다 오는 해설 조회가 ai_logs 에 쓰지 않는다(게스트 조회가 DB 쓰기를 만들지 않게)."""
    public.cookies.clear()
    db = public.app.state.st.db
    assert public.get("/api/ai/market").status_code == 200
    n = len(db.query("SELECT id FROM ai_logs"))
    assert public.get("/api/ai/market").status_code == 200
    assert len(db.query("SELECT id FROM ai_logs")) == n

@pytest.mark.parametrize("before,after", [
    ("/market?mode=replay&date=2026-12-17&t=09:30&symbol=900402", "/market?symbol=900402"),
    ("/market?mode=fixed&date=2026-12-17&t=09:30", "/market"),
    ("/stories?sd=2026-12-17&sp=post&id=3", "/stories"),
    ("/m/story?sd=2026-12-17&sp=post", "/m/story"),
    ("/stories/calendar?cd=2026-12-17&sid=X&view=month", "/stories/calendar?view=month"),
    ("/replay?mode=replay&date=2026-12-17&t=09:30", "/market"),
    ("/m/replay", "/m/market"),
    ("/watch?watch_id=5", "/watch?watch_id=5"),
    ("/stories/events?id=3", "/stories/events?id=3"),
    ("//evil.com/?mode=replay", "/"),
    ("https://evil.com/", "/"),
])
def test_live_next(before, after):
    assert auth.live_next(before) == after


def test_login_and_relogin_start_live(locked):
    c, fake = locked, locked.fake
    c.cookies.clear()
    target = "/market?mode=replay&date=2026-12-17&t=09:30&symbol=900402"
    for _ in range(2):
        r = c.get("/auth/nuni/login", params={"next": target})
        q = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)
        fake.last_nonce = q["nonce"][0]
        r = c.get("/auth/nuni/callback", params={"code": "abc", "state": q["state"][0]})
        assert r.status_code == 303 and r.headers["location"] == "/market?symbol=900402"
        assert c.post("/api/auth/logout").status_code == 200
        c.cookies.clear()

    # 배포 전에 시작된 로그인 흐름에 남아 있는 과거 시점도 콜백에서 제거한다.
    r = c.get("/auth/nuni/login?next=/watch")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)
    fake.last_nonce = q["nonce"][0]
    from unittest.mock import patch
    original = auth.read_blob

    def old_flow(blob, cfg, kind):
        value = original(blob, cfg, kind)
        if kind == "flow" and value:
            return {**value, "next": target}
        return value

    with patch.object(auth, "read_blob", side_effect=old_flow):
        r = c.get("/auth/nuni/callback", params={"code": "abc", "state": q["state"][0]})
    assert r.status_code == 303 and r.headers["location"] == "/market?symbol=900402"
    c.cookies.clear()
