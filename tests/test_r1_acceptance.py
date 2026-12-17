"""STOCK-00-R1 §5 수용 시험. 네트워크 없이 가짜 시계·합성 서버로만 실행한다."""

import json
import logging
import os
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest

from stockp0.clock import KST, FakeClock
from stockp0.corise import CoRisePolicy, MemberObs, evaluate_corise, market_dedup
from stockp0.measurement import MeasurementRun, PollStats, Round, RunConfig
from stockp0.models import MarketEvent
from stockp0.pipeline import compare_providers, summarize_session
from stockp0.providers.kiwoom import KiwoomRest, KiwoomWsProtocol
from stockp0.quality import EventQuality
from stockp0.ratelimit import RateBudgetExceeded, RateLimiter
from stockp0.realtime import RealtimeSession, SubscriptionRecord
from stockp0.runner import SYNTHETIC_SCENARIOS, build_synthetic, run_live, run_synthetic_scenario, summarize_runs
from stockp0.synthetic import Scenario, SyntheticMarket

S = 1_000_000_000
POL = CoRisePolicy(max_skew_s=30)


# ---------------------------------------------------------------- 1. 동반 상승 집계
def test_corise_A_with_B_up_C_down_D_stale_and_B_duplicated():
    ref = 100 * S
    obs = [
        MemberObs("B", 1.2, ref),
        MemberObs("C", -0.8, ref),
        MemberObs("D", 2.0, ref - 120 * S),  # 기준 시각보다 120초 늦게 들어온(오래된) 관측
    ]
    r = evaluate_corise("T1", "A", ["A", "B", "C", "D", "B"], obs, provider_member_count=4, query_complete=True,
                        policy=POL, ref_mono_ns=ref, candidate_obs=MemberObs("A", 3.0, ref))
    assert r.total_other == 3
    assert r.duplicates_removed == 1
    assert (r.valid, r.up, r.down, r.flat, r.stale, r.unobserved) == (2, 1, 1, 0, 1, 0)
    assert r.coverage == "partial" and r.judgeable is True
    assert r.candidate_up is True  # 후보 자신의 상승은 별도 표시(집계에 넣지 않음)
    assert "A" not in r.members


def test_corise_all_unobserved_is_not_judgeable():
    r = evaluate_corise("T1", "A", ["A", "B", "C"], [], provider_member_count=3, query_complete=True,
                        policy=POL, ref_mono_ns=0)
    assert r.judgeable is False and r.judgement.startswith("판단 불가")
    assert r.unobserved == 2 and r.coverage == "none"


def test_corise_partial_composition_and_missing_member_is_not_exit():
    # 구성 조회가 일부만 성공: 전체 수를 확정할 수 없으므로 total_other = null, 부분 관측
    r = evaluate_corise("T1", "A", ["A", "B"], [MemberObs("B", 0.5, 0)], provider_member_count=5, query_complete=False,
                        policy=POL, ref_mono_ns=0)
    assert r.total_other is None and r.coverage == "partial" and "부분" in r.judgement
    # 완전 조회인데 공급원 구성 수보다 응답이 적다 → 빠진 종목은 미관측(탈퇴로 기록하지 않음)
    r2 = evaluate_corise("T1", "A", ["A", "B"], [MemberObs("B", 0.5, 0)], provider_member_count=4, query_complete=True,
                         policy=POL, ref_mono_ns=0)
    assert r2.total_other == 3 and r2.unobserved == 2 and r2.coverage == "partial"
    assert set(r2.members.values()) <= {"up", "down", "flat", "stale", "unobserved", "incomparable"}


def test_corise_incomparable_basis_or_exchange():
    r = evaluate_corise("T1", "A", ["B", "C"], [MemberObs("B", 1.0, 0, exchange="NXT"), MemberObs("C", 1.0, 0, basis="theme_rate")],
                        provider_member_count=None, query_complete=True, policy=POL, ref_mono_ns=0)
    assert r.incomparable == 2 and r.valid == 0 and not r.judgeable


def test_market_dedup_counts_each_symbol_once_using_latest():
    a = evaluate_corise("T1", "A", ["B", "C"], [MemberObs("B", 1, 0), MemberObs("C", 1, 0)], provider_member_count=None,
                        query_complete=True, policy=POL, ref_mono_ns=0)
    b = evaluate_corise("T2", "X", ["B", "D"], [MemberObs("B", -1, 0), MemberObs("D", 1, 0)], provider_member_count=None,
                        query_complete=True, policy=POL, ref_mono_ns=0)
    m = market_dedup([a, b])
    assert m["unique_symbols"] == 3
    assert m["counts"]["up"] == 2 and m["counts"]["down"] == 1  # B는 마지막 관측(하락) 1회만
    assert m["multi_theme_symbols"] == {"B": ["T1", "T2"]}
    assert m["conflicting_symbols"] == ["B"]


# ---------------------------------------------------------------- 2. 종단 시간 정의
def _round(quote_s, trade_s, judge_s, *, ack_s=0.02, end_s=600.0):
    rec = SubscriptionRecord("A", False, 0, acked_mono_ns=int(ack_s * S), status="ok",
                             first_quote_mono_ns=None if quote_s is None else int(quote_s * S),
                             first_trade_mono_ns=None if trade_s is None else int(trade_s * S))
    rd = Round("A", 1, "new", -int(0.2 * S), 0, 1, sub=rec, sub_request_mono=0,
               corise_judgeable_mono=None if judge_s is None else int(judge_s * S))
    sess = SimpleNamespace(stats=SimpleNamespace(last_event_mono_ns=int((end_s - 1) * S)), connected=True)
    return rd.to_dict(int(end_s * S), sess)


def test_end_to_end_quote_first():
    d = _round(0.7, 2.5, 1.2)  # R1 예: 호가 0.7s, 판단 1.2s, 체결 2.5s → 셋 다 2.5s
    assert d["discovery_to_first_quote_ms"] == 700.0
    assert d["discovery_to_corise_judgeable_ms"] == 1200.0
    assert d["discovery_to_first_trade_ms"] == 2500.0
    assert d["all_three_ready_ms"] == 2500.0
    steps = [s["step"] for s in d["ordered_steps"]]
    assert steps.index("first_valid_quote") < steps.index("corise_judgeable") < steps.index("first_valid_trade")


def test_end_to_end_trade_first():
    d = _round(1.5, 0.4, 0.9)
    assert d["all_three_ready_ms"] == 1500.0
    steps = [s["step"] for s in d["ordered_steps"]]
    assert steps.index("first_valid_trade") < steps.index("first_valid_quote")


def test_end_to_end_normal_no_trade_is_null_with_reason():
    d = _round(0.3, None, 0.8)
    assert d["discovery_to_first_trade_ms"] is None and d["all_three_ready_ms"] is None
    assert d["all_three_missing"] == ["first_valid_trade"]
    assert d["no_trade"]["classification"] == "no_trade_likely"  # 연결 정상·다른 종목 수신 중 → 무거래로 분류
    assert d["no_trade"]["waited_s"] > 590


def test_end_to_end_with_scripted_server_arrivals():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    server.script = {"900001": [("quote", 0.7), ("trade", 2.5)], "900002": [("trade", 0.4), ("quote", 1.5)], "900003": [("quote", 0.3)]}
    session.open()
    out = MeasurementRun(rest, session, clock, RunConfig(window_s=8)).run()
    by = {r["symbol"]: r for r in out["rounds"]}
    a, b, c = by["900001"], by["900002"], by["900003"]
    ack = a["discovery_to_subscribe_request_ms"] + a["subscribe_request_to_ack_ms"]
    assert a["discovery_to_first_quote_ms"] == pytest.approx(ack + 700, abs=1)
    assert a["discovery_to_first_trade_ms"] == pytest.approx(ack + 2500, abs=1)
    assert a["all_three_ready_ms"] == max(a["discovery_to_first_trade_ms"], a["discovery_to_first_quote_ms"], a["discovery_to_corise_judgeable_ms"])
    assert b["discovery_to_first_trade_ms"] < b["discovery_to_first_quote_ms"]
    assert c["discovery_to_first_trade_ms"] is None and c["all_three_ready_ms"] is None and c["no_trade"] is not None


def test_ack_never_is_not_estimated():
    out = run_synthetic_scenario("ack_never", window_s=10)
    for r in out["measurement"]["rounds"]:
        assert r["subscription_status"] == "timeout"
        assert r["subscribe_request_to_ack_ms"] is None
        assert "추정하지 않음" in r["subscription_reason"]
        assert r["discovery_to_first_trade_ms"] is None


# ---------------------------------------------------------------- 3. 이탈·재진입
def test_exit_and_reentry_are_separate_rounds_without_event_reuse():
    out = run_synthetic_scenario("candidate_reentry")
    m = out["measurement"]
    r1 = [r for r in m["rounds"] if r["symbol"] == "900001"]
    assert [r["kind"] for r in r1] == ["new", "reentry"]
    first, second = r1
    assert first["exited_ms"] is not None and first["subscription_status"] == "removed"
    assert first["observation_stopped_after_exit"] is True
    assert second["unobserved_gap_since_prev_exit_ms"] > 0 and second["gap_note"]
    # 재진입 회차의 첫 체결은 재진입 발견 이후에만 잡힌다(이전 회차 값 재사용 없음)
    assert second["discovery_to_first_trade_ms"] > 0
    assert second["subscription_kind"] == "reentry"
    hist = out["session"]["subscriptions_history"]
    assert any(h["symbol"] == "900001" and h["status"] == "removed" for h in hist)
    assert m["round_counts"] == {"new": 4, "reentry": 1}


def test_events_after_unsubscribe_are_not_attributed():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    rec = session.subscribe(["900001"])[0]
    session.pump_until(clock.mono_ns() + 5 * S)
    n_before = rec.trades
    session.unsubscribe(["900001"], reason="test")
    session.pump_until(clock.mono_ns() + 10 * S)
    assert rec.trades == n_before and rec.status == "removed"
    rec2 = session.subscribe(["900001"])[0]
    assert rec2 is not rec
    session.pump_until(clock.mono_ns() + 5 * S)
    assert rec2.first_trade_mono_ns is not None and rec2.first_trade_mono_ns > rec.removed_mono_ns


# ---------------------------------------------------------------- 4. 600초 공통 창
def test_600s_window_runs_polling_and_receiving_in_parallel():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    start = clock.mono_ns()
    out = MeasurementRun(rest, session, clock, RunConfig(window_s=600)).run()
    w, rp, tp = out["window"], out["rank_poll"], out["theme_poll"]
    assert w["mode"] == "full" and w["actual_s"] == pytest.approx(600, abs=0.5) and not w["partial"]
    assert rp["requests"] == 60 and rp["successes"] == 60  # 120초가 아니라 600초 내내 폴링
    assert rp["last_success_from_start_s"] >= 590  # 마지막 폴링 간격까지 계속
    assert rp["max_gap_between_successes_s"] <= 10.5
    assert tp["requests"] == 20 and tp["last_success_from_start_s"] > 540
    recv = [(e.recv_mono_ns - start) / S for e in session.events]
    assert min(recv) < 5 and any(t > 120 for t in recv) and max(recv) > 590  # 수신도 창 끝까지 병행


def test_short_window_is_labeled_short_test():
    out = run_synthetic_scenario("duplicate_and_out_of_order", window_s=60)
    assert out["measurement"]["window"]["mode"] == "short_test"
    assert "짧은 시험" in out["measurement"]["window"]["note"]


def test_early_end_is_recorded_as_partial():
    out = run_synthetic_scenario("outage", window_s=600)
    w = out["measurement"]["window"]
    assert w["partial"] is True and w["actual_s"] < 600
    assert any("재접속 실패" in r for r in w["partial_reasons"])


def test_keyboard_interrupt_is_partial():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    run = MeasurementRun(rest, session, clock, RunConfig(window_s=600))
    orig = session.pump_until
    calls = {"n": 0}

    def pump(deadline):
        calls["n"] += 1
        if calls["n"] > 30:
            raise KeyboardInterrupt
        return orig(deadline)

    session.pump_until = pump
    out = run.run()
    assert out["window"]["partial"] and "사용자 중단(Ctrl+C)" in out["window"]["partial_reasons"]


# ---------------------------------------------------------------- 5. 원천 시각 없음·값 불변·같은 초 체결
def _ev(sym, t, price, qty, recv_ns, seq, src="s"):
    return MarketEvent("p", "KRX", sym, "trade", t, src, recv_ns, recv_ns, seq, price=price, qty=qty)


def test_missing_source_time_gives_unmeasured_data_age():
    clock = FakeClock()
    clock.set_kst(datetime(2026, 12, 17, 10, 0, tzinfo=KST))
    q = EventQuality(clock)
    ev = _ev("A", None, 100, 1, clock.wall_ns(), 1, src="unknown")
    q.annotate(ev)
    assert "source_time_missing" in ev.flags and q.data_ages_s == []
    sess = SimpleNamespace(events=[ev], quality=q, subscribed={}, history=[],
                           stats=SimpleNamespace(messages=1, pings=0, invalid_events=0, unattributed_events=0, reconnects=[], gave_up=False))
    s = summarize_session(sess)
    assert s["data_age_s"]["status"] == "미측정"


def test_unchanged_values_do_not_produce_update_interval_or_failure():
    clock = FakeClock()
    ps = PollStats("x", clock, 10, (5, 15), "verifiable")
    for i in range(6):
        clock.advance(10)
        ps.ok(clock.mono_ns(), 40.0, ("same",))
    d = ps.to_dict(0, clock.mono_ns())
    assert d["value_change_interval_s"]["status"] == "미측정"
    assert "변화가 없다는 것만으로 갱신 실패로 보지 않음" in d["verdict"]
    assert d["rtt_ms"]["n"] == 6


def test_same_second_trades_are_kept_and_ambiguous_matches_excluded():
    a = [_ev("A", "100000", 100, 5, 1_000, 1), _ev("A", "100000", 100, 5, 2_000, 2), _ev("A", "100001", 101, 3, 3_000, 3)]
    b = [_ev("A", "100000", 100, 5, 1_500, 1), _ev("A", "100001", 101, 3, 3_200, 2), _ev("A", "100002", 99, 1, 4_000, 3)]
    r = compare_providers(a, b)
    assert r["unique_matches"] == 1 and r["ambiguous_keys"] == 1 and r["ambiguous_events_a"] == 2
    assert r["unmatched_b"] == 1
    assert r["recv_diff_ms_a_minus_b_estimate"]["n"] == 1
    assert len(a) == 3 and len(b) == 3  # 원본 이벤트는 그대로
    out = run_synthetic_scenario("same_second_trades", window_s=10)
    assert out["session"]["flags"].get("same_as_previous") == 1  # 표시만 하고 버리지 않음
    assert out["session"]["invalid_events"] == 0


# ---------------------------------------------------------------- 6. 공통 조회 예산
def _check_budget(times, max_calls=4, window=S, min_gap=0.25 * S):
    times = sorted(times)
    assert all(b - a >= min_gap - 1 for a, b in zip(times, times[1:]))
    for i, t in enumerate(times):
        assert sum(1 for x in times[i:] if x < t + window) <= max_calls


def test_concurrent_threads_share_one_budget():
    clock = FakeClock()
    lim = RateLimiter(clock, 0.25, max_calls=4, window_s=1.0, max_wait_s=100)
    ths = [threading.Thread(target=lambda: [lim.acquire() for _ in range(5)]) for _ in range(6)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert lim.calls == 30
    _check_budget(lim.call_mono_ns)


def test_pages_token_and_retries_share_the_budget():
    clock, market, rest, session, server = build_synthetic(Scenario(rate_limit_first_n=2))
    rest.trade_value_ranking(max_pages=2)
    rest.theme_groups()
    lim = rest.exec.limiter
    assert lim.calls >= 1 + 2 + 2 + 1  # 토큰 + 제한 응답 2회 + 페이지 2개 + 테마
    _check_budget(lim.call_mono_ns)


def test_same_provider_env_host_shares_limiter_by_default():
    from stockp0.config import ProviderCredentials
    from stockp0.secrets import Secret

    c = ProviderCredentials("kiwoom", "real", Secret("k-1"), Secret("s-1"))
    clock = FakeClock()
    a = KiwoomRest(c, None, clock, base_url="https://same.invalid")
    b = KiwoomRest(c, None, clock, base_url="https://same.invalid")
    m = KiwoomRest(ProviderCredentials("kiwoom", "mock", Secret("k-1"), Secret("s-1")), None, clock, base_url="https://mock.invalid")
    assert a.exec.limiter is b.exec.limiter
    assert m.exec.limiter is not a.exec.limiter and m.exec.limiter.max_calls == 1  # 모의: TR당 1초 1회 기준


def test_budget_exceeded_is_finite():
    clock = FakeClock()
    lim = RateLimiter(clock, 0.0, max_calls=1, window_s=60.0, max_wait_s=1.0)
    lim.acquire()
    t0 = clock.mono_ns()
    with pytest.raises(RateBudgetExceeded):
        lim.acquire()
    assert clock.mono_ns() == t0  # 기다리지 않고 바로 종료


# ---------------------------------------------------------------- 7. 차단·출처·유출
WEEKDAY_10 = datetime(2026, 12, 17, 10, 0, tzinfo=KST)
MARKER_KEY, MARKER_SECRET, MARKER_PRICE = "MARKERKEY7Q9Z", "MARKERSECRET4X2W", 987650


def _fake_build(marker_price=MARKER_PRICE):
    def build(creds, clock):
        market = SyntheticMarket(clock, Scenario(name="leak", marker_price=marker_price))
        rest = KiwoomRest(creds, market.transport(), clock, base_url="https://fake.invalid",
                          limiter=RateLimiter(clock, 0.25, max_calls=4))
        proto = KiwoomWsProtocol(rest.token)
        session = RealtimeSession(proto, market.ws_server().connect, clock, ack_timeout_s=2.0)
        return rest, session
    return build


def _fake_clock():
    c = FakeClock()
    c.set_kst(WEEKDAY_10)
    return c


def _keys(monkeypatch, env="mock"):
    monkeypatch.setenv("KIWOOM_APP_KEY", MARKER_KEY)
    monkeypatch.setenv("KIWOOM_SECRET_KEY", MARKER_SECRET)
    monkeypatch.setenv("KIWOOM_ENV", env)


def _all_text(root):
    out = []
    for dp, _, fs in os.walk(root):
        for f in fs:
            out.append(open(os.path.join(dp, f), encoding="utf-8", errors="replace").read())
    return "\n".join(out)


def test_raw_values_and_keys_do_not_leak_into_results_or_logs(tmp_path, monkeypatch, caplog):
    _keys(monkeypatch)
    caplog.set_level(logging.DEBUG)
    d, res = run_live("kiwoom", base=str(tmp_path), window_s=30, assume_trading_day=True,
                      _build=_fake_build(), _clock=_fake_clock(), _now=WEEKDAY_10)
    assert res["status"] == "completed", res.get("error")
    assert res["origin"] == "mock_server"
    assert res["measurement"]["rounds"]  # 측정은 실제로 수행됨
    text = _all_text(tmp_path) + caplog.text + json.dumps(res, ensure_ascii=False)
    for marker in (MARKER_KEY, MARKER_SECRET, "98765", "합성종목"):
        assert marker not in text, marker
    # 결과 외의 파일(녹화·캐시)은 만들지 않는다
    files = [os.path.join(dp, f) for dp, _, fs in os.walk(tmp_path) for f in fs]
    assert [os.path.basename(f) for f in files] == ["result.json"]


def test_exception_text_is_redacted(tmp_path, monkeypatch):
    _keys(monkeypatch)

    def boom(creds, clock):
        raise RuntimeError(f"연결 실패 key={MARKER_KEY} secret={MARKER_SECRET} " + "x" * 1000)

    d, res = run_live("kiwoom", base=str(tmp_path), window_s=30, assume_trading_day=True, _build=boom,
                      _clock=_fake_clock(), _now=WEEKDAY_10)
    assert res["status"] == "failed" and len(res["error"]) <= 300
    text = _all_text(tmp_path)
    assert MARKER_KEY not in text and MARKER_SECRET not in text


def test_unconfirmed_session_blocks_only_that_task(tmp_path, monkeypatch):
    _keys(monkeypatch)
    d, res = run_live("kiwoom", base=str(tmp_path), window_s=30, _build=_fake_build(), _clock=_fake_clock(), _now=WEEKDAY_10)
    assert res["status"] == "failed" and "개장일 미확인" in res["error"]
    assert "measurement" not in res
    # 같은 조건에서도 인증 확인 작업은 차단하지 않는다
    d2, res2 = run_live("kiwoom", base=str(tmp_path), auth_only=True, _build=_fake_build(), _clock=_fake_clock(), _now=WEEKDAY_10)
    assert res2["status"] == "completed" and "measurement" not in res2


def test_query_only_permission_runs_without_writing_recordings(tmp_path, monkeypatch):
    # 기본 정책: 개인 장중 조회만 '조건부', 녹화·보관은 '미확인' → 측정은 하되 녹화 파일은 쓰지 않는다
    _keys(monkeypatch)
    d, res = run_live("kiwoom", base=str(tmp_path), window_s=30, assume_trading_day=True,
                      _build=_fake_build(), _clock=_fake_clock(), _now=WEEKDAY_10)
    pf = {c["item"]: c for c in res["preflight"]["checks"]}
    assert "녹화 기본 OFF" in pf["원천 녹화 권한"]["detail"]
    assert not any(f.endswith(".jsonl") for _, _, fs in os.walk(tmp_path) for f in fs)


def test_mock_results_cannot_be_promoted_to_live(tmp_path, monkeypatch):
    _keys(monkeypatch, env="mock")
    d, res = run_live("kiwoom", base=str(tmp_path), segment="early", window_s=600, assume_trading_day=True,
                      _build=_fake_build(), _clock=_fake_clock(), _now=WEEKDAY_10)
    assert res["origin"] == "mock_server" and os.sep + "mock_server" + os.sep in d
    # 누군가 모의 결과를 live 폴더로 옮겨도 출처 표기가 달라 실측 표에 들어가지 않는다
    fake_live = tmp_path / "live" / "moved"
    fake_live.mkdir(parents=True)
    (fake_live / "result.json").write_text(open(os.path.join(d, "result.json"), encoding="utf-8").read(), encoding="utf-8")
    t = summarize_runs(str(tmp_path))
    assert t["live"] == [] and len(t["mock_server"]) == 1
    assert t["two_segment_status"]["early"] == "미측정"
    assert t["mock_server"][0]["mode"] == "full" and t["mock_server"][0]["rank"]["requests"] == 60
