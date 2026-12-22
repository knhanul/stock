"""추세 백테스트(5단계) — 토스 과거 1분봉으로 장중 추세 지표를 '실제 지연'대로 다시 만들어 조건을 시험한다.

지연 재현
  - 시점 t(분, 봉 끝 시각 기준)의 추세 지표는 t−delay_min(기본 15분)까지 끝난 1분봉과 t 의 봉 종가(현재가 대용)로만 계산한다.
    실시간 계산과 같은 함수(live.trend.symbol_trend)를 써서 정의가 같다. 분봉이 30분 넘게 늦은 종목은 실시간처럼 뺀다.
  - 평소 대비 거래량·전일 고가·20일 고점은 그날 이전 거래일(최대 20일)만 쓴다(그날 자료 섞지 않음).
  - 국면(허용/주의/차단/알 수 없음)은 유동성 통과 종목(최근 30분 분당 거래대금 ≥ liquidity_min)으로 실시간과 같은 규칙.
    전환 확인은 t 와 t−1분 판정이 같을 때만 바꾸는 방식으로 근사한다(실시간은 1분 간격 두 바퀴).
  - 진입은 신호 다음 분(t+1) 봉 종가, 청산은 진입 뒤 30·60분 봉 종가와 그날 정규장 마지막 봉 종가. 비용(왕복)을 뺀 값도 준다.
  - 테마 강도는 그 시점 분봉이 있는 구성 종목의 30분 평균(실시간과 같음). 구성은 그날 유효한 소속만.
한계: 상장폐지 종목은 없음(생존 편향), 거래대금은 종가×거래량 추정, 토스 백필이 덜 된 종목은 과거 일수가 적다(표본 수를 함께 준다).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import statistics as stt
import threading
import time
import uuid
from bisect import bisect_right
from collections import OrderedDict
from datetime import datetime
from typing import Any

from .live.trend import KINDS, LAG_MAX, LIQ_MIN, RV_MIN_DAYS, THEME_MIN, T_CLOSE, T_OPEN, SymBars, _z, compute_ref, load_day_bars, \
    raw_regime, ref_days, symbol_trend
from .live import dayprofile
from .live.tossfeed import toss_db_path
from .mdnas import NasUnavailable, timed_query
from .timeutil import kst

HORIZONS = (30, 60)
MAX_DAYS = 30
REGIMES = ("허용", "주의", "차단", "알 수 없음")
FEATURE_VERSION = "tbt-1"


def hm(t: int) -> str:
    return f"{t // 60:02d}:{t % 60:02d}"


def parse_hm(s: str) -> int:
    h, m = map(int, str(s).split(":")[:2])
    return h * 60 + m


def _cut(b: SymBars, i: int) -> SymBars:
    n = SymBars()
    n.o = b.o
    n.t, n.h, n.l, n.c, n.v, n.val = b.t[:i], b.h[:i], b.l[:i], b.c[:i], b.v[:i], b.val[:i]
    return n


def _close_at(b: SymBars, x: int) -> int | None:
    return b.close_at(x)


class Params:
    """특징 계산에 영향을 주는 값(캐시 키)."""

    def __init__(self, delay_min: int = 15, step_min: int = 10, start: str = "09:40", end: str = "14:30", liquidity_min: float = LIQ_MIN) -> None:
        if not 10 <= int(delay_min) <= 30:
            raise ValueError("delay_min 은 10~30분")
        if not 5 <= int(step_min) <= 60:
            raise ValueError("step_min 은 5~60분")
        self.delay, self.step = int(delay_min), int(step_min)
        self.start, self.end = max(T_OPEN + 30, parse_hm(start)), min(T_CLOSE - 61, parse_hm(end))
        if self.start > self.end:
            raise ValueError("시작·끝 시각 범위 오류(09:31~14:30 안)")
        self.liq = float(liquidity_min)

    def key(self) -> tuple:
        return (FEATURE_VERSION, self.delay, self.step, self.start, self.end, self.liq)

    def times(self) -> list[int]:
        return list(range(self.start, self.end + 1, self.step))


def day_features(toss_path: str, main_db, date: str, p: Params, *, kinds: dict[str, str], names: dict[str, str],
                 bars: dict[str, SymBars] | None = None) -> dict[str, Any]:
    """하루치: 평가 시각마다 국면과 유동성 통과 종목의 지표·앞으로의 수익률. bars 를 주면(NAS 에서 읽은 날) 로컬 분봉 대신 쓴다."""
    t0 = time.monotonic()
    if bars is None:
        bars = load_day_bars(toss_path, date)
    mem: dict[str, list[str]] = {}
    for th, s in main_db.rows("SELECT theme_id, symbol FROM theme_membership WHERE valid_from<=? AND (valid_to IS NULL OR ?<valid_to)",
                              (date, date)):
        mem.setdefault(th, []).append(s)
    pref: dict[str, list[int]] = {}
    for s, b in bars.items():
        acc, a = 0, [0]
        for x in b.val:
            acc += x
            a.append(acc)
        pref[s] = a
    con = sqlite3.connect(f"file:{toss_path}?mode=ro", uri=True, timeout=30.0)
    refs: dict[str, dict | None] = {}
    try:
        prev_days = [d for d in ref_days(con, date, 21) if d < date][-20:]

        def ref(s: str) -> dict | None:
            if s not in refs:
                refs[s] = compute_ref(con, prev_days, s)
            return refs[s]

        def liquid_at(t: int) -> tuple[dict[str, tuple[int, int]], dict[str, float]]:
            """t 시점(분봉은 t−delay 까지): 지연 30분 이내 종목의 (자른 위치, 마지막 봉) · 30분 상승률(테마용)."""
            T = t - p.delay
            ok: dict[str, tuple[int, int]] = {}
            r30: dict[str, float] = {}
            for s, b in bars.items():
                i = bisect_right(b.t, T)
                if i == 0 or t - b.t[i - 1] > LAG_MAX:
                    continue
                ok[s] = (i, b.t[i - 1])
                P = b.close_at(t)
                c30 = b.c[bisect_right(b.t, t - 30, 0, i) - 1] if bisect_right(b.t, t - 30, 0, i) > 0 else None
                if P and c30:
                    r30[s] = (P / c30 - 1) * 100
            return ok, r30

        def snapshot(t: int, *, full: bool) -> dict[str, Any]:
            ok, r30 = liquid_at(t)
            rows: dict[str, dict] = {}
            for s, (i, Ts) in ok.items():
                if kinds.get(s) not in KINDS:
                    continue
                b = bars[s]
                a = bisect_right(b.t, Ts - 30, 0, i)
                span = min(30, Ts - T_OPEN + 1)
                if span <= 0 or (pref[s][i] - pref[s][a]) / span < p.liq:
                    continue
                P = b.close_at(t)
                rf = ref(s) if full else None
                r = symbol_trend(_cut(b, i), P, rf["prev_c"] if rf else None, t, rf)
                if r["ret30"] is None:
                    continue
                r["ref_days"] = rf["days"] if rf else 0
                rows[s] = r
            n = len(rows)
            up = sum(1 for r in rows.values() if r["ret30"] > 0) / n if n else None
            av = sum(1 for r in rows.values() if (r["vwap_gap"] or 0) > 0) / n if n else None
            return {"rows": rows, "r30": r30, "up30": up, "above_vwap": av, "n": n}

        out_times = []
        state = None
        for t in p.times():
            cur = snapshot(t, full=True)
            prev = snapshot(t - 1, full=False)
            raw = raw_regime(cur["up30"], cur["above_vwap"], cur["n"], p.delay)
            raw_prev = raw_regime(prev["up30"], prev["above_vwap"], prev["n"], p.delay)
            if state is None or raw == "알 수 없음" or raw == raw_prev:
                state = raw
            rows = cur["rows"]
            # 테마 강도(30분 평균, 구성 5종목 이상)·상대강도·점수 — 실시간과 같은 식
            th = {}
            for tid, ms in mem.items():
                xs = [cur["r30"][s] for s in ms if s in cur["r30"] and kinds.get(s) in KINDS]
                if len(xs) >= THEME_MIN:
                    th[tid] = sum(xs) / len(xs)
            best: dict[str, float] = {}
            for tid, ms in mem.items():
                if tid in th:
                    for s in ms:
                        if s not in best or th[tid] > best[s]:
                            best[s] = th[tid]
            wsum = sum(r["v30"] for r in rows.values())
            mkt30 = sum(r["ret30"] * r["v30"] for r in rows.values()) / wsum if wsum else None
            liq = list(rows)
            if len(liq) >= 2:
                zr = _z({s: rows[s]["ret30"] for s in liq})
                zv = _z({s: (rows[s]["rv"] if rows[s]["rv"] is not None else rows[s]["acc"]) for s in liq})
                zt = _z({s: best.get(s) for s in liq})
            items = []
            for s, r in rows.items():
                b = bars[s]
                entry = b.close_at(t + 1)
                fw = {}
                for h in HORIZONS:
                    x = b.close_at(t + 1 + h) if b.t[-1] >= t + 1 + h else None
                    fw[str(h)] = round((x / entry - 1) * 100, 3) if x and entry else None
                fw["close"] = round((b.c[-1] / entry - 1) * 100, 3) if entry and b.t[-1] >= T_CLOSE - 1 else None
                items.append({
                    "symbol": s, "ret30": r["ret30"], "ret60": r["ret60"], "day_pct": r["day_pct"], "vwap_gap": r["vwap_gap"],
                    "hod_gap": r["hod_gap"], "new_high": r["new_high"], "acc": r["acc"], "rv": r["rv"], "atr1m": r["atr1m"],
                    "gap_prev_hi": r["gap_prev_hi"], "gap_hi20": r["gap_hi20"], "vpm": r["vpm"], "lag": r["lag"], "ref_days": r["ref_days"],
                    "rs_mkt": round(r["ret30"] - mkt30, 3) if mkt30 is not None else None,
                    "rs_theme": round(r["ret30"] - best[s], 3) if s in best else None,
                    "score": round(0.4 * zr[s] + 0.4 * zv[s] + 0.2 * zt[s], 3) if len(liq) >= 2 else None,
                    "entry": entry, "fwd": fw})
            out_times.append({"t": t, "state": state, "raw": raw, "up30": cur["up30"], "above_vwap": cur["above_vwap"],
                              "n_liquid": cur["n"], "mkt_ret30": round(mkt30, 3) if mkt30 is not None else None, "items": items})
    finally:
        con.close()
    return {"date": date, "symbols": len(bars), "prev_days": len(prev_days), "times": out_times,
            "seconds": round(time.monotonic() - t0, 2)}


# ------------------------------------------------------------------ 조건·집계
COND_KEYS = {"ret30_min": ("ret30", ">="), "ret60_min": ("ret60", ">="), "rv_min": ("rv", ">="), "acc_min": ("acc", ">="),
             "rs_mkt_min": ("rs_mkt", ">="), "rs_theme_min": ("rs_theme", ">="), "vwap_gap_min": ("vwap_gap", ">="),
             "hod_gap_min": ("hod_gap", ">="), "day_pct_max": ("day_pct", "<=")}


def _match(it: dict, c: dict) -> bool:
    for k, (f, op) in COND_KEYS.items():
        v = c.get(k)
        if v is None or v == "":
            continue
        x = it.get(f)
        if x is None:
            return False
        if (op == ">=" and x < float(v)) or (op == "<=" and x > float(v)):
            return False
    if c.get("new_high") and not it.get("new_high"):
        return False
    if c.get("min_ref_days") and (it.get("ref_days") or 0) < int(c["min_ref_days"]):
        return False
    return True


def _stats(xs: list[float], cost: float) -> dict[str, Any]:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "avg": round(sum(xs) / len(xs), 3), "median": round(stt.median(xs), 3),
            "win": round(sum(1 for x in xs if x > 0) / len(xs), 3), "avg_net": round(sum(xs) / len(xs) - cost, 3),
            "win_net": round(sum(1 for x in xs if x > cost) / len(xs), 3),
            "p10": round(sorted(xs)[max(0, int(len(xs) * 0.1) - 1)], 3) if len(xs) >= 10 else None}


def evaluate(days: list[dict], cond: dict, *, names: dict[str, str], cost_pct: float = 0.21) -> dict[str, Any]:
    regimes = set(cond.get("regimes") or REGIMES)
    top_n = int(cond["top_n"]) if cond.get("top_n") else None
    once = cond.get("once_per_day") is not False  # 빠지면 하루 한 번
    sig, base = [], []
    per_day = []
    for d in days:
        seen: set[str] = set()
        n_day = 0
        for tm in d["times"]:
            ok_state = tm["state"] in regimes
            for it in tm["items"]:
                base.append((tm["state"], it["fwd"]))
            if not ok_state:
                continue
            cands = [it for it in tm["items"] if _match(it, cond)]
            if top_n:
                cands = sorted([c for c in cands if c["score"] is not None], key=lambda c: -c["score"])[:top_n]
            for it in cands:
                if once and it["symbol"] in seen:
                    continue
                seen.add(it["symbol"])
                n_day += 1
                sig.append({"date": d["date"], "t": hm(tm["t"]), "state": tm["state"], "name": names.get(it["symbol"]), **it})
        states = [tm["state"] for tm in d["times"]]
        per_day.append({"date": d["date"], "signals": n_day, "symbols_with_bars": d["symbols"], "prev_days": d["prev_days"],
                        "states": {s: states.count(s) for s in REGIMES if states.count(s)},
                        "avg60": _stats([x["fwd"]["60"] for x in sig if x["date"] == d["date"]], cost_pct).get("avg")})
    hz = [str(h) for h in HORIZONS] + ["close"]
    summ = {h: _stats([x["fwd"][h] for x in sig], cost_pct) for h in hz}
    baseline = {h: _stats([f[h] for st, f in base if st in regimes], cost_pct) for h in hz}
    by_state = {s: {h: _stats([x["fwd"][h] for x in sig if x["state"] == s], cost_pct) for h in hz} for s in REGIMES
                if any(x["state"] == s for x in sig)}
    hist = {"20일 이상": 0, "5~19일": 0, "5일 미만": 0}
    for x in sig:
        r = x["ref_days"] or 0
        hist["20일 이상" if r >= 20 else "5~19일" if r >= RV_MIN_DAYS else "5일 미만"] += 1
    sig.sort(key=lambda x: (x["date"], x["t"], -(x["score"] or -99)))
    return {"signals": len(sig), "days": len(days), "symbols": len({x["symbol"] for x in sig}), "summary": summ, "baseline": baseline,
            "by_state": by_state, "per_day": per_day, "history_days": hist,
            "rv_missing": sum(1 for x in sig if x["rv"] is None),
            "samples": [{k: x[k] for k in ("date", "t", "symbol", "name", "state", "ret30", "rv", "acc", "vwap_gap", "rs_mkt", "score", "ref_days",
                                           "entry")} | {"fwd": x["fwd"]} for x in sig[-300:]],
            "cost_pct": cost_pct}


# ------------------------------------------------------------------ 실행(백그라운드)·캐시
class BusyError(RuntimeError):
    pass


NAS_SYMBOLS = 200     # NAS 한 번 조회의 종목 수(응답 크기·제한시간)


def load_day_bars_nas(read, date: str, symbols: list[str]) -> dict[str, SymBars]:
    """로컬에서 정리한 날의 정규장 1분봉을 NAS 에서 종목 묶음으로 읽는다(load_day_bars 와 같은 모양)."""
    def fn(nas, limit_s, killer) -> dict[str, SymBars]:
        out: dict[str, SymBars] = {}
        for i in range(0, len(symbols), NAS_SYMBOLS):
            part = symbols[i:i + NAS_SYMBOLS]
            rows = timed_query(nas, "SELECT symbol, t, o, h, l, c, volume, value FROM toss_bars_1m WHERE date=%s AND symbol IN ("
                               + ", ".join(["%s"] * len(part)) + ") AND session='krx' ORDER BY symbol, t", (date, *part), limit_s=limit_s, killer=killer)
            for s, t, o, h, l, c, v, val in rows:
                b = out.get(s)
                if b is None:
                    b = out[s] = SymBars()
                    b.o = o
                b.t.append(t), b.h.append(h), b.l.append(l), b.c.append(c), b.v.append(v), b.val.append(val)
        return out
    return read(fn)


class TrendBacktester:
    def __init__(self, settings, db) -> None:
        self.s, self.db = settings, db
        self.nas_read = None      # MdNasService.read — 로컬에서 정리한 날만 쓴다
        self.path = toss_db_path(settings)
        self._cache: OrderedDict[tuple, dict] = OrderedDict()
        self._runs: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        self._busy = threading.Lock()

    def available_days(self) -> list[dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5.0)
        try:
            days = ref_days(con, "9999-12-31", 40)
            gone = set(dayprofile.purged_dates(con))
        finally:
            con.close()
        return [{"date": d, **({"store": "nas"} if d in gone else {})} for d in days]

    @property
    def running(self) -> bool:
        return any(r["status"] == "running" for r in list(self._runs.values()))

    def _nas_bars(self, date: str) -> dict[str, SymBars] | None:
        """로컬에서 정리한 날이면 NAS 분봉, 아니면 None(로컬 사용)."""
        con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5.0)
        try:
            if date not in dayprofile.purged_dates(con):
                return None
            syms = dayprofile.symbols(con, date)
        finally:
            con.close()
        if self.nas_read is None:
            raise RuntimeError(f"{date} 분봉은 NAS 에 보관되어 있습니다(이 서버에 NAS 연결 설정 없음)")
        try:
            return load_day_bars_nas(self.nas_read, date, syms)
        except NasUnavailable as e:
            raise RuntimeError(f"{date} 분봉은 NAS 에 보관되어 있지만 지금 읽지 못했습니다({e}). 자료가 없는 것이 아닙니다") from None

    def _day(self, date: str, p: Params, kinds, names) -> dict:
        k = (date, *p.key())
        with self._lock:
            if k in self._cache:
                self._cache.move_to_end(k)
                return self._cache[k]
        d = day_features(self.path, self.db, date, p, kinds=kinds, names=names, bars=self._nas_bars(date))
        if date < datetime.now().date().isoformat():  # 오늘은 아직 자료가 늘어나니 캐시하지 않음
            with self._lock:
                self._cache[k] = d
                while len(self._cache) > 60:
                    self._cache.popitem(last=False)
        return d

    def start(self, body: dict) -> dict[str, Any]:
        p = Params(**{k: body[k] for k in ("delay_min", "step_min", "start", "end", "liquidity_min") if body.get(k) not in (None, "")})
        avail = [d["date"] for d in self.available_days()]
        dfrom, dto = body.get("date_from") or (avail[-10] if len(avail) >= 10 else (avail[0] if avail else "")), body.get("date_to") or (avail[-1] if avail else "")
        days = [d for d in avail if dfrom <= d <= dto]
        if not days:
            raise ValueError("기간 안에 토스 1분봉이 있는 날이 없음")
        if len(days) > MAX_DAYS:
            raise ValueError(f"한 번에 최대 {MAX_DAYS}거래일")
        if any(r["status"] == "running" for r in self._runs.values()):
            raise BusyError("다른 추세 백테스트가 계산 중입니다(동시 1개). 끝난 뒤 다시 실행하세요.")
        cond = {k: body.get(k) for k in (*COND_KEYS, "new_high", "min_ref_days", "regimes", "top_n", "once_per_day")}
        cost = float(body.get("cost_pct", 0.21))
        rid = uuid.uuid4().hex[:10]
        run = {"id": rid, "status": "running", "created_at": int(time.time()), "days": days, "done": 0,
               "params": {"delay_min": p.delay, "step_min": p.step, "start": hm(p.start), "end": hm(p.end), "liquidity_min": p.liq,
                          "date_from": days[0], "date_to": days[-1], "cost_pct": cost, **cond}}
        with self._lock:
            self._runs[rid] = run
            while len(self._runs) > 20:
                self._runs.popitem(last=False)
        threading.Thread(target=self._run, args=(run, p, days, cond, cost), name=f"tbt-{rid}", daemon=True).start()
        return self.get(rid)

    def _run(self, run: dict, p: Params, days: list[str], cond: dict, cost: float) -> None:
        t0 = time.monotonic()
        try:
            with self._busy:  # 한 번에 하나(메모리·CPU 보호)
                kinds = {s: k for s, k in self.db.rows("SELECT symbol, kind FROM symbols")}
                names = {s: n for s, n in self.db.rows("SELECT symbol, name FROM symbols")}
                feats = []
                for d in days:
                    feats.append(self._day(d, p, kinds, names))
                    run["done"] += 1
                res = evaluate(feats, cond, names=names, cost_pct=cost)
                res["day_seconds"] = {f["date"]: f["seconds"] for f in feats}
            res["seconds"] = round(time.monotonic() - t0, 1)
            res["hash"] = hashlib.sha256(json.dumps(res["summary"], sort_keys=True).encode()).hexdigest()[:12]
            run.update(status="done", result=res, finished_at=int(time.time()))
        except Exception as e:  # noqa: BLE001
            run.update(status="error", error=f"{type(e).__name__}: {e}"[:300])

    def get(self, rid: str) -> dict[str, Any]:
        r = self._runs.get(rid)
        if r is None:
            raise KeyError(rid)
        return {k: v for k, v in r.items()} | {"created_kst": kst(r["created_at"])}

    def list(self) -> list[dict[str, Any]]:
        return [{k: r[k] for k in ("id", "status", "created_at", "params", "done")} | {"n_days": len(r["days"]),
                "signals": (r.get("result") or {}).get("signals")} for r in reversed(self._runs.values())]


__all__ = ["TrendBacktester", "day_features", "evaluate", "Params", "math"]
