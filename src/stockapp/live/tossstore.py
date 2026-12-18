"""토스 분봉 저장소(분석용). 화면용 Hot DB(stockapp.db)와 다른 SQLite 파일(toss.db)에 둔다.

- 웹 화면 경로(/api/market 등)는 이 파일을 열지 않는다. 키움 수집기와 쓰기 잠금을 다투지도 않는다.
- 최근 toss_keep_1m_days 거래일은 1분봉(toss_bars_1m). 그보다 오래된 날은 NAS 이관·대조 뒤 archive-nas 가 지운다(5분봉 묶기는 기본 끔).
  묶기(compact)는 하루 한 번 장 마감 뒤: 오래된 날짜의 1분봉을 5분봉으로 합쳐 넣고 그 날짜의 1분봉을 지운다.

봉 시각(끝 기준)
  - t = 봉이 끝나는 시각, 그날 00:00(KST)부터의 분. 예) 09:00~09:01 봉 → t=541(09:01), 장 마감 단일가(15:30 시작) → t=931(15:31).
  - 5분봉 구간: 1분봉 끝 시각 t 가 (T-5, T] 인 봉을 모아 끝 시각 T(5의 배수)로 둔다.
    예) 09:01~09:05 끝 봉 → T=09:05, 15:26~15:30 → 15:30, 마감 단일가 15:31 → 15:35(혼자), NXT 15:41~15:45 → 15:45.
  - session: 'krx' = 정규장(1분봉 t 541~931, 5분봉 T 545~935), 'nxt' = 그 밖(넥스트레이드 프리·애프터마켓).
  - 거래대금(value)은 토스가 주지 않아 종가×거래량 추정이다(5분봉은 그 합).
  - 토스 시세는 KRX·NXT 통합으로 보인다(정규장 거래량에 NXT 체결이 섞일 수 있음).
"""

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Any, Iterable

KRX_1M = (541, 931)   # 09:01 ~ 15:31 (끝 시각)
KRX_5M = (545, 935)

SCHEMA = """
CREATE TABLE IF NOT EXISTS toss_bars_1m (
  date TEXT NOT NULL, symbol TEXT NOT NULL, t INTEGER NOT NULL,
  o INTEGER NOT NULL, h INTEGER NOT NULL, l INTEGER NOT NULL, c INTEGER NOT NULL,
  volume INTEGER NOT NULL, value INTEGER NOT NULL, session TEXT NOT NULL, avail INTEGER NOT NULL,
  PRIMARY KEY (date, symbol, t)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS toss_bars_5m (
  date TEXT NOT NULL, symbol TEXT NOT NULL, t INTEGER NOT NULL,
  o INTEGER NOT NULL, h INTEGER NOT NULL, l INTEGER NOT NULL, c INTEGER NOT NULL,
  volume INTEGER NOT NULL, value INTEGER NOT NULL, bars INTEGER NOT NULL, session TEXT NOT NULL,
  PRIMARY KEY (date, symbol, t)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS toss_state (
  symbol TEXT PRIMARY KEY, cursor TEXT, reached_date TEXT, target_from TEXT,
  exhausted INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0,
  cool_until INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS toss_meta (k TEXT PRIMARY KEY, v TEXT);
"""

COLS_1M = ["date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "session", "avail"]
COLS_5M = ["date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "bars", "session"]


def session_1m(t: int) -> str:
    return "krx" if KRX_1M[0] <= t <= KRX_1M[1] else "nxt"


def session_5m(t: int) -> str:
    return "krx" if KRX_5M[0] <= t <= KRX_5M[1] else "nxt"


def bucket_5m(t: int) -> int:
    return -(-t // 5) * 5


def hhmm(t: int) -> str:
    return f"{t // 60:02d}:{t % 60:02d}"


def aggregate_5m(rows: Iterable[tuple]) -> list[tuple]:
    """1분봉 (symbol, t, o, h, l, c, volume, value) — symbol·t 순 정렬 — 을 5분봉 행(COLS_5M 에서 date 뺀 순서)으로."""
    out: list[tuple] = []
    cur: list | None = None
    for s, t, o, h, l, c, v, val in rows:
        b = bucket_5m(t)
        if cur is not None and cur[0] == s and cur[1] == b:
            cur[3] = max(cur[3], h)
            cur[4] = min(cur[4], l)
            cur[5] = c
            cur[6] += v
            cur[7] += val
            cur[8] += 1
        else:
            if cur is not None:
                out.append((*cur, session_5m(cur[1])))
            cur = [s, b, o, h, l, c, v, val, 1]
    if cur is not None:
        out.append((*cur, session_5m(cur[1])))
    return out


class TossStore:
    def __init__(self, path: str, *, timeout_s: float = 30.0) -> None:
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=timeout_s)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self._lock = threading.RLock()

    def close(self) -> None:
        self.conn.close()

    # ---------------------------------------------------------------- 기본
    def rows(self, sql: str, params: Iterable[Any] = ()) -> list[tuple]:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        r = self.rows(sql, params)
        return r[0][0] if r else None

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).rowcount

    def get_meta(self, k: str) -> str | None:
        return self.scalar("SELECT v FROM toss_meta WHERE k=?", (k,))

    def set_meta(self, k: str, v: str) -> None:
        self.execute("INSERT INTO toss_meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))

    # ---------------------------------------------------------------- 쓰기
    def write_1m(self, rows: list[tuple]) -> int:
        """rows: COLS_1M 순서. 같은 (date, symbol, t) 는 새 값으로 바꾼다(진행 중이던 봉은 저장하지 않으므로 확정값끼리의 갱신)."""
        if not rows:
            return 0
        q = ",".join("?" for _ in COLS_1M)
        upd = ",".join(f"{c}=excluded.{c}" for c in COLS_1M[3:])
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(f"INSERT INTO toss_bars_1m ({','.join(COLS_1M)}) VALUES ({q}) "
                                      f"ON CONFLICT(date, symbol, t) DO UPDATE SET {upd}", rows)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return len(rows)

    def save_state(self, row: dict[str, Any]) -> None:
        cols = ["symbol", "cursor", "reached_date", "target_from", "exhausted", "errors", "cool_until", "last_error", "updated_at"]
        q = ",".join("?" for _ in cols)
        upd = ",".join(f"{c}=excluded.{c}" for c in cols[1:])
        self.execute(f"INSERT INTO toss_state ({','.join(cols)}) VALUES ({q}) ON CONFLICT(symbol) DO UPDATE SET {upd}",
                     [row.get(c) for c in cols])

    # ---------------------------------------------------------------- 묶기
    def dates_1m(self) -> list[str]:
        return [r[0] for r in self.rows("SELECT DISTINCT date FROM toss_bars_1m ORDER BY date")]

    def compact_date(self, date: str) -> dict[str, int]:
        """한 날짜의 1분봉을 5분봉으로 합쳐 넣고(같은 칸은 새 값으로) 그 날짜 1분봉을 지운다. 한 트랜잭션."""
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                src = self.conn.execute("SELECT symbol, t, o, h, l, c, volume, value FROM toss_bars_1m WHERE date=? ORDER BY symbol, t",
                                        (date,)).fetchall()
                agg = aggregate_5m(src)
                q = ",".join("?" for _ in COLS_5M)
                upd = ",".join(f"{c}=excluded.{c}" for c in COLS_5M[3:])
                self.conn.executemany(f"INSERT INTO toss_bars_5m ({','.join(COLS_5M)}) VALUES ({q}) "
                                      f"ON CONFLICT(date, symbol, t) DO UPDATE SET {upd}", [(date, *r) for r in agg])
                n_del = self.conn.execute("DELETE FROM toss_bars_1m WHERE date=?", (date,)).rowcount
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return {"date": date, "bars_1m": len(src), "bars_5m": len(agg), "deleted_1m": n_del}

    def compact(self, keep_from: str) -> list[dict[str, int]]:
        """keep_from(1분봉으로 남길 가장 오래된 거래일)보다 이전 날짜를 모두 5분봉으로."""
        return [self.compact_date(d) for d in self.dates_1m() if d < keep_from]

    # ---------------------------------------------------------------- 읽기(분석용)
    def bars(self, symbol: str, date_from: str, date_to: str | None = None, *, interval: str = "1m",
             session: str | None = "krx") -> list[dict[str, Any]]:
        """분석용 읽기. interval='1m' 은 1분봉 표만, '5m' 은 5분봉 표 + (아직 1분봉인 날은) 1분봉을 즉석으로 묶은 값.
        session='krx'(기본) 정규장만, 'nxt' 그 밖만, None 전부. t 는 봉 끝 시각(분), hhmm 문자열을 함께 준다."""
        date_to = date_to or date_from
        dates = sorted({r[0] for r in self.rows(
            "SELECT DISTINCT date FROM toss_bars_1m WHERE date BETWEEN ? AND ? UNION SELECT DISTINCT date FROM toss_bars_5m WHERE date BETWEEN ? AND ?",
            (date_from, date_to, date_from, date_to))})
        out: list[dict[str, Any]] = []
        for d in dates:
            if interval == "1m":
                rs = self.rows("SELECT t, o, h, l, c, volume, value, session FROM toss_bars_1m WHERE date=? AND symbol=? ORDER BY t", (d, symbol))
                out += [{"date": d, "t": t, "hhmm": hhmm(t), "o": o, "h": h, "l": l, "c": c, "volume": v, "value": val, "session": se}
                        for t, o, h, l, c, v, val, se in rs]
            elif interval == "5m":
                rs = self.rows("SELECT t, o, h, l, c, volume, value, bars, session FROM toss_bars_5m WHERE date=? AND symbol=? ORDER BY t", (d, symbol))
                if not rs:
                    src = self.rows("SELECT symbol, t, o, h, l, c, volume, value FROM toss_bars_1m WHERE date=? AND symbol=? ORDER BY t", (d, symbol))
                    rs = [r[1:] for r in aggregate_5m(src)]
                out += [{"date": d, "t": t, "hhmm": hhmm(t), "o": o, "h": h, "l": l, "c": c, "volume": v, "value": val, "bars": n, "session": se}
                        for t, o, h, l, c, v, val, n, se in rs]
            else:
                raise ValueError("interval 은 1m 또는 5m")
        if session:
            out = [r for r in out if r["session"] == session]
        return out

    def summary(self) -> dict[str, Any]:
        one = self.query("SELECT date, COUNT(DISTINCT symbol) AS symbols, COUNT(*) AS bars FROM toss_bars_1m GROUP BY date ORDER BY date DESC")
        five = self.query("SELECT MIN(date) AS first, MAX(date) AS last, COUNT(DISTINCT date) AS days, COUNT(*) AS bars FROM toss_bars_5m")
        size = sum(os.path.getsize(self.path + x) for x in ("", "-wal") if os.path.exists(self.path + x))
        return {"path": self.path, "size_mb": round(size / 1e6, 1), "days_1m": one, "five_min": five[0] if five else None}
