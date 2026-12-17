"""합성 전체 흐름: 순위 → 테마 → 구성 → 구독 → 첫 체결·호가."""

from stockp0.pipeline import run_discovery, summarize_session
from stockp0.runner import SYNTHETIC_SCENARIOS, build_synthetic, run_synthetic_scenario


def test_full_discovery_flow_records_each_step():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    res = run_discovery(rest, session, clock, top_n=3, observe_s=30)
    assert len(res["candidates"]) == 3
    assert res["ranking"]["rows_received"] > 0
    assert res["ranking"]["complete"] is False  # 연속조회가 남았는데 1페이지에서 멈췄음을 표시
    for sym in res["candidates"]:
        pc = res["per_candidate"][sym]
        assert pc["themes_found"] >= 1
        t = pc["themes"][0]
        assert t["observed_members"] == t["provider_member_count"]  # 관측 수와 전체 수를 함께 기록
        sub = pc["subscription"]
        assert sub["status"] == "ok" and sub["request_to_ack_ms"] is not None
        assert sub["ack_to_first_trade_ms"] is not None and sub["ack_to_first_quote_ms"] is not None
        assert pc["discovery_to_first_trade_ms"] > sub["ack_to_first_trade_ms"]
    # 900004~900006 등 여러 테마 소속 종목 표기는 후보 테마만 조회하므로 없을 수도 있으나 키는 존재
    assert "multi_theme_symbols" in res
    summary = summarize_session(session)
    assert summary["events"] > 0 and summary["invalid_events"] == 0
    assert summary["inter_arrival_s"]["status"] == "measured"
    session.close()
    assert session.subscribed == {}


def test_existing_subscription_is_distinguished_from_new():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    first = session.subscribe(["900001"])
    assert first[0].already_subscribed is False
    again = session.subscribe(["900001", "900002"])
    by = {r.symbol: r for r in again}
    assert by["900001"].already_subscribed is True
    assert by["900002"].already_subscribed is False


def test_all_scenarios_run_and_are_labeled_synthetic():
    for name in SYNTHETIC_SCENARIOS:
        out = run_synthetic_scenario(name, observe_s=30, poll_s=30)
        assert out["origin"] == "synthetic"


def test_rate_limit_is_retried_with_bounded_attempts():
    out = run_synthetic_scenario("rate_limited", observe_s=10)
    assert out["rest_retry"]["rate_limited"] == 2
    assert out["rest_retry"]["waits_s"] == [1.0, 2.0]
    assert "error" not in out


def test_rate_limit_beyond_max_attempts_fails_instead_of_looping():
    from stockp0.synthetic import Scenario

    clock, market, rest, session, server = build_synthetic(Scenario(rate_limit_first_n=10))
    import pytest
    from stockp0.providers.base import RateLimitedError

    with pytest.raises(RateLimitedError):
        rest.trade_value_ranking()
    # 토큰 발급 1회 + 순위 조회 3회(상한). 무한 재시도하지 않는다
    assert rest.exec.log.rate_limited == 3 and rest.exec.log.waits_s == [1.0, 2.0]


def test_subscription_rejection_is_isolated_per_symbol():
    out = run_synthetic_scenario("subscription_rejected", observe_s=10)
    per = out["discovery"]["per_candidate"]
    assert per["900002"]["subscription"]["status"] == "rejected"
    assert per["900001"]["subscription"]["status"] == "ok"
    assert per["900003"]["subscription"]["status"] == "ok"


def test_no_trade_symbol_is_classified_as_likely_no_trade_not_outage():
    out = run_synthetic_scenario("no_trade_symbol", observe_s=60)
    assert out["silence_classification"] == "no_trade_likely"
    assert out["discovery"]["per_candidate"]["900001"]["discovery_to_first_trade_ms"] is None
    assert "first_trade_note" in out["discovery"]["per_candidate"]["900001"]


def test_partial_theme_query_is_not_treated_as_membership_exit():
    out = run_synthetic_scenario("theme_partial", observe_s=5)
    t = out["discovery"]["per_candidate"]["900001"]["themes"][0]
    assert t["query_complete"] is False
    assert t["observed_members"] < t["provider_member_count"]
    assert "탈퇴" in t["note"]


def test_synthetic_is_deterministic():
    a = run_synthetic_scenario("baseline", observe_s=20, poll_s=20)
    b = run_synthetic_scenario("baseline", observe_s=20, poll_s=20)
    assert a["session"]["events"] == b["session"]["events"]
    assert a["discovery"]["per_candidate"] == b["discovery"]["per_candidate"]
