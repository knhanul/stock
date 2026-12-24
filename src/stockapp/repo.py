"""데이터 접근과 '당시 알 수 있었던 정보' 규칙(PIT).

- 모든 화면·계산은 Ctx(date, as_of, feed)를 받는다. 분봉은 avail ≤ as_of 인 것만 보인다.
- 실시간(합성 피드)과 재생은 같은 함수를 쓰고 시계(as_of)와 피드 상태만 다르다.
- 피드 장면(지연·끊김·빈 데이터)은 실시간 날짜에만 적용한다. 원천 자료를 바꾸지 않고 이용 가능 시각만 바꾼다.
- origin=live(실시세)이면 오늘(KST) 분봉은 수집 워커가 계속 채우므로 짧은 주기(live_ttl_s)로 캐시를 새로 읽는다.
  실시세에는 체결이 없는 분(무체결)·동시호가 구간(15:20~15:30)이 정상적으로 비어 있으므로 빈 분은 건너뛴다.
"""

from __future__ import annotations

import os

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from . import ORIGIN
from .db import Database
from .synth import DATA_VERSION, THEMES, generate
from .timeutil import MINUTES, day_open_ts, kst, today_kst

LIVE_ORIGIN = "live"
LIVE_DATA_VERSION = "live-v1"
DAY_CACHE_SYMBOL_DAYS = int(os.environ.get("STOCKAPP_DAY_CACHE_SYMBOL_DAYS", "9000"))  # 메모리에 둘 분봉 종목×일 상한(전 종목 약 3일)
CLOSING_AUCTION_M = 380  # 15:20 — 실시세는 15:20~15:30 사이 체결이 없고 15:30 단일가 체결만 m=389 에 들어간다


@dataclass(frozen=True)
class Feed:
    """피드 장면. normal | delayed | disconnected | empty"""
    scenario: str = "normal"
    delay_s: int = 0
    disconnect_ts: int | None = None

    def key(self) -> str:
        return f"{self.scenario}:{self.delay_s}:{self.disconnect_ts}"


@dataclass(frozen=True)
class Ctx:
    date: str
    as_of: int
    feed: Feed = field(default_factory=Feed)
    mode: str = "fixed"   # live | replay | fixed
    scope: str = "full"   # full | top:N

    def key(self) -> str:
        return f"{self.date}|{self.as_of}|{self.feed.key()}|{self.scope}"


@dataclass
class DayBars:
    """한 종목 하루 분봉. 길이 390, 없는 분은 None."""
    o: list
    h: list
    l: list
    c: list
    v: list
    val: list
    avail: list


class Repo:
    def __init__(self, db: Database, *, live_date: str = "2026-12-17", bar_latency_s: int = 2, seed: int = 20261217,
                 origin: str = ORIGIN, live_ttl_s: float = 5.0, today=today_kst) -> None:
        self.db = db
        self.origin = origin
        self._live_date = live_date
        self._today = today
        self.live_ttl_s = live_ttl_s
        self._refreshed = time.monotonic()
        self.bar_latency_s = bar_latency_s
        self.seed = seed
        self._day_cache: dict[str, dict[str, DayBars]] = {}
        self._lock = threading.RLock()
        self.data_version = DATA_VERSION
        self.quote_hint = None  # 실시세: (ctx, symbol) → 토스 현재가 {price_ts, change_pct} | None. 분봉이 늦은 종목을 '무체결'로 오판하지 않게
        self._meta_cache: dict[str, Any] = {}
        self._cut_cache: dict[tuple, int] = {}
        # 자료가 바뀔 때마다 1씩 오르는 세대 번호. 화면 계산 결과 캐시(스냅샷·테마 상태·발굴 이력)의 열쇠에 넣는다.
        self.generation = 0
        self._stamp: tuple | None = None
        self.watch_carry = True  # 관찰을 다음 거래일에도 이어서 볼지(watchlist.py, 설정 watch_carry)
        self.past: Any = None  # 실시세: 로컬 보관 기간 밖의 날을 NAS 에서 읽는 창구(pastdays.PastDays). 없으면 로컬만

    @property
    def is_live(self) -> bool:
        return self.origin == LIVE_ORIGIN

    @property
    def data_level(self) -> str:
        """보유 자료 수준. 실시세 DB 는 키움 실시간 체결의 매수·매도 구분 1분 집계(trade_side_1m)를 가진다 → 'trade'.
        합성 자료는 1분봉만('minute'). 날짜·종목별로 실제 자료가 있는지는 trade_side(d) 로 따로 본다."""
        return "trade" if self.is_live else "minute"

    @property
    def live_date(self) -> str:
        """실시간 기준 날짜. 합성은 설정값, 실시세는 오늘(KST)이 거래일이면 오늘, 아니면 가장 최근 거래일."""
        if not self.is_live:
            return self._live_date
        v = self._meta_cache.get("live_date")
        if v is None:
            t = self._today()
            ds = [d for d in self.days() if d <= t]
            v = self._meta_cache["live_date"] = t if (t in ds or not ds) else ds[-1]
        return v

    @live_date.setter
    def live_date(self, v: str) -> None:
        self._live_date = v

    # ------------------------------------------------------------ 초기화
    def is_initialized(self) -> bool:
        try:
            return self.db.scalar("SELECT v FROM meta WHERE k='origin'") == self.origin
        except Exception:  # noqa: BLE001
            return False

    def stored_origin(self) -> str | None:
        try:
            return self.db.scalar("SELECT v FROM meta WHERE k='origin'")
        except Exception:  # noqa: BLE001
            return None

    def init_live(self) -> dict[str, Any]:
        """실시세 DB 준비: 마이그레이션 후 빈 DB면 출처를 live 로 표시한다. 합성 DB를 실시세로 바꾸지 않는다(폴더를 분리)."""
        self.db.migrate()
        cur = self.stored_origin()
        if cur is None:
            n = self.db.scalar("SELECT COUNT(*) FROM bars_1m") or 0
            if n:
                raise RuntimeError("출처 표시가 없는데 분봉이 있는 DB는 실시세로 쓰지 않음")
            self.db.upsert("meta", ["k", "v"], ["k"], [("origin", LIVE_ORIGIN), ("data_version", LIVE_DATA_VERSION),
                                                      ("created_at", str(int(time.time())))])
            cur = LIVE_ORIGIN
        if cur != LIVE_ORIGIN:
            raise RuntimeError(f"출처가 '{cur}'인 DB는 실시세(live) 모드로 열지 않음. 다른 STOCKAPP_DATA_DIR(또는 DB)을 쓰세요")
        self.data_version = self.db.scalar("SELECT v FROM meta WHERE k='data_version'") or LIVE_DATA_VERSION
        self.invalidate()
        return {"status": "실시세 DB 준비", "origin": LIVE_ORIGIN, "data_version": self.data_version}

    def _data_stamp(self) -> tuple:
        """오늘 자료가 바뀌었는지 가늠하는 값(인덱스를 타는 가벼운 집계 몇 개). 같으면 캐시를 그대로 쓴다."""
        t = self._today()
        q = self.db.rows
        return (t,
                q("SELECT COUNT(*), MAX(avail) FROM bars_1m WHERE date=?", (t,))[0],
                q("SELECT COUNT(*), MAX(avail) FROM index_1m WHERE date=?", (t,))[0],
                q("SELECT COUNT(*) FROM prev_close WHERE date=?", (t,))[0],
                q("SELECT COUNT(*) FROM feed_gaps WHERE date=?", (t,))[0],
                q("SELECT COUNT(*), MAX(date) FROM trading_days")[0],
                q("SELECT COUNT(*), MAX(listed_date), COUNT(delisted_date) FROM symbols")[0],
                q("SELECT COUNT(*), MAX(known_at), COUNT(valid_to) FROM theme_membership")[0],
                q("SELECT COUNT(*) FROM themes")[0],
                q("SELECT COUNT(*), MAX(avail) FROM trade_side_1m WHERE date=?", (t,))[0])

    def _drop_derived(self, date: str | None) -> None:
        """분봉에서 계산한 결과 캐시를 버린다(date=None 이면 전부). 지표 엔진도 다시 만들게 한다(오래된 계산값 재사용 방지)."""
        eng = self.__dict__.get("_engines")
        if eng is not None:
            if date is None:
                eng.clear()
            else:
                eng.pop(date, None)
        for k in ("_ts_cache", "_disc_cache", "_snap_cache"):
            c = self.__dict__.get(k)
            if c is not None:
                c.clear()
        self.generation += 1

    def calc_key(self, ctx: Ctx, i: int) -> str:
        """계산 결과 캐시 키. 실시세 'live' 요청은 as_of가 매초 바뀌므로 (날짜, 기준 분, 관측 범위, 자료 세대)로 묶는다
        — 같은 세대 안에서는 새 분봉이 없으므로 같은 분의 결과가 같다. 그 밖(합성·시각 고정·재생·피드 장면)은 ctx 전체로 구분한다."""
        if self.is_live and ctx.mode == "live" and ctx.feed.scenario == "normal":
            return f"L|{ctx.date}|{i}|{ctx.scope}|g{self.generation}"
        return f"{ctx.key()}|{ctx.mode}|g{self.generation}"

    def maybe_refresh(self) -> None:
        """실시세: live_ttl_s 마다 오늘 자료가 바뀌었는지 보고, 바뀌었을 때만 오늘 분봉·기준정보·계산 캐시를 새로 읽는다
        (수집 워커가 다른 프로세스에서 쓰므로)."""
        if not self.is_live or time.monotonic() - self._refreshed < self.live_ttl_s:
            return
        with self._lock:
            self._refreshed = time.monotonic()
            stamp = self._data_stamp()
            if stamp == self._stamp:
                return
            self._stamp = stamp
            self._day_cache.pop(self._today(), None)
            self._meta_cache.clear()
            self._cut_cache.clear()
            self._drop_derived(self._today())

    def init_synthetic(self, *, force: bool = False) -> dict[str, Any]:
        self.db.migrate()
        if self.is_initialized() and not force:
            self.data_version = self.db.scalar("SELECT v FROM meta WHERE k='data_version'")
            return {"status": "이미 초기화됨", "data_version": self.data_version}
        t0 = time.perf_counter()
        uni, days, bars, pcs, idx, gaps = generate(self.bar_latency_s, self.seed)
        with self.db.tx():
            for t in ("bars_1m", "prev_close", "index_1m", "feed_gaps", "theme_membership", "themes", "symbols", "trading_days", "meta"):
                self.db.execute(f"DELETE FROM {t}")
            self.db.executemany("INSERT INTO meta VALUES (?,?)", [("origin", ORIGIN), ("data_version", DATA_VERSION),
                                                                  ("seed", str(self.seed)), ("generated_at", str(int(time.time())))])
            self.db.executemany("INSERT INTO symbols (symbol, name, kind, market, listed_date, delisted_date, origin) VALUES (?,?,?,?,?,?,?)",
                                [(s["symbol"], s["name"], s["kind"], s["market"], s["listed_date"], s["delisted_date"], s["origin"]) for s in uni.symbols])
            self.db.executemany("INSERT INTO themes VALUES (?,?)", list(THEMES.items()))
            self.db.executemany("INSERT INTO theme_membership VALUES (?,?,?,?,?)",
                                [(m["theme_id"], m["symbol"], m["valid_from"], m["valid_to"], day_open_ts(m["valid_from"]) - 3600) for m in uni.membership])
            self.db.executemany("INSERT INTO trading_days VALUES (?,?,?,?,?)",
                                [(d, days[i - 1] if i else None, day_open_ts(d), day_open_ts(d) + 390 * 60, None) for i, d in enumerate(days)])
            for i in range(0, len(bars), 20000):
                self.db.executemany("INSERT INTO bars_1m (symbol, date, m, ts, o, h, l, c, volume, value, avail) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                    bars[i:i + 20000])
            self.db.executemany("INSERT INTO prev_close VALUES (?,?,?)", pcs)
            self.db.executemany("INSERT INTO index_1m VALUES (?,?,?,?,?)", idx)
            self.db.executemany("INSERT INTO feed_gaps VALUES (?,?,?,?,?,?)", gaps)
        self.invalidate()
        return {"status": "초기화", "days": len(days), "bars": len(bars), "symbols": len(uni.symbols), "seconds": round(time.perf_counter() - t0, 2)}

    def assert_synthetic(self) -> None:
        if self.db.scalar("SELECT v FROM meta WHERE k='origin'") != ORIGIN:
            raise RuntimeError("합성 출처가 아닌 DB는 열지 않음")

    def assert_origin(self) -> None:
        cur = self.stored_origin()
        if cur != self.origin:
            raise RuntimeError(f"DB 출처({cur})가 실행 모드({self.origin})와 다름: 열지 않음")

    # ------------------------------------------------------------ 기준 정보
    def days(self) -> list[str]:
        if "days" not in self._meta_cache:
            if self.is_live:
                # 실시세: Hot DB 보관 기간을 지나 분봉이 NAS로 옮겨진 날은 화면 계산에서 뺀다(거래일 표는 그대로 둠)
                oldest = self.db.scalar("SELECT MIN(date) FROM bars_1m")
                t = self._today()
                self._meta_cache["days"] = [r[0] for r in self.db.rows("SELECT date FROM trading_days WHERE date <= ? ORDER BY date", (t,))
                                            if oldest is None or r[0] >= oldest]
            else:
                self._meta_cache["days"] = [r[0] for r in self.db.rows("SELECT date FROM trading_days ORDER BY date")]
        return self._meta_cache["days"]

    def past_days(self) -> list[str]:
        """로컬에는 없고 NAS 에 대조까지 끝나 보관된 거래일(마지막 확인 기준). NAS 에 접속하지 않는다."""
        if not self.is_live or self.past is None:
            return []
        if "past_days" not in self._meta_cache:
            ds = self.days()
            self._meta_cache["past_days"] = [d for d in self.past.dates() if (not ds or d < ds[0])]
        return self._meta_cache["past_days"]

    def all_days(self) -> list[str]:
        """고를 수 있는 모든 날(NAS 보관 + 로컬)."""
        return self.past_days() + self.days()

    def is_past(self, d: str) -> bool:
        return self.past is not None and d in self.past_days()

    def preload(self, dates: list[str], before: int = 5) -> None:
        """NAS 에 있는 날을 화면 잠금을 잡기 전에 미리 읽는다. 읽지 못하면 PastUnavailable."""
        for d in dates:
            if self.is_past(d):
                self.past.load(d)
            if d != self.live_date:
                self.prev_days(d, before)

    def preload_range(self, date_from: str, date_to: str) -> None:
        """기간 실험·일괄 검증: NAS 에서 읽을 날을 화면 잠금 밖에서 미리 읽는다."""
        from .pastdays import MAX_RANGE_DAYS

        ds = [d for d in self.all_days() if date_from <= d <= date_to]
        past = [d for d in ds if self.is_past(d)]
        if len(past) > MAX_RANGE_DAYS:
            raise ValueError(f"NAS 에 보관된 날은 한 번에 {MAX_RANGE_DAYS}거래일까지 계산합니다(고른 기간에 {len(past)}일). 기간을 나눠 주세요.")
        self.preload(ds)

    def _trading_chain(self) -> list[str]:
        if "chain" not in self._meta_cache:
            self._meta_cache["chain"] = [r[0] for r in self.db.rows("SELECT date FROM trading_days ORDER BY date")]
        return self._meta_cache["chain"]

    def prev_day(self, d: str) -> str | None:
        p = self.prev_days(d, 1)
        return p[0] if p else None

    def prev_days(self, d: str, n: int) -> list[str]:
        ds = self.days()
        i = ds.index(d) if d in ds else None
        if i is not None and (i >= n or d == self.live_date or not self.past_days()):
            return ds[max(0, i - n):i]
        if i is None and not self.is_past(d):
            return []
        # 로컬 창 앞쪽: 거래일 달력을 거슬러 NAS 에 있는 날을 잇는다. 사이가 비면 거기서 멈춘다(엉뚱한 날을 전일로 쓰지 않게)
        ch = self._trading_chain()
        if d not in ch:
            return ds[:i] if i else []
        out: list[str] = []
        for x in reversed(ch[max(0, ch.index(d) - n):ch.index(d)]):
            if x not in ds:
                if not self.is_past(x):
                    break
                try:
                    self.past.load(x)
                except Exception:  # noqa: BLE001 - 로컬에 있는 날의 화면은 NAS 가 꺼져도 기존처럼 연다
                    if i is None:
                        raise
                    break
            out.append(x)
        return out[::-1]

    def symbols(self) -> dict[str, dict]:
        if "symbols" not in self._meta_cache:
            self._meta_cache["symbols"] = {r["symbol"]: r for r in self.db.query("SELECT * FROM symbols ORDER BY symbol")}
        return self._meta_cache["symbols"]

    def listed_on(self, d: str) -> list[str]:
        """그날 상장 종목(종목코드 순). 날짜별로 한 번만 만든다(돌려준 목록을 바꾸지 말 것)."""
        k = ("listed", d)
        v = self._meta_cache.get(k)
        if v is None:
            v = self._meta_cache[k] = [s for s, r in self.symbols().items()
                                       if r["listed_date"] <= d and (r["delisted_date"] is None or d <= r["delisted_date"])]
        return v

    def listed_set(self, d: str) -> frozenset[str]:
        k = ("listed_set", d)
        v = self._meta_cache.get(k)
        if v is None:
            v = self._meta_cache[k] = frozenset(self.listed_on(d))
        return v

    def themes(self) -> dict[str, str]:
        if "themes" not in self._meta_cache:
            self._meta_cache["themes"] = {r["theme_id"]: r["name"] for r in self.db.query("SELECT * FROM themes ORDER BY theme_id")}
        return self._meta_cache["themes"]

    def membership(self) -> list[dict]:
        if "membership" not in self._meta_cache:
            self._meta_cache["membership"] = self.db.query("SELECT * FROM theme_membership")
        return self._meta_cache["membership"]

    def _membership_by_theme(self) -> dict[str, list[dict]]:
        v = self._meta_cache.get("membership_by_theme")
        if v is None:
            v = {}
            for m in self.membership():
                v.setdefault(m["theme_id"], []).append(m)
            self._meta_cache["membership_by_theme"] = v
        return v

    def _members_map(self, d: str, as_of: int) -> dict[str, list[str]]:
        """(날짜, 기준 시각) → 테마별 구성 종목. 모든 테마를 한 번에 만들어 둔다."""
        cache = self._meta_cache.setdefault("members_map", {})
        k = (d, as_of)
        v = cache.get(k)
        if v is None:
            listed = self.listed_set(d)
            v = {}
            for t, rows in self._membership_by_theme().items():
                v[t] = sorted({m["symbol"] for m in rows if m["valid_from"] <= d and (m["valid_to"] is None or d < m["valid_to"])
                               and m["known_at"] <= as_of and m["symbol"] in listed})
            if len(cache) > 256:
                cache.clear()
            cache[k] = v
        return v

    def members(self, theme_id: str, d: str, as_of: int) -> list[str]:
        """기준일에 유효하고 기준 시각까지 알려진 소속만. 현재 구성으로 과거를 채우지 않는다(돌려준 목록을 바꾸지 말 것)."""
        return self._members_map(d, as_of).get(theme_id, [])

    def themes_of(self, symbol: str, d: str, as_of: int) -> list[str]:
        cache = self._meta_cache.setdefault("themes_of_map", {})
        k = (d, as_of)
        inv = cache.get(k)
        if inv is None:
            mm = self._members_map(d, as_of)
            inv = {}
            for t in self.themes():  # 테마 순서 유지
                for s_ in mm.get(t, ()):
                    inv.setdefault(s_, []).append(t)
            if len(cache) > 256:
                cache.clear()
            cache[k] = inv
        return inv.get(symbol, [])

    def gaps(self, d: str) -> list[dict]:
        if self.is_past(d):
            return self.past.load(d).gaps
        return self.db.query("SELECT * FROM feed_gaps WHERE date=? ORDER BY start_m", (d,))

    def prev_close(self, symbol: str, d: str) -> int | None:
        if self.is_past(d):
            return self.past.load(d).prev_close.get(symbol)
        k = ("pc", d)
        if k not in self._meta_cache:
            self._meta_cache[k] = {r[0]: r[1] for r in self.db.rows("SELECT symbol, close FROM prev_close WHERE date=?", (d,))}
        return self._meta_cache[k].get(symbol)

    # ------------------------------------------------------------ 분봉
    def day(self, d: str) -> dict[str, DayBars]:
        with self._lock:
            if d in self._day_cache:
                self._day_cache[d] = self._day_cache.pop(d)  # 최근 사용 순서 유지(LRU)
            else:
                # 전 종목(약 3천 종목×390분)이 들어오면 하루치가 수백 MB가 될 수 있다. 메모리에 둔 '종목×일' 합이
                # DAY_CACHE_SYMBOL_DAYS 를 넘으면 가장 오래 안 쓴 날부터 내린다(종목 수가 적으면 여러 날을 그대로 둔다).
                while self._day_cache and sum(len(v) for v in self._day_cache.values()) >= DAY_CACHE_SYMBOL_DAYS:
                    self._day_cache.pop(next(iter(self._day_cache)))
                out: dict[str, DayBars] = {}
                src = self.past.load(d).bars if self.is_past(d) else self.db.rows(
                    "SELECT symbol, m, o, h, l, c, volume, value, avail FROM bars_1m WHERE date=? ORDER BY symbol, m", (d,))
                for (s, m, o, h, l, c, v, val, av) in src:
                    b = out.get(s)
                    if b is None:
                        b = out[s] = DayBars(*([None] * MINUTES for _ in range(7)))
                    b.o[m], b.h[m], b.l[m], b.c[m], b.v[m], b.val[m], b.avail[m] = o, h, l, c, v, val, av
                self._day_cache[d] = out
            return self._day_cache[d]

    def trade_side(self, d: str) -> dict[str, list]:
        """그날 종목별 체결강도(228) 분 배열 {종목: [m분 마지막 체결강도 또는 None]×390}. 자료 없는 종목은 키가 없다.
        실시세 DB 에만 표가 있다(합성은 빈 dict)."""
        k = ("tside", d)
        v = self._meta_cache.get(k)
        if v is None:
            v = {}
            if self.is_live:
                for s, m, st in (self.past.load(d).strength if self.is_past(d) else self.db.rows(
                        "SELECT symbol, m, strength FROM trade_side_1m WHERE date=? AND strength IS NOT NULL ORDER BY symbol, m", (d,))):
                    if 0 <= m < MINUTES:
                        v.setdefault(s, [None] * MINUTES)[m] = float(st)
            self._meta_cache[k] = v
        return v

    def index_day(self, d: str) -> list[tuple[float, int] | None]:
        k = ("idx", d)
        if k not in self._meta_cache:
            arr: list = [None] * MINUTES
            for m, v, av in (self.past.load(d).index if self.is_past(d) else
                             self.db.rows("SELECT m, value, avail FROM index_1m WHERE date=? ORDER BY m", (d,))):
                arr[m] = (v, av)
            self._meta_cache[k] = arr
        return self._meta_cache[k]

    def eff_avail(self, ctx: Ctx, avail: int | None, ts: int) -> int | None:
        if avail is None:
            return None
        if ctx.date != self.live_date or ctx.mode == "replay":
            return avail
        f = ctx.feed
        if f.scenario == "empty":
            return None
        if f.scenario == "disconnected" and f.disconnect_ts is not None and avail > f.disconnect_ts:
            return None
        return avail + (f.delay_s if f.scenario == "delayed" else 0)

    def cutoff(self, ctx: Ctx, symbol: str) -> int:
        """기준 시각에 이용 가능한 마지막 분 인덱스 + 1(없으면 0). 공백·정지 분(None)은 건너뛴다."""
        key = (ctx.key(), symbol)
        c = self._cut_cache.get(key)
        if c is not None:
            return c
        b = self.day(ctx.date).get(symbol)
        k = 0
        if b is not None:
            base = day_open_ts(ctx.date)
            for m in range(MINUTES):
                if b.avail[m] is None:
                    continue
                av = self.eff_avail(ctx, b.avail[m], base + 60 * m)
                if av is None or av > ctx.as_of:
                    break
                k = m + 1
        if len(self._cut_cache) > 200_000:
            self._cut_cache.clear()
        self._cut_cache[key] = k
        return k

    def market_cutoff(self, ctx: Ctx) -> int:
        """시장 전체 기준 분 인덱스: 지수 분봉 이용 가능 기준."""
        arr = self.index_day(ctx.date)
        base = day_open_ts(ctx.date)
        k = 0
        for m in range(MINUTES):
            if arr[m] is None:
                if self.is_live:
                    continue  # 실시세: 체결 없는 분·동시호가 구간은 비어 있는 게 정상
                break
            av = self.eff_avail(ctx, arr[m][1], base + 60 * m)
            if av is None or av > ctx.as_of:
                break
            k = m + 1
        return k

    def feed_status(self, ctx: Ctx, stale_after_s: int = 90, disconnected_after_s: int = 300) -> dict[str, Any]:
        """수신 상태(실시간·지연·끊김·데이터 없음)를 값의 성격과 별도로 판단한다."""
        base = day_open_ts(ctx.date)
        close = base + MINUTES * 60
        k = self.market_cutoff(ctx)
        if ctx.date not in self.days() and not self.is_past(ctx.date):
            return {"state": "데이터 없음", "reason": "거래일 자료 없음", "last_data_kst": None, "age_s": None}
        if ctx.as_of < base + 60 + self.bar_latency_s:
            return {"state": "장 시작 전", "reason": "첫 분봉 완성 전", "last_data_kst": None, "age_s": None}
        if k == 0:
            st = "끊김" if ctx.feed.scenario == "disconnected" else "데이터 없음"
            return {"state": st, "reason": "이용 가능한 분봉 없음" + (f"(피드 장면: {ctx.feed.scenario})" if ctx.feed.scenario != "normal" else ""),
                    "last_data_kst": None, "age_s": None}
        last_bar_end = base + 60 * k
        expected_end = min(close, ctx.as_of - self.bar_latency_s)
        if self.is_live and base + 60 * CLOSING_AUCTION_M < expected_end < close:
            expected_end = base + 60 * CLOSING_AUCTION_M  # 15:20~15:30 동시호가: 단일가 체결 전까지 새 분봉이 없는 게 정상
        age = max(0, expected_end - last_bar_end)
        if ctx.as_of >= close + self.bar_latency_s and k == MINUTES:
            state = "장 마감(확정)"
        elif ctx.feed.scenario == "disconnected" and age > 0:
            state = "끊김"
        elif age > stale_after_s:
            state = "지연"
        else:
            state = "정상"
        return {"state": state, "last_data_kst": kst(last_bar_end), "age_s": age, "stale_after_s": stale_after_s,
                "scenario": ("실시세" if self.is_live else ctx.feed.scenario) if ctx.date == self.live_date and ctx.mode != "replay" else "기록",
                "note": "수신 상태(정상·지연·끊김)와 값의 성격(잠정·확정)은 따로 표시한다"}

    def data_hash(self, d: str) -> str:
        h = hashlib.sha256()
        for s, b in sorted(self.day(d).items()):
            h.update(json.dumps([s, b.c, b.v, b.avail]).encode())
        return h.hexdigest()[:16]

    def invalidate(self, d: str | None = None) -> None:
        with self._lock:
            if d:
                self._day_cache.pop(d, None)
            else:
                self._day_cache.clear()
            self._meta_cache.clear()
            self._cut_cache.clear()
            self._stamp = None
            self._drop_derived(d)


def theme_label(name: str) -> str:
    """원본 테마명('그룹_세부')을 화면용으로 읽기 쉽게: '그룹 · 세부'. 원본은 raw_name 으로 함께 둔다(상세 화면에 표시)."""
    return " · ".join(p.strip() for p in name.split("_") if p.strip()) or name
