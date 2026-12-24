"""OVH(Hot) DB 쓰기 도우미. 모든 쓰기는 멱등(같은 키는 갱신 또는 유지)이라 재실행·재접속 후 다시 써도 안전하다."""

from __future__ import annotations

import json
import time
from typing import Any, Iterable

from ..db import Database
from ..timeutil import MINUTES, day_open_ts
from .source import BarRow

BAR_COLS = ["symbol", "date", "m", "ts", "o", "h", "l", "c", "volume", "value", "avail", "src"]
STATUS_KEY = "collector_status"


class HotStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- 분봉
    def write_bars(self, symbol: str, date: str, rows: Iterable[BarRow], *, src: str, avail: int, overwrite: bool = True) -> int:
        """overwrite=False 면 이미 있는 분은 그대로 두고 빈 분만 채운다(보정·보완용)."""
        base = day_open_ts(date)
        data = [(symbol, date, m, base + 60 * m, o, h, l, c, v, val, max(avail, base + 60 * m + 60), src)
                for (m, o, h, l, c, v, val) in rows if 0 <= m < MINUTES]
        if not data:
            return 0
        self.db.upsert("bars_1m", BAR_COLS, ["symbol", "date", "m"], data, update=None if overwrite else [])
        return len(data)

    def write_index(self, date: str, rows: Iterable[tuple[int, float]], *, avail: int, overwrite: bool = True) -> int:
        base = day_open_ts(date)
        data = [(date, m, base + 60 * m, float(v), max(avail, base + 60 * m + 60)) for m, v in rows if 0 <= m < MINUTES]
        if data:
            # 이미 있는 분은 값만 갱신하고 처음 이용 가능해진 시각(avail)은 유지한다(재생 시점 정합성)
            self.db.upsert("index_1m", ["date", "m", "ts", "value", "avail"], ["date", "m"], data, update=["ts", "value"] if overwrite else [])
        return len(data)

    def have_minutes(self, date: str, symbol: str) -> set[int]:
        return {r[0] for r in self.db.rows("SELECT m FROM bars_1m WHERE date=? AND symbol=?", (date, symbol))}

    def add_gap(self, date: str, symbol: str | None, start_m: int, end_m: int, kind: str, note: str) -> None:
        start_m, end_m = max(0, start_m), min(MINUTES - 1, end_m)
        if end_m < start_m:
            return
        dup = self.db.scalar("SELECT COUNT(*) FROM feed_gaps WHERE date=? AND COALESCE(symbol,'')=? AND start_m=? AND end_m=? AND kind=?",
                             (date, symbol or "", start_m, end_m, kind))
        if not dup:
            self.db.execute("INSERT INTO feed_gaps (date, symbol, start_m, end_m, kind, note) VALUES (?,?,?,?,?,?)",
                            (date, symbol, start_m, end_m, kind, note[:300]))

    # ---------------------------------------------------------------- 기준 정보
    def ensure_trading_day(self, date: str, prev_date: str | None, note: str | None = None) -> None:
        o = day_open_ts(date)
        self.db.upsert("trading_days", ["date", "prev_date", "open_ts", "close_ts", "note"], ["date"],
                       [(date, prev_date, o, o + MINUTES * 60, note)])

    def last_trading_day_before(self, date: str) -> str | None:
        return self.db.scalar("SELECT MAX(date) FROM trading_days WHERE date < ?", (date,))

    def ensure_symbols(self, rows: list[dict[str, Any]], today: str) -> int:
        data = [(r["symbol"], r.get("name") or r["symbol"], r.get("kind") or "unclassified", r.get("market") or "UNKNOWN",
                 r.get("listed_date") or today, None, "live") for r in rows]
        self.db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"], data,
                       update=["name", "kind", "market", "delisted_date"])
        return len(data)

    def ensure_placeholder_symbols(self, symbols: Iterable[str], today: str) -> int:
        """테마·순위에만 나온 종목(마스터 밖)도 외래키를 맞추기 위해 '미분류'로 넣는다. 이미 있으면 그대로."""
        data = [(s, s, "unclassified", "UNKNOWN", today, None, "live") for s in set(symbols) if s]
        self.db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"], data, update=[])
        return len(data)

    def mark_delisted(self, present: set[str], date: str) -> int:
        """마스터 조회가 완전할 때만 호출: 목록에서 사라진 종목에 폐지일(직전 거래일)을 남긴다."""
        prev = self.last_trading_day_before(date) or date
        gone = [r[0] for r in self.db.rows("SELECT symbol FROM symbols WHERE delisted_date IS NULL AND market IN ('KOSPI','KOSDAQ')")
                if r[0] not in present]
        for s in gone:
            self.db.execute("UPDATE symbols SET delisted_date=? WHERE symbol=?", (prev, s))
        return len(gone)

    def clamp_listed_date(self, symbols: Iterable[str], date: str) -> int:
        """실제 분봉이 존재하는 종목의 상장일이 그 거래일보다 뒤로 잡혀 있으면(임시 등록 등) 해당 거래일로 맞춘다."""
        n = 0
        for s in set(symbols):
            cur = self.db.scalar("SELECT listed_date FROM symbols WHERE symbol=?", (s,))
            if cur and cur > date:
                self.db.execute("UPDATE symbols SET listed_date=? WHERE symbol=?", (date, s))
                n += 1
        return n

    def extend_theme_membership_back(self, earliest_date: str) -> int:
        """백필된 과거 거래일에도 테마 구성이 조회되도록, 열린 소속의 시작일을 earliest_date 로 확장한다."""
        rows = self.db.rows(
            "SELECT theme_id, symbol, valid_from, known_at FROM theme_membership WHERE valid_to IS NULL AND valid_from > ?",
            (earliest_date,),
        )
        if not rows:
            return 0
        target_known = day_open_ts(earliest_date) - 3600
        moved = 0
        for tid, sym, vf, ka in rows:
            exists = self.db.scalar(
                "SELECT COUNT(*) FROM theme_membership WHERE theme_id=? AND symbol=? AND valid_from=?",
                (tid, sym, earliest_date),
            )
            if exists:
                continue
            new_ka = min(int(ka), target_known)
            self.db.execute(
                "UPDATE theme_membership SET valid_from=?, known_at=? WHERE theme_id=? AND symbol=? AND valid_from=?",
                (earliest_date, new_ka, tid, sym, vf),
            )
            moved += 1
        return moved

    def write_trade_side(self, date: str, rows: list[tuple], *, avail: int) -> int:
        """키움 실시간 체결의 매수·매도 구분 1분 집계(trade_side_1m). 같은 분이 다시 오면(늦게 온 체결) 더하고,
        체결강도는 더 늦은 체결 시각의 값으로 바꾼다. rows: MinuteAggregator.flush_side 형식."""
        if not rows:
            return 0
        cols = ["date", "symbol", "m", "buy_vol", "sell_vol", "buy_cnt", "sell_cnt", "buy_value", "sell_value", "strength", "strength_sec",
                "complete", "avail"]
        add = ", ".join(f"{c}=trade_side_1m.{c}+excluded.{c}" for c in cols[3:9])
        newer = "excluded.strength IS NOT NULL AND (trade_side_1m.strength IS NULL OR COALESCE(excluded.strength_sec, 0) >= COALESCE(trade_side_1m.strength_sec, 0))"
        sql = (f"INSERT INTO trade_side_1m ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) ON CONFLICT (date, symbol, m) DO UPDATE SET "
               f"{add}, strength=CASE WHEN {newer} THEN excluded.strength ELSE trade_side_1m.strength END, "
               f"strength_sec=CASE WHEN {newer} THEN excluded.strength_sec ELSE trade_side_1m.strength_sec END, "
               "complete=CASE WHEN trade_side_1m.complete=0 OR excluded.complete=0 THEN 0 ELSE 1 END, avail=excluded.avail")
        self.db.executemany(sql, [(date, s, m, *rest, avail) for s, m, *rest in rows])
        return len(rows)

    def write_live_quotes(self, date: str, rows: list[tuple], *, at: int) -> int:
        """구독 종목의 마지막 체결가를 종목마다 한 줄로 덮어쓴다(화면 표시용). rows: (종목, 가격, 체결 시각, 체결강도)."""
        if rows:
            with self.db.tx():   # 200종목이라도 쓰기 한 번
                self.db.upsert("live_quotes", ["symbol", "date", "price", "ts", "strength", "active", "updated_at"], ["symbol"],
                               [(s, date, p, ts, st, 1, at) for s, p, ts, st in rows])
        return len(rows)

    def drop_live_quotes(self, symbols: Iterable[str] | None = None) -> None:
        """구독에서 빠진 종목(None = 전부)은 더 갱신되지 않는다고 표시한다. 값은 남긴다."""
        if symbols is None:
            self.db.execute("UPDATE live_quotes SET active=0 WHERE active=1")
        else:
            self.db.executemany("UPDATE live_quotes SET active=0 WHERE symbol=?", [(s,) for s in symbols])

    def write_live_books(self, date: str, rows: list[tuple], *, at: int) -> int:
        """관찰 종목의 마지막 호가. rows: (종목, 시각, 매도 총잔량, 매수 총잔량, 단계 JSON)."""
        if rows:
            with self.db.tx():
                self.db.upsert("live_books", ["symbol", "date", "ts", "ask_total", "bid_total", "levels", "updated_at"], ["symbol"],
                               [(s, date, ts, a, b, lv, at) for s, ts, a, b, lv in rows])
        return len(rows)

    def drop_live_books(self) -> None:
        self.db.execute("DELETE FROM live_books")

    def write_prev_close(self, date: str, rows: Iterable[tuple[str, int]]) -> int:
        data = [(s, date, int(c)) for s, c in rows if c]
        self.db.upsert("prev_close", ["symbol", "date", "close"], ["symbol", "date"], data)
        return len(data)

    def sync_themes(self, groups: list[dict[str, Any]], members: dict[str, tuple[list[str], bool]], date: str, known_at: int) -> dict[str, int]:
        """테마 소속 이력: 새로 보인 소속은 valid_from=오늘, 사라진 소속은 valid_to=오늘(조회가 완전한 테마만)."""
        self.db.upsert("themes", ["theme_id", "name"], ["theme_id"], [(g["theme_id"], g["name"]) for g in groups])
        added = closed = 0
        for tid, (syms, complete) in members.items():
            open_rows = {r[0]: r[1] for r in self.db.rows(
                "SELECT symbol, valid_from FROM theme_membership WHERE theme_id=? AND valid_to IS NULL", (tid,))}
            for s in syms:
                if s not in open_rows:
                    self.db.upsert("theme_membership", ["theme_id", "symbol", "valid_from", "valid_to", "known_at"],
                                   ["theme_id", "symbol", "valid_from"], [(tid, s, date, None, known_at)], update=["valid_to"])
                    added += 1
            if complete:
                for s, vf in open_rows.items():
                    if s not in syms and vf < date:
                        self.db.execute("UPDATE theme_membership SET valid_to=? WHERE theme_id=? AND symbol=? AND valid_from=?", (date, tid, s, vf))
                        closed += 1
        return {"themes": len(groups), "added": added, "closed": closed}

    # ---------------------------------------------------------------- 수집기 상태
    def set_status(self, **status: Any) -> None:
        status["updated_at"] = int(time.time())
        self.db.upsert("meta", ["k", "v"], ["k"], [(STATUS_KEY, json.dumps(status, ensure_ascii=False, default=str))])

    def get_status(self) -> dict[str, Any] | None:
        v = self.db.scalar("SELECT v FROM meta WHERE k=?", (STATUS_KEY,))
        try:
            return json.loads(v) if v else None
        except ValueError:
            return None

    def last_bar_ts(self, date: str | None = None) -> int | None:
        if date:
            m = self.db.scalar("SELECT MAX(m) FROM bars_1m WHERE date=?", (date,))
            return None if m is None else day_open_ts(date) + 60 * int(m)
        d = self.db.scalar("SELECT MAX(date) FROM bars_1m")
        return None if d is None else self.last_bar_ts(d)
