"""거래일 달력·시간대(STOCK-07 9절). 외부 호출·NAS 접속 없음(계산만).

- 시간대는 IANA 이름으로만 계산한다(서머타임은 zoneinfo 규칙표, 고정 시차를 쓰지 않음).
- 휴장일은 코드에 적지 않는다. NAS md_market_calendar(공식 자료를 관리자가 가져온 행 · KRX 실거래 기록)를 수집 워커가
  OVH meta(ac.calendar)에 최근 구간만 요약해 두고, 화면·계획은 그것만 읽는다. 달력 행이 없는 평일은 '확인 불가'(unknown).
- 정규장 마감 시각은 시장 구조 정보(거래소 공시)이며, 조기 폐장은 달력 행의 close_local 로 덮어쓴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


@dataclass(frozen=True)
class MarketDef:
    id: str
    name: str
    tz: str
    open_local: str
    close_local: str
    basis: str          # 정규장 시간 근거(공식 문서 확인 / 확인 필요)
    holiday_source: str  # 휴장일 공식 자료 위치(가져오기는 관리자 CLI: stockapp md-auto calendar-import)


# 정규장 시간: 거래소 공시 기준. '확인일'은 문서(MARKET-CALENDAR.md)에 적는다. 휴장일은 넣지 않는다.
MARKETS: tuple[MarketDef, ...] = (
    MarketDef("KRX", "한국거래소", "Asia/Seoul", "09:00", "15:30", "KRX 정규장(공식)", "KRX 정보데이터시스템 휴장일 공지 · NAS trading_days 실거래 기록"),
    MarketDef("NYSE", "미국 증시(NYSE·NASDAQ)", "America/New_York", "09:30", "16:00", "NYSE Holidays & Trading Hours(공식)",
              "https://www.nyse.com/markets/hours-calendars (휴장·조기 폐장 13:00)"),
    MarketDef("USBOND", "미국 국채·자금시장(FRED 금리)", "America/New_York", "08:00", "17:00", "SIFMA 권고 휴장일(확인 필요) — FRED 는 다음 영업일 반영",
              "SIFMA Holiday Schedule(관리자 가져오기, 확인 필요)"),
    MarketDef("JPX", "도쿄증권거래소", "Asia/Tokyo", "09:00", "15:30", "JPX 2024-11-05 부터 15:30 마감(공식 보도자료)", "JPX Market Holidays 페이지"),
    MarketDef("SSE", "상하이증권거래소", "Asia/Shanghai", "09:30", "15:00", "SSE 정규장(확인 필요)", "SSE 휴장 공지(확인 필요)"),
    MarketDef("HKEX", "홍콩거래소", "Asia/Hong_Kong", "09:30", "16:00", "HKEX 정규장(확인 필요)", "HKEX Trading Calendar(확인 필요)"),
    MarketDef("TWSE", "대만증권거래소", "Asia/Taipei", "09:00", "13:30", "TWSE 정규장(확인 필요)", "TWSE Holiday Schedule(확인 필요)"),
    MarketDef("LSE", "런던증권거래소", "Europe/London", "08:00", "16:30", "LSE 정규장(확인 필요)", "LSE Business Days(확인 필요)"),
    MarketDef("XETRA", "독일 Xetra", "Europe/Berlin", "09:00", "17:30", "Xetra 정규장(확인 필요)", "Deutsche Börse Trading Calendar(확인 필요)"),
    MarketDef("CME", "미국 선물(CME·NYMEX·COMEX·CBOT)", "America/Chicago", "17:00", "16:00", "상품별 상이(확인 필요)", "CME Holiday Calendar(확인 필요)"),
    MarketDef("FXG", "외환시장(24시간, 뉴욕 17:00 기준 일 마감)", "America/New_York", "17:00", "17:00", "관행(확인 필요)", "주말만 휴장으로 보고 나머지는 확인 불가"),
)
MARKET_BY_ID = {m.id: m for m in MARKETS}
REQUIRED_TZ = ("Asia/Seoul", "America/New_York", "Asia/Tokyo", "Asia/Shanghai", "Asia/Hong_Kong", "Asia/Taipei", "Europe/London", "Europe/Berlin")

_COUNTRY_IDX = {"KR": "KRX", "US": "NYSE", "JP": "JPX", "CN": "SSE", "HK": "HKEX", "TW": "TWSE", "DE": "XETRA", "GB": "LSE"}


def market_for(series_id: str) -> str:
    """지표 → 거래일 판정에 쓰는 시장. (지표 사전 calendar_id 를 덮지 않고 자동 수집 판단용으로만 쓴다)"""
    from .. import mdcatalog

    s = mdcatalog.SERIES_BY_ID.get(series_id)
    if s is None:
        return "KRX"
    if s.category in ("IDX", "FLOW"):
        return _COUNTRY_IDX.get(s.country or "", "NYSE")
    if s.category == "CMD":
        return "CME"
    if s.category == "RATE":
        return "KRX" if s.country == "KR" else "USBOND"
    if s.category == "FX":
        if s.country == "KR":
            return "KRX"
        return "USBOND" if series_id == "FX.USD_BROAD" else "FXG"
    return "KRX" if s.country == "KR" else "USBOND"   # 경제통계: 발표 판단은 발표 주기로, 달력은 표시용


# ------------------------------------------------------------------ 달력 요약(meta ac.calendar) 읽기
class Calendar:
    """{market: {date: {"o": 1|0, "c": "HH:MM"|None, "v": verify_status}}} — 워커가 NAS 에서 최근 구간만 옮겨 둔 것."""

    def __init__(self, data: dict[str, dict[str, dict[str, Any]]] | None = None) -> None:
        self.data = data or {}

    def row(self, market: str, d: date) -> dict[str, Any] | None:
        return (self.data.get(market) or {}).get(d.isoformat())

    def status(self, market: str, d: date) -> str:
        """open · closed · unknown. 주말은 휴장(외환·선물도 주말 일 마감 없음으로 본다), 행이 없는 평일은 unknown."""
        r = self.row(market, d)
        if r is not None and r.get("o") is not None:
            return "open" if int(r["o"]) == 1 else "closed"
        if d.weekday() >= 5:
            return "closed"
        return "unknown"

    def official(self, market: str, d: date) -> bool:
        r = self.row(market, d)
        return bool(r and r.get("o") is not None)

    def close_local(self, market: str, d: date) -> str:
        r = self.row(market, d)
        return (r or {}).get("c") or MARKET_BY_ID[market].close_local

    def close_ts(self, market: str, d: date) -> int:
        """현지 거래일 d 의 마감 시각(UTC epoch). 서머타임은 zoneinfo 로."""
        m = MARKET_BY_ID[market]
        hh, mm = map(int, self.close_local(market, d).split(":"))
        return int(datetime.combine(d, dtime(hh, mm), ZoneInfo(m.tz)).timestamp())

    def is_session(self, market: str, d: date) -> bool:
        return self.status(market, d) in ("open", "unknown")

    def add_sessions(self, market: str, d: date, n: int) -> date:
        """d 뒤로 n 번째 거래일(달력 open·확인 불가 평일을 거래일로 셈)."""
        x = d
        k = 0
        for _ in range(60):
            if k >= n:
                return x
            x += timedelta(days=1)
            if self.is_session(market, x):
                k += 1
        return x

    def prev_session(self, market: str, d: date) -> date:
        x = d
        for _ in range(30):
            x -= timedelta(days=1)
            if self.is_session(market, x):
                return x
        return d - timedelta(days=1)


def local_day(ts: float, tz: str) -> date:
    return datetime.fromtimestamp(ts, ZoneInfo(tz)).date()


def avail_ts(cal: Calendar, market: str, d: date, *, lag_sessions: int = 0, avail_local: str | None = None, delay_min: int = 0) -> int:
    """거래일 d 의 자료가 공급처에서 받을 수 있게 되는 시각(추정, 설정값).
    lag_sessions=0: 그날 마감 + delay_min. lag_sessions=n: n 거래일 뒤 현지 avail_local(없으면 마감 시각) + delay_min."""
    m = MARKET_BY_ID[market]
    if lag_sessions <= 0 and not avail_local:
        return cal.close_ts(market, d) + delay_min * 60
    day = cal.add_sessions(market, d, lag_sessions) if lag_sessions > 0 else d
    t = avail_local or cal.close_local(market, day)
    hh, mm = map(int, t.split(":"))
    return int(datetime.combine(day, dtime(hh, mm), ZoneInfo(m.tz)).timestamp()) + delay_min * 60


def expected_latest(cal: Calendar, market: str, now: float, **kw: Any) -> tuple[date | None, date | None]:
    """(받을 수 있어야 하는 가장 최근 거래일, 아직 공개 전인 가장 최근 거래일[발표 대기]).
    최근 거래일부터 거꾸로 보며 avail_ts ≤ now 인 첫 날이 기대 최신일."""
    m = MARKET_BY_ID[market]
    d = local_day(now, m.tz)
    pending = None
    for _ in range(40):
        if cal.is_session(market, d):
            if avail_ts(cal, market, d, **kw) <= now:
                return d, pending
            if cal.close_ts(market, d) <= now and pending is None:
                pending = d          # 장은 끝났지만 공급처 반영 전
        d -= timedelta(days=1)
    return None, pending


def next_avail_after(cal: Calendar, market: str, now: float, **kw: Any) -> int | None:
    """지금 이후 처음으로 새 거래일 자료가 공개될 시각."""
    m = MARKET_BY_ID[market]
    d = local_day(now, m.tz) - timedelta(days=7)
    for _ in range(40):
        if cal.is_session(market, d):
            t = avail_ts(cal, market, d, **kw)
            if t > now:
                return t
        d += timedelta(days=1)
    return None


def kst_hm(ts: int | float | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(ts, KST).strftime("%m-%d %H:%M")


def calendar_rows_to_cache(rows: Iterable[tuple]) -> dict[str, dict[str, dict[str, Any]]]:
    """NAS md_market_calendar (market_id, trade_date, is_open, close_local, early_close, verify_status) → 요약 dict."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for mk, d, o, cl, early, vs in rows:
        ds = str(d)[:10]
        m = MARKET_BY_ID.get(str(mk))
        c = str(cl)[:5] if cl and (int(early or 0) or (m and str(cl)[:5] != m.close_local)) else None
        out.setdefault(str(mk), {})[ds] = {"o": None if o is None else int(o), "c": c, "v": vs}
    return out


def session_info(cal: Calendar, market: str, d: date) -> dict[str, Any]:
    """화면·문서용: 현지 거래일의 마감(현지·한국 시각)과 서머타임 여부."""
    m = MARKET_BY_ID[market]
    ts = cal.close_ts(market, d)
    z = ZoneInfo(m.tz)
    loc = datetime.fromtimestamp(ts, z)
    return {"market": market, "trade_date": d.isoformat(), "status": cal.status(market, d), "official": cal.official(market, d),
            "close_local": loc.strftime("%H:%M"), "close_kst": datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d %H:%M"),
            "dst": bool(loc.dst()), "tz": m.tz}
