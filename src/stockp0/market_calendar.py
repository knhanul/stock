"""거래 세션 판정 (KRX 정규장 기준).

정규장 09:00~15:30 KST(평일). 휴장일은 STOCKP0_HOLIDAYS_FILE가 있을 때만 판단한다.
없으면 '휴장일 미확인'으로 표시한다. 특별 개장시간 변경(수능일 등)은 반영하지 않으므로
실측 전 공식 공지로 확인한다. NXT 시간대는 0차에서 다루지 않는다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time

from .clock import KST

REGULAR_OPEN = time(9, 0)
REGULAR_CLOSE = time(15, 30)
EARLY_WINDOW_END = time(9, 10)  # 0C 장 초반 표본 구간(제안): 09:00~09:10


@dataclass
class SessionInfo:
    now_kst: str
    is_weekday: bool
    holiday_known: bool
    is_holiday: bool | None
    in_regular_session: bool
    phase: str  # pre_open | early | regular | closed
    note: str
    confirmed: bool = False  # 휴장일 목록이 있어 개장일 여부를 확인했는가 (단축장·개장 지연은 별도 미확인)


def load_holidays(path: str | None = None) -> set[str] | None:
    path = path or os.environ.get("STOCKP0_HOLIDAYS_FILE")
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}


def session_info(now: datetime, holidays: set[str] | None = None) -> SessionInfo:
    now = now.astimezone(KST)
    t = now.time()
    weekday = now.weekday() < 5
    known = holidays is not None
    is_hol = (now.strftime("%Y-%m-%d") in holidays) if known else None
    open_day = weekday and (is_hol is not True)
    in_reg = open_day and REGULAR_OPEN <= t < REGULAR_CLOSE
    if not open_day or t >= REGULAR_CLOSE:
        phase = "closed"
    elif t < REGULAR_OPEN:
        phase = "pre_open"
    elif t < EARLY_WINDOW_END:
        phase = "early"
    else:
        phase = "regular"
    note = ("" if known else "휴장일 목록 미설정: 개장일 여부 미확인. ") + "단축장·개장 시각 변경은 반영하지 않음(미확인)"
    return SessionInfo(now.isoformat(timespec="seconds"), weekday, known, is_hol, in_reg, phase, note, confirmed=known)
