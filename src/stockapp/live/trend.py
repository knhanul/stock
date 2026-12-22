"""전 종목 장중 추세(분봉 최대 10분 지연 + 현재가 1분) — 토스 워커가 계산해 quotes.db 에 쓴다.

실시간 매매 판단(키움 실시간)과 따로, 10분 늦어도 의미가 있는 '흐름'만 본다. 화면 서버는 결과 표만 읽기 전용으로 연다.

1단계
  - 야간 기준표(trend_ref): 종목별 지난 20거래일 같은 시각 누적 거래량 평균(391칸), 전일 고·저·종, 20일 고·저, 하루 평균 폭.
    장 마감 채우기(close) 뒤 계산. 종목 하나씩 읽어(스트리밍) 메모리를 적게 쓴다. 워커가 새로 뜨면 기준표가 낡았을 때 다시 만든다.
  - 오늘 분봉 요약: 10분 채우기마다 오늘 정규장 1분봉을 종목별 배열로 다시 읽어 둔다(약 1초).
  - 1분 추세표(trend_now): 현재가 바퀴(1분)마다 30·60분 상승률, 당일 고점과의 거리·신고가, VWAP 위치, 오전·오후,
    거래 가속(분모 하한), 기울기·R², 평소 대비 거래량, 분봉 지연(lag). 분봉이 LAG_MAX 분 넘게 늦은 종목은 뺀다.
2단계
  - 시장 국면(trend_market): 유동성 통과 종목의 30분 상승 비율·VWAP 위 비율 → 허용/주의/차단, 두 바퀴 연속일 때만 바꿈.
    분봉이 30분 넘게 늦으면 '알 수 없음'.
  - 상대강도: 시장(거래대금 가중 30분 상승률)·소속 테마 중 가장 강한 테마 평균과의 차이.
  - 테마 순환(trend_theme): 구성 5종목 이상 테마의 30분 평균, 두 바퀴 평균 순위와 30분 전 순위.
  - 유동성 하한: 최근 30분 분당 평균 거래대금 LIQ_MIN 이상만 국면·후보에 넣는다.
거래대금은 토스가 주지 않아 종가×거래량 추정이다.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
import time
from array import array
from bisect import bisect_right
from datetime import datetime
from typing import Any

from ..timeutil import KST, day_open_ts
from . import dayprofile

log = logging.getLogger("stockapp.trend")

T_OPEN, T_CLOSE = 541, 931       # 정규장 1분봉 끝 시각(분)
NMIN = T_CLOSE - T_OPEN + 1      # 391칸
LAG_MAX = 30                     # 분봉이 이보다 늦은 종목은 추세에서 뺀다(분)
LIQ_MIN = 3e7                    # 유동성 하한: 최근 30분 분당 평균 거래대금(원)
ACC_FLOOR = 3e8                  # 거래 가속 분모 하한: 직전 30분 거래대금(원)
REF_DAYS = 20
RV_MIN_DAYS = 5                  # 평소 대비 거래량은 과거 5일 이상일 때만
THEME_MIN = 5
REGIME_MIN = 20                  # 국면 계산에 필요한 유동성 통과 종목 수
KINDS = ("stock", "preferred")
KEEP_DAYS = 5                    # 국면·테마 시계열 보관 거래일

SCHEMA = """
CREATE TABLE IF NOT EXISTS trend_ref (
  symbol TEXT PRIMARY KEY, base_date TEXT NOT NULL, days INTEGER NOT NULL, prev_date TEXT,
  prev_h INTEGER, prev_l INTEGER, prev_c INTEGER, hi20 INTEGER, lo20 INTEGER, range_pct REAL, prof BLOB);
CREATE TABLE IF NOT EXISTS trend_now (
  symbol TEXT PRIMARY KEY, date TEXT NOT NULL, at INTEGER NOT NULL, bar_t INTEGER NOT NULL, lag INTEGER NOT NULL,
  price INTEGER NOT NULL, day_pct REAL, ret30 REAL, ret60 REAL, am REAL, pm REAL, hod_gap REAL, new_high INTEGER,
  vwap_gap REAL, acc REAL, rv REAL, slope_h REAL, r2 REAL, vpm REAL, v30 INTEGER, atr1m REAL,
  gap_prev_hi REAL, gap_hi20 REAL, rs_mkt REAL, rs_theme REAL, liquid INTEGER NOT NULL, score REAL);
CREATE TABLE IF NOT EXISTS trend_market (
  date TEXT NOT NULL, at INTEGER NOT NULL, state TEXT NOT NULL, raw TEXT NOT NULL, up30 REAL, above_vwap REAL, near_high REAL,
  mkt_ret30 REAL, n_liquid INTEGER NOT NULL, n_symbols INTEGER NOT NULL, bars_asof INTEGER, PRIMARY KEY (date, at));
CREATE TABLE IF NOT EXISTS trend_theme (
  date TEXT NOT NULL, at INTEGER NOT NULL, theme_id TEXT NOT NULL, n INTEGER NOT NULL, ret30 REAL, avg2 REAL, up30 REAL,
  above_vwap REAL, value30 INTEGER, rank INTEGER NOT NULL, PRIMARY KEY (date, at, theme_id));
CREATE TABLE IF NOT EXISTS quotes_meta (k TEXT PRIMARY KEY, v TEXT);
"""

NOW_COLS = ["symbol", "date", "at", "bar_t", "lag", "price", "day_pct", "ret30", "ret60", "am", "pm", "hod_gap", "new_high",
            "vwap_gap", "acc", "rv", "slope_h", "r2", "vpm", "v30", "atr1m", "gap_prev_hi", "gap_hi20", "rs_mkt", "rs_theme",
            "liquid", "score"]


def minute_of(ts: int) -> int:
    return int((ts + 9 * 3600) % 86400 // 60)


def hhmm(t: int | None) -> str | None:
    return None if t is None else f"{t // 60:02d}:{t % 60:02d}"


def _pct(a: float | None, b: float | None, nd: int = 2) -> float | None:
    if not a or not b:
        return None
    return round((a / b - 1) * 100, nd)


class SymBars:
    """한 종목의 오늘 정규장 1분봉(끝 시각 오름차순)."""
    __slots__ = ("o", "t", "h", "l", "c", "v", "val")

    def __init__(self) -> None:
        self.o = 0
        self.t, self.h, self.l, self.c = array("i"), array("q"), array("q"), array("q")
        self.v, self.val = array("q"), array("q")

    def close_at(self, x: int) -> int | None:
        i = bisect_right(self.t, x) - 1
        return self.c[i] if i >= 0 else None

    def range_sum(self, arr, lo: int, hi: int) -> int:
        """끝 시각 lo < t <= hi 인 봉의 합."""
        a, b = bisect_right(self.t, lo), bisect_right(self.t, hi)
        return sum(arr[a:b])


def load_day_bars(toss_path: str, date: str) -> dict[str, SymBars]:
    out: dict[str, SymBars] = {}
    if not os.path.exists(toss_path):
        return out
    con = sqlite3.connect(f"file:{toss_path}?mode=ro", uri=True, timeout=10.0)
    try:
        cur: SymBars | None = None
        sym = None
        for s, t, o, h, l, c, v, val in con.execute(
                "SELECT symbol, t, o, h, l, c, volume, value FROM toss_bars_1m WHERE date=? AND session='krx' ORDER BY symbol, t", (date,)):
            if s != sym:
                sym, cur = s, SymBars()
                cur.o = o
                out[s] = cur
            cur.t.append(t), cur.h.append(h), cur.l.append(l), cur.c.append(c), cur.v.append(v), cur.val.append(val)
    finally:
        con.close()
    return out


def ref_days(con, base_date: str, n: int = REF_DAYS) -> list[str]:
    """base_date 포함 그 이전 1분봉 날짜 n개(오름차순). 인덱스로 하루씩 거슬러 찾는다. 로컬에서 정리한 날(요약 보유)도 센다."""
    purged = dayprofile.purged_dates(con)
    days, d = [], base_date
    while len(days) < n:
        r = con.execute("SELECT MAX(date) FROM toss_bars_1m WHERE date<=?", (d,)).fetchone()
        i = bisect_right(purged, d)
        x = max((r[0] if r and r[0] else ""), purged[i - 1] if i else "")
        if not x:
            break
        days.append(x)
        d = datetime.fromordinal(datetime.fromisoformat(x).toordinal() - 1).date().isoformat()
    return sorted(days)


def compute_ref(con, days: list[str], symbol: str) -> dict[str, Any] | None:
    """한 종목의 기준값: days(과거 거래일) 정규장 1분봉으로 같은 시각 누적 거래량 평균(391칸)·전일 고저종·기간 고저·하루 평균 폭."""
    if not days:
        return None
    per: dict[str, list[tuple]] = {}
    for d, t, o, h, l, c, v in con.execute(
            f"SELECT date, t, o, h, l, c, volume FROM toss_bars_1m WHERE date IN ({','.join('?' * len(days))}) "
            "AND symbol=? AND session='krx' ORDER BY date, t", (*days, symbol)):
        per.setdefault(d, []).append((t, o, h, l, c, v))
    pre = dayprofile.load(con, [d for d in days if d not in per], symbol) if len(per) < len(days) else {}  # 로컬에서 정리한 날
    if not per and not pre:
        return None
    ds = sorted([*per, *pre])
    prof = array("f", [0.0] * NMIN)
    daily = []
    for d in ds:
        if d in pre:
            acc = 0
            for k, v in enumerate(pre[d][4]):
                acc += v
                prof[k] += acc
            daily.append(pre[d][:4])
            continue
        bs = per[d]
        acc, i = 0, 0
        for k in range(NMIN):
            m = T_OPEN + k
            while i < len(bs) and bs[i][0] <= m:
                acc += bs[i][5]
                i += 1
            prof[k] += acc
        daily.append((bs[0][1], max(x[2] for x in bs), min(x[3] for x in bs), bs[-1][4]))
    for k in range(NMIN):
        prof[k] /= len(ds)
    last = daily[-1]
    rng = [(h - l) / c * 100 for (_, h, l, c) in daily if c]
    return {"days": len(ds), "prev_date": ds[-1], "prev_h": last[1], "prev_l": last[2], "prev_c": last[3],
            "hi20": max(x[1] for x in daily), "lo20": min(x[2] for x in daily),
            "range_pct": round(sum(rng) / len(rng), 3) if rng else None, "prof": prof}


def _fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx == 0 or syy == 0:
        return 0.0, 0.0
    return sxy / sxx, sxy * sxy / (sxx * syy)


def symbol_trend(b: SymBars, price: int, prev_close: int | None, now_min: int, ref: dict | None) -> dict[str, Any]:
    """종목 하나의 추세 값. now_min = 현재가 시각(분, 정규장 끝 시각 931 로 자름)."""
    T = b.t[-1]
    lag = max(0, now_min - T)
    P = price
    c30, c60 = b.close_at(now_min - 30), b.close_at(now_min - 60)
    hod = max(b.h)
    vol, val = sum(b.v), sum(b.val)
    vwap = val / vol if vol else None
    v_last = b.range_sum(b.val, T - 30, T)
    v_prev = b.range_sum(b.val, T - 60, T - 30)
    span = min(30, T - T_OPEN + 1)
    acc = round(v_last / max(v_prev, ACC_FLOOR), 2) if T - T_OPEN >= 59 else None
    a = bisect_right(b.t, T - 60)
    base = prev_close or b.o
    slope_h = r2 = None
    if len(b.t) - a >= 10 and base:
        xs = [float(x) for x in b.t[a:]] + [float(now_min)]
        ys = [c / base for c in b.c[a:]] + [P / base]
        sl, rr = _fit(xs, ys)
        slope_h, r2 = round(sl * 60 * 100, 2), round(rr, 2)
    k = bisect_right(b.t, T - 30)
    tr = [max(b.h[i], b.c[i - 1]) - min(b.l[i], b.c[i - 1]) for i in range(max(1, k), len(b.t))]
    atr1m = round(sum(tr) / len(tr) / P * 100, 3) if tr and P else None
    c720 = b.close_at(720) if T >= 720 else None
    rv = None
    if ref and ref.get("prof") is not None and ref["days"] >= RV_MIN_DAYS:
        pv = ref["prof"][min(NMIN - 1, T - T_OPEN)]
        if pv > 0:
            rv = round(vol / pv, 2)
    return {
        "bar_t": T, "lag": lag, "price": P, "day_pct": _pct(P, prev_close), "ret30": _pct(P, c30), "ret60": _pct(P, c60),
        "am": _pct(c720, b.o), "pm": _pct(P, c720) if c720 else None,
        "hod_gap": round((P / max(hod, P) - 1) * 100, 2), "new_high": 1 if P > hod else 0,
        "vwap_gap": _pct(P, vwap), "acc": acc, "rv": rv, "slope_h": slope_h, "r2": r2,
        "vpm": round(v_last / span) if span > 0 else 0, "v30": v_last, "atr1m": atr1m,
        "gap_prev_hi": _pct(P, ref.get("prev_h")) if ref else None, "gap_hi20": _pct(P, ref.get("hi20")) if ref else None,
    }


def raw_regime(up30: float | None, above_vwap: float | None, n_liquid: int, bars_lag: int | None) -> str:
    if bars_lag is None or bars_lag > LAG_MAX or n_liquid < REGIME_MIN or up30 is None or above_vwap is None:
        return "알 수 없음"
    if up30 >= 0.55 and above_vwap >= 0.50:
        return "허용"
    if up30 <= 0.40 and above_vwap <= 0.40:
        return "차단"
    return "주의"


def next_state(prev: dict | None, raw: str, date: str) -> dict:
    """두 바퀴 연속 같은 판정일 때만 국면을 바꾼다. '알 수 없음'은 바로 반영, 날이 바뀌면 처음 판정 그대로."""
    if not prev or prev.get("date") != date or raw == "알 수 없음" or prev.get("state") == "알 수 없음":
        return {"date": date, "state": raw, "pending": None, "n": 0}
    if raw == prev["state"]:
        return {"date": date, "state": raw, "pending": None, "n": 0}
    n = prev["n"] + 1 if prev.get("pending") == raw else 1
    if n >= 2:
        return {"date": date, "state": raw, "pending": None, "n": 0}
    return {"date": date, "state": prev["state"], "pending": raw, "n": n}


def _z(vals: dict[str, float | None]) -> dict[str, float]:
    v = [x for x in vals.values() if x is not None]
    if len(v) < 2:
        return {k: 0.0 for k in vals}
    m = sum(v) / len(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / len(v)) or 1.0
    return {k: (max(-3.0, min(3.0, (x - m) / sd)) if x is not None else -3.0) for k, x in vals.items()}


class TrendEngine:
    def __init__(self, settings, db, toss_path: str, quotes_path: str, *, wall=time.time) -> None:
        self.s, self.db, self.toss_path, self.path = settings, db, toss_path, quotes_path
        self.wall = wall
        self.conn = sqlite3.connect(quotes_path, check_same_thread=False, isolation_level=None, timeout=10.0)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._ref_lock = threading.Lock()
        self.bars: dict[str, SymBars] = {}
        self.bars_date: str | None = None
        self.ref: dict[str, dict] = {}
        self._meta_cache: tuple[float, dict, dict] | None = None
        self.last: dict[str, Any] | None = None
        self.load_ref()

    # ------------------------------------------------------------ meta
    def set_meta(self, k: str, v: Any) -> None:
        with self._lock:
            self.conn.execute("INSERT INTO quotes_meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                              (k, json.dumps(v, ensure_ascii=False, default=str)))

    def get_meta(self, k: str) -> Any:
        r = self.conn.execute("SELECT v FROM quotes_meta WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else None

    # ------------------------------------------------------------ 1단계: 야간 기준표

    def build_ref(self, base_date: str, *, symbols: list[str] | None = None) -> dict[str, Any]:
        """base_date 포함 그 이전 20거래일로 기준표를 다시 만든다(종목 하나씩 읽음)."""
        with self._ref_lock:
            t0 = time.monotonic()
            con = sqlite3.connect(f"file:{self.toss_path}?mode=ro", uri=True, timeout=30.0)
            try:
                days = ref_days(con, base_date)
                if not days:
                    return {"symbols": 0, "days": 0}
                if symbols is None:
                    symbols = [r[0] for r in self.db.rows("SELECT symbol FROM symbols WHERE kind IN ('stock','preferred','etf') ORDER BY symbol")]
                batch, n = [], 0
                for s in symbols:
                    r = compute_ref(con, days, s)
                    if r is None:
                        continue
                    batch.append((s, base_date, r["days"], r["prev_date"], r["prev_h"], r["prev_l"], r["prev_c"], r["hi20"],
                                  r["lo20"], r["range_pct"], r["prof"].tobytes()))
                    n += 1
                    if len(batch) >= 200:
                        self._write_ref(batch)
                        batch = []
                if batch:
                    self._write_ref(batch)
            finally:
                con.close()
            with self._lock:
                self.conn.execute("DELETE FROM trend_ref WHERE base_date<>?", (base_date,))
            res = {"base_date": base_date, "days": len(days), "from": days[0], "symbols": n, "seconds": round(time.monotonic() - t0, 1),
                   "at": int(self.wall())}
            self.set_meta("trend_ref", res)
            self.load_ref()
            return res

    def _write_ref(self, rows: list[tuple]) -> None:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany("INSERT OR REPLACE INTO trend_ref VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def load_ref(self) -> None:
        ref = {}
        for s, base, days, pd, ph, pl, pc, hi, lo, rng, prof in self.conn.execute(
                "SELECT symbol, base_date, days, prev_date, prev_h, prev_l, prev_c, hi20, lo20, range_pct, prof FROM trend_ref"):
            a = array("f")
            if prof:
                a.frombytes(prof)
            ref[s] = {"base_date": base, "days": days, "prev_date": pd, "prev_h": ph, "prev_l": pl, "prev_c": pc, "hi20": hi,
                      "lo20": lo, "range_pct": rng, "prof": a if len(a) == NMIN else None}
        self.ref = ref

    def ref_due(self, base_date: str) -> bool:
        m = self.get_meta("trend_ref") or {}
        return not self.ref or (m.get("base_date") or "") < base_date

    # ------------------------------------------------------------ 1단계: 오늘 분봉 요약
    def reload_bars(self, date: str) -> int:
        t0 = time.monotonic()
        self.bars = load_day_bars(self.toss_path, date)
        self.bars_date = date
        log.info("추세 분봉 요약 %s: %d종목 %.1f초", date, len(self.bars), time.monotonic() - t0)
        return len(self.bars)

    def _symbols_themes(self, date: str) -> tuple[dict[str, str], dict[str, list[str]]]:
        now = time.monotonic()
        if self._meta_cache and now - self._meta_cache[0] < 300:
            return self._meta_cache[1], self._meta_cache[2]
        kinds = {s: k for s, k in self.db.rows("SELECT symbol, kind FROM symbols")}
        mem: dict[str, list[str]] = {}
        for t, s in self.db.rows("SELECT theme_id, symbol FROM theme_membership WHERE valid_from<=? AND (valid_to IS NULL OR ?<valid_to)",
                                 (date, date)):
            mem.setdefault(t, []).append(s)
        self._meta_cache = (now, kinds, mem)
        return kinds, mem

    # ------------------------------------------------------------ 1·2단계: 1분 추세
    def update(self, date: str, at: int | None = None, *, final: bool = False) -> dict[str, Any]:
        t0 = time.monotonic()
        at = int(at if at is not None else self.wall())
        if self.bars_date != date:
            self.reload_bars(date)
        bars = self.bars
        now_min = min(minute_of(at), T_CLOSE)
        quotes = self.conn.execute("SELECT symbol, price, prev_close, price_ts FROM quotes WHERE date=?", (date,)).fetchall()
        kinds, mem = self._symbols_themes(date)
        rows: dict[str, dict[str, Any]] = {}
        excluded = 0
        for s, price, pc, pts in quotes:
            b = bars.get(s)
            if b is None or not price or pts is None and not final:
                continue
            r = symbol_trend(b, price, pc, now_min, self.ref.get(s))
            if r["lag"] > LAG_MAX:
                excluded += 1
                continue
            r["liquid"] = 1 if kinds.get(s) in KINDS and r["vpm"] >= LIQ_MIN else 0
            rows[s] = r
        bars_asof = max((b.t[-1] for b in bars.values()), default=None)  # 분봉이 어디까지 들어왔나(종목 제외와 무관)
        bars_lag = now_min - bars_asof if bars_asof is not None else None
        liq = [s for s, r in rows.items() if r["liquid"] and r["ret30"] is not None]
        n = len(liq)
        up30 = round(sum(1 for s in liq if rows[s]["ret30"] > 0) / n, 3) if n else None
        above = round(sum(1 for s in liq if (rows[s]["vwap_gap"] or 0) > 0) / n, 3) if n else None
        near = round(sum(1 for s in liq if rows[s]["hod_gap"] >= -1.0) / n, 3) if n else None
        wsum = sum(rows[s]["v30"] for s in liq)
        mkt30 = round(sum(rows[s]["ret30"] * rows[s]["v30"] for s in liq) / wsum, 3) if wsum else None
        raw = raw_regime(up30, above, n, bars_lag)
        st = next_state(self.get_meta("trend_state"), raw, date)
        # 테마 순환
        prev = {t: v for t, v in self.conn.execute(
            "SELECT theme_id, ret30 FROM trend_theme WHERE date=? AND at=(SELECT MAX(at) FROM trend_theme WHERE date=? AND at<?)",
            (date, date, at))}
        ago = {t: rk for t, rk in self.conn.execute(
            "SELECT theme_id, rank FROM trend_theme WHERE date=? AND at=(SELECT MAX(at) FROM trend_theme WHERE date=? AND at<=?)",
            (date, date, at - 1800))}
        th = []
        for t, ms in mem.items():
            xs = [rows[s] for s in ms if s in rows and kinds.get(s) in KINDS and rows[s]["ret30"] is not None]
            if len(xs) < THEME_MIN:
                continue
            r30 = sum(x["ret30"] for x in xs) / len(xs)
            avg2 = (r30 + prev[t]) / 2 if prev.get(t) is not None else r30
            th.append({"theme_id": t, "n": len(xs), "ret30": round(r30, 3), "avg2": round(avg2, 3),
                       "up30": round(sum(1 for x in xs if x["ret30"] > 0) / len(xs), 3),
                       "above_vwap": round(sum(1 for x in xs if (x["vwap_gap"] or 0) > 0) / len(xs), 3),
                       "value30": sum(x["v30"] for x in xs)})
        th.sort(key=lambda r: (-r["avg2"], r["theme_id"]))
        for i, r in enumerate(th):
            r["rank"] = i + 1
        th_r30 = {r["theme_id"]: r["ret30"] for r in th}
        best: dict[str, float] = {}
        for t, ms in mem.items():
            if t in th_r30:
                for s in ms:
                    if s not in best or th_r30[t] > best[s]:
                        best[s] = th_r30[t]
        for s, r in rows.items():
            r["rs_mkt"] = round(r["ret30"] - mkt30, 2) if r["ret30"] is not None and mkt30 is not None else None
            r["rs_theme"] = round(r["ret30"] - best[s], 2) if r["ret30"] is not None and s in best else None
            r["score"] = None
        # 추세 후보 점수(유동성 통과만): 0.4·30분 상승 + 0.4·거래(평소 대비, 없으면 가속) + 0.2·가장 강한 테마
        if len(liq) >= 2:
            zr = _z({s: rows[s]["ret30"] for s in liq})
            zv = _z({s: (rows[s]["rv"] if rows[s]["rv"] is not None else rows[s]["acc"]) for s in liq})
            zt = _z({s: best.get(s) for s in liq})
            for s in liq:
                rows[s]["score"] = round(0.4 * zr[s] + 0.4 * zv[s] + 0.2 * zt[s], 3)
        recs = [tuple([s, date, at] + [r.get(c) for c in NOW_COLS[3:]]) for s, r in rows.items()]
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.execute("DELETE FROM trend_now")
                self.conn.executemany(f"INSERT INTO trend_now ({','.join(NOW_COLS)}) VALUES ({','.join('?' * len(NOW_COLS))})", recs)
                self.conn.execute("INSERT OR REPLACE INTO trend_market VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                  (date, at, st["state"], raw, up30, above, near, mkt30, n, len(rows), bars_asof))
                self.conn.executemany("INSERT OR REPLACE INTO trend_theme VALUES (?,?,?,?,?,?,?,?,?,?)",
                                      [(date, at, r["theme_id"], r["n"], r["ret30"], r["avg2"], r["up30"], r["above_vwap"], r["value30"], r["rank"])
                                       for r in th])
                old = [d for (d,) in self.conn.execute("SELECT DISTINCT date FROM trend_market ORDER BY date DESC")][KEEP_DAYS:]
                for d in old:
                    self.conn.execute("DELETE FROM trend_market WHERE date=?", (d,))
                    self.conn.execute("DELETE FROM trend_theme WHERE date=?", (d,))
                self.conn.execute("INSERT INTO quotes_meta (k, v) VALUES ('trend_state', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                                  (json.dumps(st, ensure_ascii=False),))
                self.last = {"date": date, "at": at, "now_min": now_min, "bars_asof": bars_asof, "bars_lag": bars_lag, "symbols": len(rows),
                             "excluded_lag": excluded, "liquid": n, "themes": len(th), "state": st["state"], "raw": raw, "final": final,
                             "ref_symbols": len(self.ref), "seconds": round(time.monotonic() - t0, 2)}
                self.conn.execute("INSERT INTO quotes_meta (k, v) VALUES ('trend_last', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                                  (json.dumps(self.last, ensure_ascii=False),))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return self.last


def start_ref_build(engine: TrendEngine, base_date: str) -> threading.Thread:
    def run() -> None:
        try:
            r = engine.build_ref(base_date)
            log.info("추세 기준표 %s", json.dumps(r, ensure_ascii=False))
            print(f"추세 기준표: {r}", flush=True)
        except Exception as e:  # noqa: BLE001
            log.warning("추세 기준표 실패: %s: %s", type(e).__name__, e)
            engine.set_meta("trend_error", {"at": int(time.time()), "error": f"ref {type(e).__name__}: {e}"[:300]})
    th = threading.Thread(target=run, name="trend-ref", daemon=True)
    th.start()
    return th


def day_minute_ts(date: str, m: int) -> int:
    return day_open_ts(date) - 9 * 3600 + 60 * m


__all__ = ["TrendEngine", "start_ref_build", "symbol_trend", "raw_regime", "next_state", "load_day_bars", "KST"]
