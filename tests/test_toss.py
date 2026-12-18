"""토스 1분봉 수집(장중 채우기·과거 백필·체크포인트·한도·봉 해석·키움 우선) 시험. 외부 통신 없음."""

from __future__ import annotations

import urllib.parse
from datetime import datetime, timedelta
from typing import Any

import pytest

from stockp0.http import HttpResponse
from stockp0.secrets import REDACTOR, Secret

from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.toss import Candle, TossClient, TossCredentials, TossError, TossRateGate, parse_candle
from stockapp.live.tossfeed import TossFeed, split_candles
from stockapp.live.tossstore import TossStore, aggregate_5m
from stockapp.repo import Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import KST, day_open_ts

CID, CSEC = "toss-client-id-ABCDEF123", "toss-client-secret-XYZ987654"
DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
SYMS = ["005930", "000660", "035420", "086520"]
UNI = SYMS + ["069500"]   # 토스 대상: 보통주 + ETF(기본 toss_kinds)


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=KST).isoformat()


def price(sym: str, ts: int) -> int:
    return 10000 + int(sym[-3:]) + (ts // 60) % 97


class FakeToss:
    """최신순 200개 페이지, nextBefore=가장 오래된 봉 timestamp(그보다 이전만 다음에). timestamp 는 봉 끝 시각."""

    def __init__(self, now: list[float], days=DAYS, *, fail: dict[str, int] | None = None) -> None:
        self.now = now
        self.calls: list[dict[str, Any]] = []
        self.tokens = 0
        self.fail = dict(fail or {})
        self.series: dict[str, list[int]] = {}
        ends: list[int] = []
        for d in days:
            base = day_open_ts(d)
            ends += [base - 3600 + 60 * k for k in range(1, 51)]           # NXT 08:01~08:50 끝
            ends += [base + 60 * k for k in range(1, 381)]                  # 09:01~15:20 끝 (m=0..379)
            ends += [base + 391 * 60]                                       # 15:31 끝(마감 단일가)
            ends += [base + 400 * 60 + 60 * k for k in range(1, 261)]       # NXT 15:41~20:00 끝
        self.ends = sorted(ends)

    def request(self, method, url, headers, body, timeout_s):
        u = urllib.parse.urlparse(url)
        self.calls.append({"method": method, "path": u.path, "q": dict(urllib.parse.parse_qsl(u.query)), "headers": dict(headers)})
        if u.path == "/oauth2/token":
            assert method == "POST" and CID in body and CSEC in body
            self.tokens += 1
            return HttpResponse(200, {}, {"access_token": f"tok-{self.tokens}-SECRETVALUE", "token_type": "Bearer", "expires_in": 86400})
        assert u.path == "/api/v1/candles"
        q = dict(urllib.parse.parse_qsl(u.query))
        assert q["interval"] == "1m" and q["adjusted"] == "false"
        sym = q["symbol"]
        if self.fail.get(sym):
            self.fail[sym] -= 1
            return HttpResponse(503, {}, {"error": "x"})
        before = datetime.fromisoformat(q["before"]).timestamp() if q.get("before") else float("inf")
        cnt = int(q["count"])
        avail = [t for t in self.ends if t < before and t - 60 < self.now[0]]  # 아직 시작 안 한 봉은 없음(진행 중 봉은 포함)
        page = list(reversed(avail))[:cnt]
        cs = [{"timestamp": iso(t), "openPrice": str(price(sym, t)), "highPrice": str(price(sym, t) + 5),
               "lowPrice": str(price(sym, t) - 5), "closePrice": f"{price(sym, t)}.0", "volume": "10", "currency": "KRW"} for t in page]
        nb = iso(page[-1]) if page and len(avail) > cnt else None
        return HttpResponse(200, {"x-ratelimit-limit": "20", "x-ratelimit-remaining": "19", "x-ratelimit-reset": "1"},
                            {"result": {"candles": cs, "nextBefore": nb}})


def kst_ts(d: str, hhmm: str) -> float:
    return datetime.strptime(f"{d} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=KST).timestamp()


@pytest.fixture()
def env(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), toss_backfill_days=3, toss_workers=2, toss_rate_margin=1.0)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    HotStore(db).ensure_symbols([{"symbol": x, "name": x, "kind": "stock", "market": "KOSPI", "listed_date": "2026-12-18"} for x in SYMS]
                                + [{"symbol": "069500", "name": "ETF", "kind": "etf", "market": "KOSPI"}], "2026-12-18")
    yield s, db
    db.close()


def make_feed(s, db, now: list[float], **kw) -> tuple[TossFeed, FakeToss]:
    fake = FakeToss(now, **kw)
    gate = TossRateGate(margin=1.0, now=lambda: 0.0, sleep=lambda x: None)
    client = TossClient(TossCredentials(Secret(CID), Secret(CSEC)), fake, gate=gate, wall=lambda: now[0], sleep=lambda x: None)
    feed = TossFeed(s, db, client, store=TossStore(s.data_dir + "/toss.db"), holidays=set(), wall=lambda: now[0], sleep=lambda x: None,
                    disk_pct=lambda: 10.0)
    return feed, fake


# ---------------------------------------------------------------------------- 봉 해석
def test_split_end_label_keeps_end_time_and_session():
    d = "2026-12-17"
    b = day_open_ts(d)
    cs = [Candle(b + 60, 1, 2, 1, 2, 5), Candle(b + 391 * 60, 3, 3, 3, 3, 7), Candle(b - 1800, 4, 4, 4, 4, 1),
          Candle(b + 401 * 60 + 60, 5, 5, 5, 5, 1), Candle(b + 120, 1, 1, 1, 1, 0)]
    sp = split_candles(cs, label="end")
    rows = sorted(sp.rows[d])
    assert [(r[0], r[7]) for r in rows] == [(510, "nxt"), (541, "krx"), (931, "krx"), (942, "nxt")]   # 08:30, 09:01, 15:31(마감 단일가), 15:42
    assert rows[1][6] == 2 * 5                                    # 거래대금 추정 = 종가×거래량
    assert [r[0] for r in split_candles(cs, label="end", keep_ext=False).rows[d]] == [541, 931]
    sp2 = split_candles(cs, label="start")
    assert sorted(r[0] for r in sp2.rows[d])[1] == 542            # start 해석이면 09:01 표기 → 09:02 끝


def test_split_drops_in_progress_bar():
    d = "2026-12-18"
    b = day_open_ts(d)
    cs = [Candle(b + 600, 1, 1, 1, 1, 1), Candle(b + 660, 1, 1, 1, 1, 1)]   # 09:10 끝, 09:11 끝
    sp = split_candles(cs, label="end", now=b + 630)                         # 09:10:30 → 09:10~09:11 봉은 진행 중
    assert [r[0] for r in sp.rows[d]] == [550]


def test_aggregate_5m_boundaries_and_values():
    rows = [("A", t, 10 + t % 7, 20 + t % 5, 1 + t % 3, 11 + t % 4, 2, 22) for t in (541, 542, 545, 546, 930, 931, 941)]
    agg = aggregate_5m(rows)
    assert [(r[1], r[8], r[9]) for r in agg] == [(545, 3, "krx"), (550, 1, "krx"), (930, 1, "krx"), (935, 1, "krx"), (945, 1, "nxt")]
    a = agg[0]
    assert a[2] == rows[0][2] and a[5] == rows[2][5]              # 시가=첫 봉, 종가=마지막 봉
    assert a[3] == max(r[3] for r in rows[:3]) and a[4] == min(r[4] for r in rows[:3])
    assert a[6] == 6 and a[7] == 66                               # 거래량·거래대금 합


def test_parse_candle_decimal_strings():
    c = parse_candle({"timestamp": "2026-12-18T08:27:00.000+09:00", "openPrice": "178200.0", "highPrice": "178300",
                      "lowPrice": "178100", "closePrice": "178200", "volume": "1234"})
    assert c and c.o == 178200 and c.volume == 1234 and c.ts == int(kst_ts("2026-12-18", "08:27"))
    assert parse_candle({"timestamp": "bad"}) is None


# ---------------------------------------------------------------------------- 한도·토큰
def test_rate_gate_follows_headers_and_blocks_on_empty_bucket():
    t = [100.0]
    slept: list[float] = []

    def sleep(x):
        slept.append(x)
        t[0] += x

    g = TossRateGate(margin=1.5, now=lambda: t[0], sleep=sleep)
    g.observe({"X-RateLimit-Limit": "10"})
    assert g.interval == pytest.approx(0.15)
    g.acquire()
    g.acquire()
    assert slept and slept[-1] == pytest.approx(0.15)
    g.observe({"X-RateLimit-Limit": "10", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "2"})
    g.acquire()
    assert sum(slept) >= 2.0
    g.observe({"Retry-After": "5"})
    before = t[0]
    g.acquire()
    assert t[0] - before >= 5.0


def test_client_reissues_token_on_401_and_retries_5xx_and_redacts():
    now = [kst_ts("2026-12-18", "10:00")]
    fake = FakeToss(now, fail={"005930": 2})
    orig = fake.request
    state = {"n401": 1}

    def req(method, url, headers, body, timeout_s):
        if "candles" in url and state["n401"]:
            state["n401"] -= 1
            return HttpResponse(401, {}, {})
        return orig(method, url, headers, body, timeout_s)

    fake.request = req  # type: ignore[method-assign]
    c = TossClient(TossCredentials(Secret(CID), Secret(CSEC)), fake, gate=TossRateGate(now=lambda: 0.0, sleep=lambda x: None),
                   wall=lambda: now[0], sleep=lambda x: None, max_attempts=4)
    candles, nb = c.candles("005930")
    assert candles and nb
    assert fake.tokens == 2 and c.stats["retries"] == 2          # 401 → 한 번만 재발급, 503 두 번 재시도
    assert all(call["headers"].get("Authorization", "Bearer tok-none").startswith("Bearer tok-") for call in fake.calls)
    assert CSEC not in REDACTOR.text(f"x {CSEC} y") and "SECRETVALUE" not in REDACTOR.text("tok-1-SECRETVALUE")
    fake2 = FakeToss(now, fail={"005930": 9})
    c2 = TossClient(TossCredentials(Secret(CID), Secret(CSEC)), fake2, gate=TossRateGate(now=lambda: 0.0, sleep=lambda x: None),
                    wall=lambda: now[0], sleep=lambda x: None, max_attempts=2)
    with pytest.raises(TossError) as ei:
        c2.candles("005930")
    assert ei.value.code == "TOSS_UNAVAILABLE" and CSEC not in str(ei.value)
    with pytest.raises(TossError):
        TossClient(TossCredentials(Secret(""), Secret("")), fake)


# ---------------------------------------------------------------------------- 장중 채우기
def _main_untouched(db) -> None:
    """화면용 Hot DB 에는 토스가 아무것도 쓰지 않는다."""
    assert db.scalar("SELECT COUNT(*) FROM bars_1m") == 0
    assert db.scalar("SELECT COUNT(*) FROM prev_close") == 0
    assert db.scalar("SELECT COUNT(*) FROM meta WHERE k LIKE 'toss%'") == 0
    assert not db.scalar("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'toss%' OR name LIKE 'bars_1m_ext%'")


def test_fill_all_symbols_into_toss_store_only(env):
    s, db = env
    d = "2026-12-18"
    now = [kst_ts(d, "10:00") + 30]
    feed, fake = make_feed(s, db, now)
    r = feed.fill(d)
    assert r["symbols"] == 5 and r["errors"] == 0
    assert {c["q"]["symbol"] for c in fake.calls if c["path"].endswith("candles")} == set(SYMS) | {"069500"}   # ETF 포함(키움 실시간에서 뺀 ETF 를 토스가 채움)
    st = feed.store
    q = "SELECT COUNT(*) FROM toss_bars_1m WHERE date=? AND symbol='035420' AND session=?"
    assert st.scalar(q, (d, "krx")) == 60 and st.scalar(q, (d, "nxt")) == 50         # 09:01~10:00 끝, NXT 프리마켓 50
    assert st.scalar("SELECT MAX(t) FROM toss_bars_1m WHERE date=? AND symbol='035420'", (d,)) == 600   # 진행 중인 10:00~10:01 봉 제외
    assert st.scalar("SELECT MIN(avail) FROM toss_bars_1m") == int(now[0])
    _main_untouched(db)
    # 10분 뒤 다시: 새 분만 받는다(1페이지로 충분)
    now[0] += 600
    n_calls = len(fake.calls)
    r2 = feed.fill(d)
    assert r2["pages"] == 5 and len(fake.calls) - n_calls == 5
    assert st.scalar("SELECT MAX(t) FROM toss_bars_1m WHERE date=? AND symbol='035420'", (d,)) == 610
    assert st.scalar("SELECT COUNT(*) FROM toss_bars_1m WHERE date=? AND symbol='035420'", (d,)) == 120


# ---------------------------------------------------------------------------- 과거 백필
def test_backfill_checkpoint_resume_and_idempotent(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now)
    assert feed.target_days() == ["2026-12-15", "2026-12-16", "2026-12-17"]
    st = feed.store
    # 1) 종목당 2페이지만 받고 멈춤 → 커서 저장
    r1 = feed.backfill(max_pages=2)
    assert r1["symbols_left"] == 5 and r1["errors"] == 0
    state = {r["symbol"]: r for r in st.query("SELECT * FROM toss_state")}
    assert set(state) == set(UNI) and all(v["cursor"] for v in state.values()) and all(v["pages"] == 2 for v in state.values())
    # 2) 이어받기 → 직전 거래일(12-14) 마감 봉까지 보고 멈춤(그날 봉은 저장 안 함)
    r2 = feed.backfill()
    assert r2["symbols_left"] == 0 and r2["errors"] == 0
    for d in feed.target_days():
        assert st.scalar("SELECT COUNT(*) FROM toss_bars_1m WHERE date=? AND session='krx'", (d,)) == 5 * 381
        assert st.scalar("SELECT COUNT(*) FROM toss_bars_1m WHERE date=? AND session='nxt'", (d,)) == 5 * 310
    assert st.scalar("SELECT COUNT(*) FROM toss_bars_1m WHERE date='2026-12-14'") == 0
    b16 = day_open_ts("2026-12-16")
    assert st.scalar("SELECT c FROM toss_bars_1m WHERE symbol='000660' AND date='2026-12-16' AND t=931") == price("000660", b16 + 391 * 60)
    _main_untouched(db)
    # 3) 다시 돌려도 호출 없음(모두 완료)
    n = len(fake.calls)
    r3 = feed.backfill()
    assert r3["chains"] == 0 and len(fake.calls) == n
    # 분석용 읽기: 1분봉, 즉석 5분봉
    one = st.bars("005930", "2026-12-16")
    assert len(one) == 381 and one[0]["hhmm"] == "09:01" and one[-1]["hhmm"] == "15:31"
    five = st.bars("005930", "2026-12-16", interval="5m")
    assert five[0]["hhmm"] == "09:05" and five[-1]["hhmm"] == "15:35" and sum(x["volume"] for x in five) == sum(x["volume"] for x in one)


def test_backfill_pauses_on_disk(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now)
    feed._disk_pct = lambda: 85.0  # type: ignore[method-assign]
    r = feed.backfill()
    assert r["ok"] is False and r["paused"] == "disk" and not fake.calls
    feed._disk_pct = lambda: 10.0  # type: ignore[method-assign]
    assert feed.backfill(symbols=["005930"])["symbols_left"] == 4


def test_backfill_error_cools_down_and_resumes(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now, fail={"086520": 3})   # 3회 시도 모두 실패
    r = feed.backfill()
    assert r["errors"] == 1 and r["symbols_left"] == 1
    row = feed.store.query("SELECT * FROM toss_state WHERE symbol='086520'")[0]
    assert row["last_error"] and row["cool_until"] > now[0]
    assert feed.backfill()["chains"] == 0                     # 쿨다운 중에는 건너뜀
    now[0] += 3600
    r3 = feed.backfill()
    assert r3["symbols_left"] == 0
    assert feed.store.query("SELECT last_error FROM toss_state WHERE symbol='086520'")[0]["last_error"] is None


def test_repair_fills_missing_recent_day_once(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now)
    r = feed.repair(["2026-12-17"])
    assert r["errors"] == 0
    assert feed.store.scalar("SELECT COUNT(DISTINCT symbol) FROM toss_bars_1m WHERE date='2026-12-17'") == 5
    n = len(fake.calls)
    feed.repair(["2026-12-17"])
    assert len(fake.calls) == n


# ---------------------------------------------------------------------------- 5분봉 묶기
def test_compact_off_by_default_keeps_1m(env):
    """NAS가 원본이 된 뒤 기본: OVH에서 5분봉으로 묶지 않는다(오래된 1분봉은 archive-nas 가 NAS 대조 뒤 지움)."""
    s, db = env
    s.toss_keep_1m_days = 2
    now = [kst_ts("2026-12-18", "07:30")]
    feed, _ = make_feed(s, db, now)
    feed.backfill()
    days = feed.store.dates_1m()
    r = feed.compact()
    assert r["days"] == [] and "skipped" in r and feed.store.dates_1m() == days
    assert feed.store.scalar("SELECT COUNT(*) FROM toss_bars_5m") == 0


def test_compact_moves_old_days_to_5m_and_keeps_recent(env):
    s, db = env
    s.toss_keep_1m_days = 2
    s.toss_compact_5m = True   # 예전 방식(설정으로 켤 때만)
    now = [kst_ts("2026-12-18", "07:30")]
    feed, _ = make_feed(s, db, now)
    feed.backfill()
    st = feed.store
    before = {d: st.scalar("SELECT SUM(volume) FROM toss_bars_1m WHERE date=? AND symbol='005930'", (d,)) for d in st.dates_1m()}
    r = feed.compact()      # 12-18(금, 오늘) 기준 최근 2거래일 = 12-17·12-18 → 12-15·12-16 묶기
    assert r["keep_from"] == "2026-12-17" and [x["date"] for x in r["days"]] == ["2026-12-15", "2026-12-16"]
    assert st.dates_1m() == ["2026-12-17"]
    for d in ("2026-12-15", "2026-12-16"):
        assert st.scalar("SELECT SUM(volume) FROM toss_bars_5m WHERE date=? AND symbol='005930'", (d,)) == before[d]
        assert st.scalar("SELECT SUM(bars) FROM toss_bars_5m WHERE date=? AND symbol='005930'", (d,)) == 691
        assert st.scalar("SELECT COUNT(*) FROM toss_bars_5m WHERE date=? AND symbol='005930' AND session='krx'", (d,)) == 77   # 09:05~15:20(76) + 15:35
    five = st.bars("005930", "2026-12-15", "2026-12-17", interval="5m")
    assert {x["date"] for x in five} == {"2026-12-15", "2026-12-16", "2026-12-17"}       # 묶은 날 + 1분봉 날(즉석 묶기)
    assert st.bars("005930", "2026-12-15") == []                                          # 1분봉은 지워짐
    assert feed.compact()["days"] == []                                                   # 다시 돌려도 그대로
    _main_untouched(db)


def test_run_once_offhours_backfills_compacts_then_returns(env):
    s, db = env
    now = [kst_ts("2026-12-19", "10:00")]   # 토요일
    feed, _ = make_feed(s, db, now)
    r = feed.run(once=True)
    assert r.get("symbols_left") == 0
    v = feed.store.get_meta("toss_status")
    assert v and CSEC not in v and "SECRETVALUE" not in v
    assert feed.store.get_meta("compacted_on") == "2026-12-19"
    _main_untouched(db)


def test_settings_validation():
    with pytest.raises(ValueError):
        load(env={}, toss_bar_label="middle")
    with pytest.raises(ValueError):
        load(env={}, toss_workers=0)
    assert load(env={"STOCKAPP_TOSS_BACKFILL_DAYS": "10"}).toss_backfill_days == 10
    with pytest.raises(ValueError):
        load(env={}, toss_keep_1m_days=0)


def test_repo_day_cache_is_bounded(env, monkeypatch):
    from stockapp import repo as repo_mod

    s, db = env
    monkeypatch.setattr(repo_mod, "DAY_CACHE_SYMBOL_DAYS", 6)     # 종목×일 6 → 2종목 날짜 3일까지
    st = HotStore(db)
    for i, d in enumerate(DAYS):
        st.ensure_trading_day(d, DAYS[i - 1] if i else None)
        for sym in ("005930", "000660"):
            st.write_bars(sym, d, [(0, 1, 1, 1, 1, 1, 1)], src="kiwoom_rest", avail=0)
    r = Repo(db, origin="live")
    for d in DAYS:
        assert "005930" in r.day(d)
    assert list(r._day_cache) == DAYS[-3:]
    r.day(DAYS[-3])                                                  # 최근 사용 → 맨 뒤로
    r.day(DAYS[0])
    assert list(r._day_cache) == [DAYS[-1], DAYS[-3], DAYS[0]]
