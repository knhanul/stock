"""실시세 수집 워커·어댑터 시험(모의 키움·한투·WebSocket, 외부 통신 없음)."""

from __future__ import annotations

import pytest

from live_fakes import ALL, FakeMarket, make_clock, make_source

from stockapp.db import Database
from stockapp.live.collector import Collector, MinuteAggregator
from stockapp.live.source import bar_minute, classify_kind, merge_bars
from stockapp.repo import Repo
from stockapp.settings import Settings

DATE = "2026-12-17"  # 목요일


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=5, live_heartbeat_s=5)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def _bars(db, sym):
    return {r[0]: r[1:] for r in db.rows("SELECT m, o, h, l, c, volume, value, src FROM bars_1m WHERE date=? AND symbol=? ORDER BY m", (DATE, sym))}


def test_bar_minute_labels_and_merge():
    assert bar_minute("20261217090100", DATE, "end") == 0
    assert bar_minute("20261217090000", DATE, "start") == 0
    assert bar_minute("20261217153000", DATE, "end") == 389
    assert bar_minute("20261217153000", DATE, "start") == 389   # 범위 밖은 마지막 분에 합침
    assert bar_minute("20261216153000", DATE, "end") is None     # 다른 날
    assert bar_minute("090500", DATE, "end") == 4
    rows = merge_bars([(0, "a", 100, 110, 90, 105, 10), (0, "b", 105, 120, 100, 115, 5), (1, "c", 1, 1, 1, 1, 0)])
    assert rows == [(0, 100, 120, 90, 115, 15, 115 * 15)]  # 거래량 0 봉은 버림, 같은 분은 합침
    assert classify_kind("005935", "삼성전자우") == "preferred" and classify_kind("005930", "삼성전자") == "stock"
    assert classify_kind("123456", "가상스팩1호") == "spac"


def test_aggregator_partial_and_late():
    from stockp0.models import MarketEvent

    a = MinuteAggregator(DATE)
    ev = lambda s, hhmmss, p, q: MarketEvent("kiwoom", "KRX", s, "trade", hhmmss, "s", 0, 0, 0, price=p, qty=q)  # noqa: E731
    a.add(ev("A", "090001", 100, 5))
    a.add(ev("A", "090030", 110, -3))  # 매도 체결(음수)은 수량 절댓값
    a.add(ev("B", "090010", 50, 1))
    a.mark_partial(["B"], 0)
    done, refetch = a.flush(1)
    assert done["A"] == [(0, 100, 110, 100, 110, 8, 100 * 5 + 110 * 3)]
    assert "B" not in done and refetch["B"] == {0}  # 부분 봉은 저장하지 않고 REST 로
    a.add(ev("A", "090059", 120, 1))  # 이미 확정된 분에 늦게 온 체결
    _, refetch = a.flush(2)
    assert refetch["A"] == {0}


def test_collect_session_backfill_ws_and_index(live):
    s, db = live
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    res = Collector(s, db, src, clock=clock, holidays=set()).run_session(DATE)
    assert res["status"] == "장 마감 수집 종료" and res["universe"] == 5 and res["gaps"] == 0
    for sym in ALL:
        got = _bars(db, sym)
        want = {m for m in range(390) if mk.bar(sym, m)}
        assert set(got) == want, sym
        for m, (o, h, l, c, v, val, srcv) in got.items():
            eo, eh, el, ec, ev, evalue = mk.bar(sym, m)
            assert (o, h, l, c, v) == (eo, eh, el, ec, ev)
            if srcv == "kiwoom_ws":
                assert val == evalue  # WebSocket 집계는 체결가×수량 합(정확값)
        srcs = {x[-1] for x in got.values()}
        assert "kiwoom_ws" in srcs and "kiwoom_rest" in srcs
        assert got[100][-1] == "kiwoom_rest" and got[370][-1] == "kiwoom_ws"
    idx = db.scalar("SELECT COUNT(*) FROM index_1m WHERE date=?", (DATE,))
    assert idx == 390 - 9  # 동시호가 9분 제외
    st = __import__("stockapp.live.store", fromlist=["HotStore"]).HotStore(db).get_status()
    assert st["state"] == "closed" and st["last_session"]["date"] == DATE
    # avail 은 실제 저장 시각(봉 끝 이후)
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE avail < ts + 60") == 0


def test_collect_reconnect_records_gap_and_backfills(live):
    s, db = live
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    t_drop = mk.base + 60 * 370 + 25
    mk.ws.drop_at = [t_drop]
    mk.ws.fail_on_reconnect = 5  # 세션 안 재접속 3회 실패 → 바깥 백오프 재접속 2회 더 실패 후 성공
    src = make_source(s, mk)
    col = Collector(s, db, src, clock=clock, holidays=set())
    res = col.run_session(DATE)
    gaps = db.query("SELECT * FROM feed_gaps WHERE date=?", (DATE,))
    assert gaps and gaps[0]["kind"] == "ws_disconnect" and gaps[0]["start_m"] == 370 and gaps[0]["symbol"] is None
    assert res["reconnects"] >= 3 and mk.ws.connects >= 7
    for sym in ALL:  # 끊긴 구간도 REST 로 모두 보완되어 모의 체결과 일치
        got = _bars(db, sym)
        for m in range(gaps[0]["start_m"], gaps[0]["end_m"] + 1):
            if mk.bar(sym, m):
                assert got[m][:5] == mk.bar(sym, m)[:5], (sym, m)
                assert got[m][-1] != "kiwoom_ws"


def test_kis_fallback_when_kiwoom_fails(live):
    s, db = live
    clock = make_clock(DATE, "10:00")
    mk = FakeMarket(clock, DATE)
    mk.kiwoom_fail = {"005930"}
    src = make_source(s, mk)
    rows, used = src.symbol_bars("005930", DATE, set(range(0, 60)))
    assert used == "kis_rest" and [r[0] for r in rows] == list(range(60))
    assert tuple(rows[10][1:6]) == mk.bar("005930", 10)[:5]
    # 키움 응답에 일부 분이 빠지면 한투로 그 분만 보완
    mk.kiwoom_missing = {"000660": {5, 6}}
    rows, used = src.symbol_bars("000660", DATE, set(range(0, 30)))
    assert used == "kiwoom_rest+kis_rest" and {5, 6} <= {r[0] for r in rows}


def test_no_secrets_in_logs_or_status(live, caplog):
    import logging

    s, db = live
    clock = make_clock(DATE, "15:25")
    mk = FakeMarket(clock, DATE)
    mk.kiwoom_fail = set(ALL)
    src = make_source(s, mk)
    src.kis = None  # 보완 공급원도 없음 → 오류 로그 발생
    with caplog.at_level(logging.INFO):
        Collector(s, db, src, clock=clock, holidays=set()).run_session(DATE)
    blob = caplog.text + str(db.query("SELECT * FROM meta")) + str(db.query("SELECT * FROM feed_gaps"))
    for secret in ("fake-kiwoom-key-AAAA", "fake-kiwoom-secret-BBBB", "fake-kis-secret-DDDD", "LIVE-FAKE-TOKEN-0001"):
        assert secret not in blob


def test_bar_label_check_prefers_end(live):
    from stockapp.live import labelcheck

    s, db = live
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    Collector(s, db, src, clock=clock, holidays=set()).run_session(DATE)
    r = labelcheck.check(db, src, DATE, symbols=2)
    assert r["kiwoom"]["suggest"] == "end" and r["kiwoom"]["match_ratio"]["end"] == 1.0
    assert r["kis"]["suggest"] == "end"


def test_universe_excludes_etf_and_fills_with_next_ranked(live):
    """실시간 구독은 ETF(ETN 포함)를 빼고 다음 거래대금 순위 일반 종목으로 채운다. 설정을 비우면 예전처럼 포함."""
    from stockapp.live.store import HotStore

    s, db = live
    clock = make_clock(DATE, "09:30")
    src = make_source(s, FakeMarket(clock, DATE))
    HotStore(db).ensure_symbols([{"symbol": "000010", "name": "가", "kind": "stock", "market": "KOSPI"},
                                 {"symbol": "069500", "name": "KODEX 200", "kind": "etf", "market": "KOSPI"},
                                 {"symbol": "500001", "name": "신한 레버리지 ETN", "kind": "etf", "market": "KOSPI"},
                                 {"symbol": "000020", "name": "나", "kind": "stock", "market": "KOSDAQ"},
                                 {"symbol": "005935", "name": "삼성전자우", "kind": "preferred", "market": "KOSPI"}], DATE)
    ranked = [("069500", "KODEX 200"), ("000010", "가"), ("500001", "신한 레버리지 ETN"), ("777770", "TIGER 미국S&P500"),
              ("000020", "나"), ("005935", "삼성전자우"), ("000030", "다")]
    asked: list[int] = []

    def ranking(n):
        asked.append(n)
        return [{"symbol": x, "name": nm, "rank": i + 1, "value_mn": 0} for i, (x, nm) in enumerate(ranked)][:n]

    src.ranking = ranking  # type: ignore[method-assign]
    c = Collector(s, db, src, clock=clock, holidays=set())
    # 마스터에 없는 777770 은 이름(TIGER)으로 ETF 추정 → 제외
    assert c._ranked(4) == ["000010", "000020", "005935", "000030"] and asked[-1] > 4
    s.live_universe_exclude_kinds = ""
    assert c._ranked(4) == ["069500", "000010", "500001", "777770"] and asked[-1] == 4


def test_raw_0b_diag_sampler_is_capped_and_redacted(live):
    """진단: 0B 원본 값 일부만, 하루 상한·종목당 1분 1건. 끄면(0) 파일 없음."""
    import json as _json
    import os

    s, db = live
    s.live_diag_0b_max = 3
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    Collector(s, db, make_source(s, mk), clock=clock, holidays=set()).run_session(DATE)
    p = os.path.join(s.data_dir, "diag", f"kiwoom_0b_{DATE}.jsonl")
    rows = [_json.loads(x) for x in open(p, encoding="utf-8")]
    assert 1 <= len(rows) <= 3
    assert all(set(r) <= {"recv", "symbol", "20", "10", "15", "228", "290", "9081"} for r in rows)
    assert len({(r["symbol"], r["recv"] // 60) for r in rows}) == len(rows)
