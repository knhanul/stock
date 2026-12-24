"""야후 파이낸스(Yahoo Finance) 원자재 선물 일별 시세 — API 키 없이 공개 chart API 로 받아 별도 DB 파일에 저장한다.

- 주소: https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=..&period2=..&interval=1d (실패하면 query2 로 한 번 더)
- 야후는 urllib 기본 User-Agent 를 429 로 막는다(2026-12-20 OVH 실측, testcheck 와 같은 방식). 브라우저 모양 User-Agent 를 보낸다.
- 여러 종목을 잇달아 부를 때는 호출 사이를 조금 띄우고, 429 면 잠깐 기다렸다가 한 번만 다시 부른다.
- range=max 는 월봉으로 내려오므로 쓰지 않고 period1=0&period2=지금 으로 2000년부터의 일봉을 받는다.
- 저장: <data_dir>/yahoo.db (화면 DB stockapp.db·토스 DB 와 분리한 새 파일). 기존 DB 파일·표는 건드리지 않는다.
  yahoo_daily(symbol, trade_date) 기본키로 UPSERT 하므로 다시 받아도 중복되지 않는다.
- 이 모듈은 스스로 호출하지 않는다. 화면의 버튼과 매일 자동 수집(autocollect.yahoo_daily, D-172)이 부른다. 주문·계좌 API 없음.
"""
from __future__ import annotations

import math
import os
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from stockp0.http import UrllibTransport

from .timeutil import KST

HOSTS = ("query1", "query2")
YAHOO_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
HEADERS = {"User-Agent": YAHOO_UA, "Accept": "application/json"}
GAP_S = 0.35
RETRY_WAIT_S = 2.0
TIMEOUT_S = 15.0
DB_FILE = "yahoo.db"

# (심볼, 이름, 분류, 단위 표기)
COMMODITIES: tuple[tuple[str, str, str, str], ...] = (
    ("CL=F", "WTI 원유", "에너지", "USD/배럴"),
    ("BZ=F", "브렌트유", "에너지", "USD/배럴"),
    ("NG=F", "천연가스", "에너지", "USD/MMBtu"),
    ("GC=F", "금", "귀금속", "USD/트로이온스"),
    ("SI=F", "은", "귀금속", "USD/트로이온스"),
    ("HG=F", "구리", "산업금속", "USD/파운드"),
    ("ZC=F", "옥수수", "농산물", "USd/부셸"),
    ("ZS=F", "대두", "농산물", "USd/부셸"),
    ("ZW=F", "밀", "농산물", "USd/부셸"),
)
BY_SYMBOL = {c[0]: c for c in COMMODITIES}
PERIODS: dict[str, tuple[str, int | None]] = {
    "1mo": ("1개월", 31), "3mo": ("3개월", 92), "1y": ("1년", 366), "5y": ("5년", 366 * 5), "max": ("전체", None),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS yahoo_daily (
  symbol TEXT NOT NULL, trade_date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL NOT NULL, volume INTEGER,
  currency TEXT, unit TEXT, name TEXT, fetched_at INTEGER NOT NULL,
  PRIMARY KEY (symbol, trade_date));
CREATE TABLE IF NOT EXISTS yahoo_sync (
  symbol TEXT PRIMARY KEY, name TEXT, yahoo_name TEXT, currency TEXT, unit TEXT,
  last_synced_at INTEGER, last_period TEXT, last_status TEXT, last_message TEXT,
  market_price REAL, market_time INTEGER);
"""


class YahooError(Exception):
    def __init__(self, message: str, status: int | None = None, kind: str = "provider_error") -> None:
        super().__init__(message)
        self.status = status
        self.kind = kind


class Busy(Exception):
    pass


def chart_url(host: str, symbol: str, period1: int, period2: int) -> str:
    q = urllib.parse.urlencode({"period1": period1, "period2": period2, "interval": "1d", "includePrePost": "false"})
    return f"https://{host}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol, safe='')}?{q}"


def period_bounds(period: str, now: int) -> tuple[int, int]:
    if period not in PERIODS:
        raise ValueError(f"기간은 {', '.join(PERIODS)} 중 하나여야 합니다")
    days = PERIODS[period][1]
    return (0 if days is None else max(0, now - days * 86400)), now + 86400


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _tz(meta: dict[str, Any]):
    try:
        return ZoneInfo(str(meta.get("exchangeTimezoneName")))
    except Exception:  # noqa: BLE001
        off = meta.get("gmtoffset")
        return timezone(timedelta(seconds=int(off))) if isinstance(off, (int, float)) else timezone.utc


def parse_chart(body: Any, symbol: str) -> dict[str, Any]:
    if not isinstance(body, dict) or not isinstance(body.get("chart"), dict):
        raise YahooError("야후 응답 형식이 올바르지 않습니다(JSON 아님)")
    ch = body["chart"]
    if ch.get("error"):
        e = ch["error"] if isinstance(ch["error"], dict) else {}
        raise YahooError(f"야후 오류 {e.get('code') or ''} {e.get('description') or ''}".strip())
    res = (ch.get("result") or [None])[0]
    if not isinstance(res, dict):
        raise YahooError(f"{symbol} 자료가 응답에 없습니다", kind="no_data")
    meta = res.get("meta") or {}
    tz = _tz(meta)
    ts = res.get("timestamp") or []
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0] or {}
    rows: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for n, t in enumerate(ts):
        def at(k: str):
            arr = q.get(k) or []
            return _num(arr[n]) if n < len(arr) else None
        close = at("close")
        if close is None:
            continue
        vol = at("volume")
        d = datetime.fromtimestamp(int(t), tz).date().isoformat()
        row = {"date": d, "open": at("open"), "high": at("high"), "low": at("low"), "close": close,
               "volume": None if vol is None else int(vol)}
        if d in seen:  # 같은 거래일이 두 번 오면 뒤의 값
            rows[seen[d]] = row
        else:
            seen[d] = len(rows)
            rows.append(row)
    rows.sort(key=lambda r: r["date"])
    rmt = meta.get("regularMarketTime")
    return {"rows": rows, "meta": {
        "symbol": meta.get("symbol") or symbol,
        "name": meta.get("longName") or meta.get("shortName"),
        "currency": meta.get("currency"),
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
        "market_price": _num(meta.get("regularMarketPrice")),
        "market_time": int(rmt) if isinstance(rmt, (int, float)) else None,
    }}


class YahooClient:
    def __init__(self, transport=None, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.tr = transport or UrllibTransport()
        self.sleep = sleep
        self.clock = clock
        self._last = 0.0

    def _pace(self) -> None:
        wait = GAP_S - (self.clock() - self._last)
        if self._last and wait > 0:
            self.sleep(wait)
        self._last = self.clock()

    def fetch(self, symbol: str, period1: int, period2: int) -> dict[str, Any]:
        problems: list[str] = []
        limited = False
        for attempt in (1, 2):
            for host in HOSTS:
                self._pace()
                try:
                    resp = self.tr.request("GET", chart_url(host, symbol, period1, period2), dict(HEADERS), None, TIMEOUT_S)
                except Exception as e:  # noqa: BLE001
                    problems.append(f"{host}: {type(e).__name__}")
                    continue
                if resp.status == 200:
                    out = parse_chart(resp.body, symbol)
                    out["host"] = host
                    return out
                if resp.status == 404:
                    raise YahooError(f"{symbol} 종목을 찾을 수 없습니다(status=404)", status=404)
                problems.append(f"{host}: status={resp.status}")
                limited = limited or resp.status == 429
            if limited and attempt == 1:
                self.sleep(RETRY_WAIT_S)
                continue
            break
        msg = "야후 파이낸스 조회 실패 · " + ", ".join(problems)
        if limited:
            raise YahooError(msg + " (호출 제한 429 · 잠시 뒤 다시)", status=429, kind="rate_limited")
        if problems and all("status=" not in p for p in problems):
            raise YahooError(msg, kind="network")
        raise YahooError(msg)


def _r(v: float | None, n: int = 4) -> float | None:
    return None if v is None else round(v, n)


def _kst(ts: int | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d %H:%M KST")


class YahooStore:
    """<data_dir>/yahoo.db. 처음 쓸 때 파일을 만들고 표를 만든다(CREATE TABLE IF NOT EXISTS)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def _c(self) -> sqlite3.Connection:
        if self._conn is None:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            c = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=30.0)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            for stmt in SCHEMA.split(";"):
                if stmt.strip():
                    c.execute(stmt)
            self._conn = c
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def q(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._c().execute(sql, params).fetchall()]

    def save(self, symbol: str, rows: list[dict[str, Any]], meta: dict[str, Any], period: str, now: int) -> dict[str, int]:
        _, name, _, unit = BY_SYMBOL[symbol]
        cur = meta.get("currency")
        with self._lock:
            c = self._c()
            before = c.execute("SELECT COUNT(*) FROM yahoo_daily WHERE symbol=?", (symbol,)).fetchone()[0]
            c.execute("BEGIN IMMEDIATE")
            try:
                c.executemany(
                    "INSERT INTO yahoo_daily (symbol, trade_date, open, high, low, close, volume, currency, unit, name, fetched_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol, trade_date) DO UPDATE SET open=excluded.open, high=excluded.high, "
                    "low=excluded.low, close=excluded.close, volume=excluded.volume, currency=excluded.currency, unit=excluded.unit, "
                    "name=excluded.name, fetched_at=excluded.fetched_at",
                    [(symbol, r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"], cur, unit, name, now) for r in rows])
                c.execute(
                    "INSERT INTO yahoo_sync (symbol, name, yahoo_name, currency, unit, last_synced_at, last_period, last_status, last_message, market_price, market_time) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET yahoo_name=excluded.yahoo_name, currency=excluded.currency, "
                    "last_synced_at=excluded.last_synced_at, last_period=excluded.last_period, last_status=excluded.last_status, "
                    "last_message=excluded.last_message, market_price=excluded.market_price, market_time=excluded.market_time",
                    (symbol, name, meta.get("name"), cur, unit, now, period, "저장", f"{len(rows)}건 받음", meta.get("market_price"), meta.get("market_time")))
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
            after = c.execute("SELECT COUNT(*) FROM yahoo_daily WHERE symbol=?", (symbol,)).fetchone()[0]
        return {"received": len(rows), "new": after - before, "updated": len(rows) - (after - before), "stored_total": after}

    def mark_failed(self, symbol: str, period: str, message: str, now: int) -> None:
        _, name, _, unit = BY_SYMBOL[symbol]
        with self._lock:
            self._c().execute(
                "INSERT INTO yahoo_sync (symbol, name, unit, last_period, last_status, last_message) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(symbol) DO UPDATE SET last_period=excluded.last_period, last_status=excluded.last_status, last_message=excluded.last_message",
                (symbol, name, unit, period, "실패", message[:300]))  # 마지막 성공 시각(last_synced_at)은 유지

    def status(self) -> list[dict[str, Any]]:
        agg = {r["symbol"]: r for r in self.q(
            "SELECT symbol, COUNT(*) n, MIN(trade_date) first_date, MAX(trade_date) last_date, MAX(fetched_at) fetched_at FROM yahoo_daily GROUP BY symbol")}
        sync = {r["symbol"]: r for r in self.q("SELECT * FROM yahoo_sync")}
        out = []
        for sym, name, group, unit in COMMODITIES:
            a, s = agg.get(sym) or {}, sync.get(sym) or {}
            out.append({"symbol": sym, "name": name, "group": group, "unit": unit, "currency": s.get("currency"),
                        "stored_rows": a.get("n", 0), "first_date": a.get("first_date"), "last_date": a.get("last_date"),
                        "last_synced_at": s.get("last_synced_at"), "last_synced_kst": _kst(s.get("last_synced_at")),
                        "last_status": s.get("last_status"), "last_message": s.get("last_message"), "last_period": s.get("last_period")})
        return out

    def bars(self, symbol: str, start_date: str | None) -> list[dict[str, Any]]:
        if start_date:
            return self.q("SELECT trade_date AS date, open, high, low, close, volume FROM yahoo_daily WHERE symbol=? AND trade_date>=? ORDER BY trade_date",
                          (symbol, start_date))
        return self.q("SELECT trade_date AS date, open, high, low, close, volume FROM yahoo_daily WHERE symbol=? ORDER BY trade_date", (symbol,))

    def prev_close_before(self, symbol: str, d: str) -> float | None:
        r = self.q("SELECT close FROM yahoo_daily WHERE symbol=? AND trade_date<? ORDER BY trade_date DESC LIMIT 1", (symbol, d))
        return r[0]["close"] if r else None


class YahooService:
    def __init__(self, data_dir: str, client: YahooClient | None = None, wall: Callable[[], float] = time.time) -> None:
        self.store = YahooStore(os.path.join(data_dir, DB_FILE))
        self.client = client or YahooClient()
        self.wall = wall
        self._run = threading.Lock()

    def catalog(self) -> dict[str, Any]:
        return {"commodities": self.store.status(),
                "periods": [{"id": k, "label": v[0]} for k, v in PERIODS.items()],
                "db_file": DB_FILE,
                "note": "야후 파이낸스 공개 chart API(키 필요 없음). 받은 일별 시세는 서버 DB(yahoo.db)에 저장해 다시 볼 수 있습니다."}

    def _symbols(self, symbols: Any) -> list[str]:
        if symbols in (None, [], "all"):
            return [c[0] for c in COMMODITIES]
        if not isinstance(symbols, list):
            raise ValueError("symbols 는 목록이어야 합니다")
        bad = [s for s in symbols if s not in BY_SYMBOL]
        if bad:
            raise ValueError(f"지원하지 않는 원자재: {', '.join(map(str, bad))}")
        return [c[0] for c in COMMODITIES if c[0] in symbols]

    def sync(self, symbols: Any = None, period: str = "1y") -> dict[str, Any]:
        syms = self._symbols(symbols)
        now = int(self.wall())
        p1, p2 = period_bounds(period, now)
        if not self._run.acquire(blocking=False):
            raise Busy("다른 야후 파이낸스 조회가 진행 중입니다. 끝난 뒤 다시 눌러 주세요")
        try:
            results = []
            for sym in syms:
                try:
                    got = self.client.fetch(sym, p1, p2)
                    if not got["rows"]:
                        raise YahooError("받은 일별 자료가 없습니다", kind="no_data")
                    saved = self.store.save(sym, got["rows"], got["meta"], period, now)
                    results.append({"symbol": sym, "status": "저장", "host": got.get("host"), **saved})
                except YahooError as e:
                    self.store.mark_failed(sym, period, str(e), now)
                    results.append({"symbol": sym, "status": "실패", "reason": str(e), "kind": e.kind})
        finally:
            self._run.release()
        data = self.stored(syms, period)
        data["sync"] = {"requested_at": now, "requested_kst": _kst(now), "period": period, "results": results,
                        "ok": sum(r["status"] == "저장" for r in results), "failed": sum(r["status"] != "저장" for r in results)}
        return data

    def stored(self, symbols: Any = None, period: str = "1y") -> dict[str, Any]:
        """DB 에 저장된 자료만 읽는다(야후 호출 없음)."""
        syms = self._symbols(symbols)
        now = int(self.wall())
        if period not in PERIODS:
            raise ValueError(f"기간은 {', '.join(PERIODS)} 중 하나여야 합니다")
        days = PERIODS[period][1]
        start = None if days is None else datetime.fromtimestamp(now - days * 86400, KST).date().isoformat()
        st = {s["symbol"]: s for s in self.store.status()}
        items = []
        for sym in syms:
            rows = self.store.bars(sym, start)
            info = dict(st[sym])
            summ: dict[str, Any] = {}
            if rows:
                last = rows[-1]
                prev = rows[-2]["close"] if len(rows) >= 2 else self.store.prev_close_before(sym, last["date"])
                chg = None if prev is None else last["close"] - prev
                pct = None if (prev in (None, 0) or chg is None) else chg / prev * 100
                summ = {"latest_close": _r(last["close"]), "latest_date": last["date"], "previous_close": _r(prev),
                        "change": _r(chg), "change_pct": _r(pct, 2)}
            items.append(info | summ | {"count": len(rows), "rows": rows})
        return {"source": "db", "period": period, "period_label": PERIODS[period][0], "from": start, "items": items,
                "storage": list(st.values()), "read_at": now, "read_kst": _kst(now)}
