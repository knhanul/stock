"""stockp0 live --diagnostics 선택 모드 시험. 네트워크 없이 가짜 시계·합성 서버로만 실행한다."""

import json
import os

from stockp0.cli import build_parser
from stockp0.clock import FakeClock
from stockp0.diagnostics import BinCounter, BoundedHistogram, LiveDiagnostics
from stockp0.providers.kiwoom import KiwoomRest, KiwoomWsProtocol
from stockp0.ratelimit import RateLimiter
from stockp0.realtime import RealtimeSession
from stockp0.runner import run_live
from stockp0.synthetic import Scenario, SyntheticMarket
from test_r1_acceptance import MARKER_KEY, MARKER_PRICE, MARKER_SECRET, WEEKDAY_10, _all_text, _keys

S = 1_000_000_000


def _build(**sc):
    def build(creds, clock):
        market = SyntheticMarket(clock, Scenario(name="diag", marker_price=MARKER_PRICE, **sc))
        rest = KiwoomRest(creds, market.transport(), clock, base_url="https://fake.invalid",
                          limiter=RateLimiter(clock, 0.25, max_calls=4))
        proto = KiwoomWsProtocol(rest.token)
        return rest, RealtimeSession(proto, market.ws_server().connect, clock, ack_timeout_s=2.0)
    return build


def _clock():
    c = FakeClock()
    c.set_kst(WEEKDAY_10)
    return c


def _run(tmp_path, diagnostics, window=60, **sc):
    return run_live("kiwoom", base=str(tmp_path), window_s=window, assume_trading_day=True, diagnostics=diagnostics,
                    _build=_build(**sc), _clock=_clock(), _now=WEEKDAY_10)


# ------------------------------------------------------------ 구간 규칙
def test_bin_boundaries_half_open_and_empty_bins_counted():
    b = BinCounter(S, 100)
    for off in (0, S - 1, S, 3 * S + 5):  # 1.0초 정각은 두 번째 구간
        b.add(off)
    r = b.summary(int(4.5 * S))
    assert r["bins"] == 5 and r["full_bins"] == 4 and r["partial_last_bin"] is True
    assert r["max"] == 2 and r["empty_bins"] == 2  # 2번·4번 구간은 0으로 포함
    assert r["peak_bins"][0] == {"offset_s": 0.0, "count": 2}


def test_bin_counter_caps_memory_and_counts_overflow():
    b = BinCounter(S, 10)
    for k in range(20):
        b.add(k * S)
    assert len(b.counts) == 10 and b.summary(20 * S)["overflow_beyond_max_bins"] == 10


def test_histogram_bounded_memory_and_approx_percentile():
    h = BoundedHistogram(sample_cap=1_000)
    vals = [(i % 1000 + 1) * 1_000_000 for i in range(200_000)]  # 1~1000ms 균등
    for v in vals:
        h.add(v)
    assert len(h.samples) == 1_000 and h.memory_items() < 1_300
    s = h.summary_ms("x")
    assert s["n"] == 200_000 and s["max"] == 1000.0
    assert 950 <= s["p95"] <= 950 * 1.13 and s["percentile_method"].startswith("log-histogram")
    exact = BoundedHistogram(sample_cap=10)
    for v in (1, 2, 3):
        exact.add(v * 1_000_000)
    assert exact.summary_ms("x")["percentile_method"].startswith("exact") and exact.summary_ms("x")["p95"] == 3.0


def test_empty_diagnostics_is_unmeasured_not_zero():
    r = LiveDiagnostics().report()
    assert r["status"] == "미측정"


# ------------------------------------------------------------ 기본 모드 회귀
def test_default_mode_unchanged_no_diag_file(tmp_path, monkeypatch):
    _keys(monkeypatch)
    d, res = _run(tmp_path, False)
    assert res["status"] == "completed" and "diagnostics_file" not in res
    assert sorted(os.listdir(d)) == ["result.json"]


def test_diagnostics_does_not_change_measurement(tmp_path, monkeypatch):
    _keys(monkeypatch)
    _, a = _run(tmp_path / "a", False)
    _, b = _run(tmp_path / "b", True)
    strip = lambda r: {k: v for k, v in r.items() if k not in ("started_kst", "finished_kst", "diagnostics_file", "host")}  # noqa: E731
    ma, mb = json.dumps(strip(a)["measurement"], sort_keys=True), json.dumps(strip(b)["measurement"], sort_keys=True)
    assert ma == mb
    assert a["session"]["events"] == b["session"]["events"] and a["session"]["messages"] == b["session"]["messages"]


def test_cli_help_lists_option_and_default_is_off():
    p = build_parser()
    assert p.parse_args(["live"]).diagnostics is False
    assert p.parse_args(["live", "--diagnostics"]).diagnostics is True
    help_text = [a for a in p._subparsers._group_actions[0].choices["live"]._actions if "--diagnostics" in a.option_strings]
    assert help_text


# ------------------------------------------------------------ 폭주·정체
def test_burst_bins_counts_and_no_sensitive_values(tmp_path, monkeypatch):
    _keys(monkeypatch)
    d, res = _run(tmp_path, True, window=60, rate_multiplier=20.0)
    assert res["status"] == "completed"
    rep = json.load(open(os.path.join(d, "diagnostics.json"), encoding="utf-8"))
    c = rep["counts"]
    assert c["messages"] > 0 and c["events"] > 0
    e1, e100 = rep["events_per_bin"]["1s"], rep["events_per_bin"]["100ms"]
    assert e1["max"] >= e1["p95"] >= e1["median"]
    assert e1["bins"] == 60 and e100["bins"] == 600
    assert e100["max"] <= e1["max"]
    assert rep["storage_queue"]["status"] == "해당 없음"
    assert rep["receive_handoff_queue"]["status"] == "미측정"  # 합성 연결은 전달 큐가 없다 → 꾸미지 않음
    assert rep["stages_ms"]["reader_to_main_perf"]["status"] == "미측정"
    assert rep["stages_ms"]["classify_parse"]["status"] == "measured"
    text = _all_text(tmp_path)
    for marker in (MARKER_KEY, MARKER_SECRET, str(MARKER_PRICE)[:5], "900001", "합성종목"):
        assert marker not in json.dumps(rep, ensure_ascii=False), marker
    assert MARKER_KEY not in text and MARKER_SECRET not in text
    # 기준 비교: 일반 부하보다 1초 최대가 크다
    d2, _ = _run(tmp_path / "base", True, window=60)
    base = json.load(open(os.path.join(d2, "diagnostics.json"), encoding="utf-8"))
    assert e1["max"] > base["events_per_bin"]["1s"]["max"]


def test_stall_shows_in_reader_to_main_and_loop_stall(tmp_path, monkeypatch):
    _keys(monkeypatch)
    d, res = _run(tmp_path, True, window=60, rest_rtt_s=1.4)
    rep = json.load(open(os.path.join(d, "diagnostics.json"), encoding="utf-8"))
    rk = rep["loop_stall_ms"]["rank_poll"]
    assert rk["status"] == "measured" and rk["max"] >= 1400
    # 조회 중 도착한 메시지는 주 루프가 늦게 꺼낸다 → 대기 시간이 정체 시간만큼 커진다
    assert rep["stages_ms"]["reader_to_main"]["max"] >= 1000
    assert rep["stages_ms"]["recv_to_processed"]["max"] >= 1000
    assert rep["loop_stall_ms"]["total_s"] > 0


# ------------------------------------------------------------ 실제 수신 스레드(로컬 평문 WebSocket, 외부 접속 없음)
def test_real_reader_thread_backlog_and_perf_stamps():
    import threading
    import time

    import pytest

    ws = pytest.importorskip("websockets.sync.server")
    from stockp0.clock import Clock
    from stockp0.realtime import WebsocketsConnection

    def handler(conn):
        for i in range(200):
            conn.send(json.dumps({"trnm": "REAL", "i": i}))
        time.sleep(1.0)

    srv = ws.serve(handler, "127.0.0.1", 0)
    port = srv.socket.getsockname()[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    class Proto:
        provider = "test"
        def login_packet(self): return None
        def classify(self, raw): return ("data", json.loads(raw))
        def parse_data(self, msg, w, m, nxt): return []

    clock = Clock()
    try:
        conn_holder = {}
        def connect():
            conn_holder["c"] = WebsocketsConnection(f"ws://127.0.0.1:{port}", clock, allow_plaintext=True, diag_stamps=True)
            return conn_holder["c"]
        sess = RealtimeSession(Proto(), connect, clock)
        diag = LiveDiagnostics()
        sess.diag = diag
        diag.start(clock.mono_ns())
        sess.open()
        time.sleep(0.5)  # 주 루프 정체 흉내: 그동안 수신 스레드는 계속 받는다
        sess.run(0.3)
        diag.stop(clock.mono_ns())
        rep = diag.report()
    finally:
        try:
            conn_holder["c"].close()
        except Exception:  # noqa: BLE001
            pass
        srv.shutdown()
    assert rep["counts"]["messages"] == 200
    assert rep["receive_handoff_queue"]["status"] == "measured" and rep["receive_handoff_queue"]["max"] >= 100
    assert rep["stages_ms"]["reader_to_main_perf"]["status"] == "measured"
    assert rep["stages_ms"]["reader_to_main"]["max"] >= 300  # 정체 0.5초 동안 쌓인 메시지
