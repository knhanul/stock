"""STOCK-01A §4 합성 시험. 네트워크·실제 키 없이 SyntheticMarket과 임시 SQLite 파일만 쓴다."""

import dataclasses
import logging
import os

import pytest

from stockp0.phase1a.ingest import Ingest, IngestConfig
from stockp0.phase1a.model import InvalidEvent, StoredEvent
from stockp0.phase1a.session import run_session
from stockp0.phase1a.store import FaultPlan, OriginRejected, SqliteStore

FAST = IngestConfig(flush_interval_s=0.01)


def _base(tmp_path):
    return str(tmp_path / "runs" / "phase1a" / "synthetic")


def _store(tmp_path, name="store.db"):
    return SqliteStore(os.path.join(_base(tmp_path), name))


def _events(st, run_id, **kw):
    return list(st.iter_events(run_id, **kw))


# ---------------------------------------------------------------- 1. 600초 가상 세션, 3종목
def test_600s_session_three_symbols_stores_and_rereads_exactly(tmp_path):
    r = run_session("baseline", base=_base(tmp_path), window_s=600, rate_multiplier=6.0, ingest_cfg=FAST)
    assert r["status"] == "completed", r["status_reasons"]
    assert r["round_counts"] == {"new": r["round_counts"]["new"]} and r["round_counts"]["new"] >= 3
    assert r["rank_polls"] == 60 and r["ranking_snapshots"] == 60 and r["theme_polls"] == 20
    assert r["theme_member_queries"] >= 3
    c = r["ingest"]["counts"]
    v = r["verify"]
    # 고유 입력 수 = 재독출 수, 순서·내용 해시 일치
    assert c["received"] == c["enqueued"] == c["committed_new"] == r["session"]["events"] == v["reread_count"]
    assert v["match"] and v["digest_match"] and v["order_match_local_seq"] and v["content_hash_recomputed_ok"]
    assert v["duplicate_event_ids"] == 0
    assert 25 <= r["session"]["events"] / 600 <= 35  # 약 30건/초(참고 부하)
    st = _store(tmp_path)
    evs = _events(st, r["run_id"])
    types = {e["event_type"] for e in evs}
    assert types == {"trade", "quote"}
    # 체결·호가 수신이 순위·테마 조회와 같은 창에서 끝까지 진행
    snaps = st.rows("ranking_snapshots", r["run_id"], "snapshot_id")
    assert evs[-1]["first_available_utc_ns"] > snaps[-1]["first_available_utc_ns"] - 15 * 10**9
    assert all(e["origin"] == "synthetic" for e in evs)
    assert st.run_row(r["run_id"])["status"] == "completed"
    assert st.checkpoint(r["run_id"])["events_committed"] == len(evs)
    # 원천 시각 미제공이 아니면 UTC로, 미제공이면 NULL
    assert all((e["source_utc_ns"] is None) == (e["source_time_raw"] is None) for e in evs)
    assert os.path.exists(r["report_path"])


def test_timing_points_are_separated_and_real_clock_reported(tmp_path):
    r = run_session("baseline", base=_base(tmp_path), window_s=30, rate_multiplier=6.0, ingest_cfg=FAST)
    ing = r["ingest"]
    assert set(ing["stage_ms"]) == {"handler", "queue_wait", "write", "total"}
    for v in ing["stage_ms"].values():
        assert v["n"] == ing["counts"]["confirmed_stored"] and {"median", "p95", "max"} <= set(v)
    assert ing["timing_clock"]["monotonic"] and ing["timing_clock"]["resolution_s"] > 0
    assert ing["max_queue_depth"] >= 1
    assert "가상" in r["virtual"]["note"] and "실제" in r["real"]["note"]


# ---------------------------------------------------------------- 2. 같은 초 동일 값 2건 + 재시도
def test_same_second_identical_trades_kept_and_retry_not_duplicated(tmp_path):
    r = run_session("same_second_trades", base=_base(tmp_path), window_s=10, ingest_cfg=FAST)
    st = _store(tmp_path)
    trades = [e for e in _events(st, r["run_id"]) if e["event_type"] == "trade"]
    key = lambda e: (e["symbol"], e["source_time_raw"], e["price"], e["qty"])  # noqa: E731
    same = {}
    for e in trades:
        same.setdefault(key(e), []).append(e)
    pairs = [v for v in same.values() if len(v) == 2]
    assert pairs, "같은 초·같은 값 체결 2건이 있어야 함"
    a, b = pairs[0]
    assert a["event_id"] != b["event_id"]  # 독립 체결 2건 유지
    # 첫 건 재시도: 같은 ID·같은 내용 → 중복 삽입 없음
    first = next(e for e in _events(st, r["run_id"]) if e["event_id"] == a["event_id"])
    cols = {f.name for f in dataclasses.fields(StoredEvent)}
    se = StoredEvent(**{k: v for k, v in first.items() if k in cols})
    before = st.count("events", r["run_id"])
    res = st.write_batch(r["run_id"], [se], committed_utc_ns=1)
    assert (res.inserted, res.duplicates, res.conflicts) == (0, 1, 0)
    assert st.count("events", r["run_id"]) == before
    # 같은 ID에 다른 내용 → 충돌로 기록, 원래 값 유지
    bad = dataclasses.replace(se, qty=(se.qty or 0) + 1)
    bad.content_hash = bad.compute_hash()
    res2 = st.write_batch(r["run_id"], [bad], committed_utc_ns=2)
    assert res2.conflicts == 1 and st.count("event_conflicts", r["run_id"]) == 1
    assert next(e for e in _events(st, r["run_id"]) if e["event_id"] == a["event_id"])["qty"] == se.qty


# ---------------------------------------------------------------- 3. 저장 중 실패·커밋 직후 응답 유실
def test_failure_during_write_and_lost_commit_ack_do_not_duplicate(tmp_path):
    faults = FaultPlan(fail_before_commit_on={2}, lose_ack_on={4, 6})
    r = run_session("baseline", base=_base(tmp_path), window_s=60, rate_multiplier=6.0, faults=faults,
                    ingest_cfg=IngestConfig(flush_interval_s=0.01, batch_size=200, retry_backoff_s=0.001))
    ing = r["ingest"]
    assert ing["write_errors"].get("StoreFault") == 1 and ing["ack_lost_retried"] == 2
    assert ing["counts"]["duplicates_on_retry"] > 0  # 커밋됐던 묶음을 다시 보냄 → 중복으로 흡수
    assert r["verify"]["match"] and r["verify"]["duplicate_event_ids"] == 0
    assert ing["counts"]["confirmed_stored"] == ing["counts"]["enqueued"]
    assert ing["counts"]["committed_new"] < ing["counts"]["confirmed_stored"]  # 응답 유실분은 재시도에서 '이미 저장됨'으로 확인
    assert r["status"] == "completed"


def test_unrecoverable_storage_failure_is_marked_incomplete(tmp_path):
    faults = FaultPlan(fail_always_from=3)
    r = run_session("baseline", base=_base(tmp_path), window_s=30, rate_multiplier=6.0, faults=faults,
                    ingest_cfg=IngestConfig(flush_interval_s=0.01, batch_size=100, retry_backoff_s=0.0))
    assert r["status"] == "incomplete"
    lost = [x for x in r["ingest"]["lost_ranges"] if x["kind"] == "storage"]
    assert lost and sum(x["count"] for x in lost) + r["ingest"]["counts"]["committed_new"] == r["ingest"]["counts"]["enqueued"]
    assert not r["verify"]["match"]  # 거짓 성공 없음
    gaps = [g for g in r["gaps"] if g["kind"] == "storage"]
    assert gaps and gaps[0]["first_lost_event_id"] and gaps[0]["lost_event_count"] > 0


# ---------------------------------------------------------------- 4. 후보 교체·재진입·연결 중단
def test_reentry_rounds_are_separate_and_gaps_recorded(tmp_path):
    r = run_session("candidate_reentry", base=_base(tmp_path), window_s=30, ingest_cfg=FAST)
    st = _store(tmp_path)
    rounds = {x["round_id"]: x for x in st.rows("subscription_rounds", r["run_id"])}
    assert rounds["900001#1"]["kind"] == "new" and rounds["900001#2"]["kind"] == "reentry"
    assert rounds["900001#1"]["removed_utc_ns"] is not None
    r2 = rounds["900001#2"]
    evs = [e for e in _events(st, r["run_id"], symbol="900001")]
    for e in evs:
        if e["round_id"] == "900001#2":
            assert e["first_available_utc_ns"] >= r2["ack_utc_ns"]  # 재진입 회차에 이전 회차 자료 없음
        if e["round_id"] == "900001#1":
            assert e["first_available_utc_ns"] <= rounds["900001#1"]["removed_utc_ns"]
    assert {e["round_id"] for e in evs} >= {"900001#1", "900001#2"}
    unsub = [g for g in st.rows("gaps", r["run_id"]) if g["kind"] == "unsubscribed" and g["symbol"] == "900001"]
    assert unsub and unsub[0]["end_utc_ns"] == r2["discovered_utc_ns"] and unsub[0]["market_events_missed"] is None


def test_disconnect_gap_records_reconnect_and_unknown_missed_count(tmp_path):
    r = run_session("disconnect_reconnect", base=_base(tmp_path), window_s=60, ingest_cfg=FAST)
    st = _store(tmp_path)
    g = [x for x in st.rows("gaps", r["run_id"]) if x["kind"] == "connection"]
    assert len(g) == 1
    g = g[0]
    assert g["start_utc_ns"] < g["reconnected_utc_ns"] <= g["resubscribed_utc_ns"] <= g["first_valid_utc_ns"]
    assert g["market_events_missed"] is None and g["recovered"] == 0  # 끊긴 동안 수는 미상, 복구 아님
    assert r["verify"]["match"] and any("수신 공백" in s for s in r["status_reasons"])


def test_outage_stops_but_storage_is_still_verified(tmp_path):
    r = run_session("outage", base=_base(tmp_path), window_s=60, ingest_cfg=FAST)
    g = [x for x in r["gaps"] if x["kind"] == "connection"][0]
    assert "end_utc_ns" not in g  # 복귀 못 함 → NULL
    assert r["verify"]["match"]


# ---------------------------------------------------------------- 5. 부분 테마·늦게 도착한 이벤트
def test_partial_theme_is_not_exit_and_no_history_before_first_version(tmp_path):
    r = run_session("theme_partial", base=_base(tmp_path), window_s=10, ingest_cfg=FAST)
    st = _store(tmp_path)
    vers = st.rows("theme_versions", r["run_id"], "version_no")
    assert vers and any(v["query_complete"] == 0 for v in vers)
    assert all(v["provider_basis_date"] is None for v in vers)  # 공급원 기준일 미제공 → NULL
    tid = vers[0]["theme_id"]
    before = st.theme_as_of(r["run_id"], tid, vers[0]["first_available_utc_ns"] - 1)
    assert before["status"] == "이력 없음" and before["members"] is None  # 현재 구성으로 과거를 채우지 않음
    now = st.theme_as_of(r["run_id"], tid, vers[-1]["first_available_utc_ns"])
    assert now["members"]


def test_partial_theme_after_complete_marks_unconfirmed_not_exited(tmp_path):
    st = _store(tmp_path)
    st.create_run("r1", origin="synthetic", provider="p", scenario="s", seed=1, config={}, started_utc_ns=0)
    st.add_theme_version("r1", "T", members=["A", "B", "C"], composition_hash="h1", observed_utc_ns=10, first_available_utc_ns=10,
                         provider_member_count=3, query_complete=True)
    st.add_theme_version("r1", "T", members=["A"], composition_hash="h2", observed_utc_ns=20, first_available_utc_ns=20,
                         provider_member_count=3, query_complete=False)
    v = st.theme_as_of("r1", "T", 25)
    assert v["status"] == "부분 조회" and v["members"] == ["A"] and v["unconfirmed_members"] == ["B", "C"]
    assert st.theme_as_of("r1", "T", 15)["members"] == ["A", "B", "C"]  # 기준 시각에 알 수 있었던 구성


def test_late_arriving_event_is_not_visible_before_it_arrived(tmp_path):
    r = run_session("duplicate_and_out_of_order", base=_base(tmp_path), window_s=60, ingest_cfg=FAST)
    st = _store(tmp_path)
    evs = _events(st, r["run_id"])
    late = next(e for e in evs if "out_of_order" in e["flags"])
    assert late["source_utc_ns"] < late["first_available_utc_ns"] - 1_000_000_000  # 원천 시각은 과거
    t = late["first_available_utc_ns"]
    ids_before = {e["event_id"] for e in _events(st, r["run_id"], as_of_utc_ns=t - 1)}
    ids_at = [e["event_id"] for e in _events(st, r["run_id"], as_of_utc_ns=t)]
    assert late["event_id"] not in ids_before and late["event_id"] in ids_at  # 미래 정보 참조 없음
    # 동률(같은 최초 이용 가능 시각)은 로컬 순번으로 정렬
    keys = [(e["first_available_utc_ns"], e["epoch"], e["local_seq"]) for e in evs]
    assert keys == sorted(keys)
    dup = [e for e in evs if "same_as_previous" in e["flags"]]
    assert dup  # 같은 체결 메시지 2회도 버리지 않고 각각 보존


# ---------------------------------------------------------------- 6. 느린 저장·큐 포화·강제 종료
def test_queue_saturation_respects_capacity_and_exposes_unsaved_range(tmp_path):
    cfg = IngestConfig(queue_capacity=50, batch_size=25, flush_interval_s=0.001, put_timeout_s=0.0)
    r = run_session("baseline", base=_base(tmp_path), window_s=60, rate_multiplier=6.0, ingest_cfg=cfg,
                    faults=FaultPlan(slow_s=0.02))
    ing = r["ingest"]
    c = ing["counts"]
    assert ing["max_queue_depth"] <= 50
    over = [x for x in ing["lost_ranges"] if x["kind"] == "queue_overflow"]
    assert over and c["lost_total"] > 0
    assert c["committed_new"] + c["lost_total"] == c["received"]
    assert r["status"] == "incomplete" and r["verify"]["match"]  # 저장된 것은 정확, 미저장 범위는 따로 표시
    assert any(g["kind"] == "queue_overflow" and g["lost_event_count"] > 0 for g in r["gaps"])


def test_forced_shutdown_reports_unsaved_queue(tmp_path):
    cfg = IngestConfig(queue_capacity=100_000, batch_size=10, flush_interval_s=0.05)
    r = run_session("baseline", base=_base(tmp_path), window_s=60, rate_multiplier=6.0, ingest_cfg=cfg,
                    faults=FaultPlan(slow_s=0.01), abort_at_end=True)
    c = r["ingest"]["counts"]
    shut = [x for x in r["ingest"]["lost_ranges"] if x["kind"] == "shutdown"]
    assert shut and c["committed_new"] + c["lost_total"] == c["enqueued"]
    assert r["status"] == "incomplete"


def test_drain_timeout_is_bounded(tmp_path):
    cfg = IngestConfig(queue_capacity=100_000, batch_size=10, flush_interval_s=0.05, drain_timeout_s=0.2)
    r = run_session("baseline", base=_base(tmp_path), window_s=30, rate_multiplier=6.0, ingest_cfg=cfg, faults=FaultPlan(slow_s=0.02))
    assert r["closing"]["drained"] is False and r["status"] == "incomplete"
    assert any("종료 처리 시간" in x["reason"] for x in r["ingest"]["lost_ranges"])


def test_crash_then_resume_without_duplicates_and_marks_abnormal_end(tmp_path):
    base = _base(tmp_path)
    c1 = run_session("baseline", base=base, window_s=60, rate_multiplier=6.0, crash_after=500, ingest_cfg=FAST)
    assert c1["crashed"]
    st = _store(tmp_path)
    assert st.run_row(c1["run_id"])["status"] == "running"  # 정리 못 한 채 멈춤
    cp = st.checkpoint(c1["run_id"])
    n1 = st.count("events", c1["run_id"])
    assert cp is None or cp["events_committed"] == n1
    st.close()
    r = run_session("baseline", base=base, window_s=30, rate_multiplier=6.0, resume_run_id=c1["run_id"], ingest_cfg=FAST)
    assert r["epoch"] == 2 and r["status"] == "incomplete"
    assert any(g["kind"] == "abnormal_end" for g in _store(tmp_path).rows("gaps", c1["run_id"]))
    st = _store(tmp_path)
    total = st.count("events", c1["run_id"])
    assert total == n1 + r["ingest"]["counts"]["committed_new"]  # 순번 충돌·중복 없음(epoch 분리)
    assert st.conn.execute("SELECT COUNT(DISTINCT event_id) FROM events WHERE run_id=?", (c1["run_id"],)).fetchone()[0] == total
    assert r["verify"]["match"]


def test_slow_storage_and_sync_lookup_bottlenecks_are_distinguishable(tmp_path):
    slow = run_session("baseline", base=_base(tmp_path), window_s=20, rate_multiplier=6.0,
                       ingest_cfg=IngestConfig(batch_size=20, flush_interval_s=0.001), faults=FaultPlan(slow_s=0.03))
    look = run_session("baseline", base=_base(tmp_path), window_s=20, rate_multiplier=6.0,
                       ingest_cfg=IngestConfig(batch_size=20, flush_interval_s=0.001), sync_lookup_s=0.002)
    s, k = slow["ingest"]["stage_ms"], look["ingest"]["stage_ms"]
    assert s["write"]["median"] + s["queue_wait"]["median"] > 10 * s["handler"]["median"]
    assert k["handler"]["median"] >= 2.0 and k["handler"]["median"] > k["write"]["median"]


# ---------------------------------------------------------------- 7. 실제·모의·미상 출처와 혼합 입력
MARK = "MARKER-REAL-9f3c"


def _ev(origin, seq=1):
    se = StoredEvent(event_id=f"1:{seq}", epoch=1, local_seq=seq, origin=origin, provider=MARK, exchange="KRX", market="000",
                     session="2", trading_date="2026-12-17", symbol=MARK, event_type="trade", source_time_raw="090001",
                     source_time_precision="s", source_utc_ns=1, recv_utc_ns=2, first_available_utc_ns=2, price=987654321,
                     qty=1, provider_seq=None, round_id=None, flags="")
    se.content_hash = se.compute_hash()
    return se


@pytest.mark.parametrize("origin", ["live", "mock_server", "unknown", "", "recorded"])
def test_non_synthetic_origins_are_rejected_before_write(tmp_path, origin, caplog):
    caplog.set_level(logging.DEBUG)
    st = _store(tmp_path)
    with pytest.raises(OriginRejected):
        st.create_run("bad", origin=origin, provider="p", scenario="s", seed=None, config={}, started_utc_ns=0)
    st.create_run("ok", origin="synthetic", provider="p", scenario="s", seed=None, config={}, started_utc_ns=0)
    st.start_epoch("ok", 0)
    with pytest.raises(InvalidEvent):
        st.write_batch("ok", [_ev(origin)], committed_utc_ns=0)
    ing = Ingest(st, "ok", FAST, now_utc_ns=lambda: 0)
    with pytest.raises(OriginRejected):
        ing.put(_ev(origin))
    ing.close()
    assert st.count("events", "ok") == 0 and st.count("runs", "bad") == 0
    st.close()
    blob = b"".join(open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(tmp_path) for f in fs)
    assert MARK.encode() not in blob and b"987654321" not in blob and MARK not in caplog.text


def test_mixed_batch_is_rejected_entirely(tmp_path):
    st = _store(tmp_path)
    st.create_run("ok", origin="synthetic", provider="p", scenario="s", seed=None, config={}, started_utc_ns=0)
    st.start_epoch("ok", 0)
    good = _ev("synthetic", 1)
    with pytest.raises(InvalidEvent):
        st.write_batch("ok", [good, _ev("live", 2)], committed_utc_ns=0)
    assert st.count("events", "ok") == 0
    tampered = _ev("synthetic", 3)
    tampered.price = 1  # 해시와 내용 불일치
    with pytest.raises(InvalidEvent):
        st.write_batch("ok", [tampered], committed_utc_ns=0)
    assert st.write_batch("ok", [good], committed_utc_ns=0).inserted == 1


def test_db_path_and_scenario_are_restricted(tmp_path):
    with pytest.raises(OriginRejected):
        SqliteStore(str(tmp_path / "elsewhere" / "store.db"))
    with pytest.raises(OriginRejected):
        run_session("not_a_scenario", base=_base(tmp_path))
    with pytest.raises(OriginRejected):
        run_session("baseline", base=str(tmp_path / "runs" / "live"))


def test_real_credentials_in_environment_are_never_read_or_stored(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("KIWOOM_APP_KEY", "REALKEY-SHOULD-NOT-APPEAR")
    monkeypatch.setenv("KIWOOM_SECRET_KEY", "REALSECRET-SHOULD-NOT-APPEAR")
    monkeypatch.setenv("KIWOOM_ENV", "real")
    caplog.set_level(logging.DEBUG)
    r = run_session("baseline", base=_base(tmp_path), window_s=10, ingest_cfg=FAST)
    assert r["origin"] == "synthetic"
    blob = b"".join(open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(tmp_path) for f in fs)
    assert b"REALKEY" not in blob and b"REALSECRET" not in blob and "REALKEY" not in caplog.text


# ---------------------------------------------------------------- 8. 0차 호환
def test_phase0_cli_surface_is_unchanged():
    from stockp0.cli import build_parser

    p = build_parser()
    a = p.parse_args(["live", "--provider", "kiwoom", "--segment", "early", "--window", "600", "--top-n", "3", "--compare-kis",
                      "--location", "집PC"])
    assert (a.window, a.top_n, a.segment, a.compare_kis, a.rank_interval, a.theme_interval, a.flow, a.out) == \
        (600.0, 3, "early", True, 10.0, 30.0, "parallel", "runs")
    d = p.parse_args(["live", "--provider", "kiwoom"])
    assert (d.window, d.top_n, d.segment, d.assume_trading_day, d.location) == (600.0, 3, "adhoc", False, "미기재")
    assert p.parse_args(["preflight"]).cmd == "preflight" and p.parse_args(["summarize"]).out == "runs"


def test_phase0_synthetic_unchanged_by_rate_multiplier_default():
    from stockp0.runner import SYNTHETIC_SCENARIOS, run_synthetic_scenario

    assert all(sc.rate_multiplier == 1.0 for sc in SYNTHETIC_SCENARIOS.values())
    out = run_synthetic_scenario("baseline")
    assert out["session"]["events"] == 2995  # 1A 작업 전 0차 기준값과 같음


def test_postgres_sql_has_same_tables_and_columns_as_sqlite(tmp_path):
    import re

    from stockp0.phase1a.cli import SQL_PATH

    sql = open(SQL_PATH, encoding="utf-8").read()
    pg: dict[str, list[str]] = {}
    for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, flags=re.S):
        cols = []
        for line in body.splitlines():
            line = line.strip()
            m = re.match(r"(\w+)\s+(TEXT|BIGINT|INTEGER|BOOLEAN|DATE|JSONB|CHAR|NUMERIC)", line)
            if m:
                cols.append(m.group(1))
        pg[name] = cols
    st = _store(tmp_path)
    lite = {t: [r[1] for r in st.conn.execute(f"PRAGMA table_info({t})")]
            for (t,) in st.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert pg == lite
