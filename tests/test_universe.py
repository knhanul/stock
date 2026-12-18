"""키움 구독 종목 고르기(고정+거래대금+추세 몫, 교체 제한, 자동 복귀) 시험. 외부 통신 없음."""

from __future__ import annotations

import pytest

from live_fakes import FakeMarket, make_clock, make_source

from stockapp.db import Database
from stockapp.live.collector import Collector, MinuteAggregator
from stockapp.live.quotes import QuoteStore
from stockapp.live.trend import TrendEngine
from stockapp.live.universe import UniversePlanner, read_trend_picks
from stockapp.repo import Repo
from stockapp.settings import Settings
from stockapp.timeutil import day_open_ts

DATE = "2026-12-17"


def S(**kw):
    base = dict(mode="live", live_universe_top_n=4, live_universe_trend_n=3, live_universe_spare=2, live_universe_swap_max=2,
                live_universe_min_hold_s=600)
    base.update(kw)
    return Settings(**base)


def test_planner_target_and_initial():
    p = UniversePlanner(S(), limit=10)
    assert p.capacity == 8
    t = p.target(["W1"], ["V1", "V2", "W1", "V3", "V4", "V5"], ["V1", "T1", "T2", "T3", "T4"])
    assert t == {"W1": "fixed", "V1": "value", "V2": "value", "V3": "value", "T1": "trend", "T2": "trend", "T3": "trend"}
    assert p.initial(["W1"], ["V1", "V2"], None, 0) == ["W1", "V1", "V2"]       # 추세 없으면 고정+거래대금


def test_planner_hold_two_rounds_and_swap_max():
    p = UniversePlanner(S(), limit=10)
    cur = p.initial(["W1"], ["V1", "V2", "V3", "V4"], ["T1", "T2", "T3"], 0)
    assert len(cur) == 8
    trend2 = ["N1", "N2", "N3"]                                                  # 추세 몫이 통째로 바뀜
    r1 = p.plan(cur, ["W1"], ["V1", "V2", "V3", "V4"], trend2, 300)
    assert r1.remove == [] and r1.add == []                                       # 자리 없음·1바퀴째·10분 안 됨
    r2 = p.plan(cur, ["W1"], ["V1", "V2", "V3", "V4"], trend2, 600)
    assert sorted(r2.remove) == ["T1", "T2"] and r2.add == ["N1", "N2"]           # 2바퀴째·보유 10분 → 최대 2종목씩
    cur = [s for s in cur if s not in r2.remove] + r2.add
    r3 = p.plan(cur, ["W1"], ["V1", "V2", "V3", "V4"], trend2, 900)
    assert r3.remove == ["T3"] and r3.add == ["N3"]
    cur = [s for s in cur if s not in r3.remove] + r3.add
    assert p.composition(cur) == {"fixed": 1, "value": 4, "trend": 3}
    # 고정은 목표 밖이어도 안 뺌, 새 관찰 종목은 교체 한도와 무관하게 넣음
    r4 = p.plan(cur, ["W1", "W2", "W3", "W4"], ["V1", "V2", "V3", "V4"], [], 2000)
    assert "W1" not in r4.remove and r4.add[:3] == ["W2", "W3", "W4"]


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=3, live_universe_trend_n=2, live_universe_spare=0,
                 live_universe_swap_max=5, live_universe_min_hold_s=0, live_heartbeat_s=5, live_diag_0b_max=0)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def write_trend(s, date, at, picks, *, lag=5):
    qs = QuoteStore(str(__import__("os").path.join(s.data_dir, "quotes.db")))
    eng = TrendEngine(s, None, "/nonexistent", qs.path)
    eng.conn.execute("DELETE FROM trend_now")
    for i, sym in enumerate(picks):
        eng.conn.execute("INSERT INTO trend_now (symbol, date, at, bar_t, lag, price, ret30, liquid, score) VALUES (?,?,?,?,?,?,?,?,?)",
                         (sym, date, at, 700, 5, 1000, 1.0, 1, 10.0 - i))
    eng.conn.execute("INSERT INTO trend_now (symbol, date, at, bar_t, lag, price, ret30, liquid, score) VALUES ('999999',?,?,700,5,1,-1.0,1,99)",
                     (date, at))                                                  # 30분 하락은 후보 아님
    eng.set_meta("trend_last", {"date": date, "at": at, "bars_lag": lag})


class Sess:
    def __init__(self):
        self.sub, self.unsub, self.connected = [], [], True

    def subscribe(self, syms):
        self.sub.append(list(syms))
        return []

    def unsubscribe(self, syms, reason=""):
        self.unsub.append(list(syms))
        return []


def test_read_trend_picks_fresh_stale(live):
    s, db = live
    now = day_open_ts(DATE) + 3600
    assert read_trend_picks(s, DATE, now, exclude_kinds=set(), kinds={})[0] is None
    write_trend(s, DATE, now - 60, ["000660", "222220"])
    assert read_trend_picks(s, DATE, now, exclude_kinds=set(), kinds={}) == (["000660", "222220"], "ok")
    assert read_trend_picks(s, DATE, now, exclude_kinds={"etf"}, kinds={"000660": "etf"})[0] == ["222220"]
    assert read_trend_picks(s, DATE, now + 1900, exclude_kinds=set(), kinds={})[1].startswith("추세가 32분 낡음")
    assert read_trend_picks(s, "2026-12-18", now, exclude_kinds=set(), kinds={})[1] == "오늘 추세 없음"
    write_trend(s, DATE, now - 60, ["000660"], lag=40)
    assert read_trend_picks(s, DATE, now, exclude_kinds=set(), kinds={})[1] == "분봉이 40분 늦음"


def test_collector_initial_rebalance_and_fallback(live):
    s, db = live
    clock = make_clock(DATE, "10:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    s.live_universe_top_n = 2   # 모의 시장 5종목: 거래대금 2 + 추세 몫
    c = Collector(s, db, src, clock=clock, holidays=set())
    ranked = c._ranked(2)
    others = [x for x in c._ranked(20) if x not in ranked]
    write_trend(s, DATE, int(c.now()) - 60, others[:2])
    c.agg = MinuteAggregator(DATE)
    c.date = DATE
    c.universe = c._initial_universe(DATE)
    assert c.universe == ranked + others[:2] and c.uni_info["mode"] == "trend"
    assert c.planner.composition(c.universe) == {"value": 2, "trend": 2}
    # 추세 몫이 바뀜: 1바퀴째는 대기, 2바퀴째 교체
    write_trend(s, DATE, int(c.now()) - 60, [others[2]])
    sess = Sess()
    c._rebalance(sess, DATE)
    assert sess.unsub == [] and c.uni_info["last"]["waiting_out"] == 2
    c._rebalance(sess, DATE)
    assert sorted(sess.unsub[0]) == sorted(others[:2]) and sess.sub == [[others[2]]]
    assert others[0] in c._dropped and others[0] not in c.universe and c.uni_info["swaps_today"] == 1
    cm = c._cur_m(DATE)
    assert (others[0], cm) in c.agg.partial and cm in c.refetch[others[0]]
    assert set(range(0, cm + 1)) <= c.refetch[others[2]]                         # 편입 전 분봉은 REST 로
    # 뺀 종목의 늦은 체결은 분봉에 안 넣음
    from stockp0.models import MarketEvent
    c._on_event(MarketEvent("kiwoom", "KRX", others[0], "trade", "100001", "s", 0, 0, 0, price=1, qty=1))
    c._on_event(MarketEvent("kiwoom", "KRX", others[2], "trade", "100001", "s", 0, 0, 0, price=1, qty=1))
    assert not any(k[0] == others[0] for k in c.agg.bars) and any(k[0] == others[2] for k in c.agg.bars)
    # 추세 표가 30분 넘게 낡으면 예전 방식(넓히기만)으로 복귀
    write_trend(s, DATE, int(c.now()) - 4000, others[3:5])
    before = list(c.universe)
    c._rebalance(sess, DATE)
    assert c.uni_info["mode"] == "fallback" and c.universe[: len(before)] == before
    assert any("복귀" in e for e in c.errors)


def test_collect_session_with_trend_mode(live):
    """장중 재시작 흐름: 추세 몫이 있는 구독으로 시작해 정상 마감, 상태에 구성 표시."""
    s, db = live
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    src = make_source(s, mk)
    c = Collector(s, db, src, clock=clock, holidays=set())
    others = [x for x in c._ranked(20) if x not in c._ranked(3)]
    write_trend(s, DATE, int(c.now()) - 60, others[:2])
    res = c.run_session(DATE)
    assert res["status"] == "장 마감 수집 종료" and res["universe"] == 5 and res["gaps"] == 0
    for sym in others[:2]:
        assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=? AND symbol=?", (DATE, sym)) > 0
    detail = c.store.get_status()["universe_detail"]
    assert detail["mode"] == "trend" and detail["composition"] == {"value": 3, "trend": 2}


def test_planner_keeps_trend_member_in_band():
    from stockapp.live.universe import TrendPicks

    p = UniversePlanner(S(live_universe_trend_n=2, live_universe_min_hold_s=0), limit=10)
    cur = p.initial([], ["V1"], TrendPicks(["T1", "T2"]), 0)
    # T1 은 30분 상승이 잠깐 음수(새 후보 목록에서 빠짐)지만 점수 순위 4위 안 → 남김. T2 는 순위 밖 → 2바퀴 뒤 뺌
    tp = TrendPicks(["N1", "N2"], band=["N1", "T1", "N2", "X", "T2"])
    r1 = p.plan(cur, [], ["V1"], tp, 100)
    r2 = p.plan(cur, [], ["V1"], tp, 200)
    assert r1.target.get("T1") == "trend" and "T2" not in r1.target
    assert r2.remove == ["T2"] and r2.add == ["N1"]
