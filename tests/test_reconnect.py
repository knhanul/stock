"""재접속·재구독과 첫 유효 데이터 복귀 시간 분리 측정."""

from stockp0.runner import SYNTHETIC_SCENARIOS, build_synthetic, run_synthetic_scenario


def test_reconnect_resubscribes_and_measures_separately():
    out = run_synthetic_scenario("disconnect_reconnect", observe_s=60)
    rc = out["session"]["reconnects"]
    assert len(rc) == 1
    r = rc[0]
    assert r["attempts"] == 2  # 첫 재접속은 거부되도록 설정
    assert r["disconnect_to_reconnected_ms"] < r["disconnect_to_resubscribed_ms"] < r["disconnect_to_first_valid_data_ms"]
    assert r["resubscribed_to_first_valid_data_ms"] > 0
    assert r["gap_recovered"] is False
    assert out["session"]["gave_up"] is False
    subs = out["session"]["subscriptions"]
    assert subs == {} or all(v["status"] == "ok" for v in subs.values())


def test_resubscription_packets_are_sent_after_reconnect():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["disconnect_reconnect"])
    session.open()
    session.subscribe(["900001", "900002"])
    session.run(40)
    assert server.connects == 3  # 최초 + 거부 1회 + 성공
    last = server.connections[-1]
    regs = [m for m in last.sent_from_client if '"REG"' in m]
    assert regs and "900001" in regs[0] and "900002" in regs[0]
    assert any('"LOGIN"' in m for m in last.sent_from_client)
    # 재접속 이후에도 이벤트가 계속 들어온다
    after = [e for e in session.events if e.recv_mono_ns > session.stats.reconnects[0].disconnected_mono_ns]
    assert after


def test_outage_gives_up_after_bounded_attempts():
    out = run_synthetic_scenario("outage", observe_s=60)
    assert out["session"]["gave_up"] is True
    r = out["session"]["reconnects"][0]
    assert r["attempts"] == 3 and r["disconnect_to_reconnected_ms"] is None


def test_ping_is_echoed():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    session.subscribe(["900001"])
    session.run(130)
    assert session.stats.pings >= 2
    assert sum(1 for m in server.connections[0].sent_from_client if "PING" in m) == session.stats.pings
