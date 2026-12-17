"""합성 전체 흐름: 순위 → 구독·테마 확인(병행) → 첫 체결·호가 → 동반 상승 판단."""

import pytest

from stockp0.measurement import MeasurementRun, RunConfig
from stockp0.pipeline import summarize_session
from stockp0.providers.base import RateLimitedError
from stockp0.runner import SYNTHETIC_SCENARIOS, build_synthetic, run_synthetic_scenario
from stockp0.synthetic import Scenario


def _run(name="baseline", window_s=30.0, **cfg):
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS[name])
    session.open()
    out = MeasurementRun(rest, session, clock, RunConfig(window_s=window_s, **cfg)).run()
    return out, session, server


def test_full_flow_records_each_step_for_each_round():
    out, session, _ = _run(window_s=30)
    assert out["ranking_scope"]["rows"] > 0
    assert out["ranking_scope"]["complete"] is False  # 연속조회가 남았는데 1페이지에서 멈췄음을 표시
    assert len(out["rounds"]) >= 3
    for r in out["rounds"][:3]:
        steps = [s["step"] for s in r["ordered_steps"]]
        for need in ("rank_request", "discovered(rank_response)", "subscribe_request", "subscribe_ack",
                     "theme_identified", "members_done", "corise_judgeable", "first_valid_quote", "first_valid_trade"):
            assert need in steps, need
        # 실제 발생 순서대로 정렬
        ts = [s["t_from_discovery_ms"] for s in r["ordered_steps"]]
        assert ts == sorted(ts)
        assert r["source_to_discovery"]["status"] == "미측정"
        c = r["corise"][0]
        assert c["total_other"] == c["provider_member_count"] - 1  # 후보 제외
    summary = summarize_session(session)
    assert summary["events"] > 0 and summary["invalid_events"] == 0
    assert summary["inter_arrival_s"]["status"] == "measured" and summary["inter_arrival_s"]["n"] > 0
    session.close()
    assert session.subscribed == {}


def test_parallel_flow_subscribes_before_theme_lookup_and_sequential_does_not():
    par, _, _ = _run(window_s=5, flow="parallel")
    seq, _, _ = _run(window_s=5, flow="sequential")
    r_par = par["rounds"][0]
    r_seq = seq["rounds"][0]
    order = lambda r: [s["step"] for s in r["ordered_steps"]]  # noqa: E731
    assert order(r_par).index("subscribe_request") < order(r_par).index("theme_identified")
    assert order(r_seq).index("theme_identified") < order(r_seq).index("subscribe_request")
    assert r_seq["discovery_to_subscribe_request_ms"] > r_par["discovery_to_subscribe_request_ms"]


def test_existing_subscription_is_distinguished_from_new():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    first = session.subscribe(["900001"])
    assert first[0].already_subscribed is False
    session.pump_until(clock.mono_ns() + 3_000_000_000)
    out = MeasurementRun(rest, session, clock, RunConfig(window_s=5)).run()
    by = {r["symbol"]: r for r in out["rounds"]}
    assert by["900001"]["subscription_kind"] == "existing"
    assert by["900001"]["discovery_to_first_trade_ms"] is None  # 발견 전 수신을 발견 후 지연으로 세지 않음
    assert any("기존 구독" in n for n in by["900001"]["notes"])
    others = [r for s, r in by.items() if s != "900001"]
    assert others and all(r["subscription_kind"] == "new" for r in others)


def test_all_scenarios_run_and_are_labeled_synthetic():
    for name in SYNTHETIC_SCENARIOS:
        out = run_synthetic_scenario(name, window_s=30)
        assert out["origin"] == "synthetic"
        assert "measurement" in out or "error" in out


def test_rate_limit_is_retried_with_bounded_attempts():
    out = run_synthetic_scenario("rate_limited", window_s=10)
    assert out["rest_retry"]["rate_limited"] == 2
    assert out["rest_retry"]["waits_s"] == [1.0, 2.0]
    assert "error" not in out


def test_rate_limit_beyond_max_attempts_fails_instead_of_looping():
    clock, market, rest, session, server = build_synthetic(Scenario(rate_limit_first_n=10))
    with pytest.raises(RateLimitedError):
        rest.trade_value_ranking()
    assert rest.exec.log.rate_limited == 3 and rest.exec.log.waits_s == [1.0, 2.0]


def test_subscription_rejection_is_isolated_per_symbol():
    out = run_synthetic_scenario("subscription_rejected", window_s=10)
    per = {r["symbol"]: r for r in out["measurement"]["rounds"]}
    assert per["900002"]["subscription_status"] == "rejected"
    assert per["900002"]["discovery_to_first_trade_ms"] is None
    assert per["900001"]["subscription_status"] == "ok"
    assert per["900003"]["subscription_status"] == "ok"


def test_partial_theme_query_is_not_treated_as_membership_exit():
    out = run_synthetic_scenario("theme_partial", window_s=5)
    c = out["measurement"]["rounds"][0]["corise"][0]
    assert c["query_complete"] is False
    assert c["total_other"] is None  # 전체 수를 모르면 null
    assert c["coverage"] in ("partial", "none")
    assert "exited" not in c["members"].values()


def test_synthetic_is_deterministic():
    a = run_synthetic_scenario("baseline", window_s=20)
    b = run_synthetic_scenario("baseline", window_s=20)
    assert a["session"]["events"] == b["session"]["events"]
    assert a["measurement"]["rounds"] == b["measurement"]["rounds"]
