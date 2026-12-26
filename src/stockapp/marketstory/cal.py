"""이야기 화면·생성에 쓰는 거래일 달력(운영 DB 만 읽음) 합치기와 거래일 판단 근거.

앞선 것이 우선: 수집 워커가 옮긴 공식 달력 → 마지막 분석 때 읽은 달력 요약 → 휴장일 목록 파일 → 키움 지수 분봉이 실제로 저장된 날.
그 아래에 거래소 휴장일 목록(marketcalendar.closures: 확인한 기간의 거래일·휴장일)을 깐다. 평일이라는 이유만으로 거래일로 확정하지 않는다: 아무 근거가 없으면 '달력 미확인'으로 남기고, 그 사실을 결과에 적는다.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any

from stockp0.market_calendar import load_holidays

from ..analysis.service import META_CALENDAR
from ..autocollect.markets import Calendar
from ..autocollect.state import calendar_cache
from ..backfill import store as S
from ..marketcalendar import closures

INDEX_DATA = "지수 분봉 저장됨"
HOLIDAY_FILE = "휴장일 목록"
LABEL = {"open": "거래일 확인", "closed": "휴장일 확인", "observed": "실제 거래 자료로 관측", "unknown": "달력 미확인"}


def load(db: Any) -> Calendar:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for src in (calendar_cache(db), (S.load_meta(db, META_CALENDAR) or {}).get("markets") or {}):
        for mk, days in src.items():
            for d, r in days.items():
                out.setdefault(mk, {}).setdefault(d, r)
    krx = out.setdefault("KRX", {})
    for d in load_holidays(os.environ.get("STOCKAPP_HOLIDAYS_FILE")) or load_holidays() or ():
        krx.setdefault(d, {"o": 0, "c": None, "v": HOLIDAY_FILE})
    for (d,) in db.rows("SELECT DISTINCT date FROM index_1m"):
        krx.setdefault(str(d)[:10], {"o": 1, "c": None, "v": INDEX_DATA})
    return Calendar(closures.merge(out, (S.load_meta(db, closures.META_BROKER) or {}).get("days")))


def basis(cal: Calendar, d: date) -> dict[str, Any]:
    """국내 거래일 판단 네 가지와 근거."""
    r = cal.row("KRX", d) or {}
    v = str(r.get("v") or "")
    if r.get("o") is None:
        k = "closed" if d.weekday() >= 5 else "unknown"
        why = "주말" if k == "closed" else "공식 달력과 실제 거래 자료 어느 쪽에도 아직 없는 평일"
    elif int(r["o"]) == 0:
        k, why = "closed", v or "공식 달력"
    elif v == INDEX_DATA or v.startswith("실거래 기록"):
        k, why = "observed", v
    else:
        k, why = "open", v or "공식 달력"
    return {"date": d.isoformat(), "status": k, "label": LABEL[k], "basis": why}
