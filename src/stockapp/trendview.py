"""전 종목 장중 추세 읽기(화면용). 토스 워커가 quotes.db 에 쓴 trend_* 표를 읽기 전용으로 연다.

- 실시세(live)·오늘·관측 범위 full 일 때만(전 종목 블록과 같은 조건). 다른 날·고정 시점에는 붙이지 않는다.
- 분봉은 최대 10분(채우기 주기) 늦고 현재가는 1분. 분봉이 20분 넘게 늦으면 '지연'으로 표시한다.
- 실시간 매매 판단용이 아니라 흐름 참고용(라벨에 기준 시각을 함께 준다).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any

from .live.quotes import quotes_db_path
from .live.trend import LAG_MAX, LIQ_MIN, THEME_MIN, hhmm, minute_of
from .repo import theme_label
from .timeutil import kst, today_kst

STALE_S = 300
DELAY_MIN = 20
CAND_N = 20

REGIME_TEXT = {
    "허용": "유동성 종목 다수가 최근 30분 오르고 VWAP 위 — 추세 매수 우호",
    "주의": "엇갈림 — 종목별로만 판단",
    "차단": "유동성 종목 다수가 최근 30분 내리고 VWAP 아래 — 추세 매수 비우호",
    "알 수 없음": "분봉이 30분 넘게 늦거나 유동성 종목이 부족해 판단 보류",
}


def _reasons(r: dict[str, Any]) -> list[str]:
    out = []  # 30분 상승률은 표의 열에 있으니 이유에는 넣지 않음
    if r["rv"] is not None and r["rv"] >= 1.5:
        out.append(f"평소 같은 시각의 {r['rv']:.1f}배 거래")
    elif r["acc"] is not None and r["acc"] >= 1.5:
        out.append(f"직전 30분보다 거래 {r['acc']:.1f}배")
    if r["new_high"]:
        out.append("당일 신고가")
    elif r["hod_gap"] is not None and r["hod_gap"] >= -1:
        out.append("당일 고점 1% 이내")
    if r["vwap_gap"] is not None:
        out.append("VWAP 부근" if abs(r["vwap_gap"]) < 0.1 else f"VWAP {'위' if r['vwap_gap'] > 0 else '아래'} {abs(r['vwap_gap']):.1f}%")
    if r["rs_theme"] is not None and r["rs_theme"] > 0:
        out.append(f"테마보다 {r['rs_theme']:+.1f}%p")
    if r["gap_hi20"] is not None and r["gap_hi20"] >= 0:
        out.append("20일 고점 돌파")
    return out


class TrendView:
    def __init__(self, settings, *, now=time.time) -> None:
        self.s, self.now = settings, now
        self.path = quotes_db_path(settings)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._cache: tuple[Any, dict[str, Any]] | None = None

    def _db(self) -> sqlite3.Connection | None:
        if self._conn is None:
            if not os.path.exists(self.path):
                return None
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False, timeout=1.0)
        return self._conn

    def applies(self, ctx) -> bool:
        return bool(self.s.is_live and getattr(self.s, "toss_trend", True) and ctx.mode == "live" and ctx.scope == "full"
                    and ctx.date == today_kst())

    def _run(self, ctx, repo, fn) -> dict[str, Any] | None:
        if not self.applies(ctx):
            return None
        with self._lock:
            try:
                db = self._db()
                if db is None:
                    return {"status": "none", "message": "전 종목 추세 표가 아직 없음"}
                base = self._base(db, ctx.date, repo)
                if base["status"] == "none":
                    return base
                return fn(db, base)
            except sqlite3.Error as e:
                self._conn = None
                return {"status": "error", "message": f"전 종목 추세 읽기 실패: {type(e).__name__}"}

    # ------------------------------------------------------------ 공통: 한 바퀴분 읽기(바퀴 시각으로 캐시)
    def _base(self, db, date: str, repo) -> dict[str, Any]:
        row = db.execute("SELECT v FROM quotes_meta WHERE k='trend_last'").fetchone()
        last = json.loads(row[0]) if row else {}
        if last.get("date") != date:
            return {"status": "none", "message": "오늘 전 종목 추세를 아직 계산하지 않음"}
        key = (date, last.get("at"), id(repo))
        if self._cache and self._cache[0] == key:
            out = self._cache[1]
        else:
            out = self._load(db, date, last, repo)
            self._cache = (key, out)
        now = int(self.now())
        age = now - int(last["at"])
        final = bool(last.get("final"))
        bars_t = last.get("bars_asof")
        lag = None if bars_t is None else (minute_of(int(last["at"])) - bars_t if final else max(0, min(minute_of(now), 931) - bars_t))
        delayed = lag is not None and lag >= DELAY_MIN and not final
        status = "stale" if age > STALE_S and not final else "ok"
        label = (f"분봉 {hhmm(bars_t)}까지({lag}분 전) + 현재가 {kst(last['at'])[11:16]} · 거래대금은 추정" if bars_t is not None
                 else "분봉 아직 없음")
        if final:
            label = f"장 마감 기준(분봉 {hhmm(bars_t)}까지·KRX 종가) · 거래대금은 추정"
        return {**out, "status": status, "age_s": age, "bars_lag_min": lag, "delayed": delayed, "final": final,
                "label": label + (" · 지연" if delayed else "")}

    def _load(self, db, date: str, last: dict, repo) -> dict[str, Any]:
        syms = repo.symbols()
        cols = [c[1] for c in db.execute("PRAGMA table_info(trend_now)")]
        rows = {r[0]: dict(zip(cols, r)) for r in db.execute("SELECT * FROM trend_now WHERE date=?", (date,))}
        for s, r in rows.items():
            m = syms.get(s) or {}
            r["name"], r["kind"], r["market"] = m.get("name"), m.get("kind"), m.get("market")
        mk = db.execute("SELECT state, raw, up30, above_vwap, near_high, mkt_ret30, n_liquid, n_symbols FROM trend_market "
                        "WHERE date=? AND at=?", (date, last["at"])).fetchone()
        regime = None
        if mk:
            regime = dict(zip(["state", "raw", "up30", "above_vwap", "near_high", "mkt_ret30", "n_liquid", "n_symbols"], mk))
            regime["text"] = REGIME_TEXT.get(regime["state"], "")
        series = [{"t": kst(at)[11:16], "state": stt, "up30": up, "above_vwap": av, "mkt_ret30": mr}
                  for at, stt, up, av, mr in db.execute(
                      "SELECT at, state, up30, above_vwap, mkt_ret30 FROM trend_market WHERE date=? ORDER BY at", (date,))]
        if len(series) > 80:  # 화면용으로 고르게 줄임(마지막은 꼭 넣음)
            step = len(series) / 80
            series = [series[int(i * step)] for i in range(80)] + [series[-1]]
        cur = {t: dict(zip(["n", "ret30", "avg2", "up30", "above_vwap", "value30", "rank"], v)) for t, *v in db.execute(
            "SELECT theme_id, n, ret30, avg2, up30, above_vwap, value30, rank FROM trend_theme WHERE date=? AND at=?", (date, last["at"]))}
        ago = dict(db.execute("SELECT theme_id, rank FROM trend_theme WHERE date=? AND at=(SELECT MAX(at) FROM trend_theme "
                              "WHERE date=? AND at<=?)", (date, date, int(last["at"]) - 1800)).fetchall())
        names = repo.themes()
        for t, v in cur.items():
            v["theme_id"], v["name"] = t, theme_label(names.get(t, t))
            v["rank_30m_ago"] = ago.get(t)
            v["rank_change"] = (ago[t] - v["rank"]) if t in ago else None
        return {"date": date, "as_of": last["at"], "as_of_kst": kst(last["at"]), "bars_asof": hhmm(last.get("bars_asof")),
                "regime": regime, "series": series, "themes": cur, "rows": rows,
                "counts": {"symbols": last.get("symbols"), "excluded_lag": last.get("excluded_lag"), "liquid": last.get("liquid")},
                "params": {"lag_max_min": LAG_MAX, "liquidity_min_per_min": LIQ_MIN, "theme_min": THEME_MIN, "delay_min": DELAY_MIN}}

    @staticmethod
    def _item(r: dict[str, Any]) -> dict[str, Any]:
        keys = ("symbol", "name", "kind", "market", "price", "day_pct", "ret30", "ret60", "am", "pm", "hod_gap", "new_high", "vwap_gap",
                "acc", "rv", "slope_h", "r2", "vpm", "atr1m", "gap_prev_hi", "gap_hi20", "rs_mkt", "rs_theme", "liquid", "score", "lag")
        out = {k: r.get(k) for k in keys}
        out["reasons"] = _reasons(r)
        return out

    def _candidates(self, base: dict, n: int) -> list[dict[str, Any]]:
        c = [r for r in base["rows"].values() if r["score"] is not None and r["ret30"] is not None and r["ret30"] > 0]
        c.sort(key=lambda r: (-r["score"], r["symbol"]))
        return [self._item(r) for r in c[:n]]

    # ------------------------------------------------------------ 화면별 블록
    def market(self, ctx, repo) -> dict[str, Any] | None:
        def fn(db, b):
            th = sorted(b["themes"].values(), key=lambda v: v["rank"])
            risers = sorted([v for v in th if v["rank_change"]], key=lambda v: (-v["rank_change"], v["rank"]))[:5]
            return {k: b[k] for k in ("status", "label", "delayed", "final", "age_s", "bars_lag_min", "as_of_kst", "bars_asof", "regime",
                                      "series", "counts", "params")} | {
                "themes": {v["theme_id"]: {k: v[k] for k in ("ret30", "rank", "rank_change", "n", "up30")} for v in th},
                "rotation": th[:8], "risers": [v for v in risers if v["rank_change"] > 0],
                "candidates": self._candidates(b, 10),
                "note": "분봉(최대 10분 지연)과 1분 현재가로 계산한 흐름 참고값입니다. 실시간 매매 판단은 키움 실시간 기준."}
        return self._run(ctx, repo, fn)

    def discovery(self, ctx, repo) -> dict[str, Any] | None:
        def fn(db, b):
            return {k: b[k] for k in ("status", "label", "delayed", "final", "age_s", "as_of_kst", "regime", "counts", "params")} | {
                "candidates": self._candidates(b, CAND_N),
                "formula": "유동성 통과(최근 30분 분당 거래대금 3천만 원 이상) 종목 중 점수 = 0.4×30분 상승 + 0.4×거래(평소 같은 시각 대비, 없으면 "
                           "직전 30분 대비) + 0.2×소속 테마 중 가장 강한 테마의 30분 평균(각각 표준점수). 30분 상승률이 양수인 종목만."}
        return self._run(ctx, repo, fn)

    def symbol(self, ctx, repo, symbol: str) -> dict[str, Any] | None:
        """한 종목의 추세 한 줄(계산에서 빠졌으면 item 은 None)."""
        def fn(db, b):
            r = b["rows"].get(symbol)
            return {k: b[k] for k in ("status", "label", "delayed", "final", "age_s", "as_of_kst")} | {"item": self._item(r) if r else None}
        return self._run(ctx, repo, fn)

    def theme(self, ctx, repo, theme_id: str) -> dict[str, Any] | None:
        def fn(db, b):
            mem = repo.members(theme_id, ctx.date, ctx.as_of)
            items = [self._item(b["rows"][s]) for s in mem if s in b["rows"]]
            items.sort(key=lambda r: (r["ret30"] is None, -(r["ret30"] or 0)))
            return {k: b[k] for k in ("status", "label", "delayed", "final", "age_s", "as_of_kst", "regime", "params")} | {
                "theme": b["themes"].get(theme_id), "members": items, "members_total": len(mem),
                "missing": len(mem) - len(items)}
        return self._run(ctx, repo, fn)
