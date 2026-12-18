"""'오늘의 시장' 전 종목 블록(data.wide).

토스 워커가 1분마다 쓰는 전 종목 현재가 표(quotes.db)를 읽기 전용으로 열어 시장 폭·테마 등락·상승률/거래대금 상위를 만든다.
- 실시세(live) 모드, 관측 범위 full, 화면 날짜 = 오늘 또는 현재가 표의 마지막 거래일(주말·휴일엔 직전 거래일 마감)일 때만.
  고정 시점·합성 모드에는 붙이지 않는다(그 시점 전 종목 시세가 없음).
- 전일 대비 거래대금: 토스 1분봉(toss.db) 전 거래일 같은 시각까지 합과, 양쪽에 다 있는 종목끼리 비교한다.
- 지수: 토스 워커가 남긴 KOSPI·KOSDAQ 마지막 값·전일 종가(quotes_meta last_index).
- 등락률은 전 종목 1분 주기, 거래대금은 토스 1분봉 누적이라 최대 10분 늦다(value_asof 를 함께 준다).
- 1·3·5분 변화, 흐름, 발굴은 기존 키움 실시간 그대로. 이 블록은 시장 스냅샷 캐시와 따로 계산한다(현재가 표 바퀴마다 한 번).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any

from .live.quotes import quotes_db_path
from .live.tossfeed import toss_db_path
from .repo import theme_label
from .timeutil import day_open_ts, kst, today_kst

STALE_S = 300  # 마지막 바퀴가 이보다 오래되면 '지연'
BREADTH_KINDS = ("stock",)  # 시장 폭은 보통주만(우선주·ETF·ETN 제외)
THEME_KINDS = ("stock", "preferred")
PREV_COVER_MIN = 0.8  # 오늘 거래대금이 있는 종목 중 전일 같은 시각 자료도 있는 종목이 이 비율 이상일 때만 비교
LAST_DATE_TTL = 30


class WideMarket:
    def __init__(self, settings, *, now=time.time) -> None:
        self.s, self.now = settings, now
        self.repo = None
        self.path = quotes_db_path(settings)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._cache: tuple[Any, dict[str, Any]] | None = None
        self.toss_path = toss_db_path(settings)
        self._prev_cache: tuple[Any, dict[str, int] | None] | None = None
        self._last_date: tuple[float, str | None] = (0.0, None)

    def _db(self) -> sqlite3.Connection | None:
        if self._conn is None:
            if not os.path.exists(self.path):
                return None
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False, timeout=1.0)
        return self._conn

    def last_date(self) -> str | None:
        """현재가 표의 마지막 바퀴 날짜(30초 캐시). 주말·휴일에는 직전 거래일."""
        t, d = self._last_date
        if self.now() - t < LAST_DATE_TTL:
            return d
        try:
            db = self._db()
            r = db and db.execute("SELECT v FROM quotes_meta WHERE k='last_round'").fetchone()
            d = (json.loads(r[0]) or {}).get("date") if r else None
        except (sqlite3.Error, ValueError):
            self._conn, d = None, None
        self._last_date = (self.now(), d)
        return d

    def applies(self, ctx) -> bool:
        if not (self.s.is_live and getattr(self.s, "toss_quotes", True) and ctx.mode == "live" and ctx.scope == "full"):
            return False
        if ctx.date == today_kst():
            return True
        with self._lock:
            return ctx.date == self.last_date()

    def get(self, ctx, repo) -> dict[str, Any] | None:
        if not self.applies(ctx):
            return None
        with self._lock:
            if repo is not self.repo:
                self.repo, self._cache = repo, None
            try:
                return self._get(ctx.date, ctx.as_of)
            except sqlite3.Error as e:
                self._conn = None
                return {"status": "error", "message": f"전 종목 시세 읽기 실패: {type(e).__name__}"}

    def quote(self, ctx, symbol: str) -> dict[str, Any] | None:
        """한 종목의 토스 현재가(오늘·실시간일 때만). 기준 시각보다 새 값은 쓰지 않는다."""
        if not self.applies(ctx):
            return None
        with self._lock:
            try:
                db = self._db()
                if db is None:
                    return None
                r = db.execute("SELECT price, change_pct, price_ts FROM quotes WHERE symbol=? AND date=?", (symbol, ctx.date)).fetchone()
            except sqlite3.Error:
                self._conn = None
                return None
        if not r or r[2] is None or r[2] > ctx.as_of:
            return None
        return {"price": r[0], "change_pct": r[1], "price_ts": int(r[2])}

    def _get(self, date: str, as_of: int) -> dict[str, Any]:
        db = self._db()
        if db is None:
            return {"status": "none", "message": "전 종목 시세 표가 아직 없음"}
        meta = {k: json.loads(v) for k, v in db.execute("SELECT k, v FROM quotes_meta WHERE k IN ('last_round','last_values','last_index')")}
        rnd, vals = meta.get("last_round") or {}, meta.get("last_values") or {}
        if rnd.get("date") != date:
            return {"status": "none", "message": "오늘 전 종목 시세를 아직 받지 않음"}
        idx = {k: v for k, v in (meta.get("last_index") or {}).items() if isinstance(v, dict) and v.get("date") == date}
        # 테마 구성은 5분 단위로만 다시 본다(구성 변경은 드묾) — 캐시 키: 바퀴 시각·거래대금 기준·구성 5분 구간
        key = (date, rnd.get("at"), vals.get("asof") if vals.get("date") == date else None, vals.get("final"), as_of // 300)
        if self._cache and self._cache[0] == key:
            out = dict(self._cache[1])
        else:
            out = self._compute(db, date, as_of, rnd, vals if vals.get("date") == date else {})
            self._cache = (key, out)
            out = dict(out)
        out["indices"] = idx or None
        age = int(self.now()) - int(rnd["at"])
        out["age_s"] = age
        if out["status"] == "ok" and age > STALE_S and not out.get("final"):
            out["status"] = "stale"
        return out

    def _compute(self, db, date: str, as_of: int, rnd: dict, vals: dict) -> dict[str, Any]:
        syms = self.repo.symbols()
        rows = db.execute("SELECT symbol, price, change_pct, value_cum FROM quotes WHERE date=?", (date,)).fetchall()
        q = {s: (p, ch, v) for s, p, ch, v in rows}
        kind = {s: (syms.get(s) or {}).get("kind") for s in q}

        def br(chs: list[float]) -> dict[str, Any]:
            up = sum(1 for c in chs if c > 0)
            down = sum(1 for c in chs if c < 0)
            return {"up": up, "down": down, "flat": len(chs) - up - down, "observed": len(chs),
                    "ratio": round(up / len(chs), 3) if chs else None}

        st_chs = [ch for s, (_, ch, _) in q.items() if ch is not None and kind[s] in BREADTH_KINDS]
        breadth = br(st_chs)
        has_val = bool(vals)
        total_val = sum(v or 0 for s, (_, _, v) in q.items() if kind[s] in THEME_KINDS) if has_val else None  # 테마 점유 분모(우선주 포함)
        stock_val = sum(v or 0 for s, (_, _, v) in q.items() if kind[s] in BREADTH_KINDS) if has_val else None  # 대표값: 시장 폭과 같은 보통주

        themes = []
        for t, name in ((t, theme_label(n)) for t, n in self.repo.themes().items()):
            mem = [s for s in self.repo.members(t, date, as_of) if s in q and kind.get(s) in THEME_KINDS]
            chs = [q[s][1] for s in mem if q[s][1] is not None]
            if not mem:
                continue
            b = br(chs)
            tv = sum(q[s][2] or 0 for s in mem) if has_val else None
            lead = max(mem, key=lambda s: (q[s][2] or 0, s)) if has_val else None
            themes.append({"theme_id": t, "name": name, "members_total": len(mem), "members_observed": len(chs),
                           "avg_change_pct": round(sum(chs) / len(chs), 3) if chs else None, "breadth": b["ratio"], "up": b["up"],
                           "up2": sum(1 for c in chs if c >= 2.0), "value": tv,
                           "share": round(tv / total_val, 4) if has_val and total_val else None,
                           "leader_by_value": lead and {"symbol": lead, "name": (syms.get(lead) or {}).get("name"), "value_cum": q[lead][2]}})
        themes.sort(key=lambda r: (r["avg_change_pct"] is None, -(r["avg_change_pct"] or 0), r["theme_id"]))

        def item(s: str) -> dict[str, Any]:
            p, ch, v = q[s]
            m = syms.get(s) or {}
            return {"symbol": s, "name": m.get("name"), "market": m.get("market"), "kind": kind[s], "price": p, "change_pct": ch,
                    "value_cum": v}

        cand = [s for s in q if kind[s] in THEME_KINDS]
        gainers = sorted((s for s in cand if q[s][1] is not None), key=lambda s: (-q[s][1], s))[:10]
        top_value = sorted((s for s in cand if q[s][2]), key=lambda s: (-q[s][2], s))[:10] if has_val else []
        n_quoted = len(q)
        prev = self._prev_compare(date, vals, {s: v for s, (_, _, v) in q.items() if kind[s] in BREADTH_KINDS and v is not None}) if has_val else None
        return {
            "status": "ok", "source": "toss", "as_of": rnd.get("at"), "as_of_kst": kst(rnd.get("at")),
            "value_asof": vals.get("asof"), "value_asof_kst": kst(vals.get("asof")), "final": bool(vals.get("final")),
            "basis": f"전 종목 {breadth['observed']:,}개(보통주) · 1분마다",
            "value_basis": ("보통주 합, 토스 1분봉 누적(종가×거래량 추정, 최대 10분 늦음)" if has_val else "거래대금 아직 없음(첫 분봉 채우기 전)"),
            "quoted": n_quoted, "round": {k: rnd.get(k) for k in ("symbols", "quoted", "traded_today", "errors", "seconds")},
            "breadth": breadth, "themes": themes, "total_value": total_val, "total_value_stock": stock_val, "prev_compare": prev,
            "top_gainers": [item(s) for s in gainers], "top_value": [item(s) for s in top_value],
            "note": "시장 폭·테마 평균 등락·상승률 상위는 전 종목 현재가(1분), 거래대금·점유는 최대 10분 늦음. 1·3·5분 변화와 흐름은 키움 실시간 상위 종목 기준.",
        }

    # ------------------------------------------------------------ 전일 같은 시각 거래대금(토스 1분봉)
    def _prev_values(self, date: str, t_end: int) -> tuple[str, dict[str, int]] | None:
        """토스 1분봉 전 거래일(오늘보다 앞선 마지막 날) 정규장 t_end 분까지 종목별 합. (전일, {종목: 합}). (전일, 시각)별 캐시."""
        if not os.path.exists(self.toss_path):
            return None
        c = sqlite3.connect(f"file:{self.toss_path}?mode=ro", uri=True, timeout=1.0)
        try:
            r = c.execute("SELECT MAX(date) FROM toss_bars_1m WHERE date<?", (date,)).fetchone()
            pd = r and r[0]
            if not pd:
                return None
            key = (pd, t_end)
            if self._prev_cache and self._prev_cache[0] == key:
                return (pd, self._prev_cache[1]) if self._prev_cache[1] is not None else None
            rows = c.execute("SELECT symbol, SUM(value) FROM toss_bars_1m WHERE date=? AND session='krx' AND t<=? GROUP BY symbol",
                             (pd, t_end)).fetchall()
        finally:
            c.close()
        vals = {s: int(v or 0) for s, v in rows if v}
        self._prev_cache = (key, vals or None)
        return (pd, vals) if vals else None

    def _prev_compare(self, date: str, vals: dict, today: dict[str, int]) -> dict[str, Any]:
        asof = vals.get("asof")
        if not asof or not today:
            return {"status": "판단 보류(오늘 거래대금 없음)", "ratio": None}
        t_end = int((int(asof) - day_open_ts(date) + 9 * 3600) // 60)  # update_values_from_toss 의 asof 와 같은 분(봉 끝)
        try:
            got = self._prev_values(date, t_end)
        except sqlite3.Error as e:
            return {"status": f"판단 보류(전일 1분봉 읽기 실패: {type(e).__name__})", "ratio": None}
        if not got:
            return {"status": "판단 보류(전일 토스 1분봉 없음)", "ratio": None}
        pd, pv = got
        common = [s for s in today if s in pv]
        cover = len(common) / len(today)
        tsum, psum = sum(today[s] for s in common), sum(pv[s] for s in common)
        hh, mm = divmod(t_end, 60)
        out = {"prev_date": pd, "until": f"{hh:02d}:{mm:02d}", "symbols": len(common), "symbols_today": len(today),
               "cover": round(cover, 3), "today_same": tsum, "prev": psum, "ratio": None}
        if cover < PREV_COVER_MIN or not psum:
            out["status"] = f"판단 보류(전일 자료가 있는 종목 {len(common):,}/{len(today):,}개뿐)"
        else:
            out["status"] = "비교 가능"
            out["ratio"] = round(tsum / psum, 3)
        return out
