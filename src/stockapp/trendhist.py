"""추세 기록 재계산 — 과거 토스 1분봉으로 시장 국면(trend_market_hist)·테마 순위(trend_theme_hist)를 다시 만든다.

실시간 추세 엔진(live.trend.TrendEngine.update)과 같은 식을 1분 간격(step)으로 하루 내내 돌린다. 다른 점:
  - 분봉 지연 0분: 시각 m 에는 끝 시각이 m 이하인 봉만 쓰고, 현재가 = 그 시점 마지막 봉 종가.
  - 테마 구성은 계산 시점(지금) 기준. 과거 구성 기록이 없다(params 에 mem_now).
  - 지금 상장된 종목만(상장폐지 종목 없음, 생존 편향). 거래대금은 종가×거래량 추정(실시간과 같음).
자료 출처: 로컬 SQLite(toss.db 처럼 toss_bars_1m 표가 있는 파일) 또는 NAS(작업 파일에 21거래일씩 굴려 가며 담는다).
"""

from __future__ import annotations

import os
import sqlite3
import time
from bisect import bisect_right
from typing import Any, Callable, Iterable

from .live.trend import (KINDS, LAG_MAX, LIQ_MIN, REF_DAYS, T_CLOSE, T_OPEN, THEME_MIN, SymBars, _z, compute_ref, day_minute_ts,
                         load_day_bars, next_state, raw_regime, symbol_trend)

MARKET_COLS = ["date", "at", "state", "raw", "up30", "above_vwap", "near_high", "mkt_ret30", "n_liquid", "n_symbols", "bars_asof", "params"]
THEME_COLS = ["date", "at", "theme_id", "n", "ret30", "avg2", "up30", "above_vwap", "value30", "rank"]
BARS_COLS = ["date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "session", "avail"]


def params_label(step: int) -> str:
    return f"lag0-step{step}-mem_now"


def members(db) -> tuple[dict[str, str], dict[str, list[str]]]:
    """종목 종류, 지금 유효한 테마 구성(과거 구성 기록이 없어 현재 구성을 과거에도 쓴다)."""
    kinds = {s: k for s, k in db.rows("SELECT symbol, kind FROM symbols")}
    mem: dict[str, list[str]] = {}
    for t, s in db.rows("SELECT theme_id, symbol FROM theme_membership WHERE valid_to IS NULL"):
        mem.setdefault(t, []).append(s)
    return kinds, mem


def _cut(b: SymBars, i: int) -> SymBars:
    n = SymBars()
    n.o = b.o
    n.t, n.h, n.l, n.c, n.v, n.val = b.t[:i], b.h[:i], b.l[:i], b.c[:i], b.v[:i], b.val[:i]
    return n


def prior_days(con, date: str, n: int = REF_DAYS) -> list[str]:
    return [r[0] for r in con.execute("SELECT DISTINCT date FROM toss_bars_1m WHERE date<? ORDER BY date DESC LIMIT ?", (date, n))][::-1]


def replay_day(path: str, date: str, kinds: dict[str, str], mem: dict[str, list[str]], *, step: int = 1
               ) -> tuple[list[tuple], list[tuple], dict[str, Any]]:
    """하루치 (시장 국면 행, 테마 행, 요약). path 의 toss_bars_1m 에 그날과 그 전 거래일(최대 20일)이 있어야 기준값이 맞다."""
    t0 = time.monotonic()
    bars = load_day_bars(path, date)
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30.0)
    try:
        prev = prior_days(con, date)
        refs = {s: compute_ref(con, prev, s) for s in bars}
    finally:
        con.close()
    label = params_label(step)
    mk: list[tuple] = []
    tr: list[tuple] = []
    state: dict | None = None
    prev_r30: dict[str, float] = {}
    for m in range(T_OPEN, T_CLOSE + 1, step):
        at = day_minute_ts(date, m)
        rows: dict[str, dict[str, Any]] = {}
        for s, b in bars.items():
            i = bisect_right(b.t, m)
            if i == 0 or m - b.t[i - 1] > LAG_MAX:
                continue
            cut = _cut(b, i)
            rf = refs.get(s)
            r = symbol_trend(cut, cut.c[-1], rf["prev_c"] if rf else None, m, rf)
            r["liquid"] = 1 if kinds.get(s) in KINDS and r["vpm"] >= LIQ_MIN else 0
            rows[s] = r
        liq = [s for s, r in rows.items() if r["liquid"] and r["ret30"] is not None]
        n = len(liq)
        up30 = round(sum(1 for s in liq if rows[s]["ret30"] > 0) / n, 3) if n else None
        above = round(sum(1 for s in liq if (rows[s]["vwap_gap"] or 0) > 0) / n, 3) if n else None
        near = round(sum(1 for s in liq if rows[s]["hod_gap"] >= -1.0) / n, 3) if n else None
        wsum = sum(rows[s]["v30"] for s in liq)
        mkt30 = round(sum(rows[s]["ret30"] * rows[s]["v30"] for s in liq) / wsum, 3) if wsum else None
        raw = raw_regime(up30, above, n, 0)
        state = next_state(state, raw, date)
        mk.append((date, at, state["state"], raw, up30, above, near, mkt30, n, len(rows), m, label))
        th = []
        for t, ms in mem.items():
            xs = [rows[s] for s in ms if s in rows and kinds.get(s) in KINDS and rows[s]["ret30"] is not None]
            if len(xs) < THEME_MIN:
                continue
            r30 = sum(x["ret30"] for x in xs) / len(xs)
            avg2 = (r30 + prev_r30[t]) / 2 if prev_r30.get(t) is not None else r30
            th.append({"theme_id": t, "n": len(xs), "ret30": round(r30, 3), "avg2": round(avg2, 3),
                       "up30": round(sum(1 for x in xs if x["ret30"] > 0) / len(xs), 3),
                       "above_vwap": round(sum(1 for x in xs if (x["vwap_gap"] or 0) > 0) / len(xs), 3),
                       "value30": sum(x["v30"] for x in xs)})
        th.sort(key=lambda r: (-r["avg2"], r["theme_id"]))
        prev_r30 = {r["theme_id"]: r["ret30"] for r in th}
        for k, r in enumerate(th):
            tr.append((date, at, r["theme_id"], r["n"], r["ret30"], r["avg2"], r["up30"], r["above_vwap"], r["value30"], k + 1))
    summary = {"date": date, "symbols": len(bars), "ref_days": len(prev), "market_rows": len(mk), "theme_rows": len(tr),
               "seconds": round(time.monotonic() - t0, 1)}
    return mk, tr, summary


def write_day(nas, mk: list[tuple], tr: list[tuple], *, batch: int = 4000) -> None:
    """그날 재계산 결과로 바꾼다(지우고 넣기: 같은 날을 다른 조건으로 다시 돌려도 남는 행이 없게)."""
    if not mk:
        return
    d = mk[0][0]
    nas.execute("DELETE FROM trend_market_hist WHERE date=%s", (d,))
    nas.execute("DELETE FROM trend_theme_hist WHERE date=%s", (d,))
    for i in range(0, len(mk), batch):
        nas.upsert("trend_market_hist", MARKET_COLS, ["date", "at"], mk[i:i + batch])
    for i in range(0, len(tr), batch):
        nas.upsert("trend_theme_hist", THEME_COLS, ["date", "at", "theme_id"], tr[i:i + batch])
    nas.commit()


# ---------------------------------------------------------------- NAS 에서 굴려 가며 읽기
def nas_iter(nas, sql: str, params: tuple, size: int = 20000) -> Iterable[list[tuple]]:
    """큰 결과를 나눠 받는다(MySQL 은 서버 쪽 커서로 메모리에 다 올리지 않음)."""
    if nas.dialect == "mysql":
        import pymysql.cursors

        cur = nas.conn.cursor(pymysql.cursors.SSCursor)
    else:
        cur = nas.conn.cursor()
        sql = sql.replace("%s", "?")
    try:
        cur.execute(sql, params)
        while True:
            rows = cur.fetchmany(size)
            if not rows:
                return
            yield [tuple(r) for r in rows]
    finally:
        cur.close()


class WorkFile:
    """NAS 1분봉(정규장)을 날짜 단위로 담아 두는 로컬 작업 파일. 계산할 날 + 그 전 거래일 20일만 유지."""

    def __init__(self, path: str) -> None:
        from .live.tossstore import TossStore

        self.store = TossStore(path)
        self.path = path

    def dates(self) -> list[str]:
        return [r[0] for r in self.store.rows("SELECT DISTINCT date FROM toss_bars_1m ORDER BY date")]

    def keep_only(self, want: set[str]) -> None:
        for d in self.dates():
            if d not in want:
                self.store.execute("DELETE FROM toss_bars_1m WHERE date=?", (d,))

    def pull(self, nas, date: str) -> int:
        n = 0
        cols = ", ".join(f"`{c}`" if nas.dialect == "mysql" else c for c in BARS_COLS)
        for chunk in nas_iter(nas, f"SELECT {cols} FROM toss_bars_1m WHERE date=%s AND session='krx'", (date,)):
            n += self.store.write_1m([(str(r[0]),) + tuple(r[1:]) for r in chunk])
        return n

    def close(self) -> None:
        self.store.close()


def run_from_nas(nas, db, calendar: list[str], todo: list[str], work_path: str, *, step: int = 1, deadline: float | None = None,
                 progress: Callable[[str], None] | None = None, on_done: Callable[[str], None] | None = None) -> dict[str, Any]:
    """calendar: NAS 에 1분봉이 있는 거래일 전체(오름차순). todo: 계산할 날(오름차순). 날마다 작업 파일을 맞추고 계산 → NAS 기록."""
    say = progress or (lambda _m: None)
    kinds, mem = members(db)
    wf = WorkFile(work_path)
    done: list[dict[str, Any]] = []
    try:
        for d in todo:
            if deadline is not None and time.time() > deadline:
                break
            k = calendar.index(d) if d in calendar else None
            if k is None:
                continue
            want = set(calendar[max(0, k - REF_DAYS):k + 1])
            wf.keep_only(want)
            have = set(wf.dates())
            for x in sorted(want - have):
                wf.pull(nas, x)
            mk, tr, sm = replay_day(work_path, d, kinds, mem, step=step)
            write_day(nas, mk, tr)
            done.append(sm)
            say(f"추세 재계산 {d}: 종목 {sm['symbols']}, 기준 {sm['ref_days']}일, 국면 {sm['market_rows']}행, 테마 {sm['theme_rows']}행 ({sm['seconds']}초)")
            if on_done:
                on_done(d)
    finally:
        wf.close()
    return {"days": done}


def run_from_file(nas, db, path: str, dates: list[str], *, step: int = 1, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """로컬 파일(toss.db 등)에 그날과 그 전 거래일이 다 있을 때."""
    say = progress or (lambda _m: None)
    kinds, mem = members(db)
    out = []
    for d in dates:
        mk, tr, sm = replay_day(path, d, kinds, mem, step=step)
        write_day(nas, mk, tr)
        out.append(sm)
        say(f"추세 재계산 {d}: 종목 {sm['symbols']}, 기준 {sm['ref_days']}일, 국면 {sm['market_rows']}행, 테마 {sm['theme_rows']}행 ({sm['seconds']}초)")
    return {"days": out}


def work_path_for(settings) -> str:
    return os.path.join(settings.data_dir, "trend_hist_work.db")
