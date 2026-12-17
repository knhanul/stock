"""시각 규칙: 저장은 epoch 초(UTC 기준 정수), 표시는 KST. 정규장 09:00~15:30, 1분봉 390개(m=0..389, 09:00~15:29 시작)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), name="KST")
MINUTES = 390


def day_open_ts(d: str) -> int:
    y, mo, da = map(int, d.split("-"))
    return int(datetime(y, mo, da, 9, 0, tzinfo=KST).timestamp())


def kst(ts: int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=KST).strftime("%Y-%m-%d %H:%M:%S")


def hhmm(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=KST).strftime("%H:%M")


def parse_kst(s: str) -> int:
    """'2026-12-17 09:30' 또는 '2026-12-17T09:30:00' (KST)."""
    s = s.replace("T", " ")
    fmt = "%Y-%m-%d %H:%M:%S" if s.count(":") == 2 else "%Y-%m-%d %H:%M"
    return int(datetime.strptime(s, fmt).replace(tzinfo=KST).timestamp())


def date_of(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=KST).date().isoformat()


def minute_label(m: int) -> str:
    return f"{9 + (m // 60):02d}:{m % 60:02d}"


def at(d: str, hh_mm: str) -> int:
    return parse_kst(f"{d} {hh_mm}")


def today_kst() -> str:
    return datetime.now(tz=KST).date().isoformat()


def minute_index(ts: float, d: str) -> int:
    """거래일 d 의 정규장 분 인덱스(봉 시작 기준). 09:00:00~09:00:59 → 0. 15:30 단일가 체결은 389로 모은다."""
    m = int((ts - day_open_ts(d)) // 60)
    return min(m, MINUTES - 1)
