"""STOCK-02 데이터 관리 관리자 권한(D-021)·대시보드 자료·기존 운영 API 보존·엄격 모드 스위치."""

from __future__ import annotations

import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockapp import admin, auth, provider_keys
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.repo import Repo
from stockapp.settings import Settings

SKEY = Fernet.generate_key().decode()
ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"   # 시험용 가짜 회원 ID
MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa"
SECRET = "SCR-ECOS-KEY-STOCK02-7777"


def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{ADMIN},{MEMBER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


@pytest.fixture()
def syn(tmp_path):
    (tmp_path / "syn").mkdir()
    s = Settings(data_dir=str(tmp_path / "syn"))
    yield s, None


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def make(s, db, *, auth_env=None, admins=None, strict=False, extra=None):
    env = {provider_keys.KEY_ENV: SKEY, **(extra or {})}
    if admins is not None:
        env[admin.ADMIN_ENV] = admins
    if strict:
        env[admin.STRICT_ENV] = "1"
    app = create_app(s, db=db, wall=lambda: 1_000_000.0, auth_env=auth_env if auth_env is not None else {}, provider_env=env)
    return TestClient(app, raise_server_exceptions=False)


def as_user(c, sub, ae):
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(sub, "회원", auth.config(ae)))
    return c


# ---------------------------------------------------------------- 판정 단위
def test_parse_and_policy_unit():
    assert admin.parse_subs(" A, b  c,,") == {"a", "b", "c"}
    ae = nuni_env()
    cfg = auth.config(ae)
    p = admin.AdminPolicy({}, cfg, "live")
    tok = auth.new_session(ADMIN, "x", cfg)
    assert p.check(tok)[:2] == (403, "admin_not_configured")          # 설정 없음 → 기본 차단
    assert p.check(None)[:2] == (401, "login_required")
    p = admin.AdminPolicy({admin.ADMIN_ENV: ADMIN.upper()}, cfg, "live")
    assert p.check(tok)[:2] == (200, "ok")
    assert p.check(auth.new_session(MEMBER, "y", cfg))[:2] == (403, "not_admin")
    none = auth.config({})
    assert admin.AdminPolicy({}, none, "synthetic").check(None)[:2] == (200, "no_auth_synthetic")
    assert admin.AdminPolicy({}, none, "live").check(None)[:2] == (403, "auth_required")


# ---------------------------------------------------------------- 사용자 유형별
def test_admin_member_guest_anonymous(live):
    s, db = live
    ae = nuni_env()
    c = as_user(make(s, db, auth_env=ae, admins=ADMIN), ADMIN, ae)
    me = c.get("/api/auth/me").json()
    assert me["admin"] is True and me["admin_configured"] is True and me["admin_reason"] == "ok"
    assert ADMIN not in json.dumps({k: v for k, v in me.items() if k != "user"})   # 관리자 목록 원문을 따로 싣지 않음
    r = c.get("/api/data/overview")
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["op_time"]["basis"].startswith("실제 현재 시각")
    assert "db_path" not in json.dumps(d) and str(db.path) not in json.dumps(d)

    m = as_user(make(s, db, auth_env=ae, admins=ADMIN), MEMBER, ae)       # 일반 로그인 회원
    me = m.get("/api/auth/me").json()
    assert me["admin"] is False and me["admin_reason"] == "not_admin"
    r = m.get("/api/data/overview")
    assert r.status_code == 403 and r.json()["code"] == "not_admin"

    a = make(s, db, auth_env=ae, admins=ADMIN)                            # 비로그인
    assert a.get("/api/data/overview").status_code == 401
    assert a.get("/data", follow_redirects=False).status_code in (303, 404)   # 화면은 로그인으로(정적 빌드가 있을 때 303)

    g = make(s, db, auth_env=nuni_env(STOCKAPP_PUBLIC_READ="1"), admins=ADMIN)   # 손님(로그인 없이 보기)
    assert g.get("/api/data/overview").status_code == 403
    assert g.get("/api/auth/me").json()["admin"] is False


def test_admin_not_configured_blocks_everyone(live):
    s, db = live
    ae = nuni_env()
    for sub in (ADMIN, MEMBER):
        c = as_user(make(s, db, auth_env=ae, admins=None), sub, ae)
        me = c.get("/api/auth/me").json()
        assert me["admin"] is False and me["admin_configured"] is False and me["admin_reason"] == "admin_not_configured"
        r = c.get("/api/data/overview")
        assert r.status_code == 403 and r.json()["code"] == "admin_not_configured"
        assert "STOCKAPP_OPS_ADMIN_SUBS" in r.json()["reason"]
        # 기존 운영 기능은 기존 판정 그대로(설정이 없으면 허용 회원 전체) — 갑자기 막히지 않음
        assert c.get("/api/ops/status").status_code == 200
        assert c.get("/api/ops/db").status_code == 200
        # 예외(STOCK-03 지시 11절): 인증정보를 다루는 기존 공급처 키 API 는 신규 공급처 관리와 같은 보호 수준 → 관리자 미설정이면 차단
        r = c.get("/api/ops/providers")
        assert r.status_code == 403 and r.json()["code"] == "admin_not_configured"
        assert c.get("/api/data/providers").status_code == 403


def test_no_auth_server(syn, live):
    s, _ = syn
    c = make(s, None)
    assert c.get("/api/auth/me").json()["admin"] is True                  # 합성 시험 서버
    assert c.get("/api/data/overview").status_code == 200
    s2, db2 = live
    c2 = make(s2, db2)
    assert c2.get("/api/auth/me").json()["admin"] is False
    assert c2.get("/api/data/overview").status_code == 403                # 실시세 + 로그인 없음


def test_time_params_rejected_and_area_switch(syn):
    s, _ = syn
    c = make(s, None)
    for q in ("mode=replay", "date=2020-03-02", "t=10:00"):
        r = c.get(f"/api/data/overview?{q}")
        assert r.status_code == 400 and "실제 현재 시각" in r.json()["detail"]
    off = make(s, None, extra={admin.AREA_ENV: "0"})
    assert off.get("/api/data/overview").status_code == 404
    assert off.get("/api/auth/me").json()["data_area"] is False


# ---------------------------------------------------------------- 엄격 모드(기본 꺼짐)
def test_strict_switch_applies_admin_to_existing_ops(live):
    s, db = live
    ae = nuni_env()
    m = as_user(make(s, db, auth_env=ae, admins=ADMIN), MEMBER, ae)
    assert m.get("/api/ops/status").status_code == 200                   # 기본: 기존 동작
    assert m.get("/api/ops/yahoo/catalog").status_code == 200
    ms = as_user(make(s, db, auth_env=ae, admins=ADMIN, strict=True), MEMBER, ae)
    for path in ("/api/ops/status", "/api/ops/yahoo/catalog", "/api/ops/macro/catalog", "/api/settings", "/api/ops/providers", "/api/ops/db"):
        r = ms.get(path)
        assert r.status_code == 403 and r.json()["code"] == "not_admin", path
    assert ms.post("/api/ops/backup").status_code == 403
    assert ms.get("/api/market").status_code == 200                      # 투자 분석은 영향 없음
    ad = as_user(make(s, db, auth_env=ae, admins=ADMIN, strict=True), ADMIN, ae)
    assert ad.get("/api/ops/status").status_code == 200
    assert ad.get("/api/auth/me").json()["admin_strict"] is True
    # 엄격 모드 + 관리자 미설정: 기존 운영도 막힘(그래서 기본 꺼짐, 켜기 전 '관리자 설정 확인됨' 필요)
    nc = as_user(make(s, db, auth_env=ae, admins=None, strict=True), ADMIN, ae)
    assert nc.get("/api/ops/status").json()["code"] == "admin_not_configured"


# ---------------------------------------------------------------- 대시보드 자료: 상태 구분·비밀값 없음·외부 호출 없음
def test_overview_states_and_no_secrets(live, monkeypatch):
    s, db = live
    ae = nuni_env()
    calls = []
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("외부 호출")))
    c = as_user(make(s, db, auth_env=ae, admins=ADMIN, extra={"BOK_ECOS_API_KEY": SECRET, "TOSS_CLIENT_ID": "tid-x", "TOSS_CLIENT_SECRET": "tsec-x"}), ADMIN, ae)
    r = c.get("/api/data/overview")
    assert r.status_code == 200 and not calls
    txt = r.text
    for s_ in (SECRET, "tid-x", "tsec-x", SKEY, ADMIN):
        assert s_ not in txt
    by = {p["id"]: p for p in r.json()["data"]["providers"]}
    assert by["ecos"]["credential"] == "등록됨" and by["ecos"]["connection"] == "미확인"   # 키 있음 ≠ 정상
    assert by["kis"]["credential"] == "미등록" and by["kis"]["connection"] == "미설정"
    assert by["toss"]["credential"] == "등록됨" and by["toss"]["connection"] == "미확인"
    assert by["yahoo"]["credential"] == "키 필요 없음" and by["yahoo"]["connection"] == "미확인"


def test_provider_rows_classification():
    """STOCK-02 대시보드 연결 상태 이름(D-038)이 STOCK-03 공통 상태 계산(provider_hub)에서 같게 나오는지."""
    from stockapp import dataarea
    rows = [
        {"cred_state": "환경변수 사용", "registered": True, "verdict": "ok", "outcome": "ok", "note": "인증·자료 수신 성공"},
        {"cred_state": "등록됨", "registered": True, "verdict": "fail", "outcome": "auth_failed"},
        {"cred_state": "등록됨", "registered": True, "verdict": "unknown", "outcome": "ok", "stale": True},
        {"cred_state": "환경변수 사용", "registered": True, "verdict": "unknown", "outcome": "blocked"},
        {"cred_state": "미등록", "registered": False, "verdict": "unknown", "outcome": None},
        {"cred_state": "인증키 불필요", "registered": None, "verdict": "unknown", "outcome": None},
    ]
    out = [dataarea.legacy_fields(r) for r in rows]
    assert [r["connection"] for r in out] == ["정상", "연결 실패", "미확인", "미확인", "미설정", "미확인"]
    assert [r["credential"] for r in out] == ["등록됨", "등록됨", "등록됨", "등록됨", "미등록", "키 필요 없음"]
