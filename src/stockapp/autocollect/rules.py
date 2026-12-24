"""자동 수집 기본 정책(STOCK-07 5·6·11절). 데이터 유형 A~G 그룹, 공급처별 공개 지연, 중첩 조회, 재시도 간격.

모든 값은 '설계 제안'이다(공급처 공식 반영 시각이 확인되지 않은 값은 '확인 필요'로 문서에 적음). 관리자는 화면·CLI 로
지표별로 바꿀 수 있고(운영 DB ac_schedule 에 바뀐 항목만 저장), '기본 설정 복원'은 그 행을 지운다.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .. import mdcatalog
from .markets import market_for

GROUPS: dict[str, dict[str, str]] = {
    "A": {"label": "국내 주식시장", "policy": "국내 거래일 기준 · 장 마감 후 수집 · 다음 거래일 보완 · 장전(08:10) 전일 자료 확인"},
    "B": {"label": "미국 주식시장", "policy": "미국 현지 거래일 기준 · 미국 장 마감 후(서머타임 자동) · 한국 장 시작 전 확보 · 한국 휴장일에도 수집"},
    "C": {"label": "주요국 증시", "policy": "각 거래소 현지 거래일·마감 시각 기준"},
    "D": {"label": "원자재", "policy": "상품 거래일·공급처 기준일, 연속 근월물(월물 교체 가능성 표시). 야후는 하루 한 번(D-172)"},
    "E": {"label": "환율", "policy": "시장 환율과 한국은행 매매기준율을 따로 관리"},
    "F": {"label": "금리", "policy": "관측일·발표일·해당 국가 영업일 구분. FRED 는 다음 영업일 반영"},
    "G": {"label": "경제통계", "policy": "월·주·분기 발표 주기. 발표 예상일 전에는 호출하지 않고, 예상일 뒤 하루 한 번만 확인"},
}
KINDS = {"after_close": "장 마감 뒤(현지 시각 기준, 서머타임 자동)", "fixed": "정해진 한국 시각", "interval": "일정 간격(시간)",
         "release": "발표 주기(경제통계: 기준기간 끝 + 발표 지연일 뒤 확인)"}

# 핵심 시장 이야기 지표(10절) — 우선순위 2단계(당일 이야기)에 쓴다
STORY_CORE: tuple[tuple[str, str], ...] = (
    ("IDX.KR.KOSPI", "전 거래일 코스피"), ("IDX.KR.KOSDAQ", "전 거래일 코스닥"), ("IDX.US.DJI", "간밤 다우존스"), ("IDX.US.SPX", "간밤 S&P500"),
    ("IDX.US.COMP", "간밤 나스닥 종합"), ("IDX.US.SOX", "미국 반도체지수"), ("RATE.US.UST10Y", "미국 국채 10년 금리"), ("FX.USDKRW", "원·달러 환율"),
    ("CMD.WTI", "WTI 원유"), ("CMD.GOLD", "금"), ("CMD.COPPER", "구리"), ("IDX.US.VIX", "VIX"),
)
STORY_SET = {s for s, _ in STORY_CORE}

# 우선순위(7절): bf_task.priority 는 작을수록 먼저. 과거 일괄 수집(STOCK-06)은 1~3 그대로 = 5단계 '장기 백필'.
LANES = {1: ("실시간 서비스 현재 자료", -50), 2: ("당일 시장 이야기 핵심 자료", -40), 3: ("최근 자료·최근 누락", -30), 4: ("과거 누락 복구", -20),
         5: ("장기 백필(STOCK-06)", 1)}
LANE_NOTE = "1단계(실시간 시세)는 기존 키움·토스 수집기 몫이라 이 대기열에 들어오지 않는다(건드리지 않음)."

RETRY_MIN = [5, 30, 120]    # 1차 5분, 2차 30분, 3차 2시간, 이후 다음 수집 주기

BASE: dict[str, Any] = {
    "enabled": False, "kind": "after_close", "lag_sessions": 0, "avail_local": None, "delay_min": 60, "fixed_times": [], "interval_h": 24,
    "release_lag_days": 30, "check_every_h": 24, "release_dates": [], "overlap": 5, "lookback_days": 90, "initial_days": 31,
    "max_catchup_days": 400, "retry_min": RETRY_MIN, "recheck_min": 60, "auto_repair": True,
}
EDITABLE = set(BASE)

# 경제통계 발표 지연(기준기간 끝 → 발표, 일). 공식 일정 미확인 — 보수적으로 잡고 하루 한 번 확인(관리자 변경 가능)
RELEASE_LAG = {"ECO.US.CPI": 12, "ECO.US.PCEPI": 26, "ECO.US.CORE_PCEPI": 26, "ECO.US.UNRATE": 5, "ECO.US.PAYEMS": 5, "ECO.US.M2": 22,
               "ECO.US.GDP": 27, "ECO.US.GDPC1": 27, "ECO.US.ICSA": 4, "ECO.KR.CPI": 1, "ECO.KR.PPI": 18, "ECO.KR.EXPORT": 0, "ECO.KR.IMPORT": 0,
               "ECO.KR.M2_AVG": 45}


def group_of(series_id: str) -> str:
    s = mdcatalog.SERIES_BY_ID.get(series_id)
    if s is None:
        return "G"
    if s.category == "IDX":
        return "A" if s.country == "KR" else "B" if s.country == "US" else "C"
    return {"FLOW": "A", "CMD": "D", "FX": "E", "RATE": "F", "ECO": "G"}.get(s.category, "G")


def lane_of(series_id: str) -> int:
    return 2 if series_id in STORY_SET else 3


def defaults(series_id: str, provider_id: str) -> dict[str, Any]:
    """연결(지표 × 공급처)의 기본 일정. 공급처 반영 시각은 설계 제안(확인 필요) — 운영 관측으로 조정."""
    s = mdcatalog.SERIES_BY_ID.get(series_id)
    c = deepcopy(BASE)
    g = group_of(series_id)
    c["group"] = g
    c["market"] = market_for(series_id)
    freq = s.frequency if s else "D"
    if g == "G" or freq in ("M", "Q", "W"):
        c.update(kind="release", release_lag_days=RELEASE_LAG.get(series_id, 30), check_every_h=24,
                 fixed_times=["23:30"] if (s and s.country == "US") else ["12:00"],
                 overlap={"M": 3, "Q": 2, "W": 4}.get(freq, 3), lookback_days=366 * 3, initial_days=366 * 2)
        return c
    if provider_id == "fred":
        # FRED 일별(금리·VIXCLS·광의 달러): 다음 영업일 오후 반영이 많음(H.15 등) — 확인 필요
        c.update(lag_sessions=1, avail_local="17:30", delay_min=0, overlap=7)
        if series_id == "FX.USD_BROAD":
            c.update(lag_sessions=6, overlap=10)     # H.10 주간 반영(확인 필요)
        return c
    if provider_id == "datago":
        c.update(lag_sessions=1, avail_local="13:00", delay_min=0)   # 금융위 지수시세: 다음 영업일 반영(확인 필요)
    elif provider_id == "ecos":
        c.update(lag_sessions=0, avail_local="18:00", delay_min=0, overlap=7)   # ECOS 일별 시장금리·매매기준율: 당일 저녁 반영 가정(확인 필요)
        if series_id == "FX.USDKRW.BOK_BASE":
            c.update(avail_local="12:00")
    elif provider_id == "yahoo":
        # 사용자 결정 D-172: 기본으로 켠다(지표별로 끌 수 있음). 비공식 경로라 재확인·재시도를 드물게 한다(간격은 설계 제안)
        c.update(enabled=True, delay_min=30, overlap=7, recheck_min=180, retry_min=[30, 120], auto_repair=False)
    elif provider_id == "kis":
        c.update(delay_min=90 if g == "A" and series_id.startswith("FLOW.") else 60 if g in ("A", "C", "E", "F") else 90)
    if g == "A" or c["market"] == "KRX":
        c["fixed_times"] = ["08:10"]        # 장전 전일 자료 확인(다음 거래일 보완 수집)
    return c


def merge(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if k in EDITABLE:
            out[k] = v
    return out


def validate(change: dict[str, Any]) -> dict[str, Any]:
    """관리자 변경 값 검사(형식·범위). 알 수 없는 항목은 거절."""
    out: dict[str, Any] = {}
    for k, v in change.items():
        if k not in EDITABLE:
            raise ValueError(f"바꿀 수 없는 항목: {k}")
        if k in ("enabled", "auto_repair"):
            out[k] = bool(v)
        elif k == "kind":
            if v not in KINDS:
                raise ValueError(f"알 수 없는 수집 주기 방식: {v}")
            out[k] = v
        elif k in ("fixed_times",):
            ts = [str(x).strip() for x in (v or []) if str(x).strip()]
            for t in ts:
                _hm(t)
            out[k] = sorted(set(ts))[:6]
        elif k == "avail_local":
            out[k] = None if v in (None, "") else _hm(str(v))
        elif k == "release_dates":
            from datetime import date

            ds = []
            for x in v or []:
                ds.append(date.fromisoformat(str(x)[:10]).isoformat())
            out[k] = sorted(set(ds))[:60]
        elif k == "retry_min":
            xs = [int(x) for x in (v or [])][:6]
            if any(x < 1 or x > 24 * 60 for x in xs):
                raise ValueError("재시도 간격은 1~1440분")
            out[k] = xs
        else:
            n = int(v)
            lim = {"lag_sessions": (0, 30), "delay_min": (0, 24 * 60), "interval_h": (1, 24 * 31), "release_lag_days": (0, 200),
                   "check_every_h": (1, 24 * 14), "overlap": (0, 60), "lookback_days": (7, 366 * 10), "initial_days": (1, 366 * 3),
                   "max_catchup_days": (7, 366 * 5), "recheck_min": (10, 24 * 60)}[k]
            if not lim[0] <= n <= lim[1]:
                raise ValueError(f"{k} 범위 {lim[0]}~{lim[1]}")
            out[k] = n
    return out


def _hm(t: str) -> str:
    try:
        hh, mm = t.split(":")
        h, m = int(hh), int(mm)
    except ValueError:
        raise ValueError(f"시각 형식은 HH:MM: {t}") from None
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"시각 범위 오류: {t}")
    return f"{h:02d}:{m:02d}"


# ------------------------------------------------------------------ 오류 분류(11절)
ERROR_CLASSES: dict[str, tuple[str, bool]] = {
    # 분류 → (한국어, 자동 재시도 여부)
    "cred_missing": ("인증정보 미등록", False), "auth_expired": ("인증 만료·인증 실패", False), "terms": ("공급처 이용 제한", False),
    "rate_limit": ("호출 한도 초과", True), "provider_server": ("공급처 서버 오류", True), "network": ("네트워크 오류", True),
    "no_data": ("조회 결과 없음", True), "format": ("데이터 형식 변경", False), "quality": ("품질 검사 오류", False),
    "nas_conn": ("NAS 연결 오류", True), "nas_write": ("NAS 저장 오류", False), "duplicate": ("중복 작업", True),
    "aborted": ("작업 중단", True), "other": ("기타 오류", False),
}


def classify_error(kind: str | None, msg: str | None = None) -> str:
    k = str(kind or "")
    m = str(msg or "")
    if k == "no_cred" or "미등록" in m:
        return "cred_missing"
    if k in ("auth_failed", "needs_permission"):
        return "auth_expired"
    if k == "terms":
        return "terms"
    if k == "rate_limited" or "상한" in m:
        return "rate_limit"
    if k in ("provider_error", "http200_error"):
        return "provider_server"
    if k in ("network", "timeout"):
        return "network"
    if k == "empty":
        return "no_data"
    if k in ("invalid", "repeat", "out_of_range", "parse"):
        return "format"
    if k in ("verify", "quality"):
        return "quality"
    if k.startswith("nas_"):
        sub = k[4:]
        return "nas_conn" if sub in ("connect", "disconnected", "timeout", "auth", "cooldown", "not_configured") else "nas_write"
    if k == "packet":
        return "nas_write"
    if k in ("conflict", "duplicate"):
        return "duplicate"
    if k in ("stopped", "aborted", "worker_exit"):
        return "aborted"
    return "other"
