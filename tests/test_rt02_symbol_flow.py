"""STOCK-RT-02: 보고 있는 종목 임시 구독, 구독 밖 종목의 토스 분봉, 매수·매도 체결대금."""

import pytest
from fastapi.testclient import TestClient
from live_fakes import ALL, FakeMarket, make_clock, make_source

from stockapp.api import create_app
from stockapp.db import Database
from stockapp.engine.evaluate import symbol_data_state
from stockapp.live import collector as col
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Ctx, Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import at

D, PREV = "2026-12-17", "2026-12-16"


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=2, live_universe_mode="value", live_view_max=2, live_view_ttl_s=90)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"],
              [(c, n, "stock", "KOSPI", "2000-01-01", None, "live") for c, n in ALL.items()])
    yield s, db
    db.close()


def _run(s, db, steps, start="15:10"):
    """steps: [(HH:MM:SS 문자열, 함수(collector))] 를 수집 도중 차례로 부른다."""
    clock = make_clock(D, start)
    mk = FakeMarket(clock, D)
    c = col.Collector(s, db, make_source(s, mk), clock=clock, holidays=set())
    todo = [(at(D, t), fn) for t, fn in steps]

    def stop():
        while todo and clock.wall_ns() / 1e9 >= todo[0][0]:
            todo.pop(0)[1](c)
        return False

    c._stop = stop
    c.run_session(D)
    assert not todo
    return c, mk


def _view(db, sym, t):
    db.upsert("live_views", ["symbol", "seen_at"], ["symbol"], [(sym, at(D, t))])


def test_viewed_symbol_is_subscribed_then_released(live):
    s, db = live
    got = {}
    base = [x for x in ALL][:2]
    a = [x for x in ALL if x not in base][0]
    _run(s, db, [("15:10:30", lambda c: _view(db, a, "15:10:30")),
                 ("15:10:50", lambda c: got.update(on=list(c.universe), views=dict(c.views))),
                 ("15:12:40", lambda c: got.update(off=list(c.universe), views2=dict(c.views)))])
    assert a in got["on"] and set(got["views"]) == {a} and len(got["on"]) == 3
    assert a not in got["off"] and got["views2"] == {} and set(got["off"]) == set(base)   # 90초 동안 신호가 없으면 뺀다
    assert db.scalar("SELECT active FROM live_quotes WHERE symbol=?", (a,)) == 0
    # 구독 전 분봉은 REST 로 채워 하루 차트가 이어지고, 받지 못한 시간의 체결대금은 만들지 않는다
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE symbol=? AND m<300", (a,)) == 300
    assert db.scalar("SELECT MIN(m) FROM trade_side_1m WHERE symbol=?", (a,)) == 370


def test_views_never_push_out_regular_symbols(live, monkeypatch):
    s, db = live
    monkeypatch.setattr(col, "WS_SYMBOL_LIMIT", 12)   # 처음 자리 계산은 한도-10
    s.live_view_max = 10
    base, rest = [x for x in ALL][:2], [x for x in ALL][2:]
    got = {}

    def shrink(c):
        monkeypatch.setattr(col, "WS_SYMBOL_LIMIT", 4)
        for i, x in enumerate(rest):
            _view(db, x, f"15:10:{30 + i}")

    def watch(c):
        db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,'x',1,?,1,1)", (rest[0], PREV))

    _run(s, db, [("15:10:40", shrink), ("15:11:00", lambda c: got.update(full=list(c.universe), v=dict(c.views))), ("15:11:01", watch),
                 ("15:11:30", lambda c: got.update(after=list(c.universe), v2=dict(c.views)))])
    assert len(got["full"]) == 4 and set(base) <= set(got["full"]) and set(got["v"]) == set(rest[-2:])   # 최근 본 순서로 빈자리만
    assert rest[0] in got["after"] and rest[0] not in got["v2"] and len(got["after"]) <= 4 and set(base) <= set(got["after"])


def test_view_becomes_regular_without_resubscribe(live):
    s, db = live
    a = [x for x in ALL][3]
    got = {}

    def watch(c):
        db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,'x',1,?,1,1)", (a, PREV))

    _run(s, db, [("15:10:20", lambda c: _view(db, a, "15:10:20")), ("15:10:30", watch), ("15:13:00", lambda c: got.update(u=list(c.universe), v=dict(c.views)))])
    assert got["u"].count(a) == 1 and got["v"] == {}      # 관찰로 등록하면 화면을 닫아도 남는다


def _app(s, db, now):
    return TestClient(create_app(s, db=db, wall=lambda: now[0], auth_env={}, provider_env={}))


def test_bars_fall_back_to_toss_and_never_show_future(live):
    s, db = live
    st, now = HotStore(db), [at(D, "10:00") + 5]
    st.ensure_trading_day(D, PREV)
    a, b = list(ALL)[:2]
    av = at(D, "10:00")
    st.write_index(D, [(m, 2500.0) for m in range(60)], avail=av)
    st.write_bars(a, D, [(m, 100, 100, 100, 100, 1, 100) for m in range(60)], src="kiwoom_ws", avail=av, overwrite=True)
    ts = TossStore(str(s.data_dir) + "/toss.db")
    q = "INSERT INTO toss_bars_1m VALUES (?,?,?,1,1,1,?,5,5,?,?)"
    for x in (a, b):
        ts.conn.executemany(q, [(D, x, 541 + m, 200 + m, "krx", at(D, "09:52") if m < 50 else at(D, "10:02")) for m in range(60)])
    ts.conn.execute(q, (D, b, 485, 999, "nxt", at(D, "09:52")))
    cl = _app(s, db, now)
    ra, rb = (cl.get(f"/api/bars/{x}").json()["data"] for x in (a, b))
    assert (ra["source"], len(ra["bars"]), ra["bars"][-1]["c"]) == ("live", 60, 100)
    assert (rb["source"], len(rb["bars"]), rb["bars"][0], rb["bars"][-1]["t"]) == ("toss", 50, {"i": 0, "t": "09:00", "c": 200, "v": 5}, "09:49")
    assert "토스 1분봉" in rb["source_label"]
    # 전일 종가를 몰라 등락률이 빈 구독 밖 종목도 자료 상태를 말할 수 있다(예전에는 종목 화면이 500)
    repo = Repo(db, origin="live")
    repo.quote_hint = lambda ctx, x: {"price_ts": now[0] - 10, "change_pct": None}
    x = symbol_data_state(repo, Ctx(date=D, as_of=now[0], mode="live"), b)
    assert x["state"] == "분봉 늦음" and "None" not in x["reason"]
    r = cl.get(f"/api/bars/{b}?mode=fixed&date={D}&t=09:51").json()["data"]
    assert r["bars"] == [] and r["source"] == "live"          # 그 시각에는 아직 받지 않은 자료


def test_flow_sums_and_reports_missing_minutes(live):
    s, db = live
    st, now = HotStore(db), [at(D, "10:00")]
    st.ensure_trading_day(D, PREV)
    a = list(ALL)[0]
    st.write_bars(a, D, [(m, 10, 10, 10, 10, 5, 50) for m in range(60)], src="kiwoom_ws", avail=at(D, "09:59"), overwrite=True)
    #        종목, 분, 매수량, 매도량, 매수건, 매도건, 매수대금, 매도대금, 강도, 강도 시각, 완전
    side = lambda m, b, x, ok=1: (a, m, 1, 1, 2, 1, b, x, 100.0, 0, ok)  # noqa: E731
    st.write_trade_side(D, [side(20, 100, 300, 0), side(50, 500, 100), side(58, 700, 200)], avail=at(D, "09:59"))
    st.write_trade_side(D, [side(59, 9999, 0)], avail=at(D, "10:05"))
    cl = _app(s, db, now)
    f = cl.get(f"/api/live/detail/{a}").json()["data"]["flow"]
    assert (f["buy"], f["sell"], f["net"], f["net5"], f["net30"]) == (1300, 600, 700, 500, 900)
    assert [x["net"] for x in f["series"]] == [-200, 200, 700] and (f["from_t"], f["until_t"]) == ("09:20", "09:58")
    assert f["missing_min"] == 58 and (f["buy_cnt"], f["sell_cnt"]) == (6, 3)
    assert cl.get(f"/api/live/detail/{list(ALL)[1]}").json()["data"]["flow"] is None
    assert cl.get("/api/live/detail/ZZZ").status_code == 404
    # 보고 있다는 신호: 아는 종목만, 끄면 남기지 않는다
    assert cl.post("/api/live/view", json={"symbol": a}).json()["data"]["enabled"] is True
    assert cl.post("/api/live/view", json={"symbol": "ZZZ"}).json()["data"]["enabled"] is False
    assert db.rows("SELECT symbol, seen_at FROM live_views") == [(a, now[0])]


def test_guest_cannot_request_subscription(live):
    s, db = live
    env = {"STOCKAPP_AUTH_MODE": "nuni_id", "STOCKAPP_PUBLIC_READ": "1"}
    cl = TestClient(create_app(s, db=db, auth_env=env, provider_env={}))
    assert cl.post("/api/live/view", json={"symbol": list(ALL)[0]}).status_code in (401, 403, 503)
    assert db.rows("SELECT * FROM live_views") == []


def test_settings_range():
    with pytest.raises(ValueError):
        load(env={"STOCKAPP_LIVE_VIEW_TTL_S": "10"})
