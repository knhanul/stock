"""STOCK-03A 시스템 진단(데이터 관리 > 시스템 관리): 권한·조회 전용·외부 호출 없음·허용 목록 내려받기·미설정 처리.

가짜 회원 ID·가짜 키·합성 자료만 쓴다. 실제 운영 서버·NAS·공급처에는 연결하지 않는다.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import sys
import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockapp import admin, auth, provider_keys, sysdiag
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings
from stockapp.yahoo import YahooStore

SKEY = Fernet.generate_key().decode()
ADMIN = "0190f5a2-7c1e-7d3a-9b2f-3a3a3a3a3a3a"     # 가짜 회원 ID
MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000003aa"
NAS_PW = "nas-pass-FAKE-03A-xyz"
NAS_HOST = "10.99.88.77"
INTERNAL = "internal-token-FAKE-03A"
ECOS_ENV = "ENVECOSKEY03A0001"


def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{ADMIN},{MEMBER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db, tmp_path
    db.close()


def make(s, db, *, ae=None, admins=ADMIN, strict=False, extra=None):
    env = {provider_keys.KEY_ENV: SKEY, "ECOS_API_KEY": ECOS_ENV, **(extra or {})}
    if admins is not None:
        env[admin.ADMIN_ENV] = admins
    if strict:
        env[admin.STRICT_ENV] = "1"
    app = create_app(s, db=db, auth_env=ae if ae is not None else nuni_env(), provider_env=env)
    app.state.sysdiag.cpu_sample_s = 0.0
    return app, TestClient(app, raise_server_exceptions=False)


def as_user(c, sub, ae=None):
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(sub, "회원", auth.config(ae or nuni_env())))
    return c


# ---------------------------------------------------------------- 권한
def test_access_admin_member_anonymous_guest_unconfigured(live):
    s, db, _ = live
    _, c = make(s, db)
    assert c.get("/api/data/system").status_code == 401                       # 비로그인
    assert c.get("/api/data/system/export?format=json").status_code == 401
    assert c.post("/api/data/system/nas-check").status_code == 401
    _, m = make(s, db)
    as_user(m, MEMBER)
    r = m.get("/api/data/system")
    assert r.status_code == 403 and r.json()["code"] == "not_admin"           # 일반 회원
    assert m.get("/api/data/system/export?format=md").status_code == 403
    assert m.post("/api/data/system/nas-check").status_code == 403
    _, g = make(s, db, ae=nuni_env(STOCKAPP_PUBLIC_READ="1"))
    assert g.get("/api/data/system").status_code == 403                       # 손님(로그인 없이 보기)
    _, nc = make(s, db, admins=None)
    as_user(nc, ADMIN)
    r = nc.get("/api/data/system")
    assert r.status_code == 403 and r.json()["code"] == "admin_not_configured"   # 관리자 미설정: 본인도 차단
    _, a = make(s, db)
    as_user(a, ADMIN)
    r = a.get("/api/data/system")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    d = r.json()["data"]
    assert d["app"]["admin_check"] == "ok" and d["app"]["admin_configured"] is True and d["read_only"] is True
    assert a.get("/api/data/system?date=2026-12-17").status_code == 400      # 시장 기준 시각 안 받음(D-011)
    _, off = make(s, db, extra={admin.AREA_ENV: "0"})
    as_user(off, ADMIN)
    assert off.get("/api/data/system").status_code == 404


def test_no_auth_live_server_blocked(live):
    s, db, _ = live
    _, c = make(s, db, ae={})
    assert c.get("/api/data/system").json()["code"] == "auth_required"


# ---------------------------------------------------------------- SQLite 진단·마이그레이션·공급처 표
def test_sqlite_operational_db_and_migrations(live):
    s, db, _ = live
    _, a = make(s, db)
    as_user(a, ADMIN)
    d = a.get("/api/data/system").json()["data"]
    o = d["database"]
    assert o["backend"] == "sqlite" and o["connected"] and o["version"] == sqlite3.sqlite_version
    assert o["migrations"]["mig_005_applied"] and not o["migrations"]["pending"]
    assert "005_provider_hub.sql" in o["migrations"]["applied"]
    assert {t["table"]: t["exists"] for t in o["hub_tables"]} == {t: True for t in sysdiag.HUB_TABLES}
    kinds = {t["table"]: t["rows_kind"] for t in o["tables"]}
    assert kinds["provider_credentials"] == "exact"
    assert o["bytes"] > 0
    names = [f["name"] for f in d["sqlite_files"]]
    assert names == ["stockapp", "toss", "quotes", "toss_deep", "yahoo"]
    assert d["sqlite_files"][0]["same_as_operational"]
    missing = {f["name"]: f for f in d["sqlite_files"] if not f["exists"]}
    assert set(missing) == {"toss", "quotes", "toss_deep", "yahoo"}


def test_big_file_uses_estimates_not_full_count(live, monkeypatch):
    s, db, _ = live
    db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "x", "y"))
    monkeypatch.setattr(sysdiag, "BIG_FILE", 0)    # 모든 파일을 큰 파일로 본다
    _, a = make(s, db)
    as_user(a, ADMIN)
    tables = a.get("/api/data/system").json()["data"]["database"]["tables"]
    kinds = {t["table"]: t["rows_kind"] for t in tables}
    assert "exact" not in kinds.values()
    assert kinds["ops_log"] == "estimate"


def test_pending_migration_reported(live):
    s, db, _ = live
    _, a = make(s, db)       # 시작할 때 자동 적용되므로, 시작 뒤 기록을 지워 '적용 전' 상태를 흉내 낸다
    db.execute("DELETE FROM schema_migrations WHERE name='005_provider_hub.sql'")
    as_user(a, ADMIN)
    m = a.get("/api/data/system").json()["data"]["database"]["migrations"]
    assert not m["mig_005_applied"] and m["pending"] == ["005_provider_hub.sql"]


# ---------------------------------------------------------------- PostgreSQL 미설치·NAS 미설정
def test_postgres_driver_missing(live, monkeypatch):
    s, db, _ = live
    monkeypatch.setitem(sys.modules, "psycopg", None)     # import 실패
    _, a = make(s, db)
    as_user(a, ADMIN)
    d = a.get("/api/data/system").json()["data"]
    pg = d["postgres"]
    assert pg["driver_installed"] is False and pg["psycopg_version"] is None and pg["uses_postgres_now"] is False
    # STOCK-04(D-054): 신규 PostgreSQL 보류 → 운영 DB 가 SQLite 이면 드라이버 미설치는 확인 필요 항목이 아니다
    assert pg["migrations_parity"] is True and pg["new_financial_db"]["state"] == "보류"
    assert not any(t["item"] == "PostgreSQL 드라이버" for t in d["todo"])


def test_nas_not_configured_and_explicit_check_only(live):
    s, db, _ = live
    app, a = make(s, db)
    as_user(a, ADMIN)
    n = a.get("/api/data/system").json()["data"]["nas"]
    assert n["configured"] is False and n["state"] == "미설정"
    r = a.post("/api/data/system/nas-check").json()["data"]["result"]
    assert r["ok"] is False and r["error_type"] == "NotConfigured"


def test_nas_configured_connects_only_on_button(live):
    s, db, _ = live
    env = {"NAS_STOCK_DB_HOST": NAS_HOST, "NAS_STOCK_DB_USER": "stock", "NAS_STOCK_DB_PASSWORD": NAS_PW, "NAS_STOCK_DB_NAME": "nuni_stock"}
    app, a = make(s, db, extra=env)
    as_user(a, ADMIN)
    calls = []

    class Cur:
        def execute(self, sql):
            assert sql == "SELECT VERSION()"

        def fetchone(self):
            return ("5.6.51-log",)

    class Con:
        def cursor(self):
            return Cur()

        def close(self):
            pass

    def fake():
        calls.append(1)
        return Con()

    app.state.sysdiag.nas_connect = fake
    d = a.get("/api/data/system").json()["data"]
    assert d["nas"]["configured"] and d["nas"]["state"] == "확인 전" and not calls     # 화면 열기만으로 접속 안 함(STOCK-05: 기록 없음은 "확인 전")
    r = a.post("/api/data/system/nas-check", json={"host": "evil.example", "port": 22}).json()["data"]["result"]   # 주소 입력은 무시
    assert r["ok"] and r["version"] == "5.6.51-log" and calls == [1]
    d = a.get("/api/data/system").json()["data"]
    assert d["nas"]["state"] == "정상" and d["nas"]["last_check"]["version"].startswith("5.6")

    def boom():
        raise RuntimeError(f"connect failed host={NAS_HOST} password={NAS_PW}")

    app.state.sysdiag.nas_connect = boom
    r = a.post("/api/data/system/nas-check").json()["data"]["result"]
    assert r["ok"] is False and NAS_PW not in json.dumps(r)
    ex = a.get("/api/data/system/export?format=json").text
    assert NAS_PW not in ex and NAS_HOST not in ex


# ---------------------------------------------------------------- 워커 기록 없음·있음
def test_workers_without_records_are_unknown_not_ok(live):
    s, db, _ = live
    _, a = make(s, db)
    as_user(a, ADMIN)
    w = {x["id"]: x for x in a.get("/api/data/system").json()["data"]["collectors"]["workers"]}
    assert w["kiwoom"]["state"] == "미확인" and w["toss"]["state"] == "미확인"
    n8n = a.get("/api/data/system").json()["data"]["collectors"]["n8n"]
    assert n8n["state"] == "미설정" and all(j["state"] == "미확인" for j in n8n["jobs"])


def test_workers_with_records(live, monkeypatch):
    s, db, root = live
    now = int(time.time())
    HotStore(db).set_status(state="collecting", heartbeat_s=5, ws="connected", recent_errors=[f"x {root}/secret/path err"])
    ts = TossStore(str(root / "toss.db"))
    ts.set_meta("toss_status", json.dumps({"state": "waiting", "updated_at": now - 60, "recent_errors": ["12-20 TOSS_RATE status=429"]}))
    ts.conn.execute("INSERT INTO toss_bars_1m VALUES ('2026-12-18','005930',540,1,1,1,1,1,1,'krx',1)")
    ts.close()
    db.execute("INSERT INTO job_runs (job, triggered_by, started_at, finished_at, status) VALUES ('backup','api',?,?,'ok')", (now - 100, now - 90))
    monkeypatch.setenv("STOCKAPP_INTERNAL_TOKEN", INTERNAL)
    _, a = make(s, db, extra={"STOCKAPP_INTERNAL_TOKEN": INTERNAL})
    as_user(a, ADMIN)
    d = a.get("/api/data/system").json()["data"]
    w = {x["id"]: x for x in d["collectors"]["workers"]}
    assert w["kiwoom"]["state"] == "정상" and w["kiwoom"]["run_state"] == "collecting"
    assert str(root) not in (w["kiwoom"]["recent_error"] or "")
    assert w["toss"]["state"] == "정상" and w["toss"]["last_data_kst"] == "2026-12-18" and "429" in w["toss"]["recent_error"]
    n8n = d["collectors"]["n8n"]
    assert n8n["state"] == "기록 있음" and {j["job"]: j for j in n8n["jobs"]}["backup"]["last_status"] == "ok"
    tf = {f["name"]: f for f in d["sqlite_files"]}["toss"]
    assert tf["exists"] and tf["date_ranges"][0]["last"] == "2026-12-18"
    ex = a.get("/api/data/system/export?format=json").text + a.get("/api/data/system/export?format=md").text
    assert INTERNAL not in ex and str(root) not in ex


# ---------------------------------------------------------------- 야후
def test_yahoo_db_missing_is_not_created(live):
    s, db, root = live
    _, a = make(s, db)
    as_user(a, ADMIN)
    y = a.get("/api/data/system").json()["data"]["yahoo"]
    assert y["file_exists"] is False and y["state"] == "미설정" and len(y["items"]) == 9
    assert not (root / "yahoo.db").exists()


def test_yahoo_baseline_counts_and_no_prices_exported(live):
    s, db, root = live
    ys = YahooStore(str(root / "yahoo.db"))
    rows = [{"date": "2026-12-16", "open": 70.1, "high": 71.2, "low": 69.3, "close": 70.98765, "volume": None},
            {"date": "2026-12-17", "open": None, "high": 72.0, "low": 70.0, "close": 71.12345, "volume": 1000}]
    ys.save("CL=F", rows, {"currency": "USD", "name": "Crude Oil"}, "1y", int(time.time()))
    ys._c().close()
    before = os.path.getsize(root / "yahoo.db")
    _, a = make(s, db)
    as_user(a, ADMIN)
    y = a.get("/api/data/system").json()["data"]["yahoo"]
    it = {i["symbol"]: i for i in y["items"]}
    cl = it["CL=F"]
    assert cl["rows"] == 2 and cl["first_date"] == "2026-12-16" and cl["last_date"] == "2026-12-17"
    assert cl["currency"] == "USD" and cl["unit"] == "USD/배럴" and cl["null_total"] == 2 and cl["duplicates"] == 0
    assert it["GC=F"]["rows"] == 0 and it["GC=F"]["state"] == "자료 없음"
    assert y["total_rows"] == 2 and y["external_call"] is False
    ex = a.get("/api/data/system/export?format=json").text + a.get("/api/data/system/export?format=md").text
    assert "70.98765" not in ex and "71.12345" not in ex
    assert os.path.getsize(root / "yahoo.db") == before


# ---------------------------------------------------------------- 내려받기: 허용 목록·비밀값·개인정보 없음
def test_export_download_allowlist_and_no_secrets(live, monkeypatch):
    s, db, root = live
    monkeypatch.setenv("STOCKAPP_BUILD_COMMIT", "072dfd08fa2094bee5ce1dd46d661ad244840f4c")
    app, a = make(s, db, extra={"STOCKAPP_BUILD_COMMIT": "072dfd08fa2094bee5ce1dd46d661ad244840f4c"})
    as_user(a, ADMIN)
    a.put("/api/data/providers/ecos/terms", json={"changes": []})
    a.post("/api/data/providers/fred/credentials", json={"values": {"FRED_API_KEY": "abcdef0123456789abcdef0123456789"}})
    rj = a.get("/api/data/system/export?format=json")
    assert rj.status_code == 200 and rj.headers["content-type"].startswith("application/json")
    assert rj.headers["content-disposition"].startswith('attachment; filename="stockapp-sysdiag-') and rj.headers["cache-control"] == "no-store"
    j = rj.json()
    assert set(j) - {"export_note"} <= set(sysdiag.EXPORT_SPEC)
    assert j["app"]["commit"] == "072dfd08fa20" and "generated_kst" in j and j["todo"]
    rm = a.get("/api/data/system/export?format=md")
    assert rm.headers["content-type"].startswith("text/markdown") and rm.text.startswith("# 이야기가 있는 스톡 시스템 진단")
    for part in ("## 1. 애플리케이션", "## 3. 운영 DB", "## 5. 야후", "## 6. 수집기", "## 7. 공급처", "## 8. PostgreSQL", "## 9. NAS", "## 12. 확인 필요"):
        assert part in rm.text
    blob = rj.text + rm.text + a.get("/api/data/system").text
    for bad in (SKEY, ADMIN, MEMBER, ECOS_ENV, "abcdef0123456789abcdef0123456789", str(root), "test-client-secret-not-real"):
        assert bad not in blob, bad
    assert a.get("/api/data/system/export?format=xml").status_code == 422


def test_export_pick_drops_unknown_fields():
    rep = {"app": {"app_version": "1", "secret_thing": "x", "python": {"nested": "no"}}, "todo": [{"item": "a", "extra": "z"}], "raw_env": {"A": "B"}}
    out = sysdiag.export_json(rep)
    assert out["app"] == {"app_version": "1", "python": None} and out["todo"] == [{"item": "a"}] and "raw_env" not in out


# ---------------------------------------------------------------- 외부 호출 없음
def test_diagnostics_make_no_network_calls(live, monkeypatch):
    s, db, _ = live
    _, a = make(s, db, extra={"NAS_STOCK_DB_HOST": NAS_HOST, "NAS_STOCK_DB_USER": "u", "NAS_STOCK_DB_PASSWORD": NAS_PW, "NAS_STOCK_DB_NAME": "n"})
    as_user(a, ADMIN)
    opened = []
    real = socket.socket.connect

    def guard(self, addr):
        opened.append(addr)
        raise OSError("network blocked in test")

    monkeypatch.setattr(socket.socket, "connect", guard)
    try:
        assert a.get("/api/data/system").status_code == 200
        assert a.get("/api/data/system/export?format=json").status_code == 200
        assert a.get("/api/data/system/export?format=md").status_code == 200
    finally:
        monkeypatch.setattr(socket.socket, "connect", real)
    assert opened == []


# ---------------------------------------------------------------- 엄격 모드 영향
def test_strict_impact_and_unaffected_functions(live, monkeypatch):
    s, db, _ = live
    _, a = make(s, db)
    as_user(a, ADMIN)
    st = a.get("/api/data/system").json()["data"]["strict"]
    assert st["strict_on"] is False and st["safe_to_enable"] is True and st["affected_route_count"] >= 15
    g = {x["prefix"]: x for x in st["groups"]}
    assert g["/api/ops/yahoo"]["routes"] == 3 and g["/api/ops/macro"]["routes"] == 3 and g["/api/settings"]["routes"] >= 1
    _, nc = make(s, db, admins=None)
    # 관리자 미설정이면 진단 자체가 막히므로 안전 판정은 관리자 본인만 본다
    assert nc.get("/api/data/system").status_code in (401, 403)
    # 엄격 모드 켜짐: 일반 회원의 투자 분석·헬스·내부 작업은 그대로, 운영·설정만 관리자
    monkeypatch.setenv("STOCKAPP_INTERNAL_TOKEN", INTERNAL)
    _, m = make(s, db, strict=True)
    as_user(m, MEMBER)
    assert m.get("/api/market").status_code == 200
    assert m.get("/api/health").status_code == 200
    assert m.get("/api/symbols").status_code == 200
    assert m.get("/api/auth/me").status_code == 200
    assert m.get("/api/internal/jobs", headers={"X-Internal-Token": INTERNAL}).status_code == 200
    for p in ("/api/ops/status", "/api/ops/macro/catalog", "/api/ops/yahoo/stored", "/api/ops/db", "/api/settings"):
        assert m.get(p).status_code == 403, p
    assert m.post("/api/ops/macro/run", json={"ids": [], "days": 7}).status_code == 403
    assert m.post("/api/ops/yahoo/sync", json={}).status_code == 403
    _, ad = make(s, db, strict=True)
    as_user(ad, ADMIN)
    assert ad.get("/api/ops/status").status_code == 200
    assert ad.get("/api/data/system").json()["data"]["strict"]["strict_on"] is True


def test_synthetic_no_auth_server_opens_and_marks_workers_na(tmp_path):
    s = Settings(data_dir=str(tmp_path))
    app = create_app(s, auth_env={}, provider_env={})
    app.state.sysdiag.cpu_sample_s = 0.0
    c = TestClient(app)
    d = c.get("/api/data/system").json()["data"]
    assert d["app"]["admin_check"] == "no_auth_synthetic" and d["app"]["mode"] == "synthetic"
    assert all(w["state"] == "해당 없음" for w in d["collectors"]["workers"])
    assert d["resources"]["disk"]["total_bytes"] > 0
