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
from stockapp.repo import Repo
from stockapp.settings import Settings, load
from stockapp.timeutil import KST, day_open_ts

CID, CSEC = "toss-client-id-ABCDEF123", "toss-client-secret-XYZ987654"
DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
SYMS = ["005930", "000660", "035420", "086520"]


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
    feed = TossFeed(s, db, client, holidays=set(), wall=lambda: now[0], sleep=lambda x: None, disk_pct=lambda: 10.0)
    return feed, fake


# ---------------------------------------------------------------------------- 봉 해석
def test_split_end_label_maps_regular_closing_and_ext():
    d = "2026-12-17"
    b = day_open_ts(d)
    cs = [Candle(b + 60, 1, 2, 1, 2, 5), Candle(b + 391 * 60, 3, 3, 3, 3, 7), Candle(b - 1800, 4, 4, 4, 4, 1),
          Candle(b + 401 * 60 + 60, 5, 5, 5, 5, 1), Candle(b + 120, 1, 1, 1, 1, 0)]
    sp = split_candles(cs, label="end")
    assert [r[0] for r in sp.reg[d]] == [0, 389]          # 09:00 시작 → 0, 15:30 시작(마감 단일가) → 389
    assert sorted(r[0] for r in sp.ext[d]) == ["0829", "1541"]
    assert sp.last_close[d] == 3                           # 정규장 마지막 봉 종가
    sp2 = split_candles(cs, label="start")
    assert [r[0] for r in sp2.reg[d]] == [1]               # start 해석이면 09:01 표기 → m=1, 15:31 → 범위 밖(ext)


def test_split_drops_in_progress_bar():
    d = "2026-12-18"
    b = day_open_ts(d)
    cs = [Candle(b + 600, 1, 1, 1, 1, 1), Candle(b + 660, 1, 1, 1, 1, 1)]   # 09:10 끝, 09:11 끝
    sp = split_candles(cs, label="end", now=b + 630)                         # 09:10:30 → 09:10~09:11 봉은 진행 중
    assert [r[0] for r in sp.reg[d]] == [9]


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
def test_fill_skips_kiwoom_symbols_and_never_overwrites(env):
    s, db = env
    d = "2026-12-18"
    now = [kst_ts(d, "10:00") + 30]
    st = HotStore(db)
    st.ensure_trading_day(d, "2026-12-17")
    # 키움이 오늘 받은 종목(005930)은 건너뛰고, 000660 은 이미 있는 09:00 봉을 그대로 둔다
    st.write_bars("005930", d, [(m, 1, 1, 1, 1, 1, 1) for m in range(60)], src="kiwoom_ws", avail=int(now[0]))
    st.write_bars("000660", d, [(0, 7, 7, 7, 7, 7, 49)], src="toss_rest", avail=int(now[0]))   # 이전 채우기 봉
    feed, fake = make_feed(s, db, now)
    r = feed.fill(d)
    assert r["kiwoom_skipped"] == 1 and r["symbols"] == 3 and r["errors"] == 0
    assert {c["q"]["symbol"] for c in fake.calls if c["path"].endswith("candles")} == {"000660", "035420", "086520"}
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=? AND symbol='035420' AND src='toss_rest'", (d,)) == 60   # 09:00~09:59
    assert db.scalar("SELECT MAX(m) FROM bars_1m WHERE date=? AND symbol='035420'", (d,)) == 59                       # 진행 중인 10:00 봉 제외
    assert db.one("SELECT c, src FROM bars_1m WHERE date=? AND symbol='000660' AND m=0", (d,)) == {"c": 7, "src": "toss_rest"}
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE symbol='005930' AND src='toss_rest'") == 0
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE symbol='069500'") == 0                                         # ETF 제외
    assert db.scalar("SELECT COUNT(*) FROM bars_1m_ext WHERE date=? AND symbol='035420'", (d,)) == 50                 # NXT 프리마켓
    assert db.scalar("SELECT MIN(avail - ts) FROM bars_1m WHERE src='toss_rest'") >= 60
    # 10분 뒤 다시: 새 분만 받는다(1페이지로 충분)
    now[0] += 600
    n_calls = len(fake.calls)
    r2 = feed.fill(d)
    assert r2["pages"] == 3 and len(fake.calls) - n_calls == 3
    assert db.scalar("SELECT MAX(m) FROM bars_1m WHERE date=? AND symbol='035420'", (d,)) == 69
    # 이후 키움이 같은 분을 쓰면 키움 값이 남는다(키움은 덮어쓰기)
    st.write_bars("035420", d, [(5, 9, 9, 9, 9, 9, 81)], src="kiwoom_rest", avail=int(now[0]), overwrite=True)
    assert db.scalar("SELECT src FROM bars_1m WHERE date=? AND symbol='035420' AND m=5", (d,)) == "kiwoom_rest"


# ---------------------------------------------------------------------------- 과거 백필
def test_backfill_checkpoint_resume_prev_close_and_idempotent(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now)
    assert feed.target_days() == ["2026-12-15", "2026-12-16", "2026-12-17"]
    # 1) 종목당 2페이지만 받고 멈춤 → 커서 저장
    r1 = feed.backfill(max_pages=2)
    assert r1["symbols_left"] == 4 and r1["errors"] == 0
    st = {r["symbol"]: r for r in db.query("SELECT * FROM toss_state")}
    assert set(st) == set(SYMS) and all(v["cursor"] for v in st.values()) and all(v["pages"] == 2 for v in st.values())
    # 2) 이어받기 → 직전 거래일(12-14) 마감 봉까지 보고 멈춤
    r2 = feed.backfill()
    assert r2["symbols_left"] == 0 and r2["errors"] == 0
    for d in feed.target_days():
        assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=? AND src='toss_rest'", (d,)) == 4 * 381
        assert db.scalar("SELECT COUNT(*) FROM prev_close WHERE date=?", (d,)) == 4
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date='2026-12-14'") == 0     # 기준일은 전일종가만
    b14 = day_open_ts("2026-12-14")
    assert db.scalar("SELECT close FROM prev_close WHERE symbol='005930' AND date='2026-12-15'") == price("005930", b14 + 391 * 60)
    b16 = day_open_ts("2026-12-16")
    assert db.scalar("SELECT close FROM prev_close WHERE symbol='000660' AND date='2026-12-17'") == price("000660", b16 + 391 * 60)
    assert db.scalar("SELECT COUNT(*) FROM trading_days WHERE date IN ('2026-12-15','2026-12-16','2026-12-17')") == 3
    assert db.scalar("SELECT listed_date FROM symbols WHERE symbol='005930'") == "2026-12-15"      # 상장일 보정
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE m=389 AND date='2026-12-16'") == 4        # 마감 단일가 봉
    assert db.scalar("SELECT COUNT(*) FROM bars_1m_ext WHERE date='2026-12-16'") == 4 * 310
    # 3) 다시 돌려도 호출 없음(모두 완료)
    n = len(fake.calls)
    r3 = feed.backfill()
    assert r3["chains"] == 0 and len(fake.calls) == n


def test_backfill_keeps_kiwoom_rows_and_pauses_on_disk(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    st = HotStore(db)
    st.ensure_trading_day("2026-12-16", "2026-12-15")
    st.write_bars("005930", "2026-12-16", [(0, 1, 1, 1, 1, 1, 1)], src="kiwoom_rest:backfill", avail=0)
    db.upsert("prev_close", ["symbol", "date", "close"], ["symbol", "date"], [("005930", "2026-12-16", 4242)])
    feed, _ = make_feed(s, db, now)
    feed._disk_pct = lambda: 85.0  # type: ignore[method-assign]
    r = feed.backfill()
    assert r["ok"] is False and r["paused"] == "disk"
    feed._disk_pct = lambda: 10.0  # type: ignore[method-assign]
    feed.backfill(symbols=["005930"])
    assert db.one("SELECT c, src FROM bars_1m WHERE symbol='005930' AND date='2026-12-16' AND m=0") == {"c": 1, "src": "kiwoom_rest:backfill"}
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE symbol='005930' AND date='2026-12-16'") == 381
    assert db.scalar("SELECT close FROM prev_close WHERE symbol='005930' AND date='2026-12-16'") == 4242   # 기존 전일종가 유지


def test_backfill_error_cools_down_and_resumes(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now, fail={"086520": 3})   # 3회 시도 모두 실패
    r = feed.backfill()
    assert r["errors"] == 1 and r["symbols_left"] == 1
    row = db.one("SELECT * FROM toss_state WHERE symbol='086520'")
    assert row["last_error"] and row["cool_until"] > now[0]
    assert feed.backfill()["chains"] == 0                     # 쿨다운 중에는 건너뜀
    now[0] += 3600
    r3 = feed.backfill()
    assert r3["symbols_left"] == 0
    assert db.one("SELECT last_error FROM toss_state WHERE symbol='086520'")["last_error"] is None


def test_repair_fills_missing_recent_day_once(env):
    s, db = env
    now = [kst_ts("2026-12-18", "07:30")]
    feed, fake = make_feed(s, db, now)
    r = feed.repair(["2026-12-17"])
    assert r["errors"] == 0
    assert db.scalar("SELECT COUNT(DISTINCT symbol) FROM bars_1m WHERE date='2026-12-17'") == 4
    n = len(fake.calls)
    feed.repair(["2026-12-17"])
    assert len(fake.calls) == n


def test_run_once_offhours_backfills_then_returns(env):
    s, db = env
    now = [kst_ts("2026-12-19", "10:00")]   # 토요일
    feed, _ = make_feed(s, db, now)
    r = feed.run(once=True)
    assert r.get("symbols_left") == 0
    st = db.scalar("SELECT v FROM meta WHERE k='toss_status'")
    assert st and CSEC not in st and "SECRETVALUE" not in st


def test_settings_validation():
    with pytest.raises(ValueError):
        load(env={}, toss_bar_label="middle")
    with pytest.raises(ValueError):
        load(env={}, toss_workers=0)
    assert load(env={"STOCKAPP_TOSS_BACKFILL_DAYS": "10"}).toss_backfill_days == 10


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
