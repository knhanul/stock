"""1B: PostgreSQL 저장소(격리 임시 클러스터), 계측 메모리 상한, 설정 분리, 부하 프로필. 합성 전용."""

import dataclasses
import json
import os
import threading

import pytest

from stockp0.phase1a.ingest import Ingest, IngestConfig
from stockp0.phase1a.model import StoredEvent
from stockp0.phase1a.session import run_session
from stockp0.phase1a.store import FaultPlan, OriginRejected, SqliteStore
from stockp0.phase1b.cli import run_profile
from stockp0.phase1b.pgtemp import TempPostgres
from stockp0.phase1b.settings import CollectSettings, load_settings
from stockp0.runner import SYNTHETIC_SCENARIOS


def _ev(run_id, seq, price=100):
    se = StoredEvent(event_id=f"1:{seq}", epoch=1, local_seq=seq, origin="synthetic", provider="kiwoom(synthetic)", exchange="KRX",
                     market="000", session="2", trading_date="2026-12-17", symbol="900001", event_type="trade",
                     source_time_raw="090001", source_time_precision="s", source_utc_ns=1, recv_utc_ns=seq,
                     first_available_utc_ns=seq, price=price, qty=1, provider_seq=None, round_id=None, flags="")
    se.content_hash = se.compute_hash()
    return se

psycopg = pytest.importorskip("psycopg")


@pytest.fixture(scope="module")
def pg():
    t = TempPostgres()
    if not t.available:
        pytest.skip("PostgreSQL 바이너리 없음 → PostgreSQL 통합 시험 미검증")
    t.start()
    yield t
    t.stop()


def _store(pg, **kw):
    from stockp0.phase1b.store_pg import PostgresStore

    return PostgresStore(pg.dsn, **kw)


def _base(tmp_path):
    return str(tmp_path / "runs" / "phase1a" / "synthetic")


# ------------------------------------------------------------ PostgreSQL
def test_pg_session_store_and_reread_match(pg, tmp_path):
    st = _store(pg)
    r = run_session("baseline", base=_base(tmp_path), window_s=60, rate_multiplier=6.0, store=st)
    assert r["status"] == "completed" and r["verify"]["match"], r["verify"]
    cp = st.checkpoint(r["run_id"])
    assert cp["events_committed"] == r["verify"]["input_count"] and cp["last_event_id"] == f"1:{cp['last_local_seq']}"
    st.close()


def test_pg_and_sqlite_give_same_rows_for_same_input(pg, tmp_path):
    st = _store(pg)
    a = run_session("baseline", base=_base(tmp_path), window_s=30, rate_multiplier=6.0, store=st)
    b = run_session("baseline", base=_base(tmp_path), window_s=30, rate_multiplier=6.0, db_name="cmp.db")
    sq = SqliteStore(os.path.join(_base(tmp_path), "cmp.db"))
    strip = lambda rows: [{k: v for k, v in r.items() if k != "run_id"} for r in rows]  # noqa: E731
    pg_rows = strip(st.iter_events(a["run_id"]))
    sq_rows = strip(sq.iter_events(b["run_id"]))
    assert pg_rows == sq_rows and len(pg_rows) > 100
    mid = pg_rows[len(pg_rows) // 2]["first_available_utc_ns"]
    assert strip(st.iter_events(a["run_id"], as_of_utc_ns=mid)) == strip(sq.iter_events(b["run_id"], as_of_utc_ns=mid))
    st.close()
    sq.close()


def _mkrun(st, rid):
    st.create_run(rid, origin="synthetic", provider="t", scenario="t", seed=1, config={}, started_utc_ns=1)
    return st.start_epoch(rid, 1)


def test_pg_retry_duplicate_and_conflict(pg):
    st = _store(pg)
    _mkrun(st, "dup1")
    e1 = _ev("dup1", 1, price=100)
    r1 = st.write_batch("dup1", [e1], committed_utc_ns=10)
    r2 = st.write_batch("dup1", [e1], committed_utc_ns=11)
    e1b = _ev("dup1", 1, price=101)
    r3 = st.write_batch("dup1", [e1b], committed_utc_ns=12)
    assert (r1.inserted, r2.duplicates, r3.conflicts) == (1, 1, 1)
    assert st.count("events", "dup1") == 1 and st.count("event_conflicts", "dup1") == 1
    assert next(st.iter_events("dup1"))["price"] == 100  # 원래 값 유지
    st.close()


def test_pg_checkpoint_atomic_with_failed_batch(pg):
    st = _store(pg, faults=FaultPlan(fail_before_commit_on={2}))
    _mkrun(st, "cp1")
    st.write_batch("cp1", [_ev("cp1", i) for i in (1, 2)], committed_utc_ns=1)
    from stockp0.phase1a.store import StoreFault

    with pytest.raises(StoreFault):
        st.write_batch("cp1", [_ev("cp1", i) for i in (3, 4)], committed_utc_ns=2)
    cp = st.checkpoint("cp1")
    assert st.count("events", "cp1") == 2 and cp["last_local_seq"] == 2 and cp["batches_committed"] == 1
    st.close()


def test_pg_connection_killed_then_reconnect_and_retry(pg, tmp_path):
    st = _store(pg)
    _mkrun(st, "kill1")
    ing = Ingest(st, "kill1", IngestConfig(batch_size=50, flush_interval_s=0.01, retry_backoff_s=0.01), now_utc_ns=lambda: 1)
    for i in range(1, 101):
        ing.put(_ev("kill1", i))
    ing.close()
    pid = st.backend_pid()
    with psycopg.connect(pg.dsn, autocommit=True) as admin:
        admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
    ing2 = Ingest(st, "kill1", IngestConfig(batch_size=50, flush_interval_s=0.01, retry_backoff_s=0.01), now_utc_ns=lambda: 2)
    for i in range(101, 201):
        ing2.put(_ev("kill1", i))
    ing2.close()
    rep = ing2.report()
    assert rep["counts"]["lost_total"] == 0 and rep["write_errors"].get("StoreFault", 0) >= 1
    assert st.reconnects >= 1 and st.count("events", "kill1") == 200 and st.duplicate_ids("kill1") == 0
    st.close()


def test_pg_crash_resume_marks_abnormal_end(pg, tmp_path):
    st = _store(pg)
    base = _base(tmp_path)
    c = run_session("baseline", base=base, window_s=60, rate_multiplier=6.0, crash_after=500, store=st)
    assert c["crashed"]
    r = run_session("baseline", base=base, window_s=30, rate_multiplier=6.0, resume_run_id=c["run_id"], store=st)
    assert r["epoch"] == 2 and r["status"] == "incomplete"
    kinds = [g["kind"] for g in st.rows("gaps", c["run_id"], "gap_id")]
    assert "abnormal_end" in kinds and st.duplicate_ids(c["run_id"]) == 0
    st.close()


def test_pg_theme_as_of_partial_not_exit(pg):
    st = _store(pg)
    _mkrun(st, "th1")
    st.add_theme_version("th1", "T", members=["A", "B", "C"], composition_hash="h1", observed_utc_ns=10, first_available_utc_ns=10,
                         provider_member_count=3, query_complete=True)
    st.add_theme_version("th1", "T", members=["A"], composition_hash="h2", observed_utc_ns=20, first_available_utc_ns=20,
                         provider_member_count=3, query_complete=False)
    assert st.theme_as_of("th1", "T", 5)["status"] == "이력 없음"
    r = st.theme_as_of("th1", "T", 25)
    assert r["status"] == "부분 조회" and r["unconfirmed_members"] == ["B", "C"]
    st.close()


def test_pg_refuses_foreign_schema_and_non_synthetic(pg):
    with psycopg.connect(pg.dsn, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS other")
        admin.execute("CREATE DATABASE other")
    dsn2 = pg.dsn.replace("dbname=postgres", "dbname=other")
    with psycopg.connect(dsn2, autocommit=True) as c:
        c.execute("CREATE SCHEMA stock1a")
        c.execute("CREATE TABLE stock1a.foreign_data (x int)")
    with pytest.raises(OriginRejected):
        _store(type("P", (), {"dsn": dsn2})())
    with psycopg.connect(dsn2, autocommit=True) as c:  # 기존 스키마를 변경하지 않았다
        assert c.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='stock1a'").fetchone()[0] == 1
    st = _store(pg)
    with pytest.raises(OriginRejected):
        st.create_run("live1", origin="live", provider="k", scenario="x", seed=None, config={}, started_utc_ns=1)
    with pytest.raises(psycopg.errors.CheckViolation):  # DB 제약도 거부
        st.conn.execute("INSERT INTO runs VALUES ('x','live','p','s',1,'v','{}',1,NULL,'running',NULL)")
    st.close()


# ------------------------------------------------------------ 계측 메모리 상한·큐 포화·부하 프로필
def test_stage_instrument_memory_is_bounded(tmp_path):
    r = run_session("baseline", base=_base(tmp_path), window_s=120, rate_multiplier=20.0,
                    ingest_cfg=IngestConfig(stage_sample_cap=500))
    im = r["ingest"]["instrument_memory"]
    assert r["verify"]["match"] and r["session"]["events"] > 5_000
    assert im["items_held"] <= 5 * (500 + 300)
    assert r["ingest"]["stage_ms"]["total"]["percentile_method"].startswith("log-histogram")


def test_profiles_normal_burst_slow_saturation(tmp_path):
    st = CollectSettings()
    base = _base(tmp_path)
    n = run_profile("normal", window_s=30, settings=st, base=base, pace=False)
    b = run_profile("burst", window_s=30, settings=st, base=base, pace=False)
    assert b["events_in"] > n["events_in"] * 1.5
    assert n["verify_match"] and b["verify_match"] and n["accounting_ok"] and b["accounting_ok"]
    s = run_profile("saturation", window_s=20, settings=st, base=base, pace=False)
    assert s["lost"] > 0 and s["max_queue_depth"] <= 200 and s["accounting_ok"]
    assert all(lr["kind"] == "queue_overflow" for lr in s["lost_ranges"])
    assert s["status"] == "incomplete"


def test_burst_default_none_keeps_phase0_identical():
    assert SYNTHETIC_SCENARIOS["baseline"].burst is None


# ------------------------------------------------------------ 설정
def test_settings_file_env_and_validation(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"queue_capacity": 5000, "batch_size": 100}), encoding="utf-8")
    s = load_settings(str(p), env={"STOCK_COLLECT_TOP_N": "4", "STOCK_COLLECT_LATENCY_BUDGET_MS": "250"})
    assert (s.queue_capacity, s.batch_size, s.top_n, s.latency_budget_ms, s.measured) == (5000, 100, 4, 250.0, False)
    assert s.ingest_config().queue_capacity == 5000
    with pytest.raises(ValueError):
        load_settings(None, env={"STOCK_COLLECT_TOP_N": "9"})
    p.write_text(json.dumps({"unknown_key": 1}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(str(p), env={})
