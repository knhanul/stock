"""누니 ID(OIDC) 로그인 — 카카오 로그인은 id.nuni.co.kr 가 맡는다 (rent.nuni.co.kr 와 같은 방식).

- 켜기: STOCKAPP_AUTH_MODE=nuni_id (기본 none = 로그인 없음, 로컬 개발·테스트용).
- 흐름: /auth/nuni/login → id.nuni.co.kr (Authorization Code + PKCE S256, state, nonce, idp_hint=kakao)
  → /auth/nuni/callback → id_token(RS256)을 JWKS 로 검증 → 허용 목록(STOCKAPP_ALLOWED_NUNI_SUBS) 확인 → 서명된 세션 쿠키.
- 미로그인: 화면 요청은 로그인으로 303, /api/* 는 401 JSON. /api/health 는 항상 열림(헬스체크).
- STOCKAPP_PUBLIC_READ=1(로그인 없이 보기): 미로그인도 화면·조회(GET)를 쓴다. 설정·운영·AI 기록 조회와 쓰기(POST·DELETE)는 403,
  예외로 저장하지 않는 검사(/api/lab/check·diff)와 추세 백테스트(동시 1개, 미로그인 20초에 한 번)만 허용. 끄려면 값을 0으로 두고 웹 재시작.
- 켜져 있는데 설정이 빠졌으면 잠긴 상태(503)로 둔다(열어 두지 않음).
- 토큰·시크릿은 로그에 남기지 않는다. 외부 패키지 없이 표준 라이브러리만 쓴다(RSA 검증 포함).
"""

# 주의: FastAPI 가 install() 안의 Request 주석을 실제 타입으로 읽어야 하므로 "from __future__ import annotations" 를 쓰지 않는다.

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SESSION_COOKIE = "stock_session"
IDT_COOKIE = "stock_idt"
FLOW_COOKIE = "stock_oidc"
RELOGIN_COOKIE = "stock_relogin"
SESSION_DAYS = 7
# 로그인 없이 열어 두는 경로
INTERNAL_PREFIX = "/api/internal/"
# 로그인 없이 보기(STOCKAPP_PUBLIC_READ=1): 로그인 안 한 사람도 화면·조회 API(GET)를 쓴다. 쓰기는 막고 아래만 허용.
GUEST_BLOCK_GET = ("/api/settings", "/api/ops/", "/api/data/", "/api/market-analysis/", "/api/market-stories/", "/api/ai/logs", "/api/recap", "/docs", "/redoc", "/openapi.json")
GUEST_POST_ALLOW = {"/api/lab/check", "/api/lab/diff", "/api/lab/trend-bt"}  # 저장하지 않는 검사·추세 백테스트(동시 1개·쿨다운)
# 시험 운영 중 시장 이야기 화면의 조회만 공개한다(2026-12-26). 새 조회 주소나 관리용 주소는 자동으로 열지 않는다.
GUEST_STORY_READ = re.compile(
    r"/api/(?:market-stories/(?:story|archive|events|events/[^/]+|calendar|calendar/detail|calendar/stats|calendar/tags)"
    r"|market-analysis/(?:options|latest|result/[^/]+))"
)
GUEST_POST_ALLOW_PREFIX = ("/api/story/",)  # 저장하지 않는 초안 미리보기(GET 종목 장면 차트와 같은 계산)
GUEST_TBT_COOLDOWN_S = 20
PUBLIC_PATHS = {"/api/health", "/api/auth/me", "/api/auth/logout", "/auth/nuni/login", "/auth/nuni/callback", "/auth/logout", "/favicon.ico", "/apple-touch-icon.png",
                "/manifest.webmanifest", "/sw.js", "/pwa-192x192.png", "/pwa-512x512.png", "/pwa-maskable-512x512.png"}

_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class NuniError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def config(env: dict[str, str] | None = None) -> dict[str, Any]:
    e = os.environ if env is None else env
    g = lambda k, d="": str(e.get(k, d) or d).strip()  # noqa: E731
    mode = g("STOCKAPP_AUTH_MODE", "none").lower().replace("-", "_")
    return dict(
        mode=mode if mode in ("none", "nuni_id") else "nuni_id",  # 모르는 값이면 잠그는 쪽으로
        issuer=g("NUNI_ID_ISSUER", "https://id.nuni.co.kr").rstrip("/"),
        client_id=g("NUNI_ID_CLIENT_ID"),
        client_secret=g("NUNI_ID_CLIENT_SECRET"),
        redirect_uri=g("NUNI_ID_REDIRECT_URI", "https://stock.nuni.co.kr/auth/nuni/callback"),
        post_logout_uri=g("NUNI_ID_POST_LOGOUT_URI", "https://stock.nuni.co.kr/"),
        brand=g("NUNI_ID_BRAND", "nuni"),
        idp_hint=g("NUNI_ID_IDP_HINT", "kakao"),
        logout_sso=g("NUNI_ID_LOGOUT_SSO", "1") != "0",
        session_secret=g("STOCKAPP_SESSION_SECRET"),
        public_read=g("STOCKAPP_PUBLIC_READ", "0").lower() in ("1", "true", "yes", "on"),
        cookie_secure=g("STOCKAPP_COOKIE_SECURE", "1").lower() not in ("0", "false", "no", "off"),
        allowed={x.strip().lower() for x in re.split(r"[,\s]+", g("STOCKAPP_ALLOWED_NUNI_SUBS")) if UUID_RE.match(x.strip().lower())},
    )


def enabled(cfg: dict[str, Any]) -> bool:
    return cfg["mode"] == "nuni_id"


def configured(cfg: dict[str, Any]) -> bool:
    return bool(cfg["issuer"] and cfg["client_id"] and cfg["client_secret"] and cfg["allowed"])


# ------------------------------------------------------------ 서명 쿠키(세션·흐름)
def _key(cfg: dict[str, Any], purpose: str) -> bytes:
    base = cfg["session_secret"] or cfg["client_secret"]
    return hashlib.sha256(f"stockapp-{purpose}:".encode() + base.encode()).digest()


def sign_blob(obj: dict[str, Any], cfg: dict[str, Any], purpose: str) -> str:
    p = b64u(json.dumps(obj, separators=(",", ":")).encode())
    return p + "." + b64u(hmac.new(_key(cfg, purpose), p.encode(), hashlib.sha256).digest())


def read_blob(v: str | None, cfg: dict[str, Any], purpose: str) -> dict[str, Any] | None:
    try:
        p, s = str(v or "").split(".")
        if not hmac.compare_digest(s, b64u(hmac.new(_key(cfg, purpose), p.encode(), hashlib.sha256).digest())):
            return None
        o = json.loads(unb64u(p))
        return o if isinstance(o, dict) and o.get("exp", 0) > time.time() else None
    except Exception:
        return None


def session_user(cookie: str | None, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """유효한 세션이면 사용자. 허용 목록에서 빠진 사람은 기존 세션도 바로 무효."""
    if not configured(cfg):
        return None
    o = read_blob(cookie, cfg, "session")
    if not o or not UUID_RE.match(str(o.get("sub", ""))) or o["sub"] not in cfg["allowed"]:
        return None
    return {"sub": o["sub"], "nickname": o.get("nick") or "누니 회원"}


def new_session(sub: str, nickname: str | None, cfg: dict[str, Any]) -> str:
    return sign_blob({"sub": sub, "nick": nickname, "exp": int(time.time()) + SESSION_DAYS * 86400}, cfg, "session")


def safe_next(v: str | None) -> str:
    """로그인 후 돌아갈 주소 — 같은 사이트의 경로만 허용(열린 리다이렉트 방지)."""
    v = str(v or "/")
    if not v.startswith("/") or v.startswith("//") or "\\" in v or v.startswith("/auth/"):
        return "/"
    return v[:500]


def live_next(v: str | None) -> str:
    """새 로그인 뒤에는 최신 시점으로 연다. 시간과 관계없는 화면·선택은 유지한다."""
    safe = safe_next(v)
    try:
        u = urllib.parse.urlsplit(safe)
    except ValueError:
        return "/"
    page = u.path
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    drop = {"mode", "date", "t"}
    if page in ("/stories", "/m/story"):
        drop.update(("sd", "sp", "id"))
    if page in ("/stories/calendar", "/m/calendar") or (page in ("/stories/events", "/m/events") and any(k == "tab" and val == "calendar" for k, val in q)):
        drop.update(("cd", "sid"))
    if page == "/replay":
        page = "/market"
    elif page == "/m/replay":
        page = "/m/market"
    kept = [(k, val) for k, val in q if k not in drop]
    if len(kept) == len(q) and page == u.path:
        return safe
    return safe_next(urllib.parse.urlunsplit(("", "", page, urllib.parse.urlencode(kept), u.fragment)))


# ------------------------------------------------------------ RS256(표준 라이브러리)
def rsa_verify_sha256(n: int, e: int, msg: bytes, sig: bytes) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(sig) != k or k < 256:  # RSA 2048 이상만
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_DIGESTINFO + hashlib.sha256(msg).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def http_json(url: str, data: bytes | None = None, headers: dict[str, str] | None = None, timeout: float = 10) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception as e:
        raise NuniError("nuni_unavailable", type(e).__name__)


class Client:
    def __init__(self, cfg: dict[str, Any], fetch: Callable[..., tuple[int, dict]] = http_json) -> None:
        self.cfg = cfg
        self.fetch = fetch
        self._d: dict | None = None
        self._dt = 0.0
        self._jwks: dict[str, tuple[int, int]] = {}
        self._jt = 0.0

    def discovery(self) -> dict:
        if self._d and time.time() - self._dt < 3600:
            return self._d
        st, d = self.fetch(self.cfg["issuer"] + "/.well-known/openid-configuration")
        if st != 200 or not d.get("authorization_endpoint") or d.get("issuer") != self.cfg["issuer"]:
            raise NuniError("nuni_unavailable", "discovery")
        self._d, self._dt = d, time.time()
        return d

    def _key_for(self, kid: str | None) -> tuple[int, int] | None:
        now = time.time()
        if not self._jwks or (kid not in self._jwks and now - self._jt > 60) or now - self._jt > 600:
            st, j = self.fetch(self.discovery()["jwks_uri"])
            if st != 200:
                raise NuniError("token", "jwks")
            self._jwks = {k["kid"]: (int.from_bytes(unb64u(k["n"]), "big"), int.from_bytes(unb64u(k["e"]), "big"))
                          for k in j.get("keys", []) if k.get("kty") == "RSA" and k.get("kid")}
            self._jt = now
        return self._jwks.get(kid or "")

    def verify_id_token(self, tok: str, nonce: str | None = None, access_token: str | None = None) -> dict[str, Any]:
        c = self.cfg
        parts = str(tok or "").split(".")
        if len(parts) != 3:
            raise NuniError("token", "malformed")
        try:
            h = json.loads(unb64u(parts[0]))
            p = json.loads(unb64u(parts[1]))
            sig = unb64u(parts[2])
        except Exception:
            raise NuniError("token", "malformed")
        if h.get("alg") != "RS256":
            raise NuniError("token", "alg")
        key = self._key_for(h.get("kid"))
        if not key:
            raise NuniError("token", "kid")
        if not rsa_verify_sha256(key[0], key[1], f"{parts[0]}.{parts[1]}".encode(), sig):
            raise NuniError("token", "signature")
        now = time.time()
        if p.get("iss") != c["issuer"]:
            raise NuniError("token", "iss")
        aud = p.get("aud") if isinstance(p.get("aud"), list) else [p.get("aud")]
        if c["client_id"] not in aud or (len(aud) > 1 and p.get("azp") != c["client_id"]):
            raise NuniError("token", "aud")
        if not isinstance(p.get("exp"), (int, float)) or p["exp"] + 60 < now:
            raise NuniError("token", "expired")
        if isinstance(p.get("iat"), (int, float)) and p["iat"] - 60 > now:
            raise NuniError("token", "iat")
        if nonce is not None and (not p.get("nonce") or not hmac.compare_digest(str(p["nonce"]), nonce)):
            raise NuniError("token", "nonce")
        if not UUID_RE.match(str(p.get("sub", "")).lower()):
            raise NuniError("token", "sub")
        if p.get("brand_id") != c["brand"]:
            raise NuniError("token", "brand")
        if access_token and p.get("at_hash") and p["at_hash"] != b64u(hashlib.sha256(access_token.encode()).digest()[:16]):
            raise NuniError("token", "at_hash")
        nick = next((str(p[k]).strip()[:40] for k in ("nickname", "preferred_username") if isinstance(p.get(k), str) and p[k].strip()), None)
        return {"sub": str(p["sub"]).lower(), "nickname": nick}

    def authorize_url(self, state: str, nonce: str, verifier: str, force_login: bool = False) -> str:
        c = self.cfg
        q = {"response_type": "code", "client_id": c["client_id"], "redirect_uri": c["redirect_uri"], "scope": "openid",
             "state": state, "nonce": nonce, "code_challenge": b64u(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256"}
        if c["idp_hint"]:
            q["idp_hint"] = c["idp_hint"]
        if force_login:
            q["prompt"] = "login"
        return self.discovery()["authorization_endpoint"] + "?" + urllib.parse.urlencode(q)

    def _basic(self) -> dict[str, str]:
        c = self.cfg
        basic = base64.b64encode(f"{urllib.parse.quote(c['client_id'], safe='')}:{urllib.parse.quote(c['client_secret'], safe='')}".encode()).decode()
        return {"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + basic}

    def exchange(self, code: str, verifier: str, nonce: str) -> dict[str, Any]:
        c = self.cfg
        d = self.discovery()
        hdr = self._basic()
        body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": c["redirect_uri"], "code_verifier": verifier}).encode()
        st, t = self.fetch(d["token_endpoint"], body, hdr)
        if st != 200 or not t.get("id_token"):
            raise NuniError("token", f"HTTP {st} {str(t.get('error', ''))[:40]}")
        claims = self.verify_id_token(t["id_token"], nonce, t.get("access_token"))
        if t.get("refresh_token"):  # refresh token 은 쓰지 않음 → 바로 폐기
            try:
                self.fetch(d.get("revocation_endpoint") or c["issuer"] + "/oauth/revoke",
                           urllib.parse.urlencode({"token": t["refresh_token"], "token_type_hint": "refresh_token"}).encode(), hdr)
            except Exception:
                pass
        claims["id_token"] = t["id_token"]
        return claims

    def end_session_url(self, id_token_hint: str | None) -> str | None:
        d = self.discovery()
        if not d.get("end_session_endpoint"):
            return None
        q = {"client_id": self.cfg["client_id"], "post_logout_redirect_uri": self.cfg["post_logout_uri"]}
        if id_token_hint:
            q["id_token_hint"] = id_token_hint
        return d["end_session_endpoint"] + "?" + urllib.parse.urlencode(q)


MESSAGES = {
    "not_configured": "누니 ID 로그인 설정이 아직 끝나지 않았습니다. 관리자에게 문의하세요.",
    "nuni_unavailable": "누니 ID(id.nuni.co.kr)에 연결하지 못했습니다. 잠시 뒤 다시 시도하세요.",
    "access_denied": "로그인이 취소되었거나 사용할 수 없는 계정입니다.",
    "flow": "로그인 시간이 지났거나 요청이 올바르지 않습니다. 다시 로그인하세요.",
    "token": "로그인 확인에 실패했습니다. 다시 로그인하세요.",
    "nuni_error": "누니 ID 로그인 중 오류가 났습니다. 다시 시도하세요.",
    "not_allowed": "이 사이트에 접속이 허용되지 않은 계정입니다. 아래 회원 ID를 관리자에게 전달하세요.",
}


def message_page(code: str, sub: str | None = None) -> str:
    msg = MESSAGES.get(code, MESSAGES["nuni_error"])
    extra = f'<p>누니 회원 ID: <code>{html.escape(sub)}</code></p>' if sub else ""
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>이야기가 있는 스톡 — 로그인</title><style>body{font-family:system-ui,sans-serif;max-width:480px;margin:12vh auto;padding:0 20px;color:#222}"
            "a.btn{display:inline-block;margin-top:16px;padding:12px 18px;border-radius:8px;background:#fee500;color:#191919;text-decoration:none;font-weight:600}"
            "code{word-break:break-all;background:#f3f3f3;padding:2px 4px;border-radius:4px}</style></head><body>"
            f"<h1>이야기가 있는 스톡</h1><p>{html.escape(msg)}</p>{extra}"
            "<a class=\"btn\" href=\"/auth/nuni/login\">카카오로 로그인 (nuni-id)</a></body></html>")


def install(app: Any, env: dict[str, str] | None = None, fetch: Callable[..., tuple[int, dict]] | None = None,
            me_extra: Callable[[Any], dict[str, Any]] | None = None) -> dict[str, Any]:
    """FastAPI 앱에 로그인 라우트와 접근 제어를 붙인다. STOCKAPP_AUTH_MODE=none 이면 /api/auth/me 만 추가.
    me_extra(request): /api/auth/me 응답에 덧붙일 필드(예: 데이터 관리 관리자 여부, 원문 ID 없음)."""
    from fastapi import Request
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

    cfg = config(env)
    client = Client(cfg, fetch or http_json)
    on = enabled(cfg)
    ready = configured(cfg)
    secure = cfg["cookie_secure"]

    def set_cookie(r: Any, name: str, value: str, age: int, path: str = "/") -> None:
        if age <= 0:
            r.delete_cookie(name, path=path, secure=secure, httponly=True, samesite="lax")
        else:
            r.set_cookie(name, value, max_age=age, path=path, secure=secure, httponly=True, samesite="lax")

    def page(code: str, status: int = 200, sub: str | None = None) -> HTMLResponse:
        return HTMLResponse(message_page(code, sub), status_code=status, headers={"Cache-Control": "no-store"})

    public = bool(cfg.get("public_read"))
    guest_last = {"tbt": 0.0}

    @app.get("/api/auth/me")
    def auth_me(request: Request) -> Any:
        extra = me_extra(request) if me_extra else {}
        if not on:
            return {"mode": "none", "authenticated": False, "user": None, **extra}
        u = session_user(request.cookies.get(SESSION_COOKIE), cfg)
        body = {"mode": "nuni_id", "configured": ready, "authenticated": bool(u), "user": u, "login_url": "/auth/nuni/login",
                "guest": bool(public and not u), **extra}
        return JSONResponse(body, status_code=200 if (u or public) else 401, headers={"Cache-Control": "no-store"})

    if not on:
        return cfg

    @app.middleware("http")
    async def require_login(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if path in PUBLIC_PATHS or path.startswith(INTERNAL_PREFIX):  # 내부 배치 API는 자체 토큰(X-Internal-Token)으로 보호
            return await call_next(request)
        if not ready:
            if path.startswith("/api/"):
                return JSONResponse({"error": "로그인 설정 미완료", "reason": MESSAGES["not_configured"]}, status_code=503)
            return page("not_configured", 503)
        if session_user(request.cookies.get(SESSION_COOKIE), cfg):
            return await call_next(request)
        if public:
            ro = {"error": "읽기 전용", "reason": "로그인 없이 보기 모드에서는 저장·변경·관리 기능을 쓸 수 없습니다. 로그인하면 쓸 수 있어요."}
            if request.method in ("GET", "HEAD"):
                if not GUEST_STORY_READ.fullmatch(path) and any(path == p.rstrip("/") or path.startswith(p) for p in GUEST_BLOCK_GET):
                    return JSONResponse(ro, status_code=403, headers={"Cache-Control": "no-store"})
                return await call_next(request)
            if request.method == "POST" and (path in GUEST_POST_ALLOW or path.startswith(GUEST_POST_ALLOW_PREFIX)):
                if path == "/api/lab/trend-bt":
                    now = time.monotonic()
                    if now - guest_last["tbt"] < GUEST_TBT_COOLDOWN_S:
                        return JSONResponse({"error": "잠시 뒤 다시", "reason": f"로그인 없이 보기: 추세 백테스트는 {GUEST_TBT_COOLDOWN_S}초에 한 번"},
                                            status_code=429, headers={"Retry-After": str(GUEST_TBT_COOLDOWN_S)})
                    guest_last["tbt"] = now
                return await call_next(request)
            return JSONResponse(ro, status_code=403, headers={"Cache-Control": "no-store"})
        if path.startswith("/api/") or path in ("/docs", "/redoc", "/openapi.json") or request.method not in ("GET", "HEAD"):
            return JSONResponse({"error": "로그인 필요", "reason": "누니 ID(카카오)로 로그인하세요.", "login_url": "/auth/nuni/login"},
                                status_code=401, headers={"Cache-Control": "no-store"})
        nxt = path + (("?" + request.url.query) if request.url.query else "")
        return RedirectResponse("/auth/nuni/login?" + urllib.parse.urlencode({"next": live_next(nxt)}), status_code=303)

    @app.get("/auth/nuni/login", include_in_schema=False)
    def nuni_login(request: Request, next: str = "/") -> Any:
        if not ready:
            return page("not_configured", 503)
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        try:
            url = client.authorize_url(state, nonce, verifier, force_login=request.cookies.get(RELOGIN_COOKIE) == "1")
        except NuniError:
            return page("nuni_unavailable", 502)
        r = RedirectResponse(url, status_code=303)
        flow = {"state": state, "nonce": nonce, "verifier": verifier, "next": live_next(next), "exp": int(time.time()) + 600}
        set_cookie(r, FLOW_COOKIE, sign_blob(flow, cfg, "flow"), 600, path="/auth/nuni")
        set_cookie(r, RELOGIN_COOKIE, "", 0)
        return r

    @app.get("/auth/nuni/callback", include_in_schema=False)
    def nuni_callback(request: Request) -> Any:
        if not ready:
            return page("not_configured", 503)
        flow = read_blob(request.cookies.get(FLOW_COOKIE), cfg, "flow")

        def done(r: Any) -> Any:
            set_cookie(r, FLOW_COOKIE, "", 0, path="/auth/nuni")
            return r

        q = request.query_params
        err = q.get("error")
        if err:
            return done(page("access_denied" if err == "access_denied" else "nuni_error", 400))
        code, state = q.get("code"), q.get("state")
        if not flow or not code or not state or not hmac.compare_digest(str(state), str(flow.get("state", ""))):
            return done(page("flow", 400))
        try:
            claims = client.exchange(code, flow["verifier"], flow["nonce"])
        except NuniError as e:
            print("nuni-id login failed:", e.code, e.detail, flush=True)
            return done(page(e.code if e.code in MESSAGES else "nuni_error", 400))
        if claims["sub"] not in cfg["allowed"]:
            print("nuni-id login refused: member not on allowlist", flush=True)
            return done(page("not_allowed", 403, claims["sub"]))
        r = RedirectResponse(live_next(flow.get("next")), status_code=303)
        set_cookie(r, SESSION_COOKIE, new_session(claims["sub"], claims.get("nickname"), cfg), SESSION_DAYS * 86400)
        set_cookie(r, IDT_COOKIE, claims["id_token"], SESSION_DAYS * 86400)
        return done(r)

    def _logout_target(request: Request) -> str:
        to = "/"
        if cfg["logout_sso"]:
            try:
                to = client.end_session_url(request.cookies.get(IDT_COOKIE)) or "/"
            except NuniError:
                to = "/"
        return to

    def _clear(r: Any) -> Any:
        set_cookie(r, SESSION_COOKIE, "", 0)
        set_cookie(r, IDT_COOKIE, "", 0)
        set_cookie(r, RELOGIN_COOKIE, "1", 30 * 86400)  # 다음 로그인 1회는 카카오 계정을 다시 묻는다
        return r

    @app.post("/api/auth/logout")
    def api_logout(request: Request) -> Any:
        return _clear(JSONResponse({"ok": True, "redirect": _logout_target(request)}))

    @app.get("/auth/logout", include_in_schema=False)
    def get_logout(request: Request) -> Any:
        return _clear(RedirectResponse(_logout_target(request), status_code=303))

    return cfg
