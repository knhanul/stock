"""STOCK-FLOW-01: 장전·장후 시세, 과거 같은 시각 비교, 체결 수급 순위, 호가(기본 끔)."""

import json
import sqlite3
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from live_fakes import ALL, FakeMarket, make_clock, make_source

from stockapp import pastcompare as pc
from stockapp.api import create_app
from stockapp.archive import NasStore
from stockapp.db import Database
from stockapp.live import collector as col
from stockapp.live.quotes import QuoteFeed, QuoteStore, ext_session, quotes_db_path
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import at
from stockp0.providers.kiwoom import parse_book

D, PREV = "2026-12-17", "2026-12-16"
A, B, C3 = list(ALL)[:3]


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=2, live_universe_mode="value")
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"],
              [(c, n, "stock", "KOSPI", "2000-01-01", None, "live") for c, n in ALL.items()])
    HotStore(db).ensure_trading_day(D, PREV)
    yield s, db
    db.close()


def _app(s, db, now):
    return TestClient(create_app(s, db=db, wall=lambda: now[0], auth_env={}, provider_env={}))


# ------------------------------------------------------------------ 장전·장후
def test_ext_sessions():
    got = {m: ext_session(m) for m in (479, 480, 529, 530, 540, 939, 940, 1199, 1200)}
    assert [m for m, k in got.items() if k == "pre"] == [480, 529] and [m for m, k in got.items() if k == "post"] == [940, 1199]
    assert ext_session(531, grace=2) == "pre" and ext_session(532, grace=2) is None


class Client:
    def __init__(self, q):
        self.q = q

    def prices(self, syms):
        return [SimpleNamespace(symbol=s, price=self.q[s][0], ts=self.q[s][1]) for s in syms if s in self.q]


def test_ext_round_uses_known_base_only(live):
    s, db = live
    qs = QuoteStore(quotes_db_path(s))
    now = [at(D, "08:20")]
    pre = at(D, "08:10")
    qf = QuoteFeed(s, db, Client({A: (110, pre), B: (95, pre), C3: (50, at(PREV, "15:30"))}), qs, universe=lambda: list(ALL), wall=lambda: now[0])
    qf.prev_day = lambda d: PREV
    # 확정된 전일 종가를 모르면 등락률을 비운다
    r = qf.round_ext(D, "pre")
    assert (r["traded"], r["based"]) == (2, 0)              # 어제 체결인 종목은 장전 시세가 아니다
    assert qs.conn.execute("SELECT DISTINCT change_pct FROM quotes_ext").fetchall() == [(None,)]
    qs.write_prices(PREV, [(A, 100, 90, 11.1, 1), (B, 100, 90, 11.1, 1)], 1)
    qs.write_values(PREV, {A: 5 * 10**9, B: 10**7}, 1)
    qs.set_meta("last_values", {"date": PREV, "final": True})
    assert qf.round_ext(D, "pre")["based"] == 2
    cl = _app(s, db, now)
    e = cl.get("/api/market/context").json()["data"]["ext"]
    assert (e["label"], e["up"], e["down"], e["median_pct"], e["open"]) == ("장전", 1, 1, 2.5, True)
    assert [x["symbol"] for x in e["gainers"]] == [A] and e["losers"] == []      # 거래가 적던 종목은 순위에서 뺀다
    assert cl.get(f"/api/market/context?mode=fixed&date={D}&t=10:00").json()["data"]["ext"] is None
    # 정규장 표는 건드리지 않는다
    assert qs.conn.execute("SELECT date, price FROM quotes WHERE symbol=?", (A,)).fetchone() == (PREV, 100)
    # 08:40 뒤에는 그날의 전일 종가가 기준
    HotStore(db).write_prev_close(D, [(A, 55)])
    qf.round_ext(D, "pre")
    assert qs.conn.execute("SELECT base, change_pct FROM quotes_ext WHERE symbol=?", (A,)).fetchone() == (55, 100.0)
    # 장후 기준은 오늘 확정 종가. 확정 전이면 비운다
    qf.client = Client({A: (120, at(D, "15:50"))})
    qf.round_ext(D, "post")
    assert qs.conn.execute("SELECT base FROM quotes_ext WHERE session='post'").fetchone() == (None,)


def test_symbol_ext_and_backfilled_bars_never_show_future(live):
    s, db = live
    HotStore(db).write_prev_close(D, [(A, 100)])
    ts = TossStore(str(s.data_dir) + "/toss.db")
    row = lambda t, c, k: (D, A, t, c, c, c, c, 2, 2 * c, k, 0)  # noqa: E731  과거 백필 봉은 avail=0
    ts.write_1m([row(485, 103, "nxt"), row(541, 104, "krx"), row(600, 105, "krx"), row(931, 110, "krx"), row(950, 121, "nxt")])
    cl = _app(s, db, [at(D, "20:30")])
    get = lambda t: cl.get(f"/api/live/detail/{A}?mode=fixed&date={D}&t={t}").json()["data"]["ext"]  # noqa: E731
    assert [(x["session"], x["price"], x["change_pct"], x["volume"]) for x in get("09:30")] == [("pre", 103, 3.0, 2)]
    now = cl.get(f"/api/live/detail/{A}").json()["data"]["ext"]
    assert [(x["session"], x["price"], x["base"], x["change_pct"]) for x in now] == [("pre", 103, 100, 3.0), ("post", 121, 110, 10.0)]
    b = cl.get(f"/api/bars/{A}?mode=fixed&date={D}&t=09:30").json()["data"]
    assert [x["t"] for x in b["bars"]] == ["09:00"]           # 09:59 봉은 아직 모르는 값


# ------------------------------------------------------------------ 과거 같은 시각
def test_day_rows_do_not_look_ahead():
    idx = {600: 101.0, 601: 150.0, 931: 102.0}
    r = {x[1]: x for x in pc.day_rows(PREV, "hist", {599: ("허용", .6, .5, .1), 612: ("차단", .1, .1, -1)}, idx, 100.0)}
    assert set(r) == {600} and r[600][4:] == (.6, .5, .1, 1.0, round((102 / 101 - 1) * 100, 3))
    assert pc.day_rows(PREV, "hist", {600: ("허용", .6, .5, .1)}, {600: 101.0}, None)[0][7:] == (None, None)   # 마감·전일이 없으면 비운다


def _nas(tmp_path, days):
    con = sqlite3.connect(str(tmp_path / "nas.db"))
    con.executescript("""CREATE TABLE trend_market (date, at, state, up30, above_vwap, mkt_ret30);
      CREATE TABLE trend_market_hist (date, at, state, up30, above_vwap, mkt_ret30); CREATE TABLE toss_index_1m (date, code, t, c);""")
    for i, d in enumerate(days):
        for tb in ("trend_market", "trend_market_hist") if i else ("trend_market",):
            con.execute(f"INSERT INTO {tb} VALUES (?,?,?,?,?,?)", (d, at(d, "10:00"), "주의", (i % 10) / 10 + (0 if "hist" in tb else 9), .5 + i % 3 / 10, i % 7 / 10))
        con.executemany("INSERT INTO toss_index_1m VALUES (?,?,?,?)", [(d, "KOSPI", 600, 100.0), (d, "KOSPI", 931, 100.0 + (1 if i % 2 else -1))])
    con.commit()
    return NasStore(con, "sqlite")


def test_past_sync_and_compare(tmp_path):
    days = [f"2026-{m:02d}-{d:02d}" for m in range(7, 11) for d in range(1, 21)]
    nas, path = _nas(tmp_path, days), str(tmp_path / "quotes.db")
    r = pc.sync(nas, path, "2026-12-17", since="2026-01-01", deadline=time.time() + 30)
    assert r == {"days": 80, "left": 0}
    assert pc.sync(nas, path, "2026-12-17", since="2026-01-01", deadline=time.time() + 30)["days"] == 0     # 이미 있는 날은 다시 읽지 않는다
    got = dict(sqlite3.connect(path).execute("SELECT src, COUNT(*) FROM trend_past WHERE t=600 GROUP BY src"))
    assert got == {"live": 1, "hist": 79}                     # 재계산 기록 우선, 없으면 당시 기록
    c = pc.PastCompare(path)
    now = {"up30": .95, "above_vwap": .6, "mkt_ret30": .3, "idx_pct": None}
    x = c.compare("2026-12-17", at("2026-12-17", "10:03"), now)
    assert (x["status"], x["t"], x["days"]) == ("ok", "10:00", 80)
    f = {k["key"]: k for k in x["features"]}
    assert f["up30"]["higher_than"] == round(79 / 80, 3) and "idx_pct" not in f
    assert x["similar"]["n"] == 20 and x["similar"]["all_n"] == 80
    # 마감까지의 결과를 바꿔도 고른 날은 같다(결과를 고르는 데 쓰지 않음)
    picked = [d["date"] for d in x["similar"]["days"]]
    con = sqlite3.connect(path)
    con.execute("UPDATE trend_past SET to_close=-to_close*3")
    con.commit()
    assert [d["date"] for d in pc.PastCompare(path).compare("2026-12-17", at("2026-12-17", "10:03"), now)["similar"]["days"]] == picked
    assert c.compare("2026-07-10", at("2026-07-10", "10:03"), now)["status"] == "short"      # 그날보다 뒤의 날은 쓰지 않는다
    assert c.compare("2026-12-17", at("2026-12-17", "09:20"), now)["status"] == "early"


# ------------------------------------------------------------------ 체결 수급 순위
def test_flow_ranking(live):
    s, db = live
    st = HotStore(db)
    side = lambda x, m, b, z: (x, m, 1, 1, 1, 1, b, z, 100.0, 0, 1)  # noqa: E731
    st.write_trade_side(D, [side(A, 10, 900, 100), side(A, 58, 0, 300), side(B, 58, 50, 450)], avail=at(D, "09:59"))
    st.write_trade_side(D, [side(B, 59, 99999, 0)], avail=at(D, "10:05"))
    cl = _app(s, db, [at(D, "10:00")])
    r = cl.get("/api/flows").json()["data"]
    assert (r["symbols"], r["net"], r["recent"], r["until_t"]) == (2, 100, -700, "09:58")
    assert [(x["symbol"], x["net"]) for x in r["day"]["buy"]] == [(A, 500)] and [x["symbol"] for x in r["last"]["sell"]] == [B, A]
    assert cl.get(f"/api/flows?mode=fixed&date={D}&t=09:10").json()["data"]["status"] == "none"


# ------------------------------------------------------------------ 호가
def test_parse_book():
    v = {"21": "100001", "41": "+101", "61": "7", "51": "-100", "71": "9", "42": "+102", "62": "1", "121": "8", "125": "9"}
    assert parse_book(v) == {"time": "100001", "ask_total": 8, "bid_total": 9, "levels": [(101, 7, 100, 9), (102, 1, None, None)]}


def _collect(s, db, stop_at, reject=False):
    clock = make_clock(D, "15:10")
    mk = FakeMarket(clock, D)
    sent = []
    send = col.RealtimeSession.request

    def request(self, pkt):
        sent.append(json.loads(pkt))
        if reject:
            return "rejected", "한도 초과"
        r = send(self, pkt)
        self.p.parse_data({"data": [{"type": "0D", "item": A, "values": {"21": "151100", "41": "+101", "61": "7", "51": "-100", "71": "9", "121": "8", "125": "9"}}]},
                          0, 0, lambda: 1)
        return r

    col.RealtimeSession.request = request
    try:
        c = col.Collector(s, db, make_source(s, mk), clock=clock, holidays=set())
        c._stop = lambda: clock.wall_ns() / 1e9 >= stop_at
        c.run_session(D)
    finally:
        col.RealtimeSession.request = send
    return c, sent, clock


def test_books_only_when_enabled(live):
    s, db = live
    db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,'x',1,?,1,1)", (A, D))
    _, sent, _ = _collect(s, db, at(D, "15:11"))
    assert sent == [] and db.rows("SELECT * FROM live_books") == []           # 기본은 끔
    s.live_book_max = 5
    c, sent, clock = _collect(s, db, at(D, "15:12"))
    assert len(sent) == 1 and sent[0]["grp_no"] == "2" and sent[0]["data"][0]["type"] == ["0D"] and len(sent[0]["data"][0]["item"]) == 1
    assert db.rows("SELECT symbol, ask_total, bid_total FROM live_books") == [(A, 8, 9)]
    assert A in c.universe
    b = _app(s, db, [db.scalar("SELECT updated_at FROM live_books") + 5]).get(f"/api/live/detail/{A}").json()["data"]["book"]
    assert b["levels"] == [[101, 7, 100, 9]] and b["bid_total"] == 9
    assert _app(s, db, [db.scalar("SELECT updated_at FROM live_books") + 500]).get(f"/api/live/detail/{A}").json()["data"]["book"] is None


def test_book_reject_keeps_trades(live):
    s, db = live
    s.live_book_max = 5
    db.execute("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,'x',1,?,1,1)", (A, D))
    c, sent, _ = _collect(s, db, at(D, "15:13"), reject=True)
    assert len(sent) == 1 and c.book_syms == [] and any("호가 등록 실패" in e for e in c.errors)   # 거절되면 그날은 다시 시도하지 않는다
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE symbol=? AND m=371", (A,)) == 1           # 체결 수집은 그대로


def test_settings():
    for k, v in (("STOCKAPP_LIVE_BOOK_MAX", "31"), ("STOCKAPP_TOSS_EXT_INTERVAL_S", "10")):
        with pytest.raises(ValueError):
            load(env={k: v})
