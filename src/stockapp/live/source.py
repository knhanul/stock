"""공급원 어댑터: stockp0 의 키움·한투 클라이언트를 재사용해 stockapp DB 행 형태로 바꾼다.

분봉 시각 해석(봉의 끝 시각인지 시작 시각인지)은 공식 문서에 명시가 없어 설정(kiwoom_bar_label·kis_bar_label, 기본 end)으로 두고
실측 첫날 WebSocket 집계 봉과 대조해 확정한다(docs/live/runbook.md). 해석과 무관하게 분 인덱스는 0..389 로 모으고,
범위를 벗어난 봉(09:00 이전 동시호가·15:30 단일가)은 가장 가까운 정규장 분에 합친다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Mapping

from stockp0.clock import Clock
from stockp0.config import load_credentials
from stockp0.http import Transport, UrllibTransport
from stockp0.providers.base import ProviderError
from stockp0.providers.kis import KisRest
from stockp0.providers.kiwoom import KiwoomRest, KiwoomWsProtocol
from stockp0.secrets import REDACTOR

from ..timeutil import KST, MINUTES, day_open_ts

log = logging.getLogger("stockapp.live")

# 분봉 행: (m, o, h, l, c, volume, value)
BarRow = tuple[int, int, int, int, int, int, int]

MARKETS = {"0": "KOSPI", "10": "KOSDAQ"}


def bar_date_minute(bar_time: str, label: str) -> tuple[str, int] | None:
    """공급원 시각 'YYYYMMDDHHMMSS' → (YYYY-MM-DD, 분 인덱스). 범위 밖은 0·389로 모은다."""
    s = str(bar_time or "").strip()
    if len(s) != 14 or not s.isdigit():
        return None
    d = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    hh, mm = int(s[8:10]), int(s[10:12])
    m = (hh - 9) * 60 + mm - (1 if label == "end" else 0)
    return d, max(0, min(MINUTES - 1, m))


def bar_minute(bar_time: str, date: str, label: str) -> int | None:
    """공급원 시각 'YYYYMMDDHHMMSS'(또는 HHMMSS) → 분 인덱스. 다른 날짜면 None. 범위 밖은 0·389로 모은다."""
    s = str(bar_time or "").strip()
    if len(s) == 14:
        if f"{s[:4]}-{s[4:6]}-{s[6:8]}" != date:
            return None
        hms = s[8:]
    elif len(s) == 6:
        hms = s
    else:
        return None
    try:
        hh, mm = int(hms[:2]), int(hms[2:4])
    except ValueError:
        return None
    m = (hh - 9) * 60 + mm - (1 if label == "end" else 0)
    return max(0, min(MINUTES - 1, m))


def merge_bars(rows: list[tuple[int, str, int, int, int, int, int]]) -> list[BarRow]:
    """(m, 정렬키, o, h, l, c, volume) 목록 → 같은 분을 합친 분봉(거래대금은 종가×거래량 추정)."""
    by: dict[int, list] = {}
    for m, key, o, h, l, c, v in sorted(rows, key=lambda r: (r[0], r[1])):
        if None in (o, h, l, c) or v is None or v <= 0:
            continue
        b = by.get(m)
        if b is None:
            by[m] = [o, h, l, c, v]
        else:
            b[1], b[2], b[3], b[4] = max(b[1], h), min(b[2], l), c, b[4] + v
    return [(m, o, h, l, c, v, c * v) for m, (o, h, l, c, v) in sorted(by.items())]


@dataclass
class SourceStatus:
    kiwoom_configured: bool
    kiwoom_env: str
    kis_configured: bool
    kis_env: str

    def to_dict(self) -> dict[str, Any]:
        return {"kiwoom": {"configured": self.kiwoom_configured, "env": self.kiwoom_env},
                "kis": {"configured": self.kis_configured, "env": self.kis_env, "role": "읽기 전용 보조(당일 분봉)"}}


class LiveSource:
    def __init__(self, settings, *, kiwoom: KiwoomRest, kis: KisRest | None = None, clock: Clock | None = None,
                 ws_connect: Callable[[str], Any] | None = None) -> None:
        self.s = settings
        self.kw = kiwoom
        self.kis = kis if (kis is not None and kis.creds.configured) else None
        self.clock = clock or Clock()
        self._ws_connect = ws_connect
        self.stats = {"kiwoom_bars_calls": 0, "kis_bars_calls": 0, "kis_fallback_used": 0, "errors": 0}

    @classmethod
    def from_env(cls, settings, environ: Mapping[str, str] | None = None, *, transport: Transport | None = None,
                 clock: Clock | None = None, ws_connect=None) -> "LiveSource":
        clock = clock or Clock()
        tr = transport or UrllibTransport()
        kw = KiwoomRest(load_credentials("kiwoom", environ), tr, clock)
        kis_creds = load_credentials("kis", environ)
        kis = KisRest(kis_creds, tr, clock) if kis_creds.configured else None
        return cls(settings, kiwoom=kw, kis=kis, clock=clock, ws_connect=ws_connect)

    def status(self) -> SourceStatus:
        return SourceStatus(self.kw.creds.configured, self.kw.creds.env,
                            bool(self.kis), self.kis.creds.env if self.kis else "-")

    # ---------------------------------------------------------------- 기준 정보
    def master(self) -> tuple[list[dict[str, Any]], bool]:
        rows, complete = [], True
        for tp, market in MARKETS.items():
            r, c = self.kw.stock_list(tp)
            complete = complete and c
            for x in r:
                x["market"] = market
                x["kind"] = classify_kind(x["symbol"], x["name"])
            rows.extend(r)
        return rows, complete

    def ranking(self, top_n: int) -> list[dict[str, Any]]:
        pages = max(1, (top_n + 49) // 50)
        snap = self.kw.trade_value_ranking(exchange=self.s.live_exchange, max_pages=min(pages, 6))
        return [{"symbol": r.symbol, "name": r.name, "rank": r.rank, "value_mn": r.trade_value_million_krw}
                for r in snap.rows[:top_n] if r.symbol]

    def themes(self, limit: int) -> tuple[list[dict[str, Any]], dict[str, tuple[list[str], bool]]]:
        groups, _ = self.kw.theme_groups(exchange=self.s.live_exchange, max_pages=max(1, (limit + 99) // 100))
        groups = groups[:limit]
        members: dict[str, tuple[list[str], bool]] = {}
        for g in groups:
            try:
                ms, _, complete = self.kw.theme_members(g.theme_id, exchange=self.s.live_exchange, max_pages=3)
            except ProviderError as e:
                log.warning("테마 구성 조회 실패 %s: %s", g.theme_id, e.safe_message)
                self.stats["errors"] += 1
                continue
            members[g.theme_id] = (sorted({m.symbol.split("_")[0] for m in ms if m.symbol}), complete)
        return [{"theme_id": g.theme_id, "name": g.name} for g in groups], members

    # ---------------------------------------------------------------- 분봉
    def kiwoom_bars(self, symbol: str, date: str, *, max_pages: int = 2) -> list[BarRow]:
        self.stats["kiwoom_bars_calls"] += 1
        bars, _ = self.kw.minute_bars(symbol, exchange=self.s.live_exchange, base_dt=date.replace("-", ""), max_pages=max_pages)
        rows = []
        for b in bars:
            m = bar_minute(b.bar_time, date, self.s.kiwoom_bar_label)
            if m is not None:
                rows.append((m, b.bar_time, b.open, b.high, b.low, b.close, b.volume))
        return merge_bars(rows)

    def kis_bars(self, symbol: str, date: str, need: set[int] | None = None) -> list[BarRow]:
        """한투 당일 분봉(호출당 최대 30건). 필요한 분이 덮일 때까지 15:30부터 거꾸로 30분씩 조회한다(최대 14회)."""
        if self.kis is None:
            return []
        today = datetime.fromtimestamp(self.clock.wall_ns() / 1e9, tz=KST).date().isoformat()
        if date != today:
            return []  # FHKST03010200 은 당일만
        want = set(need) if need else set(range(MINUTES))
        hi = max(want)
        rows: list = []
        exch = self.s.live_exchange if self.s.live_exchange in ("KRX", "NXT", "INTEGRATED") else "KRX"
        for _ in range(14):
            label_min = hi + (1 if self.s.kis_bar_label == "end" else 0)
            hh, mm = 9 + label_min // 60, label_min % 60
            self.stats["kis_bars_calls"] += 1
            bars, _ = self.kis.minute_bars(symbol, exchange=exch, until_hhmmss=f"{hh:02d}{mm:02d}00")
            got = []
            for b in bars:
                m = bar_minute(b.bar_time, date, self.s.kis_bar_label)
                if m is not None:
                    got.append(m)
                    rows.append((m, b.bar_time, b.open, b.high, b.low, b.close, b.volume))
            if not got:
                break
            lo = min(got)
            if lo <= min(want) or lo == 0:
                break
            hi = lo - 1
        return [r for r in merge_bars(rows) if r[0] in want]

    def symbol_bars(self, symbol: str, date: str, need: set[int] | None = None) -> tuple[list[BarRow], str]:
        """키움 분봉 우선, 실패하거나 필요한 분이 비면 한투로 보완. 반환 (분봉, 공급원 표시)."""
        rows: list[BarRow] = []
        src = "kiwoom_rest"
        try:
            rows = self.kiwoom_bars(symbol, date)
        except ProviderError as e:
            self.stats["errors"] += 1
            log.warning("키움 분봉 실패 %s: %s", symbol, e.safe_message)
        if need is not None:
            rows = [r for r in rows if r[0] in need]
        if self.s.kis_fallback and self.kis is not None:
            have = {r[0] for r in rows}
            missing = (need if need is not None else set()) - have
            if not rows or missing:
                try:
                    extra = self.kis_bars(symbol, date, missing or need)
                except ProviderError as e:
                    self.stats["errors"] += 1
                    log.warning("한투 분봉 보완 실패 %s: %s", symbol, e.safe_message)
                    extra = []
                extra = [r for r in extra if r[0] not in have]
                if extra:
                    self.stats["kis_fallback_used"] += 1
                    rows = sorted(rows + extra)
                    src = "kis_rest" if not have else "kiwoom_rest+kis_rest"
        return rows, src

    def kiwoom_bars_multi(self, symbol: str, dates: set[str], *, base_dt: str | None = None, max_pages: int = 10) -> dict[str, list[BarRow]]:
        """키움 ka10080 연속조회로 여러 거래일 분봉을 한 번에 수집한다."""
        if not dates:
            return {}
        self.stats["kiwoom_bars_calls"] += 1
        min_dt = min(dates).replace("-", "")
        end_dt = (base_dt or max(dates)).replace("-", "")
        bars, _ = self.kw.minute_bars(symbol, exchange=self.s.live_exchange, base_dt=end_dt, max_pages=max_pages, stop_before_dt=min_dt)
        grouped: dict[str, list[tuple[int, str, int, int, int, int, int]]] = {}
        for b in bars:
            dm = bar_date_minute(b.bar_time, self.s.kiwoom_bar_label)
            if dm is None or dm[0] not in dates:
                continue
            grouped.setdefault(dm[0], []).append((dm[1], b.bar_time, b.open, b.high, b.low, b.close, b.volume))
        return {d: merge_bars(rs) for d, rs in grouped.items()}

    def symbol_bars_multi(self, symbol: str, dates: set[str], *, base_dt: str | None = None, max_pages: int = 10) -> tuple[dict[str, list[BarRow]], dict[str, str]]:
        """과거 여러 거래일 분봉 조회(키움 주력, 당일 누락 시 한투 읽기 전용 보조)."""
        by_day: dict[str, list[BarRow]] = {}
        src_by_day: dict[str, str] = {}
        try:
            by_day = self.kiwoom_bars_multi(symbol, dates, base_dt=base_dt, max_pages=max_pages)
            for d, rs in by_day.items():
                if rs:
                    src_by_day[d] = "kiwoom_rest:backfill"
        except ProviderError as e:
            self.stats["errors"] += 1
            log.warning("키움 과거 분봉 실패 %s: %s", symbol, e.safe_message)
        today = datetime.fromtimestamp(self.clock.wall_ns() / 1e9, tz=KST).date().isoformat()
        if today in dates and not by_day.get(today) and self.s.kis_fallback and self.kis is not None:
            try:
                extra = self.kis_bars(symbol, today)
                if extra:
                    self.stats["kis_fallback_used"] += 1
                    by_day[today] = extra
                    src_by_day[today] = "kis_rest:backfill"
            except ProviderError as e:
                self.stats["errors"] += 1
                log.warning("한투 당일 분봉 보조 실패 %s: %s", symbol, e.safe_message)
        return by_day, src_by_day

    def index_bars(self, date: str) -> list[tuple[int, float]]:
        bars, _ = self.kw.index_minute_bars(self.s.live_index_code, base_dt=date.replace("-", ""), max_pages=2)
        by: dict[int, tuple[str, float]] = {}
        for b in bars:
            m = bar_minute(b["bar_time"], date, self.s.kiwoom_bar_label)
            if m is None:
                continue
            if m not in by or b["bar_time"] > by[m][0]:
                by[m] = (b["bar_time"], b["close"])
        return [(m, v) for m, (_, v) in sorted(by.items())]

    def index_bars_multi(self, dates: set[str], *, base_dt: str | None = None, max_pages: int = 10) -> dict[str, list[tuple[int, float]]]:
        """키움 ka20005 연속조회로 여러 거래일 업종/지수 분봉을 수집한다."""
        if not dates:
            return {}
        min_dt = min(dates).replace("-", "")
        end_dt = (base_dt or max(dates)).replace("-", "")
        bars, _ = self.kw.index_minute_bars(self.s.live_index_code, base_dt=end_dt, max_pages=max_pages, stop_before_dt=min_dt)
        by: dict[str, dict[int, tuple[str, float]]] = {}
        for b in bars:
            dm = bar_date_minute(b["bar_time"], self.s.kiwoom_bar_label)
            if dm is None or dm[0] not in dates:
                continue
            d, m = dm
            slot = by.setdefault(d, {})
            if m not in slot or b["bar_time"] > slot[m][0]:
                slot[m] = (b["bar_time"], b["close"])
        return {d: [(m, v) for m, (_, v) in sorted(slot.items())] for d, slot in by.items()}

    # ---------------------------------------------------------------- 실시간
    def ws_protocol(self) -> KiwoomWsProtocol:
        return KiwoomWsProtocol(self.kw.token, exchange=self.s.live_exchange, types=("0B",), group="1")

    def ws_connect(self):
        proto = self.ws_protocol()
        url = proto.url(self.kw.creds.env)
        if self._ws_connect is not None:
            return self._ws_connect(url)
        from stockp0.realtime import WebsocketsConnection

        return WebsocketsConnection(url, self.clock)


def classify_kind(symbol: str, name: str) -> str:
    """간단 분류(추정): 스팩 → spac, 종목코드 끝자리가 0이 아니면 우선주, ETF·ETN 이름표 → etf, 나머지 stock."""
    n = name.upper()
    if "스팩" in name or "SPAC" in n:
        return "spac"
    if any(k in n for k in ("KODEX", "TIGER", "KBSTAR", "ARIRANG", "HANARO", "KOSEF", "ACE ", "SOL ", "RISE ", "PLUS ", " ETN")):
        return "etf"
    if symbol and symbol[-1] != "0":
        return "preferred"
    return "stock"


def session_bounds(date: str) -> tuple[int, int]:
    o = day_open_ts(date)
    return o, o + MINUTES * 60


def redact(s: str) -> str:
    return REDACTOR.text(s)
