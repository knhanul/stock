"""키움 0B 매수·매도 구분·체결강도(228) 저장(trade_side_1m)과 기법 연구소 '체결강도 증가' 연결 시험. 외부 통신 없음."""

from __future__ import annotations

import pytest

from live_fakes import ALL, FakeMarket, make_clock, make_source
from stockp0.models import MarketEvent
from stockp0.providers.kiwoom import KiwoomWsProtocol

from stockapp import experiment, lab, story
from stockapp.db import Database
from stockapp.engine.conditions import analyze
from stockapp.engine.evaluate import evaluate_at
from stockapp.live.collector import Collector, MinuteAggregator
from stockapp.live.store import HotStore
from stockapp.repo import Ctx, Repo
from stockapp.settings import Settings
from stockapp.timeutil import at

DATE = "2026-12-17"
SPEC = {"root": {"op": "CMP", "id": "c1", "ind": "exec_strength", "cmp": ">=", "value": 120.0}}


def ev(s, hhmmss, p, q, st=None):
    return MarketEvent("kiwoom", "KRX", s, "trade", hhmmss, "s", 0, 0, 0, price=p, qty=q, strength=st)


def test_kiwoom_parse_strength_and_signed_qty():
    proto = KiwoomWsProtocol(lambda: "tok")
    msg = {"trnm": "REAL", "data": [{"type": "0B", "item": "005930", "values": {"20": "113100", "10": "-178700", "15": "-3", "228": "96.81"}},
                                    {"type": "0B", "item": "000660", "values": {"20": "113100", "10": "+5620", "15": "+1", "228": ""}}]}
    a, b = proto.parse_data(msg, 1, 1, iter(range(10)).__next__)
    assert (a.qty, a.price, a.strength) == (-3, 178700, 96.81)
    assert (b.qty, b.strength) == (1, None)


def test_aggregator_side_split_strength_partial_and_late():
    a = MinuteAggregator(DATE)
    a.add(ev("A", "090001", 100, 5, 110.0))
    a.add(ev("A", "090030", 110, -3, 105.5))
    a.add(ev("A", "090020", 105, 2, 999.0))   # 늦게 도착했지만 더 이른 체결 → 체결강도는 090030 값 유지
    a.add(ev("B", "090010", 50, -1, 80.0))
    a.mark_partial(["B"], 0)
    rows = {r[0]: r for r in a.flush_side(1)}
    a.flush(1)
    assert rows["A"] == ("A", 0, 7, 3, 2, 1, 100 * 5 + 105 * 2, 110 * 3, 105.5, 9 * 3600 + 30, 1)
    assert rows["B"][3] == 1 and rows["B"][-1] == 0            # 일부만 받은 분은 complete=0
    a.add(ev("A", "090059", 120, -4, 101.0))                   # 이미 확정된 분에 늦게 온 체결 → 다음 flush 에 더할 몫
    assert a.flush_side(2) == [("A", 0, 0, 4, 0, 1, 0, 480, 101.0, 9 * 3600 + 59, 1)]


def test_store_additive_upsert(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "x.db"))
    Repo(db, origin="live").init_live()
    st = HotStore(db)
    st.write_trade_side(DATE, [("A", 0, 7, 3, 2, 1, 710, 330, 105.5, 32430, 1)], avail=100)
    st.write_trade_side(DATE, [("A", 0, 0, 4, 0, 1, 0, 480, 101.0, 32459, 0), ("A", 1, 1, 0, 1, 0, 10, 0, None, None, 1)], avail=200)
    st.write_trade_side(DATE, [("A", 0, 1, 0, 1, 0, 10, 0, 999.0, 32400, 1)], avail=300)   # 더 이른 체결의 228 은 무시
    r = db.one("SELECT * FROM trade_side_1m WHERE symbol='A' AND m=0")
    assert (r["buy_vol"], r["sell_vol"], r["buy_cnt"], r["sell_cnt"], r["sell_value"]) == (8, 7, 3, 2, 810)
    assert (r["strength"], r["strength_sec"], r["complete"], r["avail"]) == (101.0, 32459, 0, 300)
    assert db.one("SELECT strength FROM trade_side_1m WHERE m=1")["strength"] is None
    db.close()


@pytest.fixture()
def collected(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=5, live_heartbeat_s=5, live_diag_0b_max=0)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    clock = make_clock(DATE, "15:00")
    mk = FakeMarket(clock, DATE)
    Collector(s, db, make_source(s, mk), clock=clock, holidays=set()).run_session(DATE)
    repo = Repo(db, origin="live", today=lambda: DATE)
    lab.seed_builtins(repo)
    yield db, mk, repo
    db.close()


def test_collector_stores_trade_side(collected):
    db, mk, _ = collected
    got = {(r[0], r[1]): r[2:] for r in db.rows("SELECT symbol, m, buy_vol, sell_vol, strength, complete FROM trade_side_1m WHERE date=?", (DATE,))}
    assert got and {k[0] for k in got} == set(ALL)
    full = [(s, m) for (s, m), v in got.items() if v[3] == 1]
    assert len(full) > 5 * 15
    for s, m in full:
        b, sv, stg = mk.side(s, m)
        assert got[(s, m)][:3] == (b, sv, stg), (s, m)
    # bars_1m 스키마·값은 그대로(체결 구분은 별도 표)
    assert "buy_vol" not in [r[1] for r in db.rows("PRAGMA table_info(bars_1m)")]


def test_lab_exec_strength_runs_on_live_and_stays_missing_without_data(collected):
    db, mk, repo = collected
    s = lab.get(repo, "builtin:exec_strength")
    assert repo.data_level == "trade" and s["status"] == "valid" and s["runnable"]
    assert analyze(SPEC)["status"] == "data_missing"                      # 합성(분봉만) 기준은 그대로 자료 없음
    sym = next(iter(ALL))
    ctx = Ctx(DATE, at(DATE, "15:31"), mode="fixed")
    r = evaluate_at(repo, ctx, s["spec"], sym)
    want = mk.side(sym, 389)[2] >= 120
    assert r["status"] in ("충족", "미충족") and (r["status"] == "충족") == want
    cond = r["conditions"][0]
    assert cond["current"] == mk.side(sym, 389)[2]                       # 기준 시각까지 마지막 체결의 228
    # 자료 없는 종목·날짜는 지금처럼 자료 없음(평가 불가), 값을 만들지 않음
    db.execute("DELETE FROM trade_side_1m WHERE symbol=?", (sym,))
    repo2 = Repo(db, origin="live", today=lambda: DATE)
    r2 = evaluate_at(repo2, ctx, s["spec"], sym)
    assert r2["status"] == "평가 불가" and "체결강도" in r2["reason"]
    b = story.build_for(repo2, ctx, sym, s["spec"], strategy_id=s["strategy_id"], version=s["version"])
    assert b["supported"] is False and "체결강도" in b["unsupported_reason"]
    other = [x for x in ALL if x != sym][0]
    assert story.build_for(repo2, ctx, other, s["spec"], strategy_id=s["strategy_id"], version=s["version"])["supported"] is True


def test_experiment_skips_days_without_trade_side(collected):
    db, mk, repo = collected
    sym = next(iter(ALL))
    res = experiment.run(repo, symbol=sym, date_from=DATE, date_to=DATE, strategy_id="builtin:exec_strength", save=False)
    assert res["status"] == "완료" and res["origin"] == "live" and not res["skipped_days"]
    db.execute("DELETE FROM trade_side_1m WHERE symbol=?", (sym,))
    res = experiment.run(Repo(db, origin="live", today=lambda: DATE), symbol=sym, date_from=DATE, date_to=DATE,
                         strategy_id="builtin:exec_strength", save=False)
    assert res["status"] == "완료" and res["trades"] == [] and "체결강도" in res["skipped_days"][0]["reason"]


def test_discovery_quick_filter_enabled_with_trade_side(collected):
    from stockapp import discovery

    db, mk, repo = collected
    q = discovery.discover(repo, Ctx(DATE, at(DATE, "15:31"), mode="fixed"), discovery.Filters())["quick"]["exec_strength"]
    assert q["available"] is True and "228" in q["formula"]
