"""배치 작업(sync-master·reconcile·archive-nas·backup)·내부 API·health·실시세 모드 화면 API 시험(모의 공급원·모의 NAS)."""

from __future__ import annotations

import os
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from live_fakes import ALL, THEMES, FakeMarket, make_clock, make_source

from stockapp import jobs
from stockapp.api import create_app
from stockapp.archive import NasStore
from stockapp.db import Database
from stockapp.live.collector import Collector
from stockapp.repo import Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import at

DATE = "2026-12-17"
TOKEN = "internal-token-for-test-9f8e7d"


@pytest.fixture()
def env(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=5, hot_retention_days=30, backup_keep=2)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def test_settings_mode_env_and_defaults():
    assert load(env={}).mode == "synthetic" and load(env={}).hot_retention_days == 30 and load(env={}).backup_keep == 14
    s = load(env={"STOCKAPP_MODE": "live", "STOCKAPP_HOT_RETENTION_DAYS": "20", "STOCKAPP_BACKUP_KEEP": "7"})
    assert s.is_live and s.hot_retention_days == 20 and s.backup_keep == 7
    with pytest.raises(ValueError):
        load(env={"STOCKAPP_MODE": "real"})
    assert "PASSWORD" not in str(s.to_dict()) and "TOKEN" not in str(s.to_dict()).upper().replace("TOKEN_", "")


def test_origin_lock_between_modes(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "x.db"))
    Repo(db).init_synthetic()
    with pytest.raises(RuntimeError):
        Repo(db, origin="live").init_live()  # 합성 DB를 실시세로 열지 않음
    db.close()
    db2 = Database("sqlite", path=str(tmp_path / "y.db"))
    Repo(db2, origin="live").init_live()
    assert not Repo(db2).is_initialized()
    db2.close()


def test_sync_master_symbols_themes_prev_close(env):
    s, db = env
    clock = make_clock(DATE, "08:40")
    src = make_source(s, FakeMarket(clock, DATE))
    r = jobs.run_job("sync-master", s, db=db, source=src, now=clock.wall_ns() / 1e9)
    assert r["ok"] and r["trading_day"] and r["symbols"] == len(ALL) and r["prev_close"] == len(ALL)
    assert db.scalar("SELECT kind FROM symbols WHERE symbol='005935'") == "preferred"
    assert db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (DATE,)) == 1
    assert db.scalar("SELECT prev_date FROM trading_days WHERE date=?", (DATE,)) == "2026-12-16"
    assert db.scalar("SELECT COUNT(*) FROM theme_membership WHERE valid_to IS NULL") == sum(len(v[1]) for v in THEMES.values())
    assert db.scalar("SELECT kind FROM symbols WHERE symbol='999990'") == "unclassified"  # 마스터 밖 테마 종목
    # 이튿날 테마에서 빠진 종목은 valid_to 로 닫힘(과거 소속은 보존)
    THEMES["100"][1].remove("000660")
    try:
        clock2 = make_clock("2026-12-18", "08:40")
        r2 = jobs.sync_master(s, db, make_source(s, FakeMarket(clock2, "2026-12-18")), now=clock2.wall_ns() / 1e9, holidays=set())
    finally:
        THEMES["100"][1].append("000660")
    assert r2["themes"]["closed"] == 1
    assert db.scalar("SELECT valid_to FROM theme_membership WHERE theme_id='100' AND symbol='000660'") == "2026-12-18"
    # 주말·휴장일
    sat = at("2026-12-19", "08:40")
    assert jobs.sync_master(s, db, src, now=sat, holidays=set())["trading_day"] is False
    assert jobs.sync_master(s, db, src, now=at("2026-12-24", "08:40"), holidays={"2026-12-24"})["reason"].startswith("휴장일")
    assert db.query("SELECT status FROM job_runs")[0]["status"] == "ok"


def test_reconcile_fills_missing_and_quality(env):
    s, db = env
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    Collector(s, db, src, clock=clock, holidays=set()).run_session(DATE)
    # 수집 후 일부 분봉 유실 + WebSocket 봉이 체결을 놓친 상황을 만든다
    db.execute("DELETE FROM bars_1m WHERE symbol='005930' AND date=? AND m BETWEEN 200 AND 209", (DATE,))
    db.execute("UPDATE bars_1m SET volume = volume - 5 WHERE symbol='000660' AND date=? AND m=375", (DATE,))
    clock.set_kst(__import__("datetime").datetime(2026, 12, 17, 15, 40, tzinfo=__import__("stockp0.clock", fromlist=["KST"]).KST))
    r = jobs.run_job("reconcile", s, db=db, source=src, now=clock.wall_ns() / 1e9)
    assert r["ok"], r
    assert r["filled_minutes"] == 10 and r["replaced_minutes"] == 1
    assert db.scalar("SELECT volume FROM bars_1m WHERE symbol='000660' AND date=? AND m=375", (DATE,)) == mk.bar("000660", 375)[4]
    assert db.scalar("SELECT src FROM bars_1m WHERE symbol='000660' AND date=? AND m=375", (DATE,)).endswith(":reconcile")
    q = r["quality"]
    assert q["ok"] and q["origin"] == "live" and q["info"]["days"][0]["bars"] > 0


def test_archive_backup_jobs_and_internal_api(env, monkeypatch):
    s, db = env
    clock = make_clock(DATE, "15:25")
    mk = FakeMarket(clock, DATE)
    Collector(s, db, make_source(s, mk), clock=clock, holidays=set()).run_session(DATE)
    nas_conn = sqlite3.connect(":memory:", check_same_thread=False)

    class KeepOpen(NasStore):
        def close(self):  # 시험에서 결과를 다시 보려고 닫지 않음
            pass

    app = create_app(s, db=db, wall=lambda: at(DATE, "16:00"))
    app.state.job_overrides = {"archive-nas": {"nas_factory": lambda: KeepOpen(nas_conn, "sqlite"), "now": at(DATE, "16:00")}}
    c = TestClient(app)
    # 토큰 미설정이면 내부 API 꺼짐
    monkeypatch.delenv("STOCKAPP_INTERNAL_TOKEN", raising=False)
    assert c.post("/api/internal/jobs/backup").status_code == 503
    monkeypatch.setenv("STOCKAPP_INTERNAL_TOKEN", TOKEN)
    assert c.post("/api/internal/jobs/backup").status_code == 401
    assert c.post("/api/internal/jobs/backup", headers={"X-Internal-Token": "wrong"}).status_code == 401
    assert c.post("/api/internal/jobs/nope", headers={"X-Internal-Token": TOKEN}).status_code == 404
    h = {"X-Internal-Token": TOKEN}
    r = c.post("/api/internal/jobs/archive-nas", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["include_today"] and [d["date"] for d in body["days"]] == [DATE] and body["days"][0]["verified"]
    assert nas_conn.execute("SELECT COUNT(*) FROM bars_1m").fetchone()[0] == db.scalar("SELECT COUNT(*) FROM bars_1m")
    # 백업 3회 → backup_keep=2 개만 남음
    for _ in range(3):
        rb = c.post("/api/internal/jobs/backup", headers=h)
        assert rb.status_code == 200 and rb.json()["ok"]
        time.sleep(1.05)
    left = [f for f in os.listdir(os.path.join(s.data_dir, "backups")) if f.endswith(".db")]
    assert len(left) == 2 and rb.json()["pruned"]
    runs = c.get("/api/internal/jobs", headers=h).json()["recent"]
    assert {x["job"] for x in runs} >= {"archive-nas", "backup"} and all(x["status"] == "ok" for x in runs)
    assert TOKEN not in str(db.query("SELECT * FROM job_runs")) + str(db.query("SELECT * FROM ops_log"))
    # 실패는 HTTP 500 으로 돌려줘 n8n 이 알림을 보낼 수 있게
    app.state.job_overrides = {"archive-nas": {"nas_factory": lambda: (_ for _ in ()).throw(ConnectionError("NAS 꺼짐"))}}
    rf = c.post("/api/internal/jobs/archive-nas", headers=h)
    assert rf.status_code == 500 and rf.json()["ok"] is False


def test_health_and_live_screens(env):
    s, db = env
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    jobs.sync_master(s, db, src, now=at(DATE, "08:40"), holidays=set())
    Collector(s, db, src, clock=clock, holidays=set()).run_session(DATE)
    app = create_app(s, db=db, wall=lambda: at(DATE, "15:10"))
    c = TestClient(app)
    h = c.get("/api/health").json()
    assert h["mode"] == "live" and h["origin"] == "live" and h["last_bar_ts"] == at(DATE, "15:29")
    assert h["collector"]["state"] == "closed" and "alive" in h["collector"]
    ctx = c.get("/api/context").json()["context"]
    assert ctx["origin"] == "live" and ctx["date"] == DATE and ctx["mode_label"].startswith("실시간(실제")
    assert ctx["feed"]["state"] in ("정상", "지연")
    m = c.get("/api/market").json()
    assert m["context"]["origin"] == "live" and m["data"]
    assert c.get("/api/discovery").status_code == 200
    assert c.get(f"/api/bars/005930").status_code == 200
    assert c.post("/api/clock", json={"t": "10:00"}).status_code == 409
    assert c.post("/api/feed", json={"scenario": "delayed"}).status_code == 409
    q = c.get("/api/ops/quality").json()["data"]
    assert q["origin"] == "live"


def test_synthetic_health_unchanged(tmp_path):
    s = Settings(data_dir=str(tmp_path))
    c = TestClient(create_app(s))
    h = c.get("/api/health").json()
    assert h["ok"] and h["origin"] == "synthetic" and h["mode"] == "synthetic" and h["last_bar_ts"] is None
    assert h["collector"]["state"] == "synthetic"


def test_live_on_postgres_hot_db():
    """운영 Hot DB 가 PostgreSQL 인 경우: 마이그레이션 002·UPSERT·수집·보정·이관이 같은 결과."""
    pytest.importorskip("psycopg")
    from stockp0.phase1b.pgtemp import TempPostgres

    t = TempPostgres()
    if not t.available:
        pytest.skip("PostgreSQL 바이너리 없음")
    with t:
        s = Settings(mode="live", db_backend="postgres", pg_dsn=t.dsn, live_universe_top_n=5)
        pg = Database("postgres", dsn=t.dsn)
        Repo(pg, origin="live").init_live()
        clock = make_clock(DATE, "15:20")
        mk = FakeMarket(clock, DATE)
        src = make_source(s, mk)
        assert jobs.sync_master(s, pg, src, now=at(DATE, "08:40"), holidays=set())["ok"]
        Collector(s, pg, src, clock=clock, holidays=set()).run_session(DATE)
        n = pg.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=?", (DATE,))
        assert n == len(ALL) * (390 - 9)
        r = jobs.reconcile(s, pg, src, now=at(DATE, "15:40"))
        assert r["ok"] and r["filled_minutes"] == 0 and r["replaced_minutes"] == 0
        nas = NasStore(sqlite3.connect(":memory:"), "sqlite")
        from stockapp.archive import archive_to_nas

        a = archive_to_nas(pg, nas, today=DATE, retention_days=30)
        assert a["ok"] and nas.query("SELECT COUNT(*) FROM bars_1m")[0][0] == n
        pg.close()
