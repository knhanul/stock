"""넥스트레이드 장전(08:00~08:50)·장후(15:40~20:00) 시세 읽기(STOCK-FLOW-01).

- 토스 워커가 남긴 로컬 자료(quotes.db quotes_ext, toss.db 의 session='nxt' 분봉)만 읽는다. 공급처 호출·NAS 접속 없음.
- 정규장 집계·기법 조건·알림에는 넣지 않는다. 장전 등락률은 전일 종가, 장후 등락률은 오늘 정규장 종가 대비다.
- 현재가 조회는 거래량을 주지 않으므로 기준일 거래대금이 작은 종목은 순위에서 뺀다. 거래량은 분봉이 채워진 뒤에만 안다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import statistics
import threading
from typing import Any

from .live.quotes import EXT_SESSIONS, quotes_db_path
from .live.tossfeed import toss_db_path
from .live.tossstore import KRX_1M, hhmm
from .timeutil import day_open_ts, kst

LABEL = {"pre": "장전", "post": "장후"}
BASE = {"pre": "전일 종가 대비", "post": "정규장 종가 대비"}
MIN_VALUE = 1_000_000_000     # 순위에 넣을 기준일 거래대금 하한(원)
TOP_N = 10


class Extended:
    def __init__(self, st) -> None:
        self.st = st
        self.paths = {"quotes": quotes_db_path(st.settings), "toss": toss_db_path(st.settings)}
        self._conn: dict[str, sqlite3.Connection] = {}
        self._lock = threading.Lock()

    def _rows(self, which: str, sql: str, params: tuple = ()) -> list[tuple]:
        """파일·표가 없거나 잠겨 있으면 빈 목록(다음 조회에서 다시 연다)."""
        with self._lock:
            try:
                if which not in self._conn:
                    if not os.path.exists(self.paths[which]):
                        return []
                    self._conn[which] = sqlite3.connect(f"file:{self.paths[which]}?mode=ro", uri=True, check_same_thread=False, timeout=1.0)
                return self._conn[which].execute(sql, params).fetchall()
            except sqlite3.Error:
                self._conn.pop(which, None)
                return []

    # ------------------------------------------------------------ 시장
    def market(self, ctx) -> dict[str, Any] | None:
        """가장 최근 장전·장후 구간의 요약. 실시간 화면에서만 준다(과거 시각의 전 종목 장전·장후 현재가는 남기지 않음)."""
        if not self.st.live or ctx.mode != "live":
            return None
        last = [json.loads(r[0]) for r in self._rows("quotes", "SELECT v FROM quotes_meta WHERE k IN ('last_ext_pre','last_ext_post')")]
        last = [x for x in last if x.get("at", 0) <= ctx.as_of and x.get("traded")]
        if not last:
            return None
        cur = max(last, key=lambda x: x["at"])
        ses, date = cur["session"], cur["date"]
        syms = self.st.repo.symbols()
        rows = []
        for s, p, b, ch, ts, v in self._rows("quotes", "SELECT symbol, price, base, change_pct, price_ts, base_value FROM quotes_ext WHERE session=? AND date=?",
                                             (ses, date)):
            m = syms.get(s) or {}
            if m.get("kind") == "stock" and ch is not None:
                rows.append({"symbol": s, "name": m["name"], "price": p, "base": b, "change_pct": ch, "t": kst(ts)[11:16], "base_value": v})
        big = sorted((r for r in rows if (r["base_value"] or 0) >= MIN_VALUE), key=lambda r: (-r["change_pct"], r["symbol"]))
        a, b = EXT_SESSIONS[ses]
        now_min = (ctx.as_of - (day_open_ts(date) - 9 * 3600)) // 60
        up, down = sum(r["change_pct"] > 0 for r in rows), sum(r["change_pct"] < 0 for r in rows)
        return {"session": ses, "label": LABEL[ses], "basis": BASE[ses], "date": date, "as_of_kst": kst(cur["at"]), "window": f"{hhmm(a)}~{hhmm(b)}",
                "open": a <= now_min < b, "traded": len(rows), "no_base": cur["traded"] - cur.get("based", 0), "up": up, "down": down,
                "flat": len(rows) - up - down, "median_pct": round(statistics.median(r["change_pct"] for r in rows), 2) if rows else None,
                "ranked": len(big), "min_value": MIN_VALUE, "gainers": [r for r in big if r["change_pct"] > 0][:TOP_N],
                "losers": [r for r in reversed(big) if r["change_pct"] < 0][:TOP_N]}

    # ------------------------------------------------------------ 종목
    def symbol(self, ctx, symbol: str) -> list[dict[str, Any]]:
        """기준 시각까지의 장전·장후 시세. 자료가 없는 구간은 넣지 않는다."""
        if not self.st.live:
            return []
        mid = day_open_ts(ctx.date) - 9 * 3600
        bars = self._rows("toss", "SELECT t, c, volume, value, session FROM toss_bars_1m WHERE date=? AND symbol=? AND avail<=? AND t<=? ORDER BY t",
                          (ctx.date, symbol, ctx.as_of, (ctx.as_of - mid) // 60))
        quotes = {r[0]: r[1:] for r in self._rows("quotes", "SELECT session, price, base, price_ts FROM quotes_ext WHERE symbol=? AND date=? AND price_ts<=? "
                                                  "AND updated_at<=?", (symbol, ctx.date, ctx.as_of, ctx.as_of))}
        krx = [c for t, c, _, _, _ in bars if KRX_1M[0] <= t <= KRX_1M[1]]
        out = []
        for ses, (a, b) in EXT_SESSIONS.items():
            xs = [(t, c, v, val) for t, c, v, val, k in bars if k == "nxt" and a < t <= b]
            q = quotes.get(ses)
            if not xs and not q:
                continue
            base = q[1] if q and q[1] else (self.st.repo.prev_close(symbol, ctx.date) if ses == "pre" else krx[-1] if krx else None)
            price, ts = (xs[-1][1], mid + 60 * xs[-1][0]) if xs else (None, 0)
            if q and q[2] >= ts:
                price, ts = q[0], q[2]
            out.append({"session": ses, "label": LABEL[ses], "basis": BASE[ses], "price": price, "base": base, "t": kst(ts)[11:16],
                        "change_pct": round((price / base - 1) * 100, 2) if base else None,
                        "volume": sum(x[2] for x in xs) if xs else None, "value_est": sum(x[3] for x in xs) if xs else None,
                        "bars": [{"t": hhmm(x[0]), "c": x[1]} for x in xs]})
        return out
