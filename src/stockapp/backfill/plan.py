"""수집 기간·구간 나누기·공급처별 수집 성질(STOCK-06 5·6절). 외부 호출·NAS 접속 없음.

공급처별 구간 크기는 '한 번의 구간 = 한 번의 NAS 트랜잭션'이 되도록 정한다. 어댑터의 페이지 한도(STOCK-05 확인값) 안에 들어가게
보수적으로 잡았다. 공식 한도가 확인되지 않은 값은 '설계 제안'이며 운영 표본으로 조정한다(설정으로 바꿀 수 있음).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

PERIODS: dict[str, tuple[str, int | None]] = {
    "1m": ("최근 1개월", 31), "1y": ("최근 1년", 366), "3y": ("최근 3년", 366 * 3), "5y": ("최근 5년", 366 * 5), "10y": ("최근 10년", 366 * 10),
    "20y": ("최근 20년", 366 * 20), "since2000": ("2000년부터", None), "all": ("전체 제공 기간", None), "custom": ("사용자 지정 기간", None),
}
MODES: dict[str, str] = {
    "full": "선택 기간 전체 수집(이미 있는 값은 그대로, 바뀐 값만 이력 남기고 갱신)",
    "missing_only": "없는 데이터만 수집(NAS 에 이미 다 있는 구간은 외부 호출 없이 건너뜀)",
    "gaps": "누락 구간만 수집(NAS md_gap 의 열린 누락 구간만)",
    "recollect": "특정 기간 다시 수집(같은 값은 쓰지 않고, 바뀐 값만 수정 이력과 함께 갱신)",
}
# 전체 제공 기간: 공식 시작일을 모르면 이 날부터 거꾸로 가며 '빈 구간이 이어지면' 제공 범위 끝으로 판정한다
FLOOR = {"kis": "1980-01-01", "datago": "1990-01-01", "ecos": "1950-01-01", "fred": "1940-01-01"}
EMPTY_STOP = 3            # 빈 구간이 이만큼 이어지면 제공 범위 끝(일별)
EMPTY_STOP_LOWFREQ = 2    # 월·분기·주(구간이 길어서 2번이면 충분)


@dataclass(frozen=True)
class Profile:
    provider: str
    seg_days_daily: int        # 일별 자료 한 구간(달력일)
    seg_days_low: int          # 월·분기·주 자료 한 구간(달력일)
    min_interval_s: float      # 호출 간격(보통 강도). 낮음 강도는 2배
    daily_cap: int             # 하루 최대 호출(수집 워커만, 다른 기능과 공유하는 공급처 한도를 넘지 않게)
    calls_per_seg: int         # 한 구간 예상 호출 수(계획 표시용)
    note: str


PROFILES: dict[str, Profile] = {
    # 한투: 국내·해외 일별은 1회 최대 100행(STOCK-05 관측, 공식 명세에 상한 표기 없음) — 구간 120일(약 85거래일)이면 한 번에 끝남
    "kis": Profile("kis", 120, 120, 0.6, 3000, 1, "1회 약 100행(관측), 종료일을 앞으로 옮겨 다음 페이지. 토큰 발급 1분 1회"),
    # 공공데이터포털: numOfRows 1000·최대 3페이지 — 지수 한 종목 2년(약 500행)이면 1페이지
    "datago": Profile("datago", 730, 730, 1.0, 2000, 1, "numOfRows 1000·최대 3페이지, 개발계정 일 10,000건(웹 기능과 공유 → 수집 워커 2,000)"),
    # ECOS: 1000행·최대 3구간 — 일별 3년(약 750행), 월별 30년(360행)
    "ecos": Profile("ecos", 366 * 3, 366 * 30, 1.0, 2000, 1, "행 번호 1000 단위·최대 3구간. 공식 호출 한도 미확인(U7) — 과도하면 ERROR-602"),
    # FRED: limit 100000 — 일별 20년(약 5,200행), 월·분기 80년. 발표판(ALFRED)은 기준기간 20년씩
    "fred": Profile("fred", 366 * 20, 366 * 80, 0.6, 3000, 2, "limit 100000(공식), 분당 120회(공식) → 0.6초 간격"),
    # 야후: 비공식 경로라 일부러 드물게 부른다(매일 자동 수집만, 9종 × 재확인·재시도). 과거 일괄 수집은 하지 않는다
    "yahoo": Profile("yahoo", 366, 366, 1.0, 120, 1, "비공식 공개 조회. 매일 자동 수집 전용(D-172), 하루 120회 상한(설계 제안)"),
}
SUPPORTED_BACKFILL = set(PROFILES) - {"yahoo"}   # 키움·토스(워커 소유)·야후(매일 자동 수집과 기존 자료 이관만)는 과거 일괄 수집 대상 아님


def profile(pid: str) -> Profile:
    p = PROFILES.get(pid)
    if p is None:
        raise ValueError(f"과거 데이터 수집을 지원하지 않는 공급처: {pid}")
    return p


def seg_days(pid: str, frequency: str) -> int:
    p = profile(pid)
    return p.seg_days_daily if frequency == "D" else p.seg_days_low


def resolve_period(period: str, today: date, *, start: str | None = None, end: str | None = None, official_start: str | None = None,
                   pid: str | None = None) -> tuple[str, str, bool]:
    """(시작, 끝, 제공 범위 끝 탐색 여부). '전체 제공 기간'은 공식 시작일을 알면 그날부터, 모르면 공급처 하한부터 거꾸로 가며 빈 구간으로 판정."""
    if period not in PERIODS:
        raise ValueError(f"알 수 없는 기간: {period}")
    b = today
    if period == "custom":
        try:
            a, b = date.fromisoformat(str(start)), date.fromisoformat(str(end))
        except ValueError:
            raise ValueError("사용자 지정 기간은 YYYY-MM-DD 시작·끝이 필요합니다") from None
        if a > b:
            raise ValueError("시작일이 종료일보다 늦습니다")
        if b > today:
            b = today
        return a.isoformat(), b.isoformat(), False
    if period == "since2000":
        return "2000-01-01", b.isoformat(), True
    if period == "all":
        off = _iso(official_start)
        if off:
            return off, b.isoformat(), True
        return FLOOR.get(pid or "", "1950-01-01"), b.isoformat(), True
    days = PERIODS[period][1] or 31
    return (b - timedelta(days=days - 1)).isoformat(), b.isoformat(), False


def _iso(s: str | None) -> str | None:
    t = str(s or "")[:10]
    try:
        date.fromisoformat(t)
        return t
    except ValueError:
        if len(t) == 7:
            try:
                return date.fromisoformat(t + "-01").isoformat()
            except ValueError:
                return None
        return None


def next_segment(target_from: str, target_to: str, cursor_from: str | None, days: int) -> tuple[str, str] | None:
    """최근 → 과거 방향. cursor_from = 지금까지 끝난 가장 이른 날(그 날부터 target_to 까지 완료). 다음 구간 (a, b), 없으면 None."""
    tf, tt = date.fromisoformat(target_from), date.fromisoformat(target_to)
    b = tt if cursor_from is None else date.fromisoformat(cursor_from) - timedelta(days=1)
    if b < tf:
        return None
    a = max(tf, b - timedelta(days=days - 1))
    return a.isoformat(), b.isoformat()


def estimate(pid: str, frequency: str, target_from: str, target_to: str) -> dict[str, int]:
    p = profile(pid)
    d = (date.fromisoformat(target_to) - date.fromisoformat(target_from)).days + 1
    segs = max(1, -(-d // seg_days(pid, frequency)))
    calls = segs * p.calls_per_seg + (1 if pid == "kis" else 0)
    rows = {"D": int(d * 5 / 7), "W": d // 7, "M": d // 30, "Q": d // 91, "A": d // 365}.get(frequency, d)
    return {"segments": segs, "calls": calls, "rows_est": rows, "seconds_est": int(calls * p.min_interval_s * 1.3 + segs * 0.5)}


def bytes_estimate(store_kind: str, rows: int) -> int:
    """NAS 저장 용량 어림(행 + 기본키·보조 색인, InnoDB 여유 포함). 실제는 information_schema 로 확인."""
    per = {"daily": 190, "observation": 150, "economic": 230}.get(store_kind, 180)
    return int(rows * per)


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, dict[str, int]] = {}
    for it in items:
        e = it.get("estimate") or {}
        b = by.setdefault(it["provider_id"], {"tasks": 0, "segments": 0, "calls": 0, "rows_est": 0, "seconds_est": 0})
        b["tasks"] += 1
        for k in ("segments", "calls", "rows_est", "seconds_est"):
            b[k] += int(e.get(k) or 0)
    tot = {k: sum(v[k] for v in by.values()) for k in ("tasks", "segments", "calls", "rows_est", "seconds_est")}
    caps = {pid: PROFILES[pid].daily_cap for pid in by if pid in PROFILES}
    days = max([-(-by[p]["calls"] // max(1, caps[p])) for p in caps] or [0])
    return {"by_provider": by, "total": tot, "daily_caps": caps, "days_needed_by_cap": days}
