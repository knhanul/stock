"""과거 같은 시각의 시장 흐름과 비교(STOCK-FLOW-01).

- 원본은 NAS 의 추세 기록(trend_market_hist: 과거 분봉으로 다시 계산, trend_market: 당시 기록)과 토스 코스피 1분봉이다.
  토스 워커가 하루 한 번 10분 간격 요약만 quotes.db trend_past 로 가져온다. 화면은 이 로컬 요약만 읽는다(NAS 접속 없음).
- 닮은 날은 그 시각까지 알 수 있던 값(30분 상승 비율·VWAP 위 비율·시장 30분 등락·코스피 등락)으로만 고른다.
  그 뒤 마감까지의 움직임(to_close)은 고른 다음에 붙이는 결과이며 고르는 데 쓰지 않는다.
"""

from __future__ import annotations

import os
import sqlite3
import statistics
import threading
import time
from typing import Any

from .live.trend import minute_of

GRID_MIN = 10
GRID = tuple(range(570, 921, GRID_MIN))     # 09:30~15:20
MATCH_MIN = 5                               # 그 시각 값이 없으면 이만큼 앞까지만 찾는다
MIN_DAYS = 60
SIMILAR_N = 20
FEATURES = (("up30", "30분 상승 비율"), ("above_vwap", "VWAP 위 비율"), ("mkt_ret30", "시장 30분 등락"), ("idx_pct", "코스피 등락"))
COLS = ("date", "t", "src", "state", "up30", "above_vwap", "mkt_ret30", "idx_pct", "to_close")
SCHEMA = """CREATE TABLE IF NOT EXISTS trend_past (
  date TEXT NOT NULL, t INTEGER NOT NULL, src TEXT NOT NULL, state TEXT, up30 REAL, above_vwap REAL, mkt_ret30 REAL,
  idx_pct REAL, to_close REAL, PRIMARY KEY (t, date)) WITHOUT ROWID;"""
CHUNK_DAYS = 10


def _pick(vals: dict[int, Any], t: int) -> Any:
    """t 이전 MATCH_MIN 분 안의 가장 가까운 값. 뒤의 값은 쓰지 않는다."""
    return next((vals[x] for x in range(t, t - MATCH_MIN - 1, -1) if x in vals), None)


def day_rows(date: str, src: str, trend: dict[int, tuple], idx: dict[int, float], prev_close: float | None) -> list[tuple]:
    """하루치 요약. trend: 분 → (state, up30, above_vwap, mkt_ret30), idx: 봉 끝 분 → 코스피."""
    close = idx[max(idx)] if idx and max(idx) >= 930 else None     # 마감 단일가까지 있어야 마감값으로 본다
    out = []
    for t in GRID:
        x = _pick(trend, t)
        if x is None or x[1] is None:
            continue
        v = _pick(idx, t)
        out.append((date, t, src, *x, round((v / prev_close - 1) * 100, 3) if v and prev_close else None,
                    round((close / v - 1) * 100, 3) if v and close else None))
    return out


def sync(nas: Any, path: str, today: str, *, since: str, deadline: float) -> dict[str, Any]:
    """NAS 에만 있는 날을 최근부터 이어 붙인다(읽기 전용). 재계산 기록을 우선하고 없으면 당시 기록을 쓴다."""
    d10 = lambda v: str(v)[:10]  # noqa: E731
    con = sqlite3.connect(path, timeout=10.0, isolation_level=None)
    try:
        con.execute(SCHEMA)
        have = dict(con.execute("SELECT date, MIN(src) FROM trend_past GROUP BY date"))
        days: dict[str, str] = {}
        for table, src in (("trend_market", "live"), ("trend_market_hist", "hist")):
            days.update({d10(r[0]): src for r in nas.query(f"SELECT DISTINCT date FROM {table} WHERE date>=%s AND date<%s", (since, today))})
        todo = sorted((d for d, s in days.items() if d not in have or (s == "hist" and have[d] == "live")), reverse=True)
        done = 0
        while todo and time.time() < deadline:
            part, todo = todo[:CHUNK_DAYS], todo[CHUNK_DAYS:]
            lo, hi = min(part), max(part)
            before = nas.query("SELECT MAX(date) FROM toss_index_1m WHERE code='KOSPI' AND date<%s", (lo,))
            lo_idx = d10(before[0][0]) if before and before[0][0] else lo
            idx: dict[str, dict[int, float]] = {}
            for d, t, c in nas.query("SELECT date, t, c FROM toss_index_1m WHERE code='KOSPI' AND date BETWEEN %s AND %s AND t<=931", (lo_idx, hi)):
                idx.setdefault(d10(d), {})[int(t)] = float(c)
            seq = sorted(idx)
            rows: list[tuple] = []
            for table, src in (("trend_market", "live"), ("trend_market_hist", "hist")):
                if not any(days[d] == src for d in part):
                    continue
                got: dict[str, dict[int, tuple]] = {}
                for d, at, *v in nas.query(f"SELECT date, at, state, up30, above_vwap, mkt_ret30 FROM {table} WHERE date BETWEEN %s AND %s", (lo, hi)):
                    got.setdefault(d10(d), {})[minute_of(int(at))] = tuple(v)
                for d in part:
                    if days[d] == src:
                        i = seq.index(d) if d in idx else 0
                        p = idx[seq[i - 1]] if i > 0 else {}
                        rows += day_rows(d, src, got.get(d, {}), idx.get(d, {}), p[max(p)] if p and max(p) >= 930 else None)
            with con:
                con.execute("BEGIN")
                con.executemany("DELETE FROM trend_past WHERE date=?", [(d,) for d in part])
                con.executemany(f"INSERT INTO trend_past ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})", rows)
                con.execute("COMMIT")
            done += len(part)
        return {"days": done, "left": len(todo)}
    finally:
        con.close()


class PastCompare:
    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._cache: tuple[Any, list[dict[str, Any]]] | None = None

    def _past(self, t: int, before: str) -> list[dict[str, Any]]:
        key = (t, before, int(time.time() // 600))
        with self._lock:
            if self._cache and self._cache[0] == key:
                return self._cache[1]
            rows: list[dict[str, Any]] = []
            if os.path.exists(self.path):
                try:
                    con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=1.0)
                    try:
                        rows = [dict(zip(COLS, r)) for r in con.execute(f"SELECT {','.join(COLS)} FROM trend_past WHERE t=? AND date<? ORDER BY date", (t, before))]
                    finally:
                        con.close()
                except sqlite3.Error:
                    return []
            self._cache = (key, rows)
            return rows

    def compare(self, date: str, as_of: int, now: dict[str, Any]) -> dict[str, Any]:
        """now: FEATURES 의 지금 값(없으면 None). 닮은 날을 고를 때 쓸 수 있는 항목만 쓴다."""
        m = minute_of(as_of)
        if m < GRID[0]:
            return {"status": "early", "message": "09:30 부터 비교합니다(최근 30분 흐름이 필요합니다)."}
        t = min(GRID[-1], m // GRID_MIN * GRID_MIN)
        past = self._past(t, date)
        label = f"{t // 60:02d}:{t % 60:02d}"
        if len(past) < MIN_DAYS:
            return {"status": "short", "t": label, "days": len(past), "message": f"과거 같은 시각 기록이 {len(past)}일뿐이라 비교하지 않습니다({MIN_DAYS}일부터)."}
        feats = []
        for k, name in FEATURES:
            xs = [r[k] for r in past if r[k] is not None]
            v = now.get(k)
            if v is None or len(xs) < MIN_DAYS:
                continue
            sd = statistics.pstdev(xs)
            feats.append({"key": k, "name": name, "value": v, "median": round(statistics.median(xs), 3), "days": len(xs), "sd": sd,
                          "higher_than": round((sum(x < v for x in xs) + sum(x == v for x in xs) / 2) / len(xs), 3)})
        out = {"status": "ok", "t": label, "days": len(past), "from": past[0]["date"], "to": past[-1]["date"], "similar": None,
               "features": [{k: v for k, v in f.items() if k != "sd"} for f in feats]}
        use = [f for f in feats if f["sd"] > 0]
        if len(use) < 3:
            return out
        cand = [r for r in past if all(r[f["key"]] is not None for f in use)]
        cand.sort(key=lambda r: (sum(((r[f["key"]] - f["value"]) / f["sd"]) ** 2 for f in use), r["date"]))
        near = cand[:SIMILAR_N]
        ends = [r["to_close"] for r in near if r["to_close"] is not None]     # 고른 뒤에 붙이는 결과
        base = [r["to_close"] for r in past if r["to_close"] is not None]
        if len(ends) >= SIMILAR_N // 2:
            out["similar"] = {"n": len(ends), "up": sum(x > 0 for x in ends), "median": round(statistics.median(ends), 2), "min": min(ends), "max": max(ends),
                              "all_n": len(base), "all_up_ratio": round(sum(x > 0 for x in base) / len(base), 3), "all_median": round(statistics.median(base), 2),
                              "used": [f["name"] for f in use],
                              "days": [{"date": r["date"], "to_close": r["to_close"], "idx_pct": r["idx_pct"]} for r in near[:5]]}
        return out
