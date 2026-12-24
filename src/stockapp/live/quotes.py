"""전 종목 현재가 표(quotes.db) — '오늘의 시장' 전 종목 집계용.

- 토스 워커(story-stock-toss)가 장중 toss_quote_interval_s(60초)마다 전 종목 현재가를 200종목씩 받아 종목당 한 줄로 쓴다.
  등락률 = 현재가 ÷ 전일 종가(화면 DB prev_close) − 1. 토스 현재가 조회는 현재가·시각만 준다.
- 누적 거래대금은 토스 1분봉(toss.db, 장중 10분마다 채움)의 오늘 정규장 합(종가×거래량 추정)이라 최대 10분 늦다(value_asof).
- 화면 서버는 이 작은 파일만 읽기 전용으로 연다(전 종목 분봉을 계산하지 않음). 화면용 Hot DB 와 키움 수집기와는 무관.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable

from ..timeutil import KST, MINUTES, day_open_ts
from .toss import PRICE_BATCH, TossClient, TossError

log = logging.getLogger("stockapp.quotes")

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
  symbol TEXT PRIMARY KEY, date TEXT NOT NULL, price INTEGER NOT NULL, prev_close INTEGER, change_pct REAL,
  price_ts INTEGER, value_cum INTEGER, value_asof INTEGER, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS quotes_meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS quotes_ext (
  session TEXT NOT NULL, symbol TEXT NOT NULL, date TEXT NOT NULL, price INTEGER NOT NULL, base INTEGER, change_pct REAL,
  price_ts INTEGER NOT NULL, base_value INTEGER, updated_at INTEGER NOT NULL, PRIMARY KEY (session, symbol)) WITHOUT ROWID;
"""

# 넥스트레이드 장전·장후(그날 0시부터 분). 끝은 마지막 체결을 한 번 더 받을 여유 2분
EXT_SESSIONS = {"pre": (480, 530), "post": (940, 1200)}
EXT_GRACE_MIN = 2


def ext_session(minute: int, *, grace: int = 0) -> str | None:
    return next((k for k, (a, b) in EXT_SESSIONS.items() if a <= minute < b + grace), None)


def quotes_db_path(settings) -> str:
    return settings.toss_quotes_path or os.path.join(settings.data_dir, "quotes.db")


class QuoteStore:
    def __init__(self, path: str) -> None:
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10.0)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        self.conn.close()

    def write_prices(self, date: str, rows: list[tuple], now: int) -> int:
        """rows: (symbol, price, prev_close, change_pct, price_ts). 다른 날짜 줄의 거래대금은 비운다."""
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(
                    "INSERT INTO quotes (symbol, date, price, prev_close, change_pct, price_ts, value_cum, value_asof, updated_at) "
                    "VALUES (?,?,?,?,?,?,NULL,NULL,?) ON CONFLICT(symbol) DO UPDATE SET "
                    "value_cum=CASE WHEN quotes.date=excluded.date THEN quotes.value_cum END, "
                    "value_asof=CASE WHEN quotes.date=excluded.date THEN quotes.value_asof END, "
                    "date=excluded.date, price=excluded.price, prev_close=excluded.prev_close, change_pct=excluded.change_pct, "
                    "price_ts=excluded.price_ts, updated_at=excluded.updated_at",
                    [(s, date, p, pc, ch, ts, now) for s, p, pc, ch, ts in rows])
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return len(rows)

    def write_values(self, date: str, values: dict[str, int], asof: int) -> int:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                n = 0
                for s, v in values.items():
                    n += self.conn.execute("UPDATE quotes SET value_cum=?, value_asof=? WHERE symbol=? AND date=?", (int(v), asof, s, date)).rowcount
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return n

    def write_close(self, date: str, closes: dict[str, int], now: int) -> int:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                n = 0
                for sym, c in closes.items():
                    n += self.conn.execute(
                        "UPDATE quotes SET price=?, change_pct=CASE WHEN prev_close>0 THEN ROUND((?*1.0/prev_close-1)*100, 3) END, "
                        "price_ts=COALESCE(price_ts, value_asof), updated_at=? WHERE symbol=? AND date=?",
                        (c, c, now, sym, date)).rowcount
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return n

    def write_ext(self, date: str, session: str, rows: list[tuple], now: int) -> int:
        """장전·장후 마지막 체결. rows: (종목, 가격, 기준 종가, 등락률, 체결 시각, 기준일 거래대금). 구간마다 종목당 한 줄(지난 날짜 줄은 지운다)."""
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.execute("DELETE FROM quotes_ext WHERE session=? AND date<>?", (session, date))
                self.conn.executemany("INSERT OR REPLACE INTO quotes_ext (session, symbol, date, price, base, change_pct, price_ts, base_value, updated_at) "
                                      "VALUES (?,?,?,?,?,?,?,?,?)", [(session, s, date, p, b, ch, ts, v, now) for s, p, b, ch, ts, v in rows])
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return len(rows)

    def set_meta(self, k: str, v: Any) -> None:
        with self._lock:
            self.conn.execute("INSERT INTO quotes_meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                              (k, json.dumps(v, ensure_ascii=False, default=str)))

    def get_meta(self, k: str) -> Any:
        r = self.conn.execute("SELECT v FROM quotes_meta WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else None


class QuoteFeed:
    """전 종목 현재가 한 바퀴(약 4,300종목 = 22번 호출, 동시 4개로 약 8초)."""

    def __init__(self, settings, db, client: TossClient, store: QuoteStore, *, universe: Callable[[], list[str]],
                 wall: Callable[[], float] = time.time) -> None:
        self.s, self.db, self.client, self.store = settings, db, client, store
        self.universe = universe
        self.wall = wall
        self.last: dict[str, Any] | None = None
        self.prev_day: Callable[[str], str] | None = None         # 직전 거래일(장전 등락률의 기준 종가 확인용)
        self.on_round: Callable[[str, int], None] | None = None  # 바퀴 끝난 뒤(date, at) — 전 종목 추세 계산

    def _prices(self, syms: list[str]) -> tuple[list, int, int]:
        chunks = [syms[i:i + PRICE_BATCH] for i in range(0, len(syms), PRICE_BATCH)]
        quotes, errors = [], 0
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="quote") as ex:
            for fut in [ex.submit(self.client.prices, c) for c in chunks]:
                try:
                    quotes += fut.result()
                except TossError as e:
                    errors += 1
                    log.warning("토스 현재가 실패: %s", e.safe_message)
        return quotes, len(chunks), errors

    def _ext_base(self, date: str, session: str) -> dict[str, tuple[int | None, int | None]]:
        """종목 → (기준 종가, 기준일 거래대금). 장전은 전일 종가, 장후는 오늘 정규장 종가. 확정된 종가를 모르면 비운다(짐작하지 않음)."""
        want = date if session == "post" else (self.prev_day(date) if self.prev_day else None)
        fin = self.store.get_meta("last_values") or {}
        out: dict[str, tuple[int | None, int | None]] = {}
        if want and fin.get("date") == want and fin.get("final"):
            out = {s: (p, v) for s, p, v in self.store.conn.execute("SELECT symbol, price, value_cum FROM quotes WHERE date=?", (want,))}
        if session == "pre":   # 08:40 종목 정보 갱신 뒤에는 그날의 전일 종가(권리락 등이 반영된 기준)를 쓴다
            for s, c in self.db.rows("SELECT symbol, close FROM prev_close WHERE date=?", (date,)):
                out[s] = (c, out.get(s, (None, None))[1])
        return out

    def round_ext(self, date: str, session: str) -> dict[str, Any]:
        """장전·장후 현재가 한 바퀴. 체결 시각이 그 구간에 든 종목만 남긴다(정규장 가격을 장전·장후로 보이지 않게)."""
        t0 = time.monotonic()
        quotes, calls, errors = self._prices(self.universe())
        midnight = day_open_ts(date) - 9 * 3600
        a, b = EXT_SESSIONS[session]
        base = self._ext_base(date, session)
        rows = []
        for q in quotes:
            if q.ts is None or not midnight + 60 * a <= q.ts <= midnight + 60 * b + 59:
                continue
            c, v = base.get(q.symbol, (None, None))
            rows.append((q.symbol, q.price, c, round((q.price / c - 1) * 100, 3) if c else None, int(q.ts), v))
        now = int(self.wall())
        self.store.write_ext(date, session, rows, now)
        res = {"date": date, "session": session, "at": now, "traded": len(rows), "based": sum(1 for r in rows if r[2]), "calls": calls,
               "errors": errors, "seconds": round(time.monotonic() - t0, 1)}
        self.store.set_meta(f"last_ext_{session}", res)
        return res

    def round(self, date: str) -> dict[str, Any]:
        t0 = time.monotonic()
        syms = self.universe()
        pc = {s: c for s, c in self.db.rows("SELECT symbol, close FROM prev_close WHERE date=?", (date,))}
        quotes, calls, errors = self._prices(syms)
        rows = []
        for q in quotes:
            if q.ts is not None and datetime.fromtimestamp(q.ts, tz=KST).date().isoformat() != date:
                ts = None  # 오늘 체결 없음(어제 가격) → 등락률 계산 안 함
            else:
                ts = q.ts
            prev = pc.get(q.symbol)
            ch = round((q.price / prev - 1) * 100, 3) if prev and ts is not None else None
            rows.append((q.symbol, q.price, prev, ch, ts))
        now = int(self.wall())
        self.store.write_prices(date, rows, now)
        self.last = {"date": date, "at": now, "symbols": len(syms), "quoted": len(rows), "traded_today": sum(1 for r in rows if r[4]),
                     "calls": calls, "errors": errors, "seconds": round(time.monotonic() - t0, 1)}
        self.store.set_meta("last_round", self.last)
        if self.on_round:
            try:
                self.on_round(date, now)
            except Exception as e:  # noqa: BLE001
                log.warning("전 종목 추세 계산 실패: %s: %s", type(e).__name__, e)
                self.store.set_meta("trend_error", {"at": now, "error": f"{type(e).__name__}: {e}"[:300]})
        return self.last


    def run(self, *, is_trading_day: Callable[[str], bool], stop: Callable[[], bool],
            sleep: Callable[[float], None] = time.sleep) -> None:
        """장중(09:00~15:31) toss_quote_interval_s 마다 한 바퀴. 마감 종가는 장 마감 채우기 뒤 finalize_close 가 덮어쓴다.
        장전·장후에는 toss_ext_interval_s 마다 별도 표(quotes_ext)에만 쓴다."""
        last_at = last_ext = 0.0
        while not stop():
            now = self.wall()
            today = datetime.fromtimestamp(now, tz=KST).date().isoformat()
            if is_trading_day(today):
                base = day_open_ts(today)
                if base <= now < base + MINUTES * 60 + 60 and now - last_at >= self.s.toss_quote_interval_s:
                    last_at = now
                    try:
                        r = self.round(today)
                        log.info("토스 전 종목 현재가 %s", json.dumps(r, ensure_ascii=False))
                    except Exception as e:  # noqa: BLE001
                        log.warning("토스 전 종목 현재가 실패: %s: %s", type(e).__name__, e)
                        self.store.set_meta("last_error", {"at": int(now), "error": f"{type(e).__name__}: {e}"[:300]})
                    continue
                every = int(getattr(self.s, "toss_ext_interval_s", 0) or 0)
                ses = ext_session(int((now - base) // 60) + 540, grace=EXT_GRACE_MIN)
                if every > 0 and self.s.toss_store_ext and ses and now - last_ext >= every:
                    last_ext = now
                    try:
                        log.info("토스 장전·장후 현재가 %s", json.dumps(self.round_ext(today, ses), ensure_ascii=False))
                    except Exception as e:  # noqa: BLE001
                        log.warning("토스 장전·장후 현재가 실패: %s: %s", type(e).__name__, e)
                        self.store.set_meta("last_error", {"at": int(now), "error": f"{type(e).__name__}: {e}"[:300]})
                    continue
            sleep(1.0)


def update_values_from_toss(toss_store, quote_store: QuoteStore, date: str, *, final: bool = False) -> dict[str, Any]:
    """토스 1분봉(정규장)의 오늘 누적 거래대금(종가×거래량 추정)을 현재가 표에 채운다. 기준 시각 = 가장 늦은 봉 끝.

    final=True(장 마감 채우기 뒤)이면 현재가·등락률도 정규장 마지막 봉 종가(= KRX 종가)로 덮어쓴다.
    15:30 뒤 토스 현재가에는 NXT 애프터마켓 체결이 섞일 수 있어서다.
    """
    rows = toss_store.rows(
        "SELECT b.symbol, SUM(b.value), MAX(b.t), (SELECT c FROM toss_bars_1m x WHERE x.date=b.date AND x.symbol=b.symbol "
        "AND x.session='krx' ORDER BY x.t DESC LIMIT 1) FROM toss_bars_1m b WHERE b.date=? AND b.session='krx' GROUP BY b.symbol", (date,))
    if not rows:
        return {"symbols": 0}
    t_max = max(int(r[2]) for r in rows)
    asof = day_open_ts(date) - 9 * 3600 + 60 * t_max
    n = quote_store.write_values(date, {r[0]: r[1] or 0 for r in rows}, asof)
    closed = 0
    if final:
        closed = quote_store.write_close(date, {r[0]: int(r[3]) for r in rows if r[3]}, int(time.time()))
    quote_store.set_meta("last_values", {"date": date, "asof": asof, "symbols": n, "final": final, "closed": closed})
    return {"symbols": n, "asof": asof, "final": final, "closed": closed}


def sync_index_from_toss(client: TossClient, quote_store: QuoteStore, *, label: str = "end", now: float | None = None,
                         max_pages: int = 4) -> dict[str, Any]:
    """KOSPI·KOSDAQ 지수 1분봉(토스)으로 최근 거래일의 마지막 값·전일 종가·등락률을 quotes_meta 'last_index' 에 남긴다.

    최신 봉부터 거꾸로 받아 전 거래일 봉이 하나 보이면 멈춘다(전일 종가 = 전 거래일 마지막 봉 종가). 진행 중 봉은 쓰지 않는다.
    키움 수집기는 코스피만 받으므로 코스닥 지수는 여기서만 생긴다(토스 키는 토스 워커만 쓴다)."""
    from .toss import INDEX_CODES

    now = time.time() if now is None else now
    out: dict[str, Any] = {}
    for code in INDEX_CODES:
        bars: dict[tuple[str, int], float] = {}
        cur = None
        try:
            for _ in range(max_pages):
                cs, nb = client.index_candles(code, before=cur)
                for x in cs:
                    start = x.ts - 60 if label == "end" else x.ts
                    if start + 60 > now:  # 진행 중 봉
                        continue
                    end = datetime.fromtimestamp(start + 60, tz=KST)
                    bars[(datetime.fromtimestamp(start, tz=KST).date().isoformat(), end.hour * 60 + end.minute)] = x.c
                if len({d for d, _ in bars}) >= 2 or not cs or not nb:
                    break
                cur = nb
        except TossError as e:
            out[code] = {"error": e.safe_message}
            continue
        if not bars:
            out[code] = {"error": "no_bars"}
            continue
        (d, t) = max(bars)
        older = [k for k in bars if k[0] < d]
        pk = max(older) if older else None
        pc = bars[pk] if pk else None
        v = bars[(d, t)]
        out[code] = {"date": d, "t": t, "value": round(v, 2), "prev_close": None if pc is None else round(pc, 2),
                     "prev_date": pk[0] if pk else None,
                     "change_pct": round((v / pc - 1) * 100, 3) if pc else None, "at": int(now)}
    old = quote_store.get_meta("last_index") or {}
    keep = {k: v for k, v in out.items() if "error" not in v}
    if keep:
        quote_store.set_meta("last_index", {**old, **keep})
    return out
