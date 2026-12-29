"""종목 화면의 장중 보조 자료(STOCK-RT-02): 구독 밖 종목의 토스 분봉, 매수·매도 체결대금, 전 종목 추세 한 줄.

- 모두 이미 받아 둔 로컬 자료만 읽는다(공급처 호출·NAS 접속 없음). st.lock 을 쓰지 않는다.
- 기준 시각에 이미 받은 자료(avail ≤ as_of)만 쓴다. 토스 백필 봉은 avail 이 0 이라 봉 끝 시각도 함께 확인한다. 공급처가 다른 분봉을 한 차트에 섞지 않고 한쪽만 고른다.
- 표시 전용이다. 기법 조건·알림·시장 집계에는 넣지 않는다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any

from .live.tossfeed import toss_db_path
from .live.tossstore import KRX_1M
from .timeutil import MINUTES, day_open_ts, kst, minute_label

BOOK_STALE_S = 60      # 이보다 오래된 호가는 보여 주지 않는다
TOSS_LEAD_MIN = 3   # 토스 분봉이 저장된 키움 분봉보다 이만큼 넘게 앞서면 토스 분봉을 보여 준다
SOURCE = {"live": "키움 실시간 분봉", "toss": "토스 1분봉", "synthetic": "합성 분봉"}


class SymbolFlow:
    def __init__(self, st, reader) -> None:
        self.st, self.reader = st, reader       # reader: 운영 DB 의 읽기 전용 연결을 주는 함수
        self.path = toss_db_path(st.settings)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 분봉
    def _toss(self, date: str, symbol: str, as_of: int) -> list[dict[str, Any]]:
        with self._lock:
            try:
                if self._conn is None:
                    if not os.path.exists(self.path):
                        return []
                    self._conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False, timeout=1.0)
                rows = self._conn.execute("SELECT t, c, volume, value FROM toss_bars_1m WHERE date=? AND symbol=? AND session='krx' AND avail<=? AND t<=? ORDER BY t",
                                          (date, symbol, as_of, (as_of - day_open_ts(date)) // 60 + 540)).fetchall()
            except sqlite3.Error:
                self._conn = None
                return []
        out: list[dict[str, Any]] = []
        for t, c, v, val in rows:
            i = min(t - KRX_1M[0], MINUTES - 1)   # 15:30 에 시작한 마감 단일가 봉은 키움처럼 마지막 분에 합친다
            if out and out[-1]["i"] == i:
                out[-1]["c"], out[-1]["v"], out[-1]["val"] = c, out[-1]["v"] + v, out[-1]["val"] + val
            else:
                out.append({"i": i, "t": minute_label(i), "c": c, "v": v, "val": val})
        return out

    def _change(self, ctx, symbol: str, price: int) -> float | None:
        base = self.st.repo.prev_close(symbol, ctx.date)
        return round((price / base - 1) * 100, 2) if base else None

    def late(self, ctx, symbol: str) -> dict[str, Any] | None:
        """실시간 분봉이 없거나 끊긴 종목의 표시용 값. 기준 시각까지 받은 토스 1분봉에서만 구한다(테마 평균·단계 판정에는 넣지 않는다).
        순위와 상대 거래량은 키움 자료와 기준이 달라 만들지 않는다. 토스 분봉이 더 최근이 아니면 None."""
        if not self.st.live or ctx.feed.scenario != "normal":
            return None
        k = self.st.repo.cutoff(ctx, symbol)
        if k + TOSS_LEAD_MIN >= self.st.repo.market_cutoff(ctx):
            return None
        b = self._toss(ctx.date, symbol, ctx.as_of)
        if not b or (k and b[-1]["i"] <= k - 1 + TOSS_LEAD_MIN):
            return None
        last = b[-1]
        old = next((x["c"] for x in reversed(b) if x["i"] <= last["i"] - 5), None)
        return {"price": last["c"], "t": last["t"], "i": last["i"], "change_pct": self._change(ctx, symbol, last["c"]),
                "change_5m": round((last["c"] / old - 1) * 100, 2) if old else None, "value_cum": sum(x["val"] for x in b), "source": "toss"}

    def hint(self, ctx, symbol: str) -> dict[str, Any] | None:
        """자료 상태 판정용 단서: 토스 분봉에 더 늦은 체결이 있으면 '무체결'이 아니라 '분봉 늦음'이다."""
        x = self.late(ctx, symbol)
        return x and {"price": x["price"], "change_pct": x["change_pct"], "price_ts": day_open_ts(ctx.date) + 60 * x["i"]}

    def bars(self, ctx, symbol: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """화면용 분봉. 저장된 키움 분봉(rows)이 없거나 뒤처졌고 토스 분봉이 더 최근이면 토스 분봉으로 보여 준다."""
        if not self.st.live:
            return {"bars": rows, "source": "synthetic", "source_label": SOURCE["synthetic"]}
        src = "live"
        if ctx.feed.scenario == "normal" and self.behind(ctx, rows):
            t = self._toss(ctx.date, symbol, ctx.as_of)
            if t and (not rows or t[-1]["i"] > rows[-1]["i"] + TOSS_LEAD_MIN):
                rows, src = [{k: x[k] for k in ("i", "t", "c", "v")} for x in t], "toss"
        return {"bars": rows, "source": src, **({"change_pct": self._change(ctx, symbol, rows[-1]["c"])} if src == "toss" else {}), "source_label": SOURCE[src] + (f" · {rows[-1]['t']}까지 받음(최대 10분쯤 늦음)" if src == "toss" else "")}

    def behind(self, ctx, rows: list[dict[str, Any]]) -> bool:
        return not rows or rows[-1]["i"] + 1 + TOSS_LEAD_MIN < self.st.repo.market_cutoff(ctx)

    # ------------------------------------------------------------ 매수·매도 체결대금
    def side(self, ctx, symbol: str) -> dict[str, Any] | None:
        """분별 매수·매도 체결대금의 누적. 구독하지 않은 시간은 채우지 않고 빠진 분 수를 알린다. 자료가 없으면 None."""
        if not self.st.live or self.st.repo.is_past(ctx.date):
            return None
        db = self.reader()
        rows = db.rows("SELECT m, buy_value, sell_value, buy_cnt, sell_cnt, complete FROM trade_side_1m WHERE date=? AND symbol=? AND avail<=? ORDER BY m",
                       (ctx.date, symbol, ctx.as_of))
        if not rows:
            return None
        traded = {r[0] for r in db.rows("SELECT m FROM bars_1m WHERE date=? AND symbol=? AND avail<=? AND volume>0", (ctx.date, symbol, ctx.as_of))}
        whole = {r[0] for r in rows if r[5]}
        buy = sell = 0
        series = []
        for m, b, s, *_ in rows:
            buy, sell = buy + b, sell + s
            series.append({"i": m, "t": minute_label(m), "net": buy - sell})
        end = rows[-1][0]

        def last(n: int) -> int:
            return sum(b - s for m, b, s, *_ in rows if m > end - n)

        missing = len((traded | {r[0] for r in rows}) - whole)
        return {"buy": buy, "sell": sell, "net": buy - sell, "buy_ratio": round(buy / (buy + sell), 4) if buy + sell else None,
                "buy_cnt": sum(r[3] for r in rows), "sell_cnt": sum(r[4] for r in rows), "net5": last(5), "net30": last(30),
                "from_t": minute_label(rows[0][0]), "until_t": minute_label(end), "missing_min": missing, "series": series}

    # ------------------------------------------------------------ 구독 종목 전체의 매수·매도 체결대금
    def ranking(self, ctx, recent_min: int = 30, top: int = 15) -> dict[str, Any]:
        """실시간으로 받은 종목의 매수−매도 체결대금 순위. 전 종목이 아니며, 종목마다 받기 시작한 시각이 다르다."""
        if not self.st.live:
            return {"status": "none", "message": "매수·매도 체결 자료는 실제 시세에서만 있습니다."}
        if self.st.repo.is_past(ctx.date):
            return {"status": "none", "message": "이 날의 체결 자료는 화면용 보관 기간이 지났습니다."}
        cut = "date=? AND avail<=?"
        db, p = self.reader(), (ctx.date, ctx.as_of)
        end = db.scalar(f"SELECT MAX(m) FROM trade_side_1m WHERE {cut}", p)
        if end is None:
            return {"status": "none", "message": "이 시각까지 받은 매수·매도 체결이 없습니다."}
        syms, rows = self.st.repo.symbols(), []
        for s, b, x, a, z, n, rb, rx in db.rows(
                f"SELECT symbol, SUM(buy_value), SUM(sell_value), MIN(m), MAX(m), SUM(complete), SUM(CASE WHEN m>? THEN buy_value ELSE 0 END), "
                f"SUM(CASE WHEN m>? THEN sell_value ELSE 0 END) FROM trade_side_1m WHERE {cut} GROUP BY symbol", (end - recent_min, end - recent_min, *p)):
            i = syms.get(s) or {}
            if i.get("kind") not in ("stock", "preferred") or not (b or x):
                continue
            rows.append({"symbol": s, "name": i["name"], "buy": b, "sell": x, "net": b - x, "recent": rb - rx, "buy_ratio": round(b / (b + x), 4),
                         "from_t": minute_label(a), "until_t": minute_label(z)})
        rank = lambda k, sign: [r for r in sorted(rows, key=lambda r: (-sign * r[k], r["symbol"])) if sign * r[k] > 0][:top]  # noqa: E731
        buy, sell = sum(r["buy"] for r in rows), sum(r["sell"] for r in rows)
        return {"status": "ok", "symbols": len(rows), "until_t": minute_label(end), "recent_min": recent_min, "buy": buy, "sell": sell, "net": buy - sell,
                "recent": sum(r["recent"] for r in rows), "buy_side": sum(r["net"] > 0 for r in rows), "sell_side": sum(r["net"] < 0 for r in rows),
                "day": {"buy": rank("net", 1), "sell": rank("net", -1)}, "last": {"buy": rank("recent", 1), "sell": rank("recent", -1)}}

    # ------------------------------------------------------------ 호가(관찰 종목, 설정으로 켰을 때만)
    def book(self, ctx, symbol: str) -> dict[str, Any] | None:
        if not self.st.live or ctx.mode != "live" or self.st.settings.live_book_max <= 0:
            return None
        r = self.reader().rows("SELECT ts, ask_total, bid_total, levels, updated_at FROM live_books WHERE symbol=? AND date=?", (symbol, ctx.date))
        if not r or ctx.as_of - r[0][4] > BOOK_STALE_S:
            return None
        ts, a, b, lv, _ = r[0]
        return {"kst": kst(ts), "ask_total": a, "bid_total": b, "levels": json.loads(lv)[:5]}
