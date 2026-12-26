"""토스 3년 과거 자료(NAS) 시험: 시험 호출·일봉·지수·1분봉 구간 받기→NAS 적재→대조→임시 파일 삭제, 쉬는 시간, 추세 재계산. 외부 통신 없음."""

from __future__ import annotations

import sqlite3
import urllib.parse
from datetime import date as Date, datetime, timedelta
from typing import Any

import pytest

from stockp0.http import HttpResponse
from stockp0.secrets import Secret

from stockapp import trendhist
from stockapp.archive import NasStore, check_mysql56, month_starts, next_month
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.toss import TossClient, TossCredentials, TossRateGate, before_cursor, parse_index_candle
from stockapp.live.tossdeep import DeepBackfill
from stockapp.live.tossfeed import TossFeed
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings
from stockapp.timeutil import KST, day_open_ts

CID, CSEC = "toss-client-id-ABCDEF123", "toss-client-secret-XYZ987654"
SYMS = ["005930", "000660", "035420", "086520"]
LISTED = {"086520": "2026-12-07"}       # 늦게 상장한 종목: 그 전 구간에는 자료 없음


def weekdays(a: str, b: str) -> list[str]:
    out, d = [], Date.fromisoformat(a)
    while d <= Date.fromisoformat(b):
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


DAYS = weekdays("2026-11-02", "2026-12-18")
FLOOR = "2026-11-23"


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=KST).isoformat()


def price(sym: str, ts: int) -> int:
    return 10000 + int(sym[-3:]) + (ts // 60) % 97


def ends_of(d: str) -> list[int]:
    base = day_open_ts(d)
    return ([base - 3600 + 60 * k for k in range(1, 51)] + [base + 60 * k for k in range(1, 381)] + [base + 391 * 60]
            + [base + 400 * 60 + 60 * k for k in range(1, 261)])


class FakeToss:
    """종목 1분봉·일봉, 지수 1분봉. 최신순, nextBefore = 가장 오래된 봉 timestamp."""

    def __init__(self, now: list[float], *, reject_before: bool = False, reject: set[str] | None = None) -> None:
        self.now = now
        self.reject_before = reject_before
        self.reject = reject or set()
        self.calls: list[dict[str, Any]] = []
        self.tokens = 0
        self.ends = {s: sorted(t for d in DAYS if d >= LISTED.get(s, "") for t in ends_of(d)) for s in SYMS}
        self.daily = {s: [(day_open_ts(d) - 9 * 3600, d) for d in DAYS if d >= LISTED.get(s, "")] for s in SYMS}
        self.index = sorted(day_open_ts(d) + 60 * k for d in DAYS for k in range(1, 392))

    def _page(self, ts_list: list[int], q: dict[str, str], make) -> HttpResponse:
        before = datetime.fromisoformat(q["before"]).timestamp() if q.get("before") else float("inf")
        cnt = int(q["count"])
        avail = [t for t in ts_list if t < before and t - 60 < self.now[0]]
        page = list(reversed(avail))[:cnt]
        nb = iso(page[-1]) if page and len(avail) > cnt else None
        return HttpResponse(200, {"x-ratelimit-limit": "20", "x-ratelimit-remaining": "19", "x-ratelimit-reset": "1"},
                            {"result": {"candles": [make(t) for t in page], "nextBefore": nb}})

    def request(self, method, url, headers, body, timeout_s):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        self.calls.append({"path": u.path, "q": q})
        if u.path == "/oauth2/token":
            self.tokens += 1
            return HttpResponse(200, {}, {"access_token": f"tok-{self.tokens}", "token_type": "Bearer", "expires_in": 86400})
        if self.reject_before and q.get("before"):
            return HttpResponse(400, {}, {"error": "bad before"})
        if u.path.startswith("/api/v1/market-indicators/"):
            return self._page(self.index, q, lambda t: {"timestamp": iso(t), "openPrice": "2650.25", "highPrice": "2651.5",
                                                        "lowPrice": "2649.75", "closePrice": f"{2650 + (t // 60) % 7}.5", "volume": "1000"})
        assert u.path == "/api/v1/candles"
        sym = q["symbol"]
        if sym in self.reject:
            return HttpResponse(404, {}, {"error": "not found"})
        if q["interval"] == "1d":
            days = {ts: d for ts, d in self.daily[sym]}
            # 종가 = 그날 15:31 끝 봉 종가(1분봉과 같게)
            return self._page(sorted(days), q, lambda t: {"timestamp": iso(t), "openPrice": "100", "highPrice": "200", "lowPrice": "50",
                                                         "closePrice": str(price(sym, day_open_ts(days[t]) + 391 * 60)), "volume": "5"})
        return self._page(self.ends[sym], q, lambda t: {"timestamp": iso(t), "openPrice": str(price(sym, t)), "highPrice": str(price(sym, t) + 5),
                                                        "lowPrice": str(price(sym, t) - 5), "closePrice": f"{price(sym, t)}.0", "volume": "10"})


def kst_ts(d: str, hhmm: str) -> float:
    return datetime.strptime(f"{d} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=KST).timestamp()


@pytest.fixture()
def env(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), toss_backfill_days=3, toss_workers=2, toss_rate_margin=1.0,
                 toss_deep_chunk_days=6, toss_deep_trend=False)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    HotStore(db).ensure_symbols([{"symbol": x, "name": x, "kind": "stock", "market": "KOSPI", "listed_date": "2026-12-18"} for x in SYMS],
                                "2026-12-18")
    nas_path = str(tmp_path / "nas.db")

    def nas_factory():
        return NasStore(sqlite3.connect(nas_path, check_same_thread=False), "sqlite")

    yield s, db, nas_factory
    db.close()


def make(s, db, nas_factory, now, **kw):
    fake = FakeToss(now, **kw)
    gate = TossRateGate(margin=1.0, now=lambda: 0.0, sleep=lambda x: None)
    client = TossClient(TossCredentials(Secret(CID), Secret(CSEC)), fake, gate=gate, wall=lambda: now[0], sleep=lambda x: None)
    feed = TossFeed(s, db, client, store=TossStore(s.data_dir + "/toss.db"), holidays=set(), wall=lambda: now[0], sleep=lambda x: None,
                    disk_pct=lambda: 10.0)
    deep = DeepBackfill(feed, nas_factory=nas_factory)
    deep.set_meta("deep_plan", {"floor": FLOOR})  # 시험: 3년 대신 짧은 기간
    return feed, deep, fake


def run_until(deep, now, phase: str, n: int = 60) -> list[dict]:
    out = []
    for _ in range(n):
        out.append(deep.step(deadline=now[0] + 3600))
        if deep._arch is not None:
            deep._arch.join(30)
        if deep.meta("deep_phase") == phase:
            break
    return out


def test_deep_full_pipeline_to_nas(env):
    s, db, nas_factory = env
    now = [kst_ts("2026-12-19", "10:00")]          # 토요일(휴장) 오전: 쉬는 시간 아님
    feed, deep, fake = make(s, db, nas_factory, now)
    assert feed.backfill()["symbols_left"] == 0      # 최근 30일 창(여기서는 3일: 12-16~18)은 toss.db
    steps = run_until(deep, now, "done")
    assert deep.meta("deep_phase") == "done", steps[-3:]
    probe = deep.meta("deep_probe")
    assert probe["cursor_ok"] and probe["floor_ok"] and probe["index_ok"] and probe["daily_shift"] == 0
    nas = nas_factory()
    nas.migrate()
    deep_days = [d for d in DAYS if FLOOR <= d < "2026-12-16"]
    # 1분봉: 구간 날짜만 NAS 로, 종목별 691봉(프리 50 + 정규 381 + 애프터 260), 늦게 상장한 종목은 상장 뒤만
    per = {(str(d), s_): n for d, s_, n in nas.query("SELECT date, symbol, COUNT(*) FROM toss_bars_1m GROUP BY date, symbol")}
    for d in deep_days:
        for s_ in SYMS:
            assert per.get((d, s_), 0) == (0 if d < LISTED.get(s_, "") else 691), (d, s_)
    assert not [k for k in per if k[0] >= "2026-12-16" or k[0] < FLOOR]    # 창(toss.db)과 기간 밖은 3년 백필이 보내지 않음
    # 임시 파일은 대조 일치 뒤 비워짐, 늦게 상장한 종목은 더 과거를 다시 묻지 않음
    assert deep.store.scalar("SELECT COUNT(*) FROM toss_bars_1m") == 0
    assert deep.store.scalar("SELECT exhausted FROM deep_state WHERE symbol='086520'") == 1
    assert {r[0] for r in deep.store.rows("SELECT phase FROM deep_chunks")} == {"archived"}
    assert deep.store.scalar("SELECT COUNT(*) FROM deep_chunks") == 3     # 15일 / 6일씩
    log = {(str(d), t): st for d, t, st in nas.query("SELECT date, tbl, status FROM archive_table_log")}
    assert all(log[(d, "toss_bars_1m")] == "verified" for d in deep_days)
    # 일봉: 전일 종가 = 바로 앞 거래일 종가(기간 첫날도 앞날 종가로)
    rows = nas.query("SELECT date, c, prev_c FROM toss_bars_1d WHERE symbol='005930' ORDER BY date")
    assert str(rows[0][0]) == FLOOR and rows[-1][0] == "2026-12-18"
    assert rows[0][2] == price("005930", day_open_ts("2026-11-20") + 391 * 60)
    assert all(rows[k][2] == rows[k - 1][1] for k in range(1, len(rows)))
    assert nas.query("SELECT MIN(date) FROM toss_bars_1d WHERE symbol='086520'")[0][0] == "2026-12-07"
    # 지수 1분봉·거래일 달력
    assert nas.query("SELECT COUNT(DISTINCT date), MIN(date), MAX(date) FROM toss_index_1m WHERE code='KOSDAQ'")[0] == \
        (len([d for d in DAYS if d >= FLOOR]), FLOOR, "2026-12-18")
    td = [r[0] for r in nas.query("SELECT date FROM trading_days ORDER BY date")]
    assert td == [d for d in DAYS if d >= FLOOR]
    # 하루 한 번 새 날 이어 붙이기: 다음 날 다시 돌려도 중복 없이 그대로
    before = nas.query("SELECT COUNT(*) FROM toss_bars_1d")[0][0]
    now[0] = kst_ts("2026-12-20", "10:00")
    deep.step(deadline=now[0] + 3600)
    assert nas.query("SELECT COUNT(*) FROM toss_bars_1d")[0][0] == before
    assert deep.meta("deep_sync_on") == "2026-12-20"


def test_run_loop_starts_deep_when_only_rejected_symbols_left(env):
    """30일 백필에 토스가 늘 거절하는 종목 하나만 남아도(쉬는 중) 3년 백필은 돈다."""
    s, db, nas_factory = env
    now = [kst_ts("2026-12-19", "10:00")]
    feed, deep, fake = make(s, db, nas_factory, now, reject={"000660"})
    calls: list[float] = []
    stop = {"v": False}

    class Stub:
        last: dict = {}

        def step(self, deadline):
            calls.append(deadline)
            stop["v"] = True
            return {"idle": True}

    feed.deep = Stub()
    feed._stop = lambda: stop["v"]
    feed.run()
    assert calls, "3년 백필이 불리지 않음"
    assert feed.last_backfill["symbols_left"] == 1


def test_probe_failure_blocks_without_writes(env):
    s, db, nas_factory = env
    now = [kst_ts("2026-12-19", "10:00")]
    feed, deep, fake = make(s, db, nas_factory, now, reject_before=True)
    r = deep.step(deadline=now[0] + 600)
    assert r["idle"] and "커서" in r["blocked"]
    assert deep.meta("deep_phase") is None
    assert not [c for c in fake.calls if c["q"].get("interval") == "1d" and c["q"].get("before")]


def test_quiet_hours(env):
    s, db, nas_factory = env
    now = [0.0]
    feed, deep, _ = make(s, db, nas_factory, now)
    for when, ok in [("2026-12-18 10:00", False), ("2026-12-18 07:59", True), ("2026-12-18 16:59", False), ("2026-12-18 17:00", True),
                     ("2026-12-19 16:00", False), ("2026-12-19 15:49", True), ("2026-12-19 16:40", True)]:
        d, hm = when.split()
        now[0] = kst_ts(d, hm)
        assert deep.allowed() is ok, when
    now[0] = kst_ts("2026-12-18", "10:00")
    r = deep.step(deadline=now[0] + 600)
    assert r["idle"] and r["skip"] == "쉬는 시간"


def test_deep_off_or_no_nas(env, monkeypatch):
    s, db, nas_factory = env
    now = [kst_ts("2026-12-19", "10:00")]
    feed, deep, _ = make(s, db, nas_factory, now)
    s.toss_deep_years = 0
    assert deep.step(deadline=now[0] + 60)["skip"] == "off"
    s.toss_deep_years = 3
    for k in ("NAS_STOCK_DB_HOST", "NAS_STOCK_DB_USER", "NAS_STOCK_DB_PASSWORD", "NAS_STOCK_DB_NAME"):
        monkeypatch.delenv(k, raising=False)
    assert DeepBackfill(feed).enabled() is False  # 기본 NAS 연결인데 접속 정보가 없으면 끔


def test_cursor_and_index_parse_and_months():
    assert before_cursor(kst_ts("2026-11-05", "15:14")) == "2026-11-05T15:14:00.000+09:00"
    c = parse_index_candle({"timestamp": "2026-12-18T09:01:00+09:00", "openPrice": "2650.25", "highPrice": "2651",
                            "lowPrice": "2649.5", "closePrice": "2650.75", "volume": "12"})
    assert c is not None and c.c == 2650.75 and c.volume == 12
    assert next_month("2026-12-01") == "2027-01-01" and month_starts("2026-11-15", "2027-02-03") == \
        ["2026-11-01", "2026-12-01", "2027-01-01", "2027-02-01"]
    from stockapp import archive
    sql = open(archive.os.path.join(archive.MIG_DIR, "003_deep_history.sql"), encoding="utf-8").read()
    assert check_mysql56(sql) == []


# ---------------------------------------------------------------------------- 추세 재계산
def _trend_fixture(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "hot.db"))
    Repo(db, origin="live").init_live()
    syms = [f"{k:06d}" for k in range(1, 8)]
    HotStore(db).ensure_symbols([{"symbol": x, "name": x, "kind": "stock", "market": "KOSPI", "listed_date": "2026-01-02"} for x in syms],
                                "2026-12-18")
    with db.tx():
        db.execute("INSERT INTO themes (theme_id, name) VALUES ('T1', '테마')")
        for x in syms[:6]:
            db.execute("INSERT INTO theme_membership (theme_id, symbol, valid_from, valid_to, known_at) VALUES ('T1', ?, '2026-12-18', NULL, 0)", (x,))
    days = weekdays("2026-11-16", "2026-12-18")
    st = TossStore(str(tmp_path / "toss.db"))
    for di, d in enumerate(days):
        rows = []
        for k, x in enumerate(syms):
            for t in range(541, 932):
                p = 10000 + 10 * k + (t - 541) * (1 if k % 2 == 0 else -1) // 3 + di
                rows.append((d, x, t, p, p + 2, p - 2, p, 5000, p * 5000, "krx", 0))
        st.write_1m(rows)
    st.close()
    return db, days, str(tmp_path / "toss.db")


def test_trend_replay_matches_live_rules_and_nas_roundtrip(tmp_path):
    db, days, path = _trend_fixture(tmp_path)
    kinds, mem = trendhist.members(db)
    mk, tr, sm = trendhist.replay_day(path, days[-1], kinds, mem, step=1)
    assert sm["ref_days"] == 20 and len(mk) == 391 and sm["symbols"] == 7
    assert mk[0][3] == "알 수 없음"                      # 09:01: 30분 상승률 없음
    late = {r[1]: r for r in mk}
    m = late[max(late)]
    assert m[8] == 7 and m[4] == round(4 / 7, 3)          # 유동성 통과 7종목, 30분 상승 4종목(짝수 번째)
    assert {r[2] for r in tr} == {"T1"} and all(r[9] == 1 for r in tr)
    nas = NasStore(sqlite3.connect(str(tmp_path / "nas.db"), check_same_thread=False), "sqlite")
    nas.migrate()
    trendhist.write_day(nas, mk, tr)
    trendhist.write_day(nas, mk, tr)                     # 다시 써도 그대로
    assert nas.query("SELECT COUNT(*), MIN(params) FROM trend_market_hist")[0] == (391, "lag0-step1-mem_now")
    # NAS 에서 굴려 가며 계산해도 같은 결과
    cols = ", ".join(trendhist.BARS_COLS)
    src = sqlite3.connect(path)
    nas.upsert("toss_bars_1m", trendhist.BARS_COLS, ["date", "symbol", "t"], src.execute(f"SELECT {cols} FROM toss_bars_1m").fetchall())
    nas.commit()
    r = trendhist.run_from_nas(nas, db, days, [days[-1]], str(tmp_path / "work.db"), step=5)
    assert r["days"][0]["ref_days"] == 20
    mk5, _tr5, _ = trendhist.replay_day(path, days[-1], kinds, mem, step=5)
    got = nas.query("SELECT at, state, up30, n_liquid FROM trend_market_hist WHERE date=%s ORDER BY at", (days[-1],))
    assert [tuple(x) for x in got] == [(x[1], x[2], x[4], x[8]) for x in mk5]
    assert len(sqlite3.connect(str(tmp_path / "work.db")).execute("SELECT DISTINCT date FROM toss_bars_1m").fetchall()) == 21


def test_index_sync_runs_before_daily_and_marks_only_complete():
    """지수 이어 받기가 먼저다. 끝까지 못 받은 날은 표시하지 않고 다음에 다시 받으며, 지수가 막혀도 일봉은 받는다."""
    from types import SimpleNamespace

    from stockapp.live.tossdeep import DeepBackfill

    b, meta, calls = DeepBackfill.__new__(DeepBackfill), {"deep_probe": {"index_ok": True}}, []
    b.feed = SimpleNamespace(wall=lambda: 1_798_250_000.0, _err=calls.append)
    b.meta, b.set_meta = meta.get, meta.__setitem__
    out = [{"synced": False}, {"synced": True}]
    b.index = lambda dl, sync: calls.append("index") or out.pop(0)
    b.daily = lambda dl, sync: calls.append("daily")
    b._calendar_to_nas = lambda: None
    b._sync_daily_once(0)
    assert calls == ["index", "daily"] and "deep_index_sync_on" not in meta
    b._sync_daily_once(0)
    assert calls == ["index", "daily", "index"] and meta["deep_index_sync_on"] == meta["deep_sync_on"]
    b._sync_daily_once(0)
    assert len(calls) == 3
