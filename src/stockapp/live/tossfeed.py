"""토스 1분봉으로 전 종목 분봉을 채운다(`stockapp toss-collect` 상시 워커, `stockapp toss-backfill` 1회 실행).

역할 분담
  - 키움 WebSocket(최대 200종목, story-stock-collector)이 주력이다. 토스는 그 밖의 종목을 채운다.
  - 토스 봉은 언제나 '빈 분만' 채운다(overwrite=False). 키움 쓰기는 덮어쓰기라 같은 분이 겹치면 키움 값이 남는다.
  - 장중: toss_fill_interval_s(기본 10분)마다 키움이 그날 받지 않은 종목의 최근 봉을 받는다. 15:45·20:10 에 마무리 1회씩.
  - 그 밖의 시간(그리고 장중 채우기 사이의 남는 시간): 최근 toss_backfill_days 거래일 과거 백필. 종목별 커서(toss_state)로 이어받는다.
    데이터 디스크 사용률이 toss_disk_max_pct 이상이면 백필만 멈춘다.

봉 해석
  - 토스 timestamp 는 봉 끝 시각으로 해석한다(toss_bar_label=end, 2026-12-18 08:26 조회에서 최신 봉이 08:27 → 시작 시각일 수 없음).
  - 정규장 09:00~15:30 시작 봉은 m=0..389. 15:30 시작 봉(장 마감 단일가)은 m=389 에 합친다(키움과 같은 규칙).
  - 그 밖(NXT 08:00~08:50, 15:40~20:00)은 bars_1m_ext 에만 보관한다(toss_store_ext). 화면·분석은 KRX 정규장 기준 그대로.
  - 토스 봉은 KRX·NXT 통합 시세로 보인다(거래량에 NXT 포함 가능). src='toss_rest' 로 구분한다.
  - 진행 중인 분(아직 끝나지 않은 봉)은 저장하지 않는다.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from stockp0.market_calendar import load_holidays

from ..db import Database
from ..timeutil import KST, MINUTES, day_open_ts
from .source import merge_bars
from .store import HotStore
from .toss import Candle, TossClient, TossError

log = logging.getLogger("stockapp.toss")
SRC = "toss_rest"
STATUS_KEY = "toss_status"
EXT_COLS = ["symbol", "date", "hhmm", "ts", "o", "h", "l", "c", "volume", "src"]


# ====================================================================== 봉 해석
@dataclass
class Split:
    reg: dict[str, list[tuple]] = field(default_factory=dict)   # date → [(m, key, o, h, l, c, v)] (merge_bars 입력)
    ext: dict[str, list[tuple]] = field(default_factory=dict)   # date → [(hhmm, ts_start, o, h, l, c, v)]
    last_close: dict[str, int] = field(default_factory=dict)    # date → 이 페이지에서 가장 늦은 정규장 봉 종가
    oldest_start: int | None = None
    newest_start: int | None = None
    n: int = 0


def split_candles(candles: list[Candle], *, label: str = "end", now: float | None = None, grace_s: int = 2) -> Split:
    out = Split()
    latest_reg: dict[str, tuple[int, int]] = {}
    for c in candles:
        start = c.ts - 60 if label == "end" else c.ts
        if now is not None and start + 60 > now - grace_s:
            continue  # 진행 중인 봉
        if c.volume is None or c.volume <= 0 or min(c.o, c.h, c.l, c.c) <= 0:
            continue
        out.n += 1
        out.oldest_start = start if out.oldest_start is None else min(out.oldest_start, start)
        out.newest_start = start if out.newest_start is None else max(out.newest_start, start)
        dt = datetime.fromtimestamp(start, tz=KST)
        d = dt.date().isoformat()
        mm = (dt.hour - 9) * 60 + dt.minute
        if 0 <= mm < MINUTES or mm == MINUTES:  # 15:30 시작(마감 단일가) → 389
            m = min(mm, MINUTES - 1)
            out.reg.setdefault(d, []).append((m, start, c.o, c.h, c.l, c.c, c.volume))
            if d not in latest_reg or start > latest_reg[d][0]:
                latest_reg[d] = (start, c.c)
        else:
            out.ext.setdefault(d, []).append((f"{dt.hour:02d}{dt.minute:02d}", start, c.o, c.h, c.l, c.c, c.volume))
    out.last_close = {d: v[1] for d, v in latest_reg.items()}
    return out


# ====================================================================== 조회 사슬
@dataclass
class Chain:
    """한 종목을 과거 방향으로 연속조회하는 작업. stop_ts 이하(또는 같은) 시작 봉을 보면 멈춘다."""
    symbol: str
    kind: str                      # fill | backfill | repair
    allowed: set[str]              # 정규장 봉을 저장할 거래일
    stop_ts: int
    max_pages: int
    cursor: str | None = None
    pages: int = 0
    avail: int = 0
    seen_close: set[str] = field(default_factory=set)  # 종가(=다음 거래일 전일종가)를 이미 기록한 날짜
    reached_date: str | None = None
    exhausted: bool = False
    written: int = 0
    error: str | None = None


class TossFeed:
    def __init__(self, settings, db: Database, client: TossClient, *, holidays: set[str] | None = None,
                 wall: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 stop: Callable[[], bool] | None = None, disk_pct: Callable[[], float] | None = None) -> None:
        self.s = settings
        self.db = db
        self.client = client
        self.store = HotStore(db)
        self.holidays = holidays if holidays is not None else (load_holidays(os.environ.get("STOCKAPP_HOLIDAYS_FILE")) or load_holidays())
        self.wall, self._sleep = wall, sleep
        self._stop = stop or (lambda: False)
        self._disk_pct = disk_pct or self._disk_usage_pct
        self.stats: dict[str, Any] = {"fill_runs": 0, "fill_bars": 0, "backfill_pages": 0, "backfill_bars": 0, "ext_bars": 0,
                                      "prev_close": 0, "errors": 0, "repair_runs": 0}
        self.errors: list[str] = []
        self._repaired: dict[str, set[str]] = {}
        self._prepared_target: tuple[str, ...] | None = None
        self._last_prune: str | None = None
        self.last_fill: dict[str, Any] | None = None
        self.last_backfill: dict[str, Any] | None = None

    # ---------------------------------------------------------------- 공통
    def _disk_usage_pct(self) -> float:
        u = shutil.disk_usage(self.s.data_dir if os.path.isdir(self.s.data_dir) else ".")
        return round(u.used / u.total * 100, 1)

    def _err(self, msg: str) -> None:
        log.warning(msg)
        self.stats["errors"] += 1
        self.errors = (self.errors + [f"{datetime.now(tz=KST):%m-%d %H:%M:%S} {msg}"])[-20:]

    def is_trading_day(self, d: str) -> bool:
        dt = datetime.strptime(d, "%Y-%m-%d")
        return dt.weekday() < 5 and not (self.holidays and d in self.holidays)

    def prev_trading_day(self, d: str) -> str:
        dt = datetime.strptime(d, "%Y-%m-%d")
        for _ in range(40):
            dt -= timedelta(days=1)
            if self.is_trading_day(dt.date().isoformat()):
                return dt.date().isoformat()
        raise ValueError(f"직전 거래일을 찾지 못함: {d}")

    def next_trading_day(self, d: str) -> str:
        dt = datetime.strptime(d, "%Y-%m-%d")
        for _ in range(40):
            dt += timedelta(days=1)
            if self.is_trading_day(dt.date().isoformat()):
                return dt.date().isoformat()
        raise ValueError(f"다음 거래일을 찾지 못함: {d}")

    def universe(self) -> list[str]:
        kinds = [k.strip() for k in self.s.toss_kinds.split(",") if k.strip()]
        q = ",".join("?" for _ in kinds)
        return [r[0] for r in self.db.rows(
            f"SELECT symbol FROM symbols WHERE delisted_date IS NULL AND market IN ('KOSPI','KOSDAQ') AND kind IN ({q}) ORDER BY symbol",
            kinds)]

    def kiwoom_symbols(self, d: str) -> set[str]:
        """그날 실시간 수집기(키움 WebSocket·REST, 한투 보조)가 쓴 종목. 토스가 아닌 공급원 봉이 하나라도 있으면 수집기 담당."""
        return {r[0] for r in self.db.rows("SELECT DISTINCT symbol FROM bars_1m WHERE date=? AND src IS NOT NULL AND src <> ?", (d, SRC))}

    def set_status(self, state: str, **extra: Any) -> None:
        st = {"state": state, "pid": os.getpid(), "updated_at": int(self.wall()), "stats": self.stats, "gate": self.client.gate.stats(),
              "client": self.client.stats, "recent_errors": self.errors[-5:], "last_fill": self.last_fill,
              "last_backfill": self.last_backfill, **extra}
        self.db.upsert("meta", ["k", "v"], ["k"], [(STATUS_KEY, json.dumps(st, ensure_ascii=False, default=str))])

    # ---------------------------------------------------------------- 저장
    def _apply(self, ch: Chain, sp: Split) -> int:
        n = 0
        today = datetime.fromtimestamp(self.wall(), tz=KST).date().isoformat()
        with self.db.tx():
            for d, rows in sp.reg.items():
                if d in ch.allowed and self.is_trading_day(d):
                    n += self.store.write_bars(ch.symbol, d, merge_bars(rows), src=SRC, avail=ch.avail, overwrite=False)
                    self.store.clamp_listed_date([ch.symbol], d)
            if self.s.toss_store_ext:
                ext = [(ch.symbol, d, hhmm, ts, o, h, l, c, v, SRC) for d, rows in sp.ext.items()
                       if (d in ch.allowed or d == today) for (hhmm, ts, o, h, l, c, v) in rows]
                if ext:
                    self.db.upsert("bars_1m_ext", EXT_COLS, ["symbol", "date", "hhmm"], ext)
                    self.stats["ext_bars"] += len(ext)
            # 과거 방향으로 읽으므로 어떤 날짜의 정규장 봉을 처음 보는 페이지에 그날 마지막 봉이 있다 → 다음 거래일의 전일종가
            if ch.kind != "fill":
                for d, close in sp.last_close.items():
                    if d in ch.seen_close or d >= today:
                        continue
                    ch.seen_close.add(d)
                    nd = self.next_trading_day(d)
                    if nd in ch.allowed or nd == today:
                        self.db.upsert("prev_close", ["symbol", "date", "close"], ["symbol", "date"], [(ch.symbol, nd, int(close))], update=[])
                        self.stats["prev_close"] += 1
        ch.written += n
        return n

    def _save_state(self, ch: Chain, target_from: str) -> None:
        now = int(self.wall())
        self.db.upsert("toss_state", ["symbol", "cursor", "reached_date", "last_seen_date", "target_from", "exhausted", "pages",
                                      "errors", "cool_until", "last_error", "updated_at"], ["symbol"],
                       [(ch.symbol, ch.cursor, ch.reached_date, ch.reached_date, target_from, int(ch.exhausted), 0,
                         1 if ch.error else 0, now + 1800 if ch.error else 0, ch.error, now)],
                       update=["cursor", "reached_date", "last_seen_date", "target_from", "exhausted", "errors", "cool_until", "last_error",
                               "updated_at"])

    # ---------------------------------------------------------------- 사슬 실행(조회는 스레드, 저장은 여기서)
    def _run(self, chains: list[Chain], *, deadline: float | None = None, on_page: Callable[[Chain], None] | None = None) -> dict[str, int]:
        todo = list(chains)
        res = {"chains": len(chains), "pages": 0, "bars": 0, "errors": 0, "unfinished": 0}
        if not todo:
            return res
        workers = max(1, int(self.s.toss_workers))
        running: dict[Future, Chain] = {}
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="toss") as ex:
            def submit(ch: Chain) -> None:
                running[ex.submit(self.client.candles, ch.symbol, before=ch.cursor)] = ch

            def can_start() -> bool:
                return not self._stop() and (deadline is None or self.wall() < deadline)

            while todo and len(running) < workers * 2 and can_start():
                submit(todo.pop(0))
            while running:
                done, _ = wait(list(running), timeout=30, return_when=FIRST_COMPLETED)
                for fut in done:
                    ch = running.pop(fut)
                    ch.pages += 1
                    res["pages"] += 1
                    try:
                        candles, nxt = fut.result()
                    except TossError as e:
                        ch.error = e.safe_message
                        res["errors"] += 1
                        self._err(f"토스 분봉 실패 {ch.symbol}({ch.kind}): {e.safe_message}")
                        candles, nxt = None, None
                    except Exception as e:  # noqa: BLE001 — 한 종목 실패가 전체를 멈추지 않게
                        ch.error = type(e).__name__
                        res["errors"] += 1
                        self._err(f"토스 분봉 처리 오류 {ch.symbol}: {type(e).__name__}")
                        candles, nxt = None, None
                    more = False
                    if candles is not None:
                        sp = split_candles(candles, label=self.s.toss_bar_label, now=self.wall())
                        try:
                            res["bars"] += self._apply(ch, sp)
                        except Exception as e:  # noqa: BLE001
                            ch.error = f"저장 실패 {type(e).__name__}"
                            res["errors"] += 1
                            self._err(f"토스 분봉 저장 실패 {ch.symbol}: {type(e).__name__}: {e}")
                        oldest = sp.oldest_start
                        if oldest is None and candles:  # 진행 중 봉만 있거나 거래 없음
                            oldest = min(c.ts for c in candles) - (60 if self.s.toss_bar_label == "end" else 0)
                        if oldest is not None:
                            od = datetime.fromtimestamp(oldest, tz=KST).date().isoformat()
                            ch.reached_date = od if ch.reached_date is None else min(ch.reached_date, od)
                        ch.cursor = nxt
                        if not nxt or not candles:
                            ch.exhausted = True
                        elif ch.error is None and (oldest is None or oldest > ch.stop_ts) and ch.pages < ch.max_pages:
                            more = True
                    if on_page:
                        on_page(ch)
                    if more and can_start():
                        submit(ch)
                    elif more:
                        res["unfinished"] += 1
                    while todo and len(running) < workers * 2 and can_start():
                        submit(todo.pop(0))
        res["unfinished"] += len(todo)
        return res

    # ---------------------------------------------------------------- 장중 채우기
    def fill(self, date: str) -> dict[str, Any]:
        t0 = time.monotonic()
        now = self.wall()
        if not self.db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (date,)):
            self.store.ensure_trading_day(date, self.store.last_trading_day_before(date), "toss-collect 가 등록(sync-master 전)")
        kw = self.kiwoom_symbols(date)
        syms = [s for s in self.universe() if s not in kw]
        have = {s: m for s, m in self.db.rows("SELECT symbol, MAX(m) FROM bars_1m WHERE date=? GROUP BY symbol", (date,))}
        base = day_open_ts(date)
        pre = base - 3600 if self.s.toss_store_ext else base  # NXT 프리마켓 08:00 부터
        chains = []
        for s in syms:
            last_m = have.get(s)
            stop = pre if last_m is None else base + 60 * (int(last_m) + 1)
            chains.append(Chain(s, "fill", {date}, stop, self.s.toss_fill_max_pages, avail=int(now)))
        r = self._run(chains)
        self.stats["fill_runs"] += 1
        self.stats["fill_bars"] += r["bars"]
        self.last_fill = {"date": date, "at": int(now), "symbols": len(syms), "kiwoom_skipped": len(kw), **r,
                          "seconds": round(time.monotonic() - t0, 1)}
        return self.last_fill

    # ---------------------------------------------------------------- 과거 백필
    def target_days(self, now: float | None = None) -> list[str]:
        now = self.wall() if now is None else now
        nk = datetime.fromtimestamp(now, tz=KST)
        today = nk.date().isoformat()
        if self.is_trading_day(today) and (nk.hour, nk.minute) >= (15, 45):
            date_to = today
        else:
            date_to = self.prev_trading_day(today)
        out: list[str] = []
        d = date_to
        for _ in range(max(0, int(self.s.toss_backfill_days))):
            out.append(d)
            d = self.prev_trading_day(d)
        return sorted(out)

    def _prepare(self, days: list[str]) -> None:
        if self._prepared_target == tuple(days) or not days:
            return
        with self.db.tx():
            prev = self.prev_trading_day(days[0])
            for d in days:
                if not self.db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (d,)):
                    self.store.ensure_trading_day(d, prev, "toss-backfill")
                prev = d
            self.store.extend_theme_membership_back(days[0])
        self._prepared_target = tuple(days)

    def backfill(self, *, deadline: float | None = None, symbols: list[str] | None = None, days: list[str] | None = None,
                 max_pages: int | None = None) -> dict[str, Any]:
        t0 = time.monotonic()
        days = days if days is not None else self.target_days()
        if not days:
            return {"ok": True, "note": "toss_backfill_days=0"}
        disk = self._disk_pct()
        if disk >= self.s.toss_disk_max_pct:
            self.last_backfill = {"paused": "disk", "disk_pct": disk, "limit": self.s.toss_disk_max_pct, "at": int(self.wall())}
            return {"ok": False, **self.last_backfill}
        self._prepare(days)
        target_from = days[0]
        anchor = self.prev_trading_day(target_from)
        stop_ts = day_open_ts(anchor) + (MINUTES - 1) * 60  # 직전 거래일 마지막 정규장 봉(전일종가)까지
        allowed = set(days)
        states = {r["symbol"]: r for r in self.db.query("SELECT * FROM toss_state")}
        now = int(self.wall())
        syms = symbols if symbols is not None else self.universe()
        chains: list[Chain] = []
        pending = 0
        for s in syms:
            st = states.get(s)
            if st:
                if st["reached_date"] and st["reached_date"] < target_from:
                    continue  # 이미 목표보다 과거까지 받음
                if st["exhausted"] and st["cursor"] is None and st["target_from"] and st["target_from"] <= target_from:
                    continue  # 더 과거 자료가 없는 종목(신규 상장 등)
                if st["cool_until"] and st["cool_until"] > now and symbols is None:
                    continue
            pending += 1
            ch = Chain(s, "backfill", allowed, stop_ts, max_pages or self.s.toss_backfill_max_pages, avail=0)
            if st and st["cursor"]:  # 체크포인트에서 이어받기(직전 실패 페이지는 같은 커서로 다시 시도)
                ch.cursor = st["cursor"]
                ch.reached_date = st["reached_date"]
                if st["last_seen_date"]:
                    ch.seen_close.add(st["last_seen_date"])  # 이어받는 첫 페이지에 그날 마지막 봉은 없다(이미 지나감)
            chains.append(ch)

        def on_page(ch: Chain) -> None:
            self._save_state(ch, target_from)
            if not ch.error:
                self.db.execute("UPDATE toss_state SET pages = pages + 1 WHERE symbol=?", (ch.symbol,))

        r = self._run(chains, deadline=deadline, on_page=on_page)
        self.stats["backfill_pages"] += r["pages"]
        self.stats["backfill_bars"] += r["bars"]
        left = self._backfill_left(target_from)
        self.last_backfill = {"target": [days[0], days[-1]], "at": int(self.wall()), "symbols_pending_before": pending,
                              "symbols_left": left, "disk_pct": disk, **r, "seconds": round(time.monotonic() - t0, 1)}
        return {"ok": r["errors"] == 0 or r["bars"] > 0, **self.last_backfill}

    def _backfill_left(self, target_from: str) -> int:
        uni = set(self.universe())
        done = {r[0] for r in self.db.rows(
            "SELECT symbol FROM toss_state WHERE (reached_date IS NOT NULL AND reached_date < ?) OR (exhausted=1 AND cursor IS NULL)",
            (target_from,))}
        return len(uni - done)

    def repair(self, days: list[str], *, deadline: float | None = None) -> dict[str, Any]:
        """최근 거래일에 분봉이 하나도 없는 종목(워커가 멈췄던 날 등)을 최신부터 다시 읽어 채운다. 날짜별 한 번만 시도."""
        if not days:
            return {"chains": 0}
        uni = self.universe()
        chains = []
        oldest = min(days)
        stop_ts = day_open_ts(self.prev_trading_day(oldest)) + (MINUTES - 1) * 60
        need: set[str] = set()
        for d in days:
            have = {r[0] for r in self.db.rows("SELECT DISTINCT symbol FROM bars_1m WHERE date=?", (d,))}
            tried = self._repaired.setdefault(d, set())
            miss = [s for s in uni if s not in have and s not in tried]
            tried.update(miss)
            need.update(miss)
        today = datetime.fromtimestamp(self.wall(), tz=KST).date().isoformat()
        pages = 4 * (len([d for d in self.target_days() if d >= oldest]) + 1) + 2
        for s in sorted(need):
            chains.append(Chain(s, "repair", set(days) | ({today} if self.is_trading_day(today) else set()), stop_ts, pages, avail=0))
        r = self._run(chains, deadline=deadline)
        self.stats["repair_runs"] += 1
        return r

    def prune_ext(self) -> int:
        """bars_1m_ext 를 hot_retention_days 거래일만 남긴다(하루 한 번)."""
        days = [r[0] for r in self.db.rows("SELECT date FROM trading_days ORDER BY date DESC LIMIT ?", (self.s.hot_retention_days,))]
        if len(days) < self.s.hot_retention_days:
            return 0
        return self.db.execute("DELETE FROM bars_1m_ext WHERE date < ?", (days[-1],))

    # ---------------------------------------------------------------- 상시 실행
    def run(self, *, once: bool = False) -> dict[str, Any]:
        last_fill_at = 0.0
        finals_done: set[tuple[str, str]] = set()
        last: dict[str, Any] = {}
        while not self._stop():
            now = self.wall()
            nk = datetime.fromtimestamp(now, tz=KST)
            today = nk.date().isoformat()
            if self._last_prune != today:
                try:
                    n = self.prune_ext()
                    if n:
                        log.info("bars_1m_ext 정리 %d행", n)
                except Exception as e:  # noqa: BLE001
                    self._err(f"bars_1m_ext 정리 실패: {type(e).__name__}")
                self._last_prune = today
            next_due = now + 300
            if self.is_trading_day(today):
                base = day_open_ts(today)
                close = base + MINUTES * 60
                finals = [("close", close + 15 * 60)] + ([("ext", base + 11 * 3600 + 10 * 60)] if self.s.toss_store_ext else [])
                job = None
                if base + 60 <= now < close + 15 * 60 and now - last_fill_at >= self.s.toss_fill_interval_s:
                    job = "interval"
                for name, at in finals:
                    if now >= at and (today, name) not in finals_done and now < at + 3 * 3600:
                        job = name
                        finals_done.add((today, name))
                        break
                if job:
                    self.set_status("filling", fill_kind=job)
                    try:
                        last = self.fill(today)
                        log.info("토스 채우기(%s) %s", job, json.dumps(last, ensure_ascii=False))
                    except Exception as e:  # noqa: BLE001
                        self._err(f"토스 채우기 실패: {type(e).__name__}: {e}")
                    last_fill_at = self.wall()
                    if once and job == "ext":
                        break
                    continue
                if base + 60 <= now < close + 15 * 60:
                    next_due = min(next_due, last_fill_at + self.s.toss_fill_interval_s)
                for name, at in finals:
                    if now < at and (today, name) not in finals_done:
                        next_due = min(next_due, at)
            budget = next_due - self.wall()
            if budget >= 20:
                self.set_status("backfilling")
                try:
                    days = self.target_days()
                    self.repair(days[-2:], deadline=self.wall() + budget - 5)
                    res = self.backfill(deadline=self.wall() + budget - 5)
                    if res.get("symbols_left", 1) == 0 or res.get("paused") or (res.get("chains") == 0):
                        if once:
                            return res
                        self.set_status("idle", next_due=int(next_due))
                        self._sleep_until(min(next_due, self.wall() + 60))
                except Exception as e:  # noqa: BLE001
                    self._err(f"토스 백필 실패: {type(e).__name__}: {e}")
                    self._sleep_until(min(next_due, self.wall() + 60))
            else:
                self.set_status("waiting", next_due=int(next_due))
                self._sleep_until(next_due)
        self.set_status("stopped")
        return last

    def _sleep_until(self, t: float) -> None:
        while not self._stop() and self.wall() < t:
            self._sleep(min(1.0, t - self.wall()))
