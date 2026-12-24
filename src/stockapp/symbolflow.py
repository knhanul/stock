"""종목 화면의 장중 보조 자료(STOCK-RT-02): 구독 밖 종목의 토스 분봉, 매수·매도 체결대금, 전 종목 추세 한 줄.

- 모두 이미 받아 둔 로컬 자료만 읽는다(공급처 호출·NAS 접속 없음). st.lock 을 쓰지 않는다.
- 기준 시각에 이미 받은 자료(avail ≤ as_of)만 쓴다. 공급처가 다른 분봉을 한 차트에 섞지 않고 한쪽만 고른다.
- 표시 전용이다. 기법 조건·알림·시장 집계에는 넣지 않는다.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Any

from .live.tossfeed import toss_db_path
from .live.tossstore import KRX_1M
from .timeutil import MINUTES, minute_label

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
                rows = self._conn.execute("SELECT t, c, volume FROM toss_bars_1m WHERE date=? AND symbol=? AND session='krx' AND avail<=? ORDER BY t",
                                          (date, symbol, as_of)).fetchall()
            except sqlite3.Error:
                self._conn = None
                return []
        out: list[dict[str, Any]] = []
        for t, c, v in rows:
            i = min(t - KRX_1M[0], MINUTES - 1)   # 15:30 에 시작한 마감 단일가 봉은 키움처럼 마지막 분에 합친다
            if out and out[-1]["i"] == i:
                out[-1]["c"], out[-1]["v"] = c, out[-1]["v"] + v
            else:
                out.append({"i": i, "t": minute_label(i), "c": c, "v": v})
        return out

    def bars(self, ctx, symbol: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """화면용 분봉. 저장된 키움 분봉(rows)이 없거나 뒤처졌고 토스 분봉이 더 최근이면 토스 분봉으로 보여 준다."""
        if not self.st.live:
            return {"bars": rows, "source": "synthetic", "source_label": SOURCE["synthetic"]}
        src = "live"
        if ctx.feed.scenario == "normal" and self.behind(ctx, rows):
            t = self._toss(ctx.date, symbol, ctx.as_of)
            if t and (not rows or t[-1]["i"] > rows[-1]["i"] + TOSS_LEAD_MIN):
                rows, src = t, "toss"
        return {"bars": rows, "source": src, "source_label": SOURCE[src] + (f" · {rows[-1]['t']}까지 받음(최대 10분쯤 늦음)" if src == "toss" else "")}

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
