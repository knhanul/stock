"""'오늘의 시장' 전 종목 블록(data.wide).

토스 워커가 1분마다 쓰는 전 종목 현재가 표(quotes.db)를 읽기 전용으로 열어 시장 폭·테마 등락·상승률/거래대금 상위를 만든다.
- 실시세(live) 모드, 오늘, 관측 범위 full 일 때만. 다른 날·고정 시점·합성 모드에는 붙이지 않는다(그 시점 전 종목 시세가 없음).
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
from .repo import theme_label
from .timeutil import kst, today_kst

STALE_S = 300  # 마지막 바퀴가 이보다 오래되면 '지연'
BREADTH_KINDS = ("stock",)  # 시장 폭은 보통주만(우선주·ETF·ETN 제외)
THEME_KINDS = ("stock", "preferred")


class WideMarket:
    def __init__(self, settings, *, now=time.time) -> None:
        self.s, self.now = settings, now
        self.repo = None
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
        return bool(self.s.is_live and getattr(self.s, "toss_quotes", True) and ctx.mode == "live" and ctx.scope == "full"
                    and ctx.date == today_kst())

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
        meta = {k: json.loads(v) for k, v in db.execute("SELECT k, v FROM quotes_meta WHERE k IN ('last_round','last_values')")}
        rnd, vals = meta.get("last_round") or {}, meta.get("last_values") or {}
        if rnd.get("date") != date:
            return {"status": "none", "message": "오늘 전 종목 시세를 아직 받지 않음"}
        # 테마 구성은 5분 단위로만 다시 본다(구성 변경은 드묾) — 캐시 키: 바퀴 시각·거래대금 기준·구성 5분 구간
        key = (date, rnd.get("at"), vals.get("asof") if vals.get("date") == date else None, vals.get("final"), as_of // 300)
        if self._cache and self._cache[0] == key:
            out = dict(self._cache[1])
        else:
            out = self._compute(db, date, as_of, rnd, vals if vals.get("date") == date else {})
            self._cache = (key, out)
            out = dict(out)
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
        total_val = sum(v or 0 for s, (_, _, v) in q.items() if kind[s] in THEME_KINDS) if has_val else None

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
        return {
            "status": "ok", "source": "toss", "as_of": rnd.get("at"), "as_of_kst": kst(rnd.get("at")),
            "value_asof": vals.get("asof"), "value_asof_kst": kst(vals.get("asof")), "final": bool(vals.get("final")),
            "basis": f"전 종목 {breadth['observed']:,}개(보통주) · 1분마다",
            "value_basis": "토스 1분봉 누적(종가×거래량 추정, 최대 10분 늦음)" if has_val else "거래대금 아직 없음(첫 분봉 채우기 전)",
            "quoted": n_quoted, "round": {k: rnd.get(k) for k in ("symbols", "quoted", "traded_today", "errors", "seconds")},
            "breadth": breadth, "themes": themes, "total_value": total_val,
            "top_gainers": [item(s) for s in gainers], "top_value": [item(s) for s in top_value],
            "note": "시장 폭·테마 평균 등락·상승률 상위는 전 종목 현재가(1분), 거래대금·점유는 최대 10분 늦음. 1·3·5분 변화와 흐름은 키움 실시간 상위 종목 기준.",
        }
