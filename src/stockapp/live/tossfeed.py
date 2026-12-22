"""토스 1분봉으로 전 종목 분봉을 모은다(`stockapp toss-collect` 상시 워커, `stockapp toss-backfill` 1회 실행). 분석 전용.

저장 위치
  - 화면용 Hot DB(stockapp.db)에는 아무것도 쓰지 않는다. 별도 파일 toss.db(TossStore)에만 쓴다.
    웹 화면 경로는 toss.db 를 읽지 않으므로 화면 성능·키움 수집기와 무관하다. 종목 목록만 Hot DB 에서 읽는다.
  - 최근 toss_keep_1m_days 거래일은 1분봉. 그보다 오래된 날은 NAS 이관·대조 뒤 archive-nas 가 지운다. 3년 과거 자료는 tossdeep(NAS 직행).

일정
  - 장중: toss_fill_interval_s(기본 10분)마다 전 종목 최근 봉을 받는다(키움 구독 종목 포함 — 분석 자료를 한 공급원으로 맞춤).
    15:45·20:10(NXT 애프터마켓 끝) 에 마무리 1회씩.
  - 그 밖의 시간: 최근 toss_backfill_days 거래일 과거 백필. 종목별 커서(toss_state)로 이어받는다.
    데이터 디스크 사용률이 toss_disk_max_pct 이상이면 백필만 멈춘다.

봉 해석
  - 토스 timestamp 는 봉 끝 시각(toss_bar_label=end, 키움 봉과 OHLC 대조로 확인). 저장도 끝 시각 기준(t=그날 0시부터 분).
  - 정규장 밖(NXT 08:00~08:50, 15:40~20:00) 봉은 session='nxt' 로 함께 보관한다(toss_store_ext=false 면 버림).
  - 진행 중인 분(아직 끝나지 않은 봉)과 거래 없는 봉은 저장하지 않는다.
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
from . import dayprofile
from .toss import Candle, TossClient, TossError
from .tossstore import TossStore, session_1m

log = logging.getLogger("stockapp.toss")
STATUS_KEY = "toss_status"


# ====================================================================== 봉 해석
@dataclass
class Split:
    rows: dict[str, list[tuple]] = field(default_factory=dict)  # date → [(t_end, o, h, l, c, volume, value_est, session)]
    oldest_start: int | None = None
    newest_start: int | None = None
    n: int = 0


def split_candles(candles: list[Candle], *, label: str = "end", now: float | None = None, grace_s: int = 2,
                  keep_ext: bool = True) -> Split:
    out = Split()
    for c in candles:
        start = c.ts - 60 if label == "end" else c.ts
        if now is not None and start + 60 > now - grace_s:
            continue  # 진행 중인 봉
        if c.volume is None or c.volume <= 0 or min(c.o, c.h, c.l, c.c) <= 0:
            continue
        end = datetime.fromtimestamp(start + 60, tz=KST)
        d = datetime.fromtimestamp(start, tz=KST).date().isoformat()
        t = end.hour * 60 + end.minute if end.date().isoformat() == d else 24 * 60
        se = session_1m(t)
        out.n += 1
        out.oldest_start = start if out.oldest_start is None else min(out.oldest_start, start)
        out.newest_start = start if out.newest_start is None else max(out.newest_start, start)
        if se == "nxt" and not keep_ext:
            continue
        out.rows.setdefault(d, []).append((t, c.o, c.h, c.l, c.c, c.volume, c.c * c.volume, se))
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
    reached_date: str | None = None
    exhausted: bool = False
    written: int = 0
    error: str | None = None
    store: Any = None              # 쓸 저장소(None 이면 toss.db). 3년 백필은 임시 파일(toss_deep.db)


class TossFeed:
    def __init__(self, settings, db: Database, client: TossClient, *, store: TossStore | None = None, holidays: set[str] | None = None,
                 wall: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 stop: Callable[[], bool] | None = None, disk_pct: Callable[[], float] | None = None,
                 on_fill: Callable[[str, str], None] | None = None) -> None:
        self.s = settings
        self.db = db  # 화면용 Hot DB: 종목 목록 읽기만
        self.client = client
        self.store = store or TossStore(toss_db_path(settings))
        self.holidays = holidays if holidays is not None else (load_holidays(os.environ.get("STOCKAPP_HOLIDAYS_FILE")) or load_holidays())
        self.wall, self._sleep = wall, sleep
        self._stop = stop or (lambda: False)
        self._disk_pct = disk_pct or self._disk_usage_pct
        self.on_fill = on_fill  # 채우기 끝난 뒤(date, job) — 전 종목 현재가 표의 누적 거래대금·마감 종가 갱신
        self.stats: dict[str, Any] = {"fill_runs": 0, "fill_bars": 0, "backfill_pages": 0, "backfill_bars": 0, "errors": 0,
                                      "repair_runs": 0, "compacted_days": 0}
        self.errors: list[str] = []
        self._repaired: dict[str, set[str]] = {}
        self.last_fill: dict[str, Any] | None = None
        self.last_backfill: dict[str, Any] | None = None
        self.last_compact: dict[str, Any] | None = None
        self.deep: Any = None  # 3년 과거 자료(DeepBackfill). 30일 백필이 끝난 뒤 남는 시간에만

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

    def set_status(self, state: str, **extra: Any) -> None:
        st = {"state": state, "pid": os.getpid(), "updated_at": int(self.wall()), "stats": self.stats, "gate": self.client.gate.stats(),
              "client": self.client.stats, "recent_errors": self.errors[-5:], "last_fill": self.last_fill,
              "last_backfill": self.last_backfill, "last_compact": self.last_compact,
              "deep": self.deep.last if self.deep is not None else None, "cleanup_aware": 1, **extra}  # 정리한 날을 다시 받지 않는 판
        self.store.set_meta(STATUS_KEY, json.dumps(st, ensure_ascii=False, default=str))

    # ---------------------------------------------------------------- 저장
    def _apply(self, ch: Chain, sp: Split) -> int:
        rows = [(d, ch.symbol, *r[:7], r[7], ch.avail) for d, rs in sp.rows.items() if d in ch.allowed for r in rs]
        n = (ch.store or self.store).write_1m(rows)
        ch.written += n
        return n

    def _save_state(self, ch: Chain, target_from: str) -> None:
        now = int(self.wall())
        self.store.save_state({"symbol": ch.symbol, "cursor": ch.cursor, "reached_date": ch.reached_date, "target_from": target_from,
                               "exhausted": int(ch.exhausted), "errors": 1 if ch.error else 0, "cool_until": now + 1800 if ch.error else 0,
                               "last_error": ch.error, "updated_at": now})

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
                        sp = split_candles(candles, label=self.s.toss_bar_label, now=self.wall(), keep_ext=self.s.toss_store_ext)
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
        syms = self.universe()
        have = {s: t for s, t in self.store.rows("SELECT symbol, MAX(t) FROM toss_bars_1m WHERE date=? GROUP BY symbol", (date,))}
        midnight = day_open_ts(date) - 9 * 3600
        first = day_open_ts(date) - (3600 if self.s.toss_store_ext else 0)  # NXT 프리마켓 08:00 부터
        chains = []
        for s in syms:
            last_t = have.get(s)
            stop = first if last_t is None else midnight + 60 * (int(last_t) - 1)  # 마지막으로 받은 봉의 시작까지
            chains.append(Chain(s, "fill", {date}, stop, self.s.toss_fill_max_pages, avail=int(now)))
        r = self._run(chains)
        self.stats["fill_runs"] += 1
        self.stats["fill_bars"] += r["bars"]
        self.last_fill = {"date": date, "at": int(now), "symbols": len(syms), **r, "seconds": round(time.monotonic() - t0, 1)}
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
        # 관리자가 NAS 대조 뒤 로컬에서 정리한 날은 다시 받지 않는다(정리한 적이 없으면 기존과 같음)
        with self.store._lock:
            gone = set(dayprofile.purged_dates(self.store.conn))
        return sorted(x for x in out if x not in gone)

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
        target_from = days[0]
        anchor = self.prev_trading_day(target_from)
        stop_ts = day_open_ts(anchor) + (MINUTES - 1) * 60  # 직전 거래일 마지막 정규장 봉까지(그날 봉은 저장하지 않음, 완료 판정용)
        allowed = set(days)
        states = {r["symbol"]: r for r in self.store.query("SELECT * FROM toss_state")}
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
            if st and st["cursor"] and st["target_from"] == target_from:  # 체크포인트에서 이어받기(직전 실패 페이지는 같은 커서로 다시 시도)
                ch.cursor = st["cursor"]
                ch.reached_date = st["reached_date"]
            chains.append(ch)

        def on_page(ch: Chain) -> None:
            self._save_state(ch, target_from)
            if not ch.error:
                self.store.execute("UPDATE toss_state SET pages = pages + 1 WHERE symbol=?", (ch.symbol,))

        r = self._run(chains, deadline=deadline, on_page=on_page)
        self.stats["backfill_pages"] += r["pages"]
        self.stats["backfill_bars"] += r["bars"]
        left = self._backfill_left(target_from)
        self.last_backfill = {"target": [days[0], days[-1]], "at": int(self.wall()), "symbols_pending_before": pending,
                              "symbols_left": left, "disk_pct": disk, **r, "seconds": round(time.monotonic() - t0, 1)}
        return {"ok": r["errors"] == 0 or r["bars"] > 0, **self.last_backfill}

    def _backfill_left(self, target_from: str) -> int:
        uni = set(self.universe())
        done = {r[0] for r in self.store.rows(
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
            have = {r[0] for r in self.store.rows("SELECT DISTINCT symbol FROM toss_bars_1m WHERE date=?", (d,))}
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

    def compact(self) -> dict[str, Any]:
        """최근 toss_keep_1m_days 거래일보다 오래된 1분봉을 5분봉으로 묶고 1분봉은 지운다.
        toss_compact_5m=False(기본)면 하지 않는다: 오래된 1분봉은 NAS 이관·대조 뒤 archive-nas 작업이 지운다."""
        t0 = time.monotonic()
        if not getattr(self.s, "toss_compact_5m", False):
            self.last_compact = {"at": int(self.wall()), "skipped": "toss_compact_5m=False(NAS 이관 뒤 archive-nas 가 정리)", "days": [],
                                 "seconds": 0.0}
            return self.last_compact
        keep = max(1, int(self.s.toss_keep_1m_days))
        nk = datetime.fromtimestamp(self.wall(), tz=KST)
        today = nk.date().isoformat()
        d = today if self.is_trading_day(today) else self.prev_trading_day(today)
        for _ in range(keep - 1):
            d = self.prev_trading_day(d)
        done = self.store.compact(d)
        self.stats["compacted_days"] += len(done)
        self.last_compact = {"at": int(self.wall()), "keep_from": d, "days": done, "seconds": round(time.monotonic() - t0, 1)}
        return self.last_compact

    # ---------------------------------------------------------------- 상시 실행
    def run(self, *, once: bool = False) -> dict[str, Any]:
        last_fill_at = 0.0
        finals_done: set[tuple[str, str]] = set()
        last: dict[str, Any] = {}
        while not self._stop():
            now = self.wall()
            nk = datetime.fromtimestamp(now, tz=KST)
            today = nk.date().isoformat()
            if self.store.get_meta("compacted_on") != today and (not self.is_trading_day(today)
                                                                 or now >= day_open_ts(today) + MINUTES * 60 + 15 * 60):
                try:
                    res = self.compact()  # 하루 한 번 장 마감 뒤
                    if res["days"]:
                        log.info("토스 1분봉 → 5분봉 묶기 %s", json.dumps(res, ensure_ascii=False))
                    self.store.set_meta("compacted_on", today)
                except Exception as e:  # noqa: BLE001
                    self._err(f"토스 5분봉 묶기 실패: {type(e).__name__}: {e}")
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
                    if self.on_fill:
                        try:
                            self.on_fill(today, job)
                        except Exception as e:  # noqa: BLE001
                            self._err(f"채우기 뒤 처리 실패: {type(e).__name__}: {e}")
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
                        dr = None
                        # 30일 백필이 끝났거나, 남은 종목이 모두 실패 뒤 쉬는 중(예: 토스가 404 로 거절하는 종목)이면 3년 백필
                        idle30 = res.get("symbols_left", 1) == 0 or (res.get("chains") == 0 and not res.get("paused"))
                        if self.deep is not None and idle30 and next_due - self.wall() >= 20:
                            self.set_status("deep")
                            dr = self.deep.step(deadline=next_due - 5)
                        if dr is None or dr.get("idle"):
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


def toss_db_path(settings) -> str:
    return settings.toss_db_path or os.path.join(settings.data_dir, "toss.db")
