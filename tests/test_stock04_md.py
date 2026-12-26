"""STOCK-04 NAS 통합 금융데이터(md_*)·저장공간 관리·통합 조회.

- 기본: 시험용 모의 NAS(SQLite, 같은 표·키)로 모든 논리를 시험한다.
- MySQL 5.6: 환경변수 STOCKAPP_TEST_MYSQL56="host:port:user:password" 가 있으면 그 서버에 임시 DB 를 만들어 같은 시험을 한 번 더 한다
  (STOCK-04 작업에서는 docker mysql:5.6.51 로 실행). 없으면 그 매개변수만 건너뛴다. 운영 NAS 에는 연결하지 않는다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid

import pytest

from stockapp import archive, mdcatalog, mdnas, mdquery, provider_registry as reg, storage
from stockapp.archive import NasStore

MY56 = os.environ.get("STOCKAPP_TEST_MYSQL56", "")


def _my_cfg(dbname: str) -> archive.NasConfig:
    host, port, user, pw = MY56.split(":", 3)
    return archive.nas_config({"NAS_STOCK_DB_HOST": host, "NAS_STOCK_DB_PORT": port, "NAS_STOCK_DB_USER": user,
                               "NAS_STOCK_DB_PASSWORD": pw, "NAS_STOCK_DB_NAME": dbname})


@pytest.fixture(params=["sqlite", "mysql56"])
def env(request):
    """(NasStore, 새 연결 함수). 기존 NAS 표(001~003)를 먼저 만들어 운영 nuni_stock 과 같은 출발점에서 시작한다."""
    if request.param == "sqlite":
        con = sqlite3.connect(":memory:", check_same_thread=False)
        nas = NasStore(con, "sqlite")
        nas.migrate()
        yield nas, None
        nas.close()
        return
    if not MY56:
        pytest.skip("STOCKAPP_TEST_MYSQL56 없음 → MySQL 5.6 실제 서버 시험 미실행")
    pytest.importorskip("pymysql")
    import pymysql

    host, port, user, pw = MY56.split(":", 3)
    name = "md_t_" + uuid.uuid4().hex[:10]
    root = pymysql.connect(host=host, port=int(port), user=user, password=pw)
    # 운영 NAS 와 같게 서버 기본 문자셋 utf8 인 DB(표는 utf8mb4 를 명시)
    root.cursor().execute(f"CREATE DATABASE {name} DEFAULT CHARACTER SET utf8")
    cfg = _my_cfg(name)
    nas = NasStore(archive.connect_mysql(cfg), "mysql")
    nas.migrate()
    yield nas, (lambda: archive.connect_mysql(cfg))
    nas.close()
    root.cursor().execute(f"DROP DATABASE {name}")
    root.close()


def applied(env_):
    nas, conn = env_
    mdnas.apply(nas)
    return nas, conn


# ====================================================================== 스키마·마이그레이션
def test_md_sql_is_mysql56_compatible_and_add_only():
    files = mdnas.md_migration_files()
    assert [os.path.basename(f) for f in files] == ["001_md_core.sql", "002_feature.sql", "003_event_story.sql", "004_schedule.sql"]
    sql = "\n".join(open(f, encoding="utf-8").read() for f in files)
    assert archive.check_mysql56(sql) == []
    stmts = archive.split_sql(sql)
    assert len(stmts) == len(mdnas.MD_TABLES)
    assert all(s.startswith("CREATE TABLE IF NOT EXISTS md_") for s in stmts)
    import re

    code = ";".join(stmts).upper()
    for bad in (r"\bDROP\b", r"\bALTER\b", r"\bTRUNCATE\b", r"\bDELETE\s+FROM\b", r"\bRENAME\b", r"\bUPDATE\s+\w+\s+SET\b"):
        assert not re.search(bad, code), bad
    assert sql.count("ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci") == len(stmts)


def test_md_migrations_are_not_auto_applied_by_existing_jobs():
    """기존 archive-nas·tossdeep 가 부르는 NasStore.migrate() 는 migrations/mysql 만 적용 → md 표는 만들지 않는다."""
    assert os.path.dirname(mdnas.md_migration_files()[0]) != archive.MIG_DIR
    con = sqlite3.connect(":memory:")
    nas = NasStore(con, "sqlite")
    nas.migrate()
    names = {r[0] for r in nas.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not any(n.startswith("md_") for n in names)
    assert set(mdnas.EXISTING_TABLES) <= names
    p = mdnas.plan(nas)
    assert p["schema_version"] == 0 and [x["name"] for x in p["pending"]] == ["001_md_core.sql", "002_feature.sql", "003_event_story.sql", "004_schedule.sql"] and p["existing_tables_missing"] == []


def test_apply_repeat_and_existing_tables_preserved(env):
    nas, _ = env
    nas.upsert("toss_bars_1m", ["date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "session", "avail"], ["date", "symbol", "t"],
               [("2026-12-18", "005930", 541, 1, 2, 1, 2, 10, 20, "krx", 1)])
    nas.commit()
    before = mdnas.plan(nas)
    r = mdnas.apply(nas)
    assert r["applied_now"] == ["001_md_core.sql", "002_feature.sql", "003_event_story.sql", "004_schedule.sql"] and r["after"]["schema_version"] == mdnas.SCHEMA_VERSION_LATEST
    assert sorted(r["after"]["md_tables_present"]) == sorted(mdnas.MD_TABLES)
    assert mdnas.apply(nas)["applied_now"] == []                        # 반복 실행 안전
    assert nas.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0] == 1     # 기존 자료 보존
    assert r["after"]["existing_tables_present"] == before["existing_tables_present"] == len(mdnas.EXISTING_TABLES)
    assert nas.query("SELECT COUNT(*) FROM schema_migrations WHERE name=%s", ("nas_md/001_md_core.sql",))[0][0] == 1
    v = mdnas.verify(nas)
    assert v["ok"], v["problems"]
    assert {t["table"]: t["pk"] for t in v["tables"]} == mdnas.EXPECTED_PK


def test_apply_resumes_after_mid_failure(env):
    nas, _ = env
    real = nas.execute
    n = {"k": 0}

    def flaky(sql, params=()):
        if sql.lstrip().upper().startswith("CREATE TABLE IF NOT EXISTS MD_"):
            n["k"] += 1
            if n["k"] == 5:
                raise RuntimeError("시험: 다섯 번째 표에서 끊김")
        return real(sql, params)

    nas.execute = flaky  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        mdnas.apply(nas)
    nas.execute = real  # type: ignore[method-assign]
    mid = mdnas.plan(nas)
    assert mid["schema_version"] == 0 and 0 < len(mid["md_tables_present"]) < len(mdnas.MD_TABLES)  # DDL 은 되돌려지지 않음
    r = mdnas.apply(nas)
    assert r["applied_now"] == ["001_md_core.sql", "002_feature.sql", "003_event_story.sql", "004_schedule.sql"] and len(r["after"]["md_tables_present"]) == len(mdnas.MD_TABLES)


def test_apply_refuses_non_md_statement(tmp_path, monkeypatch):
    d = tmp_path / "nas_md"
    d.mkdir()
    (d / "002_bad.sql").write_text("DROP TABLE toss_bars_1m;", encoding="utf-8")
    monkeypatch.setattr(mdnas, "MD_MIG_DIR", str(d))
    con = sqlite3.connect(":memory:")
    nas = NasStore(con, "sqlite")
    nas.migrate()
    with pytest.raises(ValueError, match="md_ 표 추가 문장만"):
        mdnas.apply(nas)
    assert nas.query("SELECT COUNT(*) FROM sqlite_master WHERE name='toss_bars_1m'")[0][0] == 1


# ====================================================================== 데이터 사전·매핑
def test_core15_and_yahoo_registered_without_duplicates():
    ids = [s.series_id for s in mdcatalog.SERIES]
    assert len(ids) == len(set(ids))
    assert len(mdcatalog.CORE15) == 15
    assert set(mdcatalog.CORE15) == {"IDX.KR.KOSPI", "IDX.KR.KOSDAQ", "IDX.US.DJI", "IDX.US.SPX", "IDX.US.COMP", "IDX.US.SOX", "CMD.WTI", "CMD.GOLD",
                                     "CMD.COPPER", "FX.USDKRW", "FX.DXY", "RATE.US.UST2Y", "RATE.US.UST10Y", "RATE.KR.KTB3Y", "IDX.US.VIX"}
    ysid = [std for _, _, std in reg.YAHOO_SYMBOLS]
    assert len(ysid) == 9 and all(s in ids for s in ysid) and len(set(ysid)) == 9
    assert {"CMD.WTI", "CMD.GOLD", "CMD.COPPER"} <= set(ysid) & set(mdcatalog.CORE15)   # 중복 항목은 같은 ID 재사용
    assert "FX.USD_BROAD" in ids and "FX.DXY" in ids                                     # 광의 달러지수 별도(D-026)
    assert mdcatalog.SERIES_BY_ID["CMD.WTI"].negative_allowed and not mdcatalog.SERIES_BY_ID["IDX.US.SPX"].negative_allowed


def test_registry_std_ids_match_dictionary():
    """공급처 정의(provider_registry)의 표준 ID 는 모두 데이터 사전에 있어야 한다(관리 책임 D-057)."""
    for pid, items in reg.DATASETS.items():
        for ds in items:
            if ds.std_id:
                assert ds.std_id in mdcatalog.SERIES_BY_ID, (pid, ds.id, ds.std_id)
    src = mdcatalog.series_sources()
    keys = [(r["series_id"], r["provider_id"], r["valid_from"]) for r in src]
    assert len(keys) == len(set(keys))
    by = {(r["series_id"], r["provider_id"], r["provider_code"]) for r in src}
    assert ("CMD.WTI", "yahoo", "CL=F") in by and ("RATE.US.UST10Y", "fred", "DGS10") in by
    assert ("IDX.KR.KOSDAQ", "toss", "KOSDAQ") in by and ("IDX.KR.KOSPI", "toss", "KOSPI") in by
    ecos = next(r for r in src if r["series_id"] == "FX.USDKRW.BOK_BASE")
    assert (ecos["table_code"], ecos["item_code"]) == ("731Y001", "0000001")
    ktb = next(r for r in src if r["series_id"] == "RATE.KR.KTB3Y")
    # STOCK-05A: 운영 보고서(2026-12-21)에서 ECOS 817Y002/010200000 수신 확인 → 코드 확정(그 전에는 '코드 미확인')
    assert ktb["provider_code"] == "817Y002/010200000" and ktb["verify_status"].startswith("운영 수신 확인")


def test_seed_is_idempotent_and_dry_run_writes_nothing(env):
    nas, _ = applied(env)
    d = mdnas.seed(nas, dry_run=True)
    assert d["summary"]["md_series"]["insert"] == len(mdcatalog.SERIES)
    assert nas.query("SELECT COUNT(*) FROM md_series")[0][0] == 0
    s1 = mdnas.seed(nas, dry_run=False)
    s2 = mdnas.seed(nas, dry_run=False)
    for t, v in s2["summary"].items():
        assert v["insert"] == 0 and v["update"] == 0, (t, v, s2["tables"][t])
    assert nas.query("SELECT COUNT(*) FROM md_series")[0][0] == len(mdcatalog.SERIES)
    assert nas.query("SELECT COUNT(*) FROM md_provider")[0][0] == len(reg.PROVIDERS) + 1
    assert s1["summary"]["md_retention"]["insert"] == 2 * len(mdcatalog.RETENTION)
    assert nas.query("SELECT COUNT(*) FROM md_retention WHERE auto_delete<>0")[0][0] == 0     # 자동 삭제 기본 꺼짐
    # 보유 자료 없음 → 수집 완료로 보이지 않음
    rows = storage.holdings_table({"holdings": []}, None)
    assert all(r["state"] == mdcatalog.HOLD_REFERENCE_ONLY for r in rows)
    # 한글·특수문자 보존(utf8mb4)
    assert nas.query("SELECT name_ko FROM md_series WHERE series_id='IDX.US.SPX'")[0][0] == "S&P500"


def test_seed_does_not_overwrite_user_choices(env):
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False)
    nas.execute("UPDATE md_retention SET apply_state='사용자 확인' WHERE dataset_key='cmd.yahoo_daily' AND policy_kind='recommended'")
    nas.commit()
    s = mdnas.seed(nas, dry_run=False)
    assert s["summary"]["md_retention"]["update"] == 0
    assert nas.query("SELECT apply_state FROM md_retention WHERE dataset_key='cmd.yahoo_daily' AND policy_kind='recommended'")[0][0] == "사용자 확인"


def test_seed_rejects_too_long_value_instead_of_truncating(env, monkeypatch):
    nas, _ = applied(env)
    orig = mdcatalog.provider_rows
    monkeypatch.setattr(mdcatalog, "provider_rows", lambda now: [{**orig(now)[0], "name_ko": "가" * 101}])
    with pytest.raises(ValueError, match="길이"):
        mdnas.seed(nas, dry_run=False, calendar=False)


def test_krx_calendar_from_trading_days(env):
    nas, _ = applied(env)
    from datetime import datetime
    from zoneinfo import ZoneInfo

    z = ZoneInfo("Asia/Seoul")
    rows = []
    for d, oh in (("2026-11-19", 10), ("2026-11-20", 9)):   # 수능일 10시 개장 같은 특수일도 trading_days 값 그대로
        y, m, dd = map(int, d.split("-"))
        o = int(datetime(y, m, dd, oh, 0, tzinfo=z).timestamp())
        c = int(datetime(y, m, dd, 15, 30, tzinfo=z).timestamp())
        rows.append((d, None, o, c, None))
    nas.upsert("trading_days", ["date", "prev_date", "open_ts", "close_ts", "note"], ["date"], rows)
    nas.commit()
    r = mdnas.seed_krx_calendar(nas, dry_run=False)
    assert r["insert"] == 2
    assert mdnas.seed_krx_calendar(nas, dry_run=False)["insert"] == 0
    got = {str(mdnas._norm(x[0])): x[1:] for x in nas.query("SELECT trade_date, is_open, open_local, verify_status FROM md_market_calendar")}
    assert got["2026-11-19"] == (1, "10:00", "실거래 기록") and got["2026-11-20"][1] == "09:00"
    assert nas.query("SELECT COUNT(*) FROM md_market_calendar WHERE is_open=0")[0][0] == 0      # 휴장일은 만들지 않음(미확인)


def test_session_bounds_follow_dst_rules():
    # 2026-03-08 미국 서머타임 시작: 3/6(금) 09:30 EST = 14:30 UTC, 3/9(월) 09:30 EDT = 13:30 UTC
    o1, _ = mdnas.session_bounds("2026-03-06", "America/New_York", "09:30", "16:00")
    o2, c2 = mdnas.session_bounds("2026-03-09", "America/New_York", "09:30", "16:00")
    assert time.gmtime(o1).tm_hour == 14 and time.gmtime(o2).tm_hour == 13 and time.gmtime(c2).tm_hour == 20
    k, _ = mdnas.session_bounds("2026-07-01", "Asia/Seoul", "09:00", "15:30")
    assert time.gmtime(k).tm_hour == 0                                                  # 한국은 서머타임 없음
    co, cc = mdnas.session_bounds("2026-03-09", "America/Chicago", "17:00", "16:00")       # 선물: 전날 저녁 개장
    assert cc - co == 23 * 3600 and time.gmtime(co).tm_mday == 8


# ====================================================================== 값 쓰기
def _seeded(env_):
    nas, conn = applied(env_)
    mdnas.seed(nas, dry_run=False, calendar=False)
    return nas, conn


def test_daily_null_negative_duplicates_and_revision_history(env):
    nas, _ = _seeded(env)
    rows = [{"series_id": "CMD.WTI", "provider_id": "yahoo", "trade_date": "2020-04-20", "o": 17.73, "h": 17.85, "l": -40.32, "c": -37.63, "volume": None},
            {"series_id": "CMD.WTI", "provider_id": "yahoo", "trade_date": "2020-04-21", "o": None, "h": None, "l": None, "c": 10.01, "volume": 5},
            {"series_id": "IDX.US.SPX", "provider_id": "kis", "trade_date": "2020-04-20", "o": 1, "h": 1, "l": -1, "c": 1, "volume": None}]
    r = mdnas.upsert_daily(nas, rows, now=1000)
    assert r.as_dict() == {"new": 3, "same": 0, "changed": 0, "flagged": 1}
    got = {(x["series_id"], x["trade_date"]): x for x in mdnas.daily_range(nas, "CMD.WTI", "2020-04-01", "2020-04-30")}
    assert got[("CMD.WTI", "2020-04-20")]["c"] == -37.63 and got[("CMD.WTI", "2020-04-20")]["quality"] == "ok"   # 음수 허용 지표
    assert got[("CMD.WTI", "2020-04-20")]["volume"] is None and got[("CMD.WTI", "2020-04-21")]["o"] is None       # 0 으로 바꾸지 않음
    assert mdnas.daily_range(nas, "IDX.US.SPX", "2020-04-20", "2020-04-20")[0]["quality"] == "suspect"            # 음수 불허 → 표시만
    # 같은 값 재저장 = 중복 없음
    assert mdnas.upsert_daily(nas, rows[:2], now=1001).as_dict()["same"] == 2
    assert nas.query("SELECT COUNT(*) FROM md_daily")[0][0] == 3
    # 정정 → 이전 값 보존
    r3 = mdnas.upsert_daily(nas, [{**rows[1], "c": 10.5}], now=1002, run_id="run-x")
    assert r3.changed == 1
    rev = nas.query("SELECT revision, old_values, run_id FROM md_value_revision WHERE target='daily' AND series_id='CMD.WTI'")
    assert len(rev) == 1 and rev[0][0] == 1 and json.loads(rev[0][1])["c"] == 10.01 and rev[0][2] == "run-x"
    assert mdnas.daily_range(nas, "CMD.WTI", "2020-04-21", "2020-04-21")[0]["revision"] == 1
    # 공급처별 따로(같은 날 다른 공급처는 덮지 않음)
    mdnas.upsert_daily(nas, [{**rows[0], "provider_id": "kis", "c": -37.0}])
    assert len(mdnas.daily_range(nas, "CMD.WTI", "2020-04-20", "2020-04-20")) == 2
    with pytest.raises(ValueError, match="md_series 에 없는"):
        mdnas.upsert_daily(nas, [{**rows[0], "series_id": "CMD.UNKNOWN"}])


def test_daily_as_of_uses_only_available_rows_and_range_limit(env):
    nas, _ = _seeded(env)
    mdnas.upsert_daily(nas, [{"series_id": "IDX.US.SPX", "provider_id": "kis", "trade_date": "2026-12-17", "c": 1.0, "avail_at": 100},
                             {"series_id": "IDX.US.SPX", "provider_id": "kis", "trade_date": "2026-12-18", "c": 2.0, "avail_at": 200},
                             {"series_id": "IDX.US.SPX", "provider_id": "kis", "trade_date": "2026-12-19", "c": 3.0}])
    assert [x["c"] for x in mdnas.daily_range(nas, "IDX.US.SPX", "2026-12-01", "2026-12-31", as_of=150)] == [1.0]
    assert len(mdnas.daily_range(nas, "IDX.US.SPX", "2026-12-01", "2026-12-31")) == 3
    with pytest.raises(ValueError, match="너무 김"):
        mdnas.daily_range(nas, "IDX.US.SPX", "1900-01-01", "2026-12-31", max_days=3650)


def test_observation_missing_value_kept_as_null(env):
    nas, _ = _seeded(env)
    r = mdnas.upsert_observation(nas, [{"series_id": "RATE.US.UST10Y", "provider_id": "fred", "obs_date": "2026-12-17", "value": None},
                                       {"series_id": "RATE.US.UST10Y", "provider_id": "fred", "obs_date": "2026-12-18", "value": 4.2}])
    assert r.new == 2
    got = dict((str(mdnas._norm(a)), (b, q)) for a, b, q in nas.query("SELECT obs_date, value, quality FROM md_observation"))
    assert got["2026-12-17"] == (None, "missing") and got["2026-12-18"][0] == 4.2
    assert mdnas.upsert_observation(nas, [{"series_id": "RATE.US.UST10Y", "provider_id": "fred", "obs_date": "2026-12-18", "value": 4.2}]).same == 1


def test_economic_vintages_and_point_in_time(env):
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False, calendar=False)
    now = int(time.time())
    # STOCK-05A 부터 ECO.US.CPI 는 데이터 사전(seed)에 들어 있다
    assert nas.query("SELECT store_kind FROM md_series WHERE series_id='ECO.US.CPI'")[0][0] == "economic"
    del now

    def ts(d):
        from datetime import datetime, timezone
        return int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())

    first = {"series_id": "ECO.US.CPI", "provider_id": "fred", "period_start": "2026-10-01", "realtime_start": "2026-11-13", "value": 3.0,
             "release_at": ts("2026-11-13T13:30:00"), "source_vintage": "alfred", "period_label": "2026-10"}
    revised = {**first, "realtime_start": "2026-12-12", "value": 3.1, "release_at": ts("2026-12-12T13:30:00")}
    r = mdnas.upsert_economic(nas, [first, revised])
    assert r.new == 2
    rows = {str(mdnas._norm(x[0])): x[1:] for x in nas.query(
        "SELECT realtime_start, vintage_seq, is_first_release, realtime_end, value FROM md_economic ORDER BY realtime_start")}
    r1 = rows["2026-11-13"]
    assert r1[0] == 1 and r1[1] == 1 and str(mdnas._norm(r1[2])) == "2026-12-12"
    assert rows["2026-12-12"][0] == 2 and rows["2026-12-12"][1] == 0 and rows["2026-12-12"][2] is None
    # 시점 기준: 그때 알 수 있던 발표판만
    assert [x["value"] for x in mdnas.economic_as_of(nas, "ECO.US.CPI", ts("2026-11-20T00:00:00"))["rows"]] == [3.0]
    assert [x["value"] for x in mdnas.economic_as_of(nas, "ECO.US.CPI", ts("2026-12-20T00:00:00"))["rows"]] == [3.1]
    assert mdnas.economic_as_of(nas, "ECO.US.CPI", ts("2026-11-13T12:00:00"))["rows"] == []        # 발표 시각 전
    # 다시 받아도 중복 없음, 이전 발표판 보존
    assert mdnas.upsert_economic(nas, [first, revised]).same == 2
    assert nas.query("SELECT COUNT(*) FROM md_economic")[0][0] == 2
    # 같은 발표판 값 정정 → 이력
    assert mdnas.upsert_economic(nas, [{**first, "value": 2.9}]).changed == 1
    assert nas.query("SELECT COUNT(*) FROM md_value_revision WHERE target='eco'")[0][0] == 1


# ====================================================================== 수집 작업·누락
def test_collection_resume_from_last_checkpoint(env):
    nas, _ = applied(env)
    a = mdnas.start_or_resume(nas, job_kind="backfill", provider_id="fred", series_id="RATE.US.UST10Y", target_from="2000-01-01", target_to="2026-12-18")
    assert not a["resumed"]
    mdnas.checkpoint(nas, a["run_id"], "2005-12-31", {"new": 1500, "same": 0})
    mdnas.finish(nas, a["run_id"], "failed", error="연결 끊김 password=abc")
    b = mdnas.start_or_resume(nas, job_kind="backfill", provider_id="fred", series_id="RATE.US.UST10Y", target_from="2000-01-01", target_to="2026-12-18")
    assert b["resumed"] and b["run_id"] == a["run_id"] and b["cursor_pos"] == "2005-12-31" and b["counts"]["n_ok"] == 1500
    mdnas.finish(nas, b["run_id"], "done")
    c = mdnas.start_or_resume(nas, job_kind="backfill", provider_id="fred", series_id="RATE.US.UST10Y", target_from="2000-01-01", target_to="2026-12-18")
    assert not c["resumed"] and c["run_id"] != a["run_id"]


def test_gaps_distinguish_holidays_unknown_days_and_monthly():
    cal = {"2026-12-21": 1, "2026-12-22": 1, "2026-12-23": 1, "2026-12-24": 1, "2026-12-25": 0, "2026-12-28": 1}
    g = mdnas.find_gaps("D", "2026-12-21", "2026-12-29", ["2026-12-21", "2026-12-24", "2026-12-28"], cal)
    assert g["missing"] == [("2026-12-22", "2026-12-23")]            # 휴장일(25일)·주말은 누락 아님
    assert g["calendar_unknown"] == [("2026-12-29", "2026-12-29")]    # 달력에 없는 평일은 따로
    m = mdnas.find_gaps("M", "2026-01-01", "2026-06-30", ["2026-01-01", "2026-02-01", "2026-04-01", "2026-05-01", "2026-06-01"], None)
    assert m["missing"] == [("2026-03-01", "2026-03-01")] and m["expected"] == 6   # 월별은 일별로 누락 처리하지 않음
    q = mdnas.find_gaps("Q", "2025-01-01", "2025-12-31", ["2025-02-15", "2025-11-01"], None)
    assert q["missing"] == [("2025-04-01", "2025-07-01")]


def test_record_gaps_idempotent(env):
    nas, _ = applied(env)
    g = {"missing": [("2026-12-22", "2026-12-23")], "calendar_unknown": []}
    assert mdnas.record_gaps(nas, "IDX.KR.KOSPI", "toss", g) == 1
    mdnas.record_gaps(nas, "IDX.KR.KOSPI", "toss", g)
    assert nas.query("SELECT COUNT(*) FROM md_gap")[0][0] == 1


# ====================================================================== 장애 처리
def test_error_classification_gate_and_retry_limit():
    class OpErr(Exception):
        pass

    assert mdnas.classify(ConnectionError("NAS MySQL 접속 실패: timed out")) == "timeout"
    assert mdnas.classify(ConnectionError("NAS MySQL 접속 실패: refused")) == "connect"
    assert mdnas.classify(RuntimeError("NAS 접속 정보 미설정(NAS_STOCK_DB_HOST·USER·NAME)")) == "not_configured"
    assert mdnas.classify(OpErr(2006, "MySQL server has gone away")) == "disconnected"
    assert mdnas.classify(OpErr(1045, "Access denied for user")) == "auth"
    assert mdnas.classify(OpErr(1146, "Table doesn't exist")) == "schema"
    t = [0.0]
    g = mdnas.NasGate(cooldown_s=60, clock=lambda: t[0])
    g.fail("connect")
    g.check()                       # 한 번 실패로는 막지 않음
    g.fail("connect")
    with pytest.raises(mdnas.NasUnavailable) as e:
        g.check()
    assert e.value.kind == "cooldown"
    t[0] = 61
    g.check()
    g.ok()
    calls = []

    def boom():
        calls.append(1)
        raise ConnectionError("NAS MySQL 접속 실패: refused")

    with pytest.raises(ConnectionError):
        mdnas.with_retry(boom, retries=2, sleep=lambda s: None)
    assert len(calls) == 3
    calls.clear()

    def auth_fail():
        calls.append(1)
        raise OpErr(1045, "Access denied")

    with pytest.raises(OpErr):
        mdnas.with_retry(auth_fail, retries=2, sleep=lambda s: None)
    assert len(calls) == 1                                           # 인증 오류는 재시도 안 함


def _hot_db(tmp_path):
    from stockapp.db import Database
    from stockapp.repo import Repo

    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    return db


def test_service_not_configured_and_offline_keeps_last_success(tmp_path):
    db = _hot_db(tmp_path)
    svc = mdnas.MdNasService(enabled=True, configured=False, connect=None, db=db)
    r = svc.check()
    assert not r["ok"] and r["error_kind"] == "not_configured" and svc.saved()["last"]["error_kind"] == "not_configured"
    off = mdnas.MdNasService(enabled=False, configured=True, connect=lambda: None, db=db)
    assert off.check()["error_kind"] == "disabled"
    # 성공 1번 → 연결 실패 2번 → 쉬는 시간: 마지막 성공은 그대로 보임
    con = sqlite3.connect(":memory:", check_same_thread=False)
    good = NasStore(con, "sqlite")
    good.migrate()
    mdnas.apply(good)
    state = {"up": True}

    class Wrap:
        def __init__(self, c):
            self.c = c

        def cursor(self):
            return self.c.cursor()

        def commit(self):
            self.c.commit()

        def rollback(self):
            self.c.rollback()

        def close(self):
            pass

    def connect():
        if not state["up"]:
            raise ConnectionError("NAS MySQL 접속 실패: [Errno 111] Connection refused password=hunter2")
        return Wrap(con)

    t = [1000.0]
    svc2 = mdnas.MdNasService(enabled=True, configured=True, connect=connect, db=db, gate=mdnas.NasGate(cooldown_s=300, clock=lambda: t[0]),
                              wall=lambda: t[0])
    # 모의 NAS 는 sqlite 이므로 상태 확인은 sqlite 방언으로
    orig = mdnas.NasStore
    try:
        mdnas.NasStore = lambda c, d="mysql": orig(c, "sqlite")  # type: ignore[assignment]
        ok = svc2.check()
        assert ok["ok"] and ok["schema_version"] == mdnas.SCHEMA_VERSION_LATEST
        state["up"] = False
        f1 = svc2.check()
        f2 = svc2.check()
        assert f1["error_kind"] == "connect" and "hunter2" not in json.dumps(f1, ensure_ascii=False)
        t0 = time.monotonic()
        with pytest.raises(mdnas.NasUnavailable) as e3:
            svc2.check()
        assert e3.value.kind == "cooldown" and time.monotonic() - t0 < 0.5 and f2["ok"] is False
        assert svc2.saved()["last"]["error_kind"] == "connect"      # 쉬는 시간 거절은 마지막 실패 사유를 덮어쓰지 않음
    finally:
        mdnas.NasStore = orig  # type: ignore[assignment]
    s = svc2.saved()
    assert s["last"]["ok"] is False and s["last_ok"]["ok"] is True and s["last_ok"]["checked_at"] == 1000
    db.close()


def test_mysql_query_timeout_kills_long_query(env):
    nas, conn = env
    if conn is None:
        pytest.skip("MySQL 전용(KILL QUERY)")
    t0 = time.monotonic()
    with pytest.raises(mdnas.NasUnavailable) as e:
        mdnas.timed_query(nas, "SELECT SLEEP(5)", limit_s=1.0, killer=conn)
    assert e.value.kind == "timeout"
    with pytest.raises(mdnas.NasUnavailable) as e:
        mdnas.timed_query(nas, "SELECT BENCHMARK(400000000, SHA1('x'))", limit_s=1.0, killer=conn)
    assert e.value.kind == "timeout" and time.monotonic() - t0 < 4


def test_mysql_connection_lost_during_write_then_rerun_no_duplicates(env):
    nas, conn = env
    if conn is None:
        pytest.skip("MySQL 전용(연결 강제 종료)")
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False, calendar=False)
    rows = [{"series_id": "CMD.GOLD", "provider_id": "yahoo", "trade_date": f"2026-01-{d:02d}", "c": 2000.0 + d} for d in range(1, 29)]
    cid = nas.query("SELECT CONNECTION_ID()")[0][0]
    k = conn()
    k.cursor().execute(f"KILL {int(cid)}")      # 저장 직전 연결이 끊긴 상황
    k.close()
    with pytest.raises(Exception) as e:
        mdnas.upsert_daily(nas, rows)
    assert mdnas.classify(e.value) in ("disconnected", "connect")
    nas2 = NasStore(conn(), "mysql")
    r = mdnas.upsert_daily(nas2, rows)
    assert r.new == 28
    assert mdnas.upsert_daily(nas2, rows).same == 28
    assert nas2.query("SELECT COUNT(*) FROM md_daily")[0][0] == 28
    nas2.close()


def test_mysql_server_charset_and_utf8mb4(env):
    nas, conn = env
    if conn is None:
        pytest.skip("MySQL 전용")
    mdnas.apply(nas)
    st = mdnas.status(nas, killer=conn, limit_s=5)
    assert st["version"].startswith("5.6") and st["utf8mb4_supported"] and st["schema_version"] == mdnas.SCHEMA_VERSION_LATEST
    assert all(t["exists"] for t in st["tables_md"]) and all(t["exists"] for t in st["tables_existing"])
    mdnas.seed(nas, dry_run=False, calendar=False)
    nas.execute("UPDATE md_series SET note=%s WHERE series_id='IDX.KR.KOSPI'", ("한글·이모지 📈 보존",))
    nas.commit()
    assert nas.query("SELECT note FROM md_series WHERE series_id='IDX.KR.KOSPI'")[0][0] == "한글·이모지 📈 보존"


# ====================================================================== 저장공간
def test_sqlite_usage_wal_shm_and_reusable(tmp_path):
    p = str(tmp_path / "t.db")
    con = sqlite3.connect(p)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE x (date TEXT, v BLOB, PRIMARY KEY (date)) WITHOUT ROWID")
    con.executemany("INSERT INTO x VALUES (?, ?)", [(f"2026-12-{d:02d}", os.urandom(20000)) for d in range(1, 21)])
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = os.path.getsize(p)
    con.execute("DELETE FROM x WHERE date < '2026-12-11'")
    con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    u = storage.sqlite_usage(p)
    assert u["exists"] and u["main_bytes"] == before                    # 행을 지워도 파일 크기는 그대로
    assert u["reusable_bytes"] > 100_000 and u["wal_bytes"] >= 0 and u["shm_bytes"] > 0
    d = storage.date_list(p, "x")
    assert d["complete"] and d["dates"][0] == "2026-12-11" and len(d["dates"]) == 10
    con.close()
    assert storage.sqlite_usage(str(tmp_path / "none.db")) == {"exists": False}


def test_cleanup_candidates_never_delete_and_need_nas_verification():
    days = [f"2026-11-{d:02d}" for d in range(1, 31)]
    nas = {d: "verified" for d in days[:5]}
    c = storage.cleanup_candidates(days, 30, 21, 30 * 1000, nas)
    assert c["current_policy"] == [] and len(c["recommended_policy"]) == 9 and c["est_bytes_per_day"] == 1000
    assert c["recommended_verified_days"] == 5 and c["recommended_verified_est_bytes"] == 5000
    assert {x["nas"] for x in c["recommended_policy"][5:]} == {"NAS 기록 없음"}
    u = storage.cleanup_candidates(days, 30, 21, None, None)
    assert {x["nas"] for x in u["recommended_policy"]} == {"미확인"} and u["recommended_verified_est_bytes"] is None


def test_disk_levels_and_bulk_policy():
    lv = storage.parse_levels("60,70,75,80")
    assert [storage.disk_level(p, lv)["key"] for p in (10, 60, 72, 77, 80)] == ["normal", "caution", "limit_bulk", "stop_backfill", "stop_nonessential"]
    assert storage.disk_level(None, lv)["label"] == "미확인"
    assert storage.allow_bulk(72, lv, "bulk")[0] is False and storage.allow_bulk(72, lv, "backfill")[0] is True
    assert storage.allow_bulk(77, lv, "backfill")[0] is False and storage.allow_bulk(85, lv, "realtime")[0] is True
    assert storage.allow_bulk(85, lv, "incremental")[0] is False and storage.allow_bulk(None, lv, "bulk")[0] is False
    assert storage.temp_budget(600 * 1024 * 1024, 512)["over"] is True
    for bad in ("60,70,75", "80,70,75,90", "a,b,c,d"):
        with pytest.raises(ValueError):
            storage.parse_levels(bad)
    from stockapp.settings import load
    with pytest.raises(ValueError):
        load(env={"STOCKAPP_STORAGE_LEVELS": "90,80,70,60"})
    assert load(env={}).md_nas_enabled is True


def test_local_report_with_fake_disk(tmp_path):
    from collections import namedtuple

    from stockapp.live.tossstore import TossStore

    ts = TossStore(str(tmp_path / "toss.db"))
    ts.close()
    con = sqlite3.connect(str(tmp_path / "toss.db"))
    con.executemany("INSERT INTO toss_bars_1m (date, symbol, t, o, h, l, c, volume, value, session, avail) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(f"2026-11-{d:02d}", "005930", 541, 1, 1, 1, 1, 1, 1, "krx", 1) for d in range(1, 26)])
    con.commit()
    con.close()
    Du = namedtuple("Du", "total used free")
    r = storage.local_report(paths={"toss": str(tmp_path / "toss.db"), "stockapp": None}, data_dir=str(tmp_path), levels="60,70,75,80",
                             toss_keep_days=30, hot_keep_days=30, nas_snapshot={"archive_recent_toss": [{"date": "2026-11-01", "status": "verified"}]},
                             temp_max_mb=512, disk=lambda p: Du(100, 77, 23))
    assert r["level"]["key"] == "stop_backfill" and r["disk"]["used_pct"] == 77.0
    c = r["candidates"]["toss_bars_1m"]
    assert c["held_days"] == 25 and c["current_policy"] == [] and len(c["recommended_policy"]) == 4
    assert c["recommended_policy"][0]["nas"] == "이관·대조 완료" and r["auto_delete"] is False
    assert r["reclaim"]["filesystem_reclaimable_bytes"] == 0


# ====================================================================== 통합 조회
def test_merge_rules_and_conflicts():
    loc = [{"date": "2026-12-18", "t": 600, "c": 100, "is_final": 0, "provider_id": "toss"},
           {"date": "2026-12-18", "t": 601, "c": 101, "is_final": 1, "provider_id": "toss"}]
    rem = [{"date": "2026-12-18", "t": 600, "c": 99, "is_final": 1, "provider_id": "toss"},
           {"date": "2026-12-17", "t": 600, "c": 90, "is_final": 1, "provider_id": "toss"}]
    m = mdquery.merge(loc, rem, ("date", "t"), ("c",))
    assert [(r["date"], r["t"], r["c"], r["_src"]) for r in m["rows"]] == [("2026-12-17", 600, 90, "nas"), ("2026-12-18", 600, 99, "both"),
                                                                          ("2026-12-18", 601, 101, "local")]
    assert m["conflicts"][0]["reason"] == "확정 자료 우선" and m["conflicts"][0]["local"] == {"c": 100}
    a = {"provider_id": "kis", "c": 1, "revision": 0}
    b = {"provider_id": "yahoo", "c": 2, "revision": 0}
    assert mdquery.pick(a, b, {"yahoo": 1, "kis": 2})[0] is b
    assert mdquery.pick({**a, "revision": 2}, {**a, "c": 3, "revision": 1})[1] == "수정 버전 높은 쪽"
    # 가격 조정 방식이 다르면 다른 키(합치지 않음)
    m2 = mdquery.merge([{"d": "x", "adjust": "none", "c": 1}], [{"d": "x", "adjust": "split", "c": 2}], ("d", "adjust"), ("c",))
    assert len(m2["rows"]) == 2 and m2["conflicts"] == []


def test_read_minute_bars_local_plus_nas_and_offline(tmp_path):
    from stockapp.live.tossstore import TossStore

    ts = TossStore(str(tmp_path / "toss.db"))
    ts.close()
    con = sqlite3.connect(str(tmp_path / "toss.db"))
    con.executemany("INSERT INTO toss_bars_1m (date, symbol, t, o, h, l, c, volume, value, session, avail) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [("2026-12-18", "005930", t, 1, 1, 1, 100 + t, 1, 1, "krx", 1) for t in (541, 542)])
    con.commit()
    con.close()

    def nas_q(sql, p):
        assert "symbol=%s" in sql and p[0] == "005930"
        return [("2026-12-17", "005930", 541, 1, 1, 1, 50, 1, 1, "krx", 1), ("2026-12-18", "005930", 541, 1, 1, 1, 999, 1, 1, "krx", 1)]

    r = mdquery.read_minute_bars("005930", "2026-12-17", "2026-12-18", local_path=str(tmp_path / "toss.db"), nas_query=nas_q,
                                 now_date="2026-12-18", forming_t=542)
    assert [(x["date"], x["t"], x["c"], x["is_final"]) for x in r["rows"]] == [("2026-12-17", 541, 50, 1), ("2026-12-18", 541, 641, 1),
                                                                              ("2026-12-18", 542, 642, 0)]
    assert r["nas"] == "ok" and r["missing"] == []

    def down(sql, p):
        raise ConnectionError("NAS MySQL 접속 실패")

    o = mdquery.read_minute_bars("005930", "2026-12-14", "2026-12-18", local_path=str(tmp_path / "toss.db"), nas_query=down)
    assert o["nas"].startswith("offline") and o["dates"] == ["2026-12-18"] and o["missing"] == [("2026-12-14", "2026-12-17")]
    with pytest.raises(ValueError):
        mdquery.read_minute_bars("005930", "2026-01-01", "2026-12-18", local_path=None, nas_query=None)
