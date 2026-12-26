"""토스 3년 과거 자료 → NAS(분석 원본). 토스 워커(story-stock-toss) 안에서 가장 낮은 우선순위로 돈다.

같은 토스 키·같은 호출 한도(초당 20)를 쓰므로 별도 프로세스로 돌리지 않는다. 최근 30거래일 백필이 끝난 뒤에만,
쉬는 시간(거래일 08:00~17:00 = 장중·장 마감 채우기·16:00 이관, 매일 15:50~16:40 = NAS 이관)을 피해 돈다.

단계(한 번에 조금씩, 끊겨도 이어받음. 상태·임시 자료는 toss_deep.db)
  0. 시험 호출: 과거 시점 커서, 3년 전 자료, 일봉 날짜 해석(1분봉 종가와 대조), 지수 1분봉. 커서가 안 되면 멈추고 이유를 남긴다.
  1. 일봉 → NAS toss_bars_1d(전일 종가 prev_c 포함). 삼성전자 일봉 날짜로 실제 거래일 달력을 만들고 NAS trading_days 에 없는 날만 넣는다.
  2. 지수 1분봉(KOSPI·KOSDAQ) → NAS toss_index_1m. 그 뒤 하루 한 번 새 봉을 이어 붙인다(일봉도 하루 한 번 새 날만).
  3. 1분봉: 최근 30거래일 창(toss.db, 매일 archive-nas 가 이관) 바로 앞 거래일부터 과거로 chunk_days 거래일씩.
     구간마다 전 종목을 '구간 마지막 날 다음 날 0시' 커서부터 받아 toss_deep.db 에 쌓고(받기),
     다른 스레드가 날짜 순서로 NAS UPSERT → 대조(건수+거래량·종가 합) → 일치한 날만 임시 파일에서 지운다(적재).
     받기는 적재보다 최대 한 구간만 앞선다(임시 파일 ≈ 두 구간).
  4. 추세 기록 재계산(trendhist): 1분봉이 다 들어간 뒤 NAS 에서 날짜별로 꺼내 trend_market_hist·trend_theme_hist 에 쓴다.
한계: 지금 종목 목록 기준(상장폐지 종목 목록이 없어 빠짐 → 생존 편향), 수정주가 아님, 거래대금은 종가×거래량 추정.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

from ..timeutil import KST, MINUTES, day_open_ts
from .toss import INDEX_CODES, MAX_COUNT, TossError, before_cursor
from .tossfeed import Chain
from .tossstore import TossStore

log = logging.getLogger("stockapp.tossdeep")

DEEP_SCHEMA = """
CREATE TABLE IF NOT EXISTS deep_chunks (
  i INTEGER PRIMARY KEY, d_from TEXT NOT NULL, d_to TEXT NOT NULL, phase TEXT NOT NULL,
  started_at INTEGER, fetched_at INTEGER, archived_at INTEGER, pages INTEGER NOT NULL DEFAULT 0, bars INTEGER NOT NULL DEFAULT 0,
  gave_up TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS deep_state (
  symbol TEXT PRIMARY KEY, chunk INTEGER NOT NULL, cursor TEXT, done INTEGER NOT NULL DEFAULT 0, exhausted INTEGER NOT NULL DEFAULT 0,
  errors INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deep_daily (
  symbol TEXT PRIMARY KEY, done INTEGER NOT NULL DEFAULT 0, rows INTEGER NOT NULL DEFAULT 0, first TEXT, last TEXT,
  errors INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deep_days (date TEXT PRIMARY KEY);
"""
DAILY_COLS = ["symbol", "date", "o", "h", "l", "c", "volume", "prev_c"]
INDEX_COLS = ["date", "code", "t", "o", "h", "l", "c", "volume"]
CAL_SYMBOLS = ("005930", "000660")   # 실제 거래일 달력(일봉 날짜)을 뽑는 종목
MAX_ERRORS = 3                       # 한 구간에서 종목당 이만큼 실패하면 그 구간은 건너뛴다(기록 남김)


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _in(rng: str, minute: int) -> bool:
    if not rng:
        return False
    a, b = (x.strip() for x in rng.split("-"))
    return _hm(a) <= minute < _hm(b)


def _midnight(d: str) -> int:
    return day_open_ts(d) - 9 * 3600


def _kst_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=KST).date().isoformat()


def _end_minute(start: int, d: str) -> int:
    end = datetime.fromtimestamp(start + 60, tz=KST)
    return end.hour * 60 + end.minute if end.date().isoformat() == d else 24 * 60


class DeepBackfill:
    def __init__(self, feed, *, nas_factory: Callable[[], Any] | None = None, path: str | None = None,
                 trend_runner: Callable[..., Any] | None = None) -> None:
        self.feed = feed
        self.s = feed.s
        self.client = feed.client
        self.path = path or deep_db_path(self.s)
        self.store = TossStore(self.path)
        self.store.conn.executescript(DEEP_SCHEMA)
        self.nas_factory = nas_factory or _default_nas
        self._nas = None
        self.trend_runner = trend_runner
        self._arch: threading.Thread | None = None
        self.last: dict[str, Any] = {}
        self.arch_last: dict[str, Any] = {}

    # ---------------------------------------------------------------- 공통
    def meta(self, k: str, default: Any = None) -> Any:
        v = self.store.get_meta(k)
        return json.loads(v) if v is not None else default

    def set_meta(self, k: str, v: Any) -> None:
        self.store.set_meta(k, json.dumps(v, ensure_ascii=False, default=str))

    def enabled(self) -> bool:
        if int(getattr(self.s, "toss_deep_years", 0) or 0) <= 0:
            return False
        if self.nas_factory is _default_nas:
            from ..archive import nas_config

            return nas_config().configured
        return True

    def _now(self) -> float:
        return self.feed.wall()

    def _real_deadline(self, deadline: float) -> float:
        """수집기 시계(시험에서는 가짜) 기준 마감을 실제 시계로."""
        return time.time() + max(0.0, deadline - self._now())

    def allowed(self, now: float | None = None) -> bool:
        """쉬는 시간이 아닌가. 거래일 08:00~17:00(장중·마감 채우기·16:00 이관), 매일 15:50~16:40(NAS 이관)은 쉰다."""
        now = self.feed.wall() if now is None else now
        nk = datetime.fromtimestamp(now, tz=KST)
        m = nk.hour * 60 + nk.minute
        if _in(self.s.toss_deep_nas_quiet, m):
            return False
        return not (self.feed.is_trading_day(nk.date().isoformat()) and _in(self.s.toss_deep_quiet, m))

    def nas(self):
        if self._nas is None:
            n = self.nas_factory()
            n.migrate()
            self._nas = n
        return self._nas

    def _drop_nas(self) -> None:
        if self._nas is not None:
            try:
                self._nas.close()
            except Exception:  # noqa: BLE001
                pass
        self._nas = None

    def floor(self) -> str:
        p = self.meta("deep_plan") or {}
        if p.get("floor"):
            return p["floor"]
        today = datetime.fromtimestamp(self.feed.wall(), tz=KST).date()
        y = int(self.s.toss_deep_years)
        try:
            f = today.replace(year=today.year - y)
        except ValueError:  # 2월 29일
            f = today.replace(year=today.year - y, day=28)
        return f.isoformat()

    def status(self) -> dict[str, Any]:
        rows = self.store.rows("SELECT phase, COUNT(*), MIN(d_from), MAX(d_to) FROM deep_chunks GROUP BY phase")
        chunks = {r[0]: {"n": r[1], "from": r[2], "to": r[3]} for r in rows}
        return {"plan": self.meta("deep_plan"), "probe": self.meta("deep_probe"), "phase": self.meta("deep_phase"), "chunks": chunks,
                "daily_done": self.store.scalar("SELECT COUNT(*) FROM deep_daily WHERE done=1"),
                "trend_done_through": self.meta("trend_done_through"), "last": self.last, "archiver": self.arch_last,
                "staged_rows": self.store.scalar("SELECT COUNT(*) FROM (SELECT 1 FROM toss_bars_1m LIMIT 1)")}

    # ---------------------------------------------------------------- 한 걸음
    def step(self, deadline: float) -> dict[str, Any]:
        """deadline 까지 할 수 있는 만큼. 반환 idle=True 면 지금 할 일이 없음(쉬는 시간·끝남·막힘)."""
        if not self.enabled():
            return {"idle": True, "skip": "off"}
        if not self.allowed():
            return {"idle": True, "skip": "쉬는 시간"}
        t0 = time.monotonic()
        try:
            res = self._step(deadline)
        except Exception as e:  # noqa: BLE001 — NAS 끊김 등: 다음에 다시
            self._drop_nas()
            res = {"idle": True, "error": f"{type(e).__name__}: {str(e)[:200]}"}
            self.feed._err(f"토스 3년 백필 오류: {res['error']}")
        res["seconds"] = round(time.monotonic() - t0, 1)
        self.last = {**res, "at": int(self.feed.wall())}
        return res

    def _step(self, deadline: float) -> dict[str, Any]:
        probe = self.meta("deep_probe")
        if probe is None:
            probe = self.probe()
        if not probe.get("cursor_ok"):
            return {"idle": True, "blocked": "과거 시점 커서 시험 실패", "probe": probe}
        if self.meta("deep_phase") is None:
            self.set_meta("deep_phase", "daily")
        phase = self.meta("deep_phase")
        if phase == "daily":
            r = self.daily(deadline)
            if r.get("left") == 0:
                self._calendar_to_nas()
                self.set_meta("deep_sync_on", _kst_date(self._now()))
                self.set_meta("deep_phase", "index")
            return {"phase": "daily", **r}
        if phase == "index":
            if not probe.get("index_ok"):  # 지수 API 가 안 되면 지수는 건너뛰고(상태에 남김) 1분봉으로
                self._plan()
                self.set_meta("deep_phase", "bars")
                return {"phase": "index", "skipped": probe.get("index_error") or "지수 시험 호출 실패"}
            r = self.index(deadline)
            if r.get("done"):
                self._plan()
                self.set_meta("deep_phase", "bars")
            return {"phase": "index", **r}
        self._sync_daily_once(deadline)
        self._sync_past_once(deadline)
        if phase == "bars":
            return {"phase": "bars", **self.bars(deadline)}
        if phase == "trend":
            return {"phase": "trend", **self.trend(deadline)}
        return {"idle": True, "phase": phase}

    # ---------------------------------------------------------------- 0. 시험 호출
    def probe(self) -> dict[str, Any]:
        out: dict[str, Any] = {"at": int(self.feed.wall()), "delisted": "상장폐지 종목 목록 없음(종목 표에 폐지 종목 0) → 지금 상장 종목만, 생존 편향"}
        now = self.feed.wall()
        today = _kst_date(now)
        ref = self.feed.prev_trading_day(today)
        for _ in range(20):
            ref = self.feed.prev_trading_day(ref)
        try:
            cs, _nb = self.client.candles("005930", before=before_cursor(_midnight(ref) + 86400), count=MAX_COUNT)
            newest = max((c.ts for c in cs), default=None)
            out["cursor_ok"] = bool(cs) and newest is not None and newest <= _midnight(ref) + 86400
            out["cursor_newest"] = _kst_date(newest - 1) if newest else None
            out["cursor_target"] = ref
        except TossError as e:
            out["cursor_ok"] = False
            out["cursor_error"] = e.safe_message
        try:
            fl = self.floor()
            cs, _nb = self.client.candles("005930", before=before_cursor(_midnight(fl) + 86400), count=10)
            out["floor"] = fl
            out["floor_ok"] = bool(cs)
            out["floor_newest"] = _kst_date(max(c.ts for c in cs) - 1) if cs else None
        except TossError as e:
            out["floor_ok"] = False
            out["floor_error"] = e.safe_message
        try:
            out["daily_shift"] = self._probe_daily()
        except TossError as e:
            out["daily_shift"] = 0
            out["daily_error"] = e.safe_message
        try:
            cs, _nb = self.client.index_candles("KOSPI", count=5)
            out["index_ok"] = bool(cs)
        except TossError as e:
            out["index_ok"] = False
            out["index_error"] = e.safe_message
        self.set_meta("deep_probe", out)
        log.info("토스 3년 백필 시험 호출 %s", json.dumps(out, ensure_ascii=False))
        return out

    def _probe_daily(self) -> int:
        """일봉 timestamp 를 어느 날로 볼지: 0 = timestamp 의 날, -1 = 1초 앞의 날(자정 끝 시각 표기). toss.db 1분봉 마지막 정규장 종가와 맞는 쪽."""
        cs, _nb = self.client.candles("005930", count=10, interval="1d")
        days = self.feed.target_days()[-10:]
        closes: dict[str, int] = {}
        for d in days:
            r = self.feed.store.rows("SELECT c FROM toss_bars_1m WHERE date=? AND symbol='005930' AND session='krx' ORDER BY t DESC LIMIT 1", (d,))
            if r:
                closes[d] = r[0][0]
        score = {0: 0, -1: 0}
        for c in cs:
            for sh in (0, -1):
                d = _kst_date(c.ts + sh)
                if closes.get(d) == c.c:
                    score[sh] += 1
        return -1 if score[-1] > score[0] else 0

    # ---------------------------------------------------------------- 1. 일봉
    def _daily_rows(self, symbol: str, stop: str) -> list[tuple]:
        """최신부터 stop 보다 이전 날이 보일 때까지. (symbol, date, o, h, l, c, volume, prev_c) 날짜 오름차순."""
        shift = int((self.meta("deep_probe") or {}).get("daily_shift", 0))
        got: dict[str, tuple] = {}
        cur = None
        for _ in range(40):
            cs, nb = self.client.candles(symbol, before=cur, count=MAX_COUNT, interval="1d")
            for c in cs:
                if c.volume is None or min(c.o, c.h, c.l, c.c) <= 0:
                    continue
                got[_kst_date(c.ts + shift)] = (c.o, c.h, c.l, c.c, c.volume)
            if not cs or not nb or min(_kst_date(c.ts + shift) for c in cs) < stop:
                break
            cur = nb
        out, prev = [], None
        for d in sorted(got):
            o, h, l, c, v = got[d]
            if d >= stop:
                out.append((symbol, d, o, h, l, c, v, prev))
            prev = c
        return out

    def daily(self, deadline: float, *, stop: str | None = None, sync: bool = False) -> dict[str, Any]:
        syms = self.feed.universe()
        fl = self.floor()
        st = {r["symbol"]: r for r in self.store.query("SELECT * FROM deep_daily")}
        if sync:
            todo = [s for s in syms if s in st and st[s]["done"]]
        else:
            todo = [s for s in syms if not (s in st and (st[s]["done"] or st[s]["errors"] >= MAX_ERRORS))]
        nas = self.nas()
        res = {"symbols": 0, "rows": 0, "errors": 0}
        workers = max(1, int(self.s.toss_workers))

        def one(s: str) -> tuple[str, list[tuple] | None, str | None]:
            try:
                since = (st[s]["last"] if sync and st.get(s) and st[s]["last"] else (stop or fl))
                return s, self._daily_rows(s, since), None
            except TossError as e:
                return s, None, e.safe_message

        cal: set[str] = set()
        i = 0
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="deep-1d") as ex:
            while i < len(todo) and self._now() < deadline and not self.feed._stop() and self.allowed():
                batch = todo[i:i + workers * 4]
                i += len(batch)
                for s, rows, err in ex.map(one, batch):
                    now = int(self.feed.wall())
                    if err:
                        res["errors"] += 1
                        self.store.execute("INSERT INTO deep_daily (symbol, errors, last_error, updated_at) VALUES (?, 1, ?, ?) "
                                           "ON CONFLICT(symbol) DO UPDATE SET errors=errors+1, last_error=excluded.last_error, "
                                           "updated_at=excluded.updated_at", (s, err, now))
                        continue
                    for k in range(0, len(rows), 4000):
                        nas.upsert("toss_bars_1d", DAILY_COLS, ["symbol", "date"], rows[k:k + 4000])
                    nas.commit()
                    if s in CAL_SYMBOLS:
                        cal |= {r[1] for r in rows}
                    first = rows[0][1] if rows else None
                    last = rows[-1][1] if rows else None
                    self.store.execute(
                        "INSERT INTO deep_daily (symbol, done, rows, first, last, updated_at) VALUES (?, 1, ?, ?, ?, ?) "
                        "ON CONFLICT(symbol) DO UPDATE SET done=1, rows=deep_daily.rows+excluded.rows, "
                        "first=COALESCE(MIN(deep_daily.first, excluded.first), deep_daily.first, excluded.first), "
                        "last=COALESCE(MAX(deep_daily.last, excluded.last), excluded.last, deep_daily.last), updated_at=excluded.updated_at",
                        (s, len(rows), first, last, now))
                    res["symbols"] += 1
                    res["rows"] += len(rows)
        if cal:
            self.store.conn.executemany("INSERT OR IGNORE INTO deep_days (date) VALUES (?)", [(d,) for d in sorted(cal)])
        if not sync:
            done = {r[0] for r in self.store.rows("SELECT symbol FROM deep_daily WHERE done=1 OR errors>=?", (MAX_ERRORS,))}
            res["left"] = len([s for s in syms if s not in done])
        return res

    def calendar(self) -> list[str]:
        """실제 거래일(일봉 날짜). 없으면 휴장일 목록 기준."""
        days = [r[0] for r in self.store.rows("SELECT date FROM deep_days ORDER BY date")]
        return days

    def _calendar_to_nas(self) -> int:
        days = self.calendar()
        if not days:
            return 0
        nas = self.nas()
        have = {str(r[0]) for r in nas.query("SELECT date FROM trading_days WHERE date>=%s", (days[0],))}
        rows = []
        for k, d in enumerate(days):
            if d in have:
                continue
            o = day_open_ts(d)
            rows.append((d, days[k - 1] if k else None, o, o + MINUTES * 60, "토스 일봉 기준 거래일(시각은 정규장 표준 가정)"))
        for k in range(0, len(rows), 2000):
            nas.upsert("trading_days", ["date", "prev_date", "open_ts", "close_ts", "note"], ["date"], rows[k:k + 2000])
        nas.commit()
        return len(rows)

    # ---------------------------------------------------------------- 2. 지수 1분봉
    def index(self, deadline: float, *, sync: bool = False) -> dict[str, Any]:
        st = self.meta("deep_index", {}) or {}
        nas = self.nas()
        res: dict[str, Any] = {"rows": 0, "pages": 0}
        fl_ts = _midnight(self.floor())
        label_end = self.s.toss_bar_label == "end"
        ended: set[str] = set()
        for code in INDEX_CODES:
            c = st.get(code) or {}
            if c.get("done") and not sync:
                continue
            stop_ts = int(c.get("newest") or fl_ts) if sync else fl_ts
            cur = None if sync else c.get("cursor")
            newest = c.get("newest")
            while self._now() < deadline and not self.feed._stop() and self.allowed():
                cs, nb = self.client.index_candles(code, before=cur, count=MAX_COUNT)
                res["pages"] += 1
                rows = []
                for x in cs:
                    start = x.ts - 60 if label_end else x.ts
                    if start + 60 > self.feed.wall() or start < fl_ts:  # 진행 중 봉·기간 밖
                        continue
                    d = _kst_date(start)
                    rows.append((d, code, _end_minute(start, d), x.o, x.h, x.l, x.c, x.volume))
                    newest = max(newest or 0, x.ts)
                if rows:
                    nas.upsert("toss_index_1m", INDEX_COLS, ["date", "code", "t"], rows)
                    nas.commit()
                    res["rows"] += len(rows)
                oldest = min((x.ts for x in cs), default=None)
                cur = nb
                if not cs or not nb or (oldest is not None and oldest <= stop_ts):
                    c = {"done": True, "cursor": None, "newest": newest, "oldest": _kst_date(oldest) if oldest else c.get("oldest")}
                    ended.add(code)
                    break
                if not sync:            # 이어 붙이다 끊기면 최신 위치를 옮기지 않는다(다음에 같은 곳까지 다시 받아 빈 날이 남지 않게)
                    c = {**c, "cursor": cur, "newest": newest, "oldest": _kst_date(oldest)}
            st[code] = c
            self.set_meta("deep_index", st)
        res["done"] = all((st.get(k) or {}).get("done") for k in INDEX_CODES)
        res["synced"] = len(ended) == len(INDEX_CODES)
        return res

    def _sync_daily_once(self, deadline: float) -> None:
        """하루 한 번(쉬는 시간이 끝난 뒤): 일봉·지수에 새 날을 이어 붙이고 거래일 달력을 넓힌다."""
        today = _kst_date(self.feed.wall())
        # 지수가 먼저다: 종목 일봉이 제한시간을 다 쓰면 지수를 못 받고도 그날을 끝낸 것으로 적던 문제(EVENT-03). 다 받은 날만 표시한다
        if self.meta("deep_index_sync_on") != today and (self.meta("deep_probe") or {}).get("index_ok"):
            try:
                if self.index(deadline, sync=True)["synced"]:
                    self.set_meta("deep_index_sync_on", today)
            except TossError as e:      # 지수만 막힌 때에도 일봉은 계속 받는다
                self.feed._err(f"지수 이어 받기 실패: {e.safe_message}")
        if self.meta("deep_sync_on") == today:
            return
        self.daily(deadline, sync=True)
        self._calendar_to_nas()
        self.set_meta("deep_sync_on", today)

    def _sync_past_once(self, deadline: float) -> None:
        """하루 한 번: 과거 같은 시각 비교용 요약(quotes.db trend_past)을 NAS 추세 기록에서 이어 붙인다. 실패해도 백필은 계속한다."""
        today = _kst_date(self.feed.wall())
        if not getattr(self.s, "trend_past", True) or self.meta("past_sync_on") == today:
            return
        from ..pastcompare import sync
        from .quotes import quotes_db_path

        try:
            r = sync(self.nas(), quotes_db_path(self.s), today, since=self.floor(), deadline=self._real_deadline(deadline))
            if not r["left"]:
                self.set_meta("past_sync_on", today)
        except Exception as e:  # noqa: BLE001
            self._drop_nas()
            self.set_meta("past_sync_on", today)
            self.feed._err(f"과거 흐름 요약 가져오기 실패: {type(e).__name__}")

    # ---------------------------------------------------------------- 3. 1분봉 구간
    def _plan(self) -> dict[str, Any]:
        if self.meta("deep_plan") and self.store.scalar("SELECT COUNT(*) FROM deep_chunks"):
            return self.meta("deep_plan")
        cal = self.calendar()
        window = self.feed.target_days()
        head_lt = window[0] if window else _kst_date(self.feed.wall())
        fl = self.floor()
        days = [d for d in cal if fl <= d < head_lt]
        n = max(1, int(self.s.toss_deep_chunk_days))
        chunks = []
        k = len(days)
        i = 0
        while k > 0:
            part = days[max(0, k - n):k]
            chunks.append((i, part[0], part[-1], "todo"))
            k -= n
            i += 1
        self.store.conn.executemany("INSERT OR REPLACE INTO deep_chunks (i, d_from, d_to, phase) VALUES (?,?,?,?)", chunks)
        plan = {"floor": fl, "head": days[-1] if days else None, "days": len(days), "chunks": len(chunks), "chunk_days": n,
                "window_from": head_lt, "at": int(self.feed.wall())}
        self.set_meta("deep_plan", plan)
        log.info("토스 3년 백필 계획 %s", json.dumps(plan, ensure_ascii=False))
        return plan

    def chunk_days(self, d_from: str, d_to: str) -> list[str]:
        return [d for d in self.calendar() if d_from <= d <= d_to]

    def bars(self, deadline: float) -> dict[str, Any]:
        self._start_archiver(deadline)
        pending = self.store.query("SELECT * FROM deep_chunks WHERE phase IN ('todo','fetching') ORDER BY i")
        waiting = self.store.scalar("SELECT COUNT(*) FROM deep_chunks WHERE phase='fetched'")
        if not pending:
            if waiting == 0 and not (self._arch and self._arch.is_alive()):
                self.set_meta("deep_phase", "trend")
                try:
                    self.store.execute("VACUUM")  # 임시 파일 크기 되돌리기
                except Exception:  # noqa: BLE001
                    pass
                return {"fetch": "끝", "next": "trend"}
            return {"idle": True, "fetch": "끝, NAS 적재 기다림", "waiting": waiting}
        if waiting >= 2:  # 받기는 적재보다 한 구간까지만 앞선다
            return {"idle": True, "fetch": "앞 구간 NAS 적재 기다림", "waiting": waiting}
        if self.feed._disk_pct() >= float(self.s.toss_deep_disk_max_pct):
            return {"idle": True, "fetch": "디스크 한도로 쉼", "disk_pct": self.feed._disk_pct()}
        return self._fetch_chunk(pending[0], deadline)

    def _fetch_chunk(self, ck: dict[str, Any], deadline: float) -> dict[str, Any]:
        i, d_from, d_to = ck["i"], ck["d_from"], ck["d_to"]
        now = int(self.feed.wall())
        if ck["phase"] == "todo":
            self.store.execute("UPDATE deep_chunks SET phase='fetching', started_at=? WHERE i=?", (now, i))
        days = set(self.chunk_days(d_from, d_to))
        stop_ts = _midnight(d_from) - 60
        before0 = before_cursor(_midnight(d_to) + 86400)
        st = {r["symbol"]: r for r in self.store.query("SELECT * FROM deep_state")}
        chains: list[Chain] = []
        for s in self.feed.universe():
            x = st.get(s)
            if x and x["exhausted"]:
                continue
            same = bool(x) and x["chunk"] == i
            if same and (x["done"] or x["errors"] >= MAX_ERRORS):
                continue
            ch = Chain(s, "deep", days, stop_ts, int(self.s.toss_backfill_max_pages), avail=0, store=self.store)
            ch.cursor = x["cursor"] if same and x["cursor"] else before0
            if not same:
                self.store.execute("INSERT INTO deep_state (symbol, chunk, cursor, done, errors, updated_at) VALUES (?,?,?,0,0,?) "
                                   "ON CONFLICT(symbol) DO UPDATE SET chunk=excluded.chunk, cursor=excluded.cursor, done=0, errors=0, "
                                   "last_error=NULL, updated_at=excluded.updated_at", (s, i, ch.cursor, now))
            chains.append(ch)

        def on_page(ch: Chain) -> None:
            t = int(self.feed.wall())
            if ch.error:
                self.store.execute("UPDATE deep_state SET errors=errors+1, last_error=?, updated_at=? WHERE symbol=?", (ch.error, t, ch.symbol))
                return
            reached = ch.reached_date is not None and ch.reached_date < d_from
            done = 1 if (ch.exhausted or reached) else 0
            self.store.execute("UPDATE deep_state SET cursor=?, done=?, exhausted=?, pages=pages+1, updated_at=? WHERE symbol=?",
                               (ch.cursor, done, 1 if ch.exhausted else 0, t, ch.symbol))

        r = self.feed._run(chains, deadline=deadline, on_page=on_page) if chains else {"chains": 0, "pages": 0, "bars": 0, "errors": 0,
                                                                                     "unfinished": 0}
        self.store.execute("UPDATE deep_chunks SET pages=pages+?, bars=bars+? WHERE i=?", (r["pages"], r["bars"], i))
        left = self._chunk_left(i)
        out = {"chunk": i, "from": d_from, "to": d_to, **r, "symbols_left": left}
        if left == 0:
            gave = [x[0] for x in self.store.rows("SELECT symbol FROM deep_state WHERE chunk=? AND done=0 AND exhausted=0", (i,))]
            self.store.execute("UPDATE deep_chunks SET phase='fetched', fetched_at=?, gave_up=? WHERE i=?",
                               (int(self.feed.wall()), ",".join(gave) or None, i))
            log.info("토스 3년 백필 구간 받기 끝 %s", json.dumps(out, ensure_ascii=False))
            self._start_archiver(deadline)
        return out

    def _chunk_left(self, i: int) -> int:
        st = {r[0]: r for r in self.store.rows("SELECT symbol, chunk, done, exhausted, errors FROM deep_state")}
        n = 0
        for s in self.feed.universe():
            x = st.get(s)
            if x is None or x[3]:
                if x is None:
                    n += 1
                continue
            if x[1] != i or (not x[2] and x[4] < MAX_ERRORS):
                n += 1
        return n

    # ---------------------------------------------------------------- 적재(별도 스레드, 자기 NAS 연결)
    def _start_archiver(self, deadline: float) -> None:
        if self._arch and self._arch.is_alive():
            return
        if not self.store.scalar("SELECT COUNT(*) FROM deep_chunks WHERE phase='fetched'"):
            return
        self._arch = threading.Thread(target=self._archive_loop, args=(deadline,), name="deep-archive", daemon=True)
        self._arch.start()

    def _archive_loop(self, deadline: float) -> None:
        from ..archive import SqliteSource, archive_extra, _extra_stats, EXTRA_TABLES

        t1m = next(t for t in EXTRA_TABLES if t.name == "toss_bars_1m")
        nas = None
        src = SqliteSource(self.path)
        try:
            nas = self.nas_factory()
            nas.migrate()
            while self._now() < deadline and not self.feed._stop() and self.allowed():
                ck = self.store.query("SELECT * FROM deep_chunks WHERE phase='fetched' ORDER BY i LIMIT 1")
                if not ck:
                    break
                ck = ck[0]
                days = self.chunk_days(ck["d_from"], ck["d_to"])
                ensure = getattr(nas, "ensure_month_partitions", None)
                if ensure:
                    ensure("toss_bars_1m", _kst_date(self.feed.wall()))
                r = archive_extra({"toss": src}, nas, today="9999-12-31", include_today=True, trading_days=days, keep_days={},
                                  purge=False, only=["toss_bars_1m"], max_seconds=max(1.0, deadline - self._now()),
                                  batch_rows=int(self.s.archive_extra_batch_rows), date_range=(ck["d_from"], ck["d_to"]),
                                  progress=lambda m: log.info("토스 3년 적재 %s", m))
                # 대조 일치한 날만 임시 파일에서 지운다(지우기 직전 다시 셈)
                staged = [d for d in days if src.rows("SELECT 1 FROM toss_bars_1m WHERE date=? LIMIT 1", (d,))]
                hot = _extra_stats(src.rows, t1m, staged, "?")
                cold = _extra_stats(nas.query, t1m, staged, "%s")
                purged, bad = [], []
                for d in staged:
                    if hot[d] == cold[d] and hot[d][0] > 0:
                        src.delete_day("toss_bars_1m", d)
                        purged.append(d)
                    else:
                        bad.append(d)
                self.arch_last = {"chunk": ck["i"], "from": ck["d_from"], "to": ck["d_to"], "sent_days": len(r["tables"].get("toss_bars_1m", {})
                                                                                                     .get("days", [])),
                                  "purged": len(purged), "unverified": bad, "errors": r.get("errors"), "at": int(time.time())}
                if not bad and not r.get("errors") and "deferred" not in r and "aborted" not in r:
                    self.store.execute("UPDATE deep_chunks SET phase='archived', archived_at=? WHERE i=?", (int(time.time()), ck["i"]))
                    log.info("토스 3년 백필 구간 적재 끝 %s", json.dumps(self.arch_last, ensure_ascii=False))
                elif r.get("aborted") or r.get("deferred"):
                    break
                else:
                    tries = int(self.meta(f"arch_tries_{ck['i']}", 0)) + 1
                    self.set_meta(f"arch_tries_{ck['i']}", tries)
                    if tries >= 5:  # 계속 어긋나면 기록만 남기고 넘어간다(임시 파일에 그날은 남겨 둔다)
                        self.store.execute("UPDATE deep_chunks SET phase='archived', archived_at=?, note=? WHERE i=?",
                                           (int(time.time()), f"대조 불일치로 남김: {','.join(bad)}", ck["i"]))
                    break
        except Exception as e:  # noqa: BLE001
            self.arch_last = {"error": f"{type(e).__name__}: {str(e)[:200]}", "at": int(time.time())}
            self.feed._err(f"토스 3년 적재 오류: {self.arch_last['error']}")
        finally:
            src.close()
            if nas is not None:
                nas.close()

    # ---------------------------------------------------------------- 4. 추세 기록 재계산
    def trend(self, deadline: float) -> dict[str, Any]:
        if not getattr(self.s, "toss_deep_trend", True):
            self.set_meta("deep_phase", "done")
            return {"trend": "끔"}
        from ..trendhist import run_from_nas, work_path_for

        nas = self.nas()
        cal = [str(r[0]) for r in nas.query("SELECT date FROM trading_days WHERE date>=%s ORDER BY date", (self.floor(),))]
        today = _kst_date(self.feed.wall())
        through = self.meta("trend_done_through")
        todo = [d for d in cal if d < today and (through is None or d > through)]
        if not todo:
            self.set_meta("deep_phase", "done")
            return {"trend": "끝"}
        runner = self.trend_runner or run_from_nas
        r = runner(nas, self.feed.db, cal, todo, work_path_for(self.s), step=int(self.s.toss_deep_trend_step),
                   deadline=self._real_deadline(deadline),
                   progress=lambda m: log.info(m), on_done=lambda d: self.set_meta("trend_done_through", d))
        return {"trend_days": len(r.get("days", [])), "left": len(todo) - len(r.get("days", []))}


def deep_db_path(settings) -> str:
    return getattr(settings, "toss_deep_path", "") or os.path.join(settings.data_dir, "toss_deep.db")


def _default_nas():
    from ..archive import NasStore, connect_mysql, nas_config

    cfg = nas_config()
    if not cfg.configured:
        raise RuntimeError("NAS 설정 없음")
    return NasStore(connect_mysql(cfg), "mysql")
