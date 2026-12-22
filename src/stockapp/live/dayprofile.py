"""로컬에서 정리한 날의 요약(toss.db). 1분봉을 지운 뒤에도 추세 기준표(직전 20거래일)를 NAS 없이 같은 값으로 만들기 위한 사전 집계.

- toss_day_profile: 날짜·종목별 정규장 시·고·저·종가와 1분 거래량 391칸(zlib). 지우기 직전에 그날 1분봉에서 만든다.
- toss_purged: 정리한 날 표시. 토스 워커는 이 날을 다시 받지 않고, 조회는 이 날을 'NAS 에 있는 날'로 본다(자료 없음이 아님).
두 표 모두 관리자가 정리를 실행할 때만 쓴다. 표가 없으면(정리한 적 없음) 기존 동작과 완전히 같다.
"""

from __future__ import annotations

import sqlite3
import zlib
from array import array
from typing import Any

T_OPEN, NMIN = 541, 391
KEEP_PROFILES = 60       # 요약을 남기는 최근 정리일 수(추세 기준표 20일 + 백테스트 여유)

SCHEMA = """
CREATE TABLE IF NOT EXISTS toss_purged (
  date TEXT PRIMARY KEY, state TEXT NOT NULL, rows INTEGER, started_at INTEGER NOT NULL, finished_at INTEGER);
CREATE TABLE IF NOT EXISTS toss_day_profile (
  date TEXT NOT NULL, symbol TEXT NOT NULL, o INTEGER NOT NULL, h INTEGER NOT NULL, l INTEGER NOT NULL, c INTEGER NOT NULL, vol BLOB NOT NULL,
  PRIMARY KEY (date, symbol)) WITHOUT ROWID;
"""


def _rows(con: Any, sql: str, p: tuple = ()) -> list[tuple]:
    try:
        return con.execute(sql, p).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise


def purged_dates(con: Any) -> list[str]:
    """정리했거나 정리 중인 날(오름차순)."""
    return [r[0] for r in _rows(con, "SELECT date FROM toss_purged ORDER BY date")]


def pack(vol: list[int]) -> bytes:
    return zlib.compress(array("q", vol).tobytes(), 6)


def unpack(b: bytes) -> array:
    a = array("q")
    a.frombytes(zlib.decompress(b))
    return a


def build(con: Any, date: str) -> int:
    """그날 정규장 1분봉 → 종목별 요약(호출한 쪽의 트랜잭션 안에서). 반환: 종목 수."""
    out: list[tuple] = []
    sym, o, h, l, c, vol = None, 0, 0, 0, 0, [0] * NMIN

    def close() -> None:
        if sym is not None:
            out.append((date, sym, o, h, l, c, pack(vol)))

    for s, t, bo, bh, bl, bc, v in con.execute(
            "SELECT symbol, t, o, h, l, c, volume FROM toss_bars_1m WHERE date=? AND session='krx' ORDER BY symbol, t", (date,)):
        if s != sym:
            close()
            sym, o, h, l, vol = s, bo, bh, bl, [0] * NMIN
        h, l, c = max(h, bh), min(l, bl), bc
        vol[min(NMIN - 1, max(0, t - T_OPEN))] += v
    close()
    con.executemany("INSERT OR REPLACE INTO toss_day_profile VALUES (?,?,?,?,?,?,?)", out)
    return len(out)


def symbols(con: Any, date: str) -> list[str]:
    return [r[0] for r in _rows(con, "SELECT symbol FROM toss_day_profile WHERE date=? ORDER BY symbol", (date,))]


def load(con: Any, days: list[str], symbol: str) -> dict[str, tuple[int, int, int, int, array]]:
    if not days:
        return {}
    return {r[0]: (r[1], r[2], r[3], r[4], unpack(r[5])) for r in _rows(
        con, f"SELECT date, o, h, l, c, vol FROM toss_day_profile WHERE symbol=? AND date IN ({','.join('?' * len(days))})", (symbol, *days))}


def prune(con: Any, keep: int = KEEP_PROFILES) -> int:
    """오래된 요약만 비운다(NAS 원본에서 다시 만들 수 있음). 정리 표시(toss_purged)는 남긴다."""
    ds = [r[0] for r in con.execute("SELECT DISTINCT date FROM toss_day_profile ORDER BY date DESC")]
    return con.execute("DELETE FROM toss_day_profile WHERE date<?", (ds[keep - 1],)).rowcount if len(ds) > keep else 0
