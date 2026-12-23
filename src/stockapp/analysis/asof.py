"""값별 '알 수 있게 된 시각'(분석용). 관측일·발표일·공급처 수신 시각과 따로 본다.

- 시장 가격(지수·원자재·환율 시세): 그 시장 현지 마감 + 여유(분). 마감 뒤 종가는 시장에 공개된 사실이므로 공급처 반영 시각과 구분한다.
  NAS avail_at(거래일 다음 날 0시, 현지)은 더 늦은 보수적 값이라 '간밤 미국 종가'를 국내 장전에 쓸 수 없게 만든다(D-113).
- 금리·공식 환율·광의 달러·수급: 공급처 공개 규칙(autocollect.rules)과 같은 시각. n 영업일 뒤 공개는 그 지표 자신의 다음 관측일을 영업일로 센다.
- 장중에 받은 값(마감 전 수신)은 확정이 아니므로 쓰지 않는다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from .. import mdcatalog
from ..autocollect import rules
from ..autocollect.markets import MARKET_BY_ID, Calendar, expected_latest, local_day, market_for


@lru_cache(maxsize=512)
def _rule(series_id: str, provider_id: str) -> dict[str, Any]:
    return rules.defaults(series_id, provider_id)


def is_market_price(series_id: str) -> bool:
    s = mdcatalog.SERIES_BY_ID[series_id]
    return s.category in ("IDX", "CMD") or (s.category == "FX" and s.store_kind == "daily")


def close_ts(cal: Calendar, series_id: str, d: str) -> int:
    return cal.close_ts(market_for(series_id), date.fromisoformat(d))


def known_ts(cal: Calendar, series_id: str, provider_id: str, dates: Sequence[str], i: int, margin_min: int, fetched_at: int | None = None,
             receipt_h: float = 0) -> int:
    """i 번째 관측값을 알 수 있게 된 시각(UTC epoch). 시장 가격은 마감 직후(receipt_h 시간 안) 실제 수신 기록이 있으면 그 시각이 우선이고,
    과거 이력을 나중에 한꺼번에 받은 자료는 수신 시각이 뜻이 없으므로 마감 + 여유로 추정한다."""
    if is_market_price(series_id):
        c = close_ts(cal, series_id, dates[i])
        if fetched_at is not None and c <= int(fetched_at) <= c + receipt_h * 3600:
            return int(fetched_at)
        return c + margin_min * 60
    r = _rule(series_id, provider_id)
    lag = int(r["lag_sessions"])
    day = date.fromisoformat(dates[i])
    have = min(lag, len(dates) - 1 - i)
    if have > 0:
        day = date.fromisoformat(dates[i + have])
    for _ in range(lag - max(0, have)):      # 아직 다음 관측이 없으면 평일로 센다
        day += timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
    mk = market_for(series_id)
    t = r["avail_local"] or cal.close_local(mk, day)
    hh, mm = map(int, t.split(":"))
    tz = ZoneInfo(MARKET_BY_ID[mk].tz)
    return int(datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).timestamp()) + int(r["delay_min"]) * 60


def basis(cal: Calendar, series_id: str, d: str, known_at: int, margin_min: int) -> str:
    """알 수 있게 된 시각의 근거: received(실제 수신) · estimated(마감+여유 추정) · rule(공급처 공개 규칙 추정)."""
    if not is_market_price(series_id):
        return "rule"
    return "estimated" if int(known_at) == close_ts(cal, series_id, d) + margin_min * 60 else "received"


BASIS_KO = {"received": "실제 수신 시각", "estimated": "추정(현지 마감 뒤 여유 시간)", "rule": "추정(공급처 공개 규칙)"}


def provisional(cal: Calendar, series_id: str, d: str, fetched_at: int | None) -> bool:
    """장이 끝나기 전에 받은 값(확정 아님)인지. 시세·수급만 본다(금리·공식 환율은 하루 한 번 확정 고시)."""
    s = mdcatalog.SERIES_BY_ID[series_id]
    if s.category != "FLOW" and not is_market_price(series_id):
        return False
    return fetched_at is not None and int(fetched_at) < close_ts(cal, series_id, d)


FRESH_KO = {"current": "최신", "lag": "공개 시차(공급처가 아직 내지 않음)", "delayed": "늦어짐"}


def freshness(cal: Calendar, series_id: str, provider_id: str, d: str, as_of: int, margin_min: int) -> dict[str, Any]:
    """관측일 d 가 기준시각에 얼마나 최근 값인지. sessions = 그 뒤로 이미 끝난 그 시장 거래일 수(정상 휴장은 세지 않음).
    current: 끝난 거래일이 더 없음 · lag: 끝난 날이 있지만 공급처 공개 규칙상 아직 나올 때가 아님 · delayed: 나왔어야 하는데 없음."""
    mk = market_for(series_id)
    tz, day, n, last, holiday = MARKET_BY_ID[mk].tz, date.fromisoformat(d), 0, None, False
    x = local_day(as_of, tz)
    if is_market_price(series_id):
        def out(y: date) -> bool:
            return cal.close_ts(mk, y) + margin_min * 60 <= as_of
    else:
        def out(y: date) -> bool:
            return cal.close_ts(mk, y) <= as_of
    while x > day and n < 60:
        if not cal.is_session(mk, x):
            holiday = holiday or x.weekday() < 5
        elif out(x):
            n += 1
            last = last or x
        x -= timedelta(days=1)
    st = "current"
    if n:
        st = "delayed"
        if not is_market_price(series_id):
            r = _rule(series_id, provider_id)
            want, _ = expected_latest(cal, mk, as_of, lag_sessions=int(r["lag_sessions"]), avail_local=r["avail_local"], delay_min=int(r["delay_min"]))
            if want is not None and day >= want:
                st = "lag"
    return {"status": st, "label": FRESH_KO[st], "sessions": n, "latest_session": (last or day).isoformat(), "holiday_between": holiday}
