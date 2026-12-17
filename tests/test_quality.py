"""오래된 값의 판단 보류, 역순·동일값 체결 보존, 전일 자료 표시."""

from stockp0.clock import FakeClock
from stockp0.quality import AlertGate, IndicatorSpec, InputValue, classify_silence, evaluate
from stockp0.runner import run_synthetic_scenario, staleness_demo

SPEC = IndicatorSpec("체결강도 조건", {"trade": 5.0, "execution_strength": 5.0})


def test_stale_input_switches_to_unknown_and_blocks_alert():
    now = 10_000_000_000_000
    j = evaluate(SPEC, {"trade": InputValue(1, now - 60_000_000_000), "execution_strength": InputValue(120, now)}, now)
    assert j.status == "unknown" and j.alert_allowed is False
    assert "trade" in j.reasons[0]


def test_missing_required_input_blocks_alert():
    now = 10_000_000_000_000
    j = evaluate(SPEC, {"trade": InputValue(1, now), "execution_strength": None}, now)
    assert j.status == "unknown" and not j.alert_allowed
    assert any("누락" in r for r in j.reasons)


def test_previous_day_final_value_is_reference_only():
    now = 10_000_000_000_000
    j = evaluate(SPEC, {"trade": InputValue(1, now), "execution_strength": InputValue(120, now, nature="reference_prev_day")}, now)
    assert j.status == "unknown"


def test_alert_gate_blocks_repeats_and_unknown():
    res = staleness_demo(FakeClock())
    assert res["fresh"]["alert_emitted"] is True
    assert res["stale_trade"]["alert_emitted"] is False
    assert res["missing_strength"]["alert_emitted"] is False
    assert res["fresh_again"]["alert_emitted"] is False  # 같은 상태 반복 알림 방지
    gate = AlertGate()
    ok = evaluate(SPEC, {"trade": InputValue(1, 0), "execution_strength": InputValue(1, 0)}, 0)
    assert gate.offer("k", "형성중", ok) and gate.offer("k", "충족", ok) and not gate.offer("k", "충족", ok)


def test_out_of_order_and_identical_trades_are_preserved():
    out = run_synthetic_scenario("duplicate_and_out_of_order", window_s=60)
    base = run_synthetic_scenario("baseline", window_s=60)
    s = out["session"]
    assert s["kept_same_as_previous"] == 1
    assert s["kept_out_of_order"] == 1
    # 중복 메시지 1건이 삭제되지 않고 그대로 남는다
    assert s["events"] == base["session"]["events"] + 1


def test_previous_day_tick_is_flagged_stale_and_not_counted_as_first_data():
    out = run_synthetic_scenario("stale_previous_day", window_s=30)
    assert out["session"]["flags"].get("stale") == 1
    assert out["session"]["invalid_events"] == 1
    r = next(x for x in out["measurement"]["rounds"] if x["symbol"] == "900001")
    # 전일 틱(즉시 도착)이 첫 체결로 잡히면 0에 가까운 값이 나온다 → 그러지 않아야 함
    assert r["discovery_to_first_trade_ms"] - r["discovery_to_subscribe_request_ms"] - r["subscribe_request_to_ack_ms"] > 100


def test_silence_classification():
    assert classify_silence(5, True, 1) == "receiving"
    assert classify_silence(60, False, None) == "connection_lost"
    assert classify_silence(60, True, 2) == "no_trade_likely"
    assert classify_silence(60, True, 90) == "suspected_outage"
