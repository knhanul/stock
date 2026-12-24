"""화면용 실시간 현재가(D-175). 보이는 종목 몇 개의 가격만 아주 가볍게 읽는다.

- 읽는 곳: 수집기가 1~2초마다 덮어쓰는 live_quotes(구독 종목) → 토스 1분 현재가(quotes.db, 전 종목) → 마지막 완성 분봉.
  공급처 호출·토큰 발급·NAS 접속·시장 계산이 없고 st.lock 도 쓰지 않는다. SQLite 는 별도 읽기 전용 연결을 쓴다.
- 어디서 온 값인지와 체결 시각을 함께 준다. 값을 합치거나 추정하지 않는다.
- 표시 전용이다. 기법 조건과 알림은 완성된 분봉으로만 판정한다. 과거 시각 화면(고정·재생)과 합성 모드에는 주지 않는다.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from typing import Any

from .db import Database
from .live.quotes import quotes_db_path
from .timeutil import MINUTES, day_open_ts, kst

MAX_SYMBOLS = 100
SYM_RE = re.compile(r"[0-9A-Za-z]{1,12}")
FEED_STALE_S = 30      # 수집기 상태 기록이 이보다 오래되면 실시간으로 보지 않는다
LATE_S = 300           # 토스 1분 현재가 바퀴가 이보다 오래되면 '지연'
LABEL = {"live": "실시간", "minute": "1분 시세", "bar": "분봉", "late": "지연", "closed": "마감"}


def parse_symbols(raw: str) -> list[str]:
    out = list(dict.fromkeys(s for s in raw.split(",") if SYM_RE.fullmatch(s)))
    return out[:MAX_SYMBOLS]


class LiveQuotes:
    def __init__(self, st) -> None:
        self.st = st
        self.on = st.live and st.settings.live_quote_write_s > 0
        self._lock = threading.Lock()
        self._db: Database | None = None
        self._toss: sqlite3.Connection | None = None
        self.toss_path = quotes_db_path(st.settings)
        s = st.settings   # 관찰이 이 수를 넘으면 추세 종목의 구독 자리가 줄어든다(표시용)
        self.pin_room = max(0, 200 - s.live_universe_spare - s.live_universe_top_n - s.live_universe_trend_n) if st.live and s.live_universe_mode == "trend" else None

    def _reader(self) -> Database:
        if self._db is None:
            src = self.st.db
            self._db = Database.sqlite_reader(src.path) if src.backend == "sqlite" and src.path else src
        return self._db

    def _toss_rows(self, date: str, syms: list[str]) -> tuple[dict[str, tuple], int | None]:
        """토스 1분 현재가와 마지막 바퀴 시각. 파일이 없거나 읽지 못하면 빈 값."""
        import json

        if not getattr(self.st.settings, "toss_quotes", True):
            return {}, None
        try:
            if self._toss is None:
                self._toss = sqlite3.connect(f"file:{self.toss_path}?mode=ro", uri=True, check_same_thread=False, timeout=1.0)
            q = ",".join("?" for _ in syms)
            rows = {r[0]: r[1:] for r in self._toss.execute(
                f"SELECT symbol, price, prev_close, price_ts FROM quotes WHERE date=? AND symbol IN ({q})", (date, *syms))}
            m = self._toss.execute("SELECT v FROM quotes_meta WHERE k='last_round'").fetchone()
            last = json.loads(m[0]) if m else {}
            return rows, (int(last["at"]) if last.get("date") == date and last.get("at") else None)
        except (sqlite3.Error, ValueError):
            self._toss = None
            return {}, None

    def reader(self) -> Database:
        with self._lock:
            return self._reader()

    def seen(self, symbol: str) -> bool:
        """회원이 이 종목 화면을 열어 두었다고 남긴다(수집기가 빈자리에서 잠깐 구독). 보통주·ETF 등 종목표에 있는 종목만."""
        if not self.st.live or self.st.settings.live_view_max <= 0 or symbol not in self.st.repo.symbols():
            return False
        self.st.db.upsert("live_views", ["symbol", "seen_at"], ["symbol"], [(symbol, self.st.clock.now())])
        return True

    def get(self, syms: list[str]) -> dict[str, Any]:
        now = self.st.clock.now()
        if not self.on:
            return {"enabled": False, "items": {}}
        date = self.st.repo.live_date
        o = day_open_ts(date)
        closed, session = now >= o + MINUTES * 60, o <= now < o + MINUTES * 60 + 60
        out: dict[str, Any] = {"enabled": True, "date": date, "now": now, "now_kst": kst(now), "session": session,
                               "poll_ms": 2000 if session else 30000, "items": {}}
        if not syms:
            return out
        with self._lock:
            db = self._reader()
            q = ",".join("?" for _ in syms)
            live = {r[0]: r[1:] for r in db.rows(f"SELECT symbol, price, ts, strength, active FROM live_quotes WHERE date=? AND symbol IN ({q})", (date, *syms))}
            prev = {r[0]: r[1] for r in db.rows(f"SELECT symbol, close FROM prev_close WHERE date=? AND symbol IN ({q})", (date, *syms))}
            col = self.st.collector(db)
            toss, toss_at = self._toss_rows(date, syms)
            bars: dict[str, tuple] = {}
            for s in syms:
                if s not in live and s not in toss:
                    r = db.rows("SELECT m, c FROM bars_1m WHERE date=? AND symbol=? ORDER BY m DESC LIMIT 1", (date, s))
                    if r:
                        bars[s] = r[0]
        feed_ok = col.get("ws") == "connected" and col.get("heartbeat_age_s", 1 << 30) <= FEED_STALE_S and col.get("date") == date
        for s in syms:
            it = self._pick(live.get(s), toss.get(s), bars.get(s), prev.get(s), feed_ok=feed_ok, closed=closed, open_ts=o,
                            toss_late=toss_at is None or now - toss_at > LATE_S)
            if it:
                out["items"][s] = it
        return out

    @staticmethod
    def _pick(lv, toss, bar, prev, *, feed_ok: bool, closed: bool, open_ts: int, toss_late: bool) -> dict[str, Any] | None:
        strength = None
        if lv and ((feed_ok and lv[3]) or closed or not toss or toss[2] is None or lv[1] >= toss[2]):
            price, ts, strength = lv[0], int(lv[1]), lv[2]
            kind = "closed" if closed else "live" if feed_ok and lv[3] else "late"
        elif toss:
            price, ts = toss[0], toss[2]
            prev = prev or toss[1]
            kind = "closed" if closed else "late" if toss_late else "minute"
        elif bar:
            price, ts = bar[1], open_ts + 60 * (bar[0] + 1)
            kind = "closed" if closed else "bar"
        else:
            return None
        return {"price": price, "prev_close": prev, "change": price - prev if prev else None,
                "change_pct": round((price / prev - 1) * 100, 3) if prev else None,
                "ts": ts, "kst": kst(ts) if ts else None, "kind": kind, "label": LABEL[kind], "strength": strength}
