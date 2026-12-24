"""STOCK-RT-01: 관찰 이어가기, 화면 없이 하는 알림 판정, 실시간 현재가."""

import pytest
from fastapi.testclient import TestClient
from live_fakes import ALL, FakeMarket, make_clock, make_source

from stockapp import lab, monitor, watchlist
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.collector import Collector
from stockapp.live.quotes import QuoteStore
from stockapp.live.store import HotStore
from stockapp.repo import Ctx, Feed, Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import at

D, PREV = "2026-12-17", "2026-12-16"


@pytest.fixture()
def repo(tmp_path):
    r = Repo(Database("sqlite", path=str(tmp_path / "t.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def ctx(date, t, mode="live"):
    return Ctx(date, at(date, t), Feed(), mode=mode)


# ---------------------------------------------------------------- 관찰 이어가기
def test_watch_carries_to_next_day_and_matches_subscription(repo):
    w = monitor.add_watch(repo, "900402", "builtin:orb5", 1, PREV)
    m = monitor.monitor(repo, ctx(D, "10:00"))
    assert [(i["watch_id"], i["date"], i["registered_date"]) for i in m["items"]] == [(w["watch_id"], D, PREV)]
    assert m["items"][0]["transitions"][0]["t"] == "이어서 관찰"
    assert m["symbols"] == 1 and watchlist.symbols(repo.db, D) == ["900402"]          # 화면 목록 = 구독 목록
    assert monitor.monitor(repo, ctx("2026-12-15", "10:00", "fixed"))["items"] == []   # 등록 전 날짜에는 없음
    assert monitor.add_watch(repo, "900402", "builtin:orb5", 1, D) == {"watch_id": w["watch_id"], "existing": True, "registered_date": PREV}
    # 이어진 관찰의 오늘 알림이 오늘 이력에 보인다
    assert {a["watch_id"] for a in m["alerts"]} == {w["watch_id"]} and all(a["date"] == D for a in m["alerts"])


def test_daily_duplicates_collapse_and_release_together(repo):
    ids = [repo.db.insert_id("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,?,?,?,?,1)",
                             ("900402", "builtin:orb5", 1, d, 1), "watch_id") for d in ("2026-12-15", PREV, D)]
    assert [w["watch_id"] for w in watchlist.active(repo.db, D)] == [ids[-1]]
    assert [w["watch_id"] for w in watchlist.active(repo.db, PREV)] == [ids[1]]        # 과거 날짜는 그때의 등록
    monitor.remove_watch(repo, ids[-1])
    assert watchlist.active(repo.db, D) == [] and repo.db.scalar("SELECT COUNT(*) FROM watchlist") == 3   # 행은 남는다
    assert monitor.restore_watch(repo, ids[-1])["restored"] and [w["watch_id"] for w in watchlist.active(repo.db, D)] == [ids[-1]]


def test_carry_off_keeps_old_behaviour(repo):
    repo.watch_carry = False
    monitor.add_watch(repo, "900402", "builtin:orb5", 1, PREV)
    assert monitor.monitor(repo, ctx(D, "10:00"))["items"] == [] and watchlist.symbols(repo.db, D, carry=False) == []
    assert monitor.add_watch(repo, "900402", "builtin:orb5", 1, D)["existing"] is False


# ---------------------------------------------------------------- 실시세: 수집 → 현재가·알림
@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=2, live_universe_mode="value")
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def test_collector_writes_last_trade_and_pins_new_watch(live):
    s, db = live
    clock = make_clock(D, "15:10")
    mk = FakeMarket(clock, D)
    late = sorted(ALL)[-1]
    db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"],
              [(late, ALL[late], "stock", "KOSDAQ", "2000-01-01", None, "live")])
    c = Collector(s, db, make_source(s, mk), clock=clock, holidays=set())
    seen = {}

    def stop():   # 수집 도중에 관찰을 등록하고, 15:12 에 표를 들여다본다
        now = clock.wall_ns() / 1e9
        if now > at(D, "15:10") + 40 and "w" not in seen:
            seen["w"] = db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,'x',1,?,1,1)", (late, PREV))
        if now > at(D, "15:12") and "q" not in seen:
            seen["q"], seen["now"] = {r[0]: r[1:] for r in db.rows("SELECT symbol, date, price, ts, strength, active FROM live_quotes")}, now
        return False

    c._stop = stop
    assert late not in c._ranked(2)
    c.run_session(D)
    q = seen["q"]
    assert late in q and len(q) == 3                       # 10분 교체를 기다리지 않고 구독
    for sym, (d, price, ts, strength, active) in q.items():
        assert d == D and active == 1 and 0 <= seen["now"] - ts <= 13   # 체결 간격 10초 + 저장 간격 2초
        m, sec = divmod(ts - at(D, "09:00"), 60)
        assert price == next(p for x, p, _ in mk.trades(sym, m) if x == sec) and strength == mk.strength(m, sec)
    assert db.scalar("SELECT COUNT(*) FROM live_quotes") == 3   # 하루가 지나도 종목마다 한 줄


def _app(s, db, now):
    app = create_app(s, db=db, wall=lambda: now[0], auth_env={}, provider_env={})
    return app, TestClient(app)


def test_live_quotes_api_sources(live, monkeypatch):
    s, db = live
    now = [at(D, "10:00")]
    HotStore(db).ensure_trading_day(D, PREV)
    db.upsert("prev_close", ["symbol", "date", "close"], ["symbol", "date"], [("005930", D, 1000), ("000660", D, 2000)])
    HotStore(db).write_live_quotes(D, [("005930", 1010, now[0] - 3, 101.5)], at=now[0])
    tq = QuoteStore(str(s.data_dir) + "/quotes.db")
    tq.conn.executemany("INSERT INTO quotes (symbol, date, price, prev_close, price_ts, updated_at) VALUES (?,?,?,?,?,1)",
                        [("005930", D, 1005, 1000, now[0] - 1), ("000660", D, 1900, 2000, now[0] - 40)])
    tq.conn.execute("INSERT OR REPLACE INTO quotes_meta VALUES ('last_round', ?)", ('{"date": "%s", "at": %d}' % (D, now[0] - 30),))
    tq.conn.commit()
    app, cl = _app(s, db, now)
    feed = {"ws": "connected", "heartbeat_age_s": 2, "date": D}
    monkeypatch.setattr(app.state.st, "collector", lambda db=None: feed)
    get = lambda: cl.get("/api/live/quotes?symbols=005930,000660,999999,';drop").json()["data"]  # noqa: E731
    r = get()
    a, b = r["items"]["005930"], r["items"]["000660"]
    assert (a["price"], a["kind"], a["change_pct"], a["strength"]) == (1010, "live", 1.0, 101.5)
    assert (b["price"], b["kind"], b["change_pct"]) == (1900, "minute", -5.0) and set(r["items"]) == {"005930", "000660"}
    feed["ws"] = "reconnecting"                             # 실시간 수신이 끊기면 더 새로운 1분 시세로
    assert (get()["items"]["005930"]["price"], get()["items"]["005930"]["kind"]) == (1005, "minute")
    now[0] += 600                                           # 1분 시세도 멈추면 지연이라고 밝힌다
    assert get()["items"]["000660"]["kind"] == "late"
    now[0] = at(D, "15:40")
    assert get()["items"]["005930"]["kind"] == "closed" and get()["session"] is False


def test_alert_watch_runs_without_screen(live):
    s, db = live
    st_ = HotStore(db)
    now = [at(D, "09:20")]
    st_.ensure_trading_day(D, PREV)
    db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"],
              [("005930", "가상전자", "stock", "KOSPI", "2000-01-01", None, "live")])
    st_.write_prev_close(D, [("005930", 1000)])

    def bars(a, b, price):
        st_.write_bars("005930", D, [(m, price(m), price(m) + 1, price(m) - 1, price(m), 100, 100 * price(m)) for m in range(a, b)],
                       src="kiwoom_ws", avail=at(D, "09:00") + b * 60 + 3, overwrite=True)
        st_.write_index(D, [(m, 2500.0) for m in range(a, b)], avail=at(D, "09:00") + b * 60 + 3)

    bars(0, 20, lambda m: 1000 - m)
    app, cl = _app(s, db, now)
    aw, st = app.state.alert_watch, app.state.st
    assert aw.info()["on"] is False                         # 스레드는 serve 가 시작
    db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES ('005930','builtin:vwap_cross',1,?,?,1)", (PREV, at(PREV, "10:00")))
    now[0] = at(D, "09:20") + 10
    st.repo.invalidate()
    assert aw.tick() == 0 and aw.failed == 0 and db.query("SELECT * FROM alerts") == []
    bars(20, 25, lambda m: 1050 + m)                        # VWAP 을 아래에서 위로
    now[0] = at(D, "09:25") + 10
    st.repo.invalidate()
    assert aw.tick() == 1
    al = db.query("SELECT * FROM alerts")
    assert [a["state"] for a in al] == ["충족"] and al[0]["message"].startswith("[알림]") and al[0]["delivered"] == 0
    assert aw.tick() == 0                                   # 같은 자료로 다시 만들지 않는다
    now[0] += 60
    assert aw.tick() == 0 and len(db.query("SELECT * FROM alerts")) == 1
    r = cl.get("/api/alerts/recent").json()["data"]
    assert [(a["name"], a["state"]) for a in r["alerts"]] == [("가상전자", "충족")]
    assert cl.get("/api/monitor").json()["data"]["auto_alerts"]["last_run_kst"]
    # 등록하기 전에 지나간 충족은 알림으로 만들지 않는다
    db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES ('005930','builtin:orb_story',1,?,?,1)", (D, now[0]))
    db.execute("DELETE FROM alerts")
    db.execute("UPDATE watchlist SET created_at=?", (now[0],))
    st.repo.invalidate()
    assert aw.tick() == 0
    now[0] = at(D, "16:30")
    st.repo.invalidate()
    assert aw.tick() == 0 and aw.due(now[0]) is False


def test_settings_ranges():
    assert load(env={"STOCKAPP_ALERT_EVAL_S": "0", "STOCKAPP_LIVE_QUOTE_WRITE_S": "0", "STOCKAPP_WATCH_CARRY": "0"}).watch_carry is False
    with pytest.raises(ValueError):
        load(env={"STOCKAPP_ALERT_EVAL_S": "1"})
