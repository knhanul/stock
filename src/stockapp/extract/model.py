"""추출 검증 공통 형식(STOCK-05): 수신 상태 이름·오류 분류·표준 행.

표준 행(한 기준일·기준기간 한 줄). 원본에 없는 값은 만들지 않는다(None 그대로, 0 으로 바꾸지 않음).
  {"date": "YYYY-MM-DD"(일별) 또는 기간 시작일(월·분기), "period": 원본 기간 표기(월·분기 통계), "value": 종가·관측값,
   "open", "high", "low", "volume"(있을 때만), "raw_date": 원본 날짜 문자열(형식 검사용)}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 수신 상태(화면 문구와 같음). 색만으로 구분하지 않도록 이름을 함께 보낸다.
STATUS = {
    "ok": "수신 성공",
    "empty": "수신 자료 없음",
    "stored_ok": "저장 자료 조회",
    "stored_empty": "저장 자료 없음",
    "no_cred": "인증정보 미등록",
    "needs_permission": "활용 신청 필요",
    "auth_failed": "인증 실패",
    "rate_limited": "호출 한도 초과",
    "http200_error": "응답 200 내부 오류",
    "provider_error": "공급처 오류",
    "network": "통신 오류",
    "invalid": "요청 오류",
    "not_allowed": "허용 목록 밖 요청",
    "not_supported": "지원하지 않음",
    "needs_check": "구현 확인 필요",
    "worker_needed": "워커 연동 필요",
    "unconfirmed": "공급처 미확정",
    "blocked": "외부 호출 차단(합성 모드)",
    "nas_failed": "NAS 연결 실패",
    "call_limit": "호출 상한으로 건너뜀",
    "stopped": "중지됨",
    "pending": "대기",
    "running": "진행 중",
}
SUCCESS = {"ok", "stored_ok"}
NOT_TRIED = {"no_cred", "not_supported", "needs_check", "worker_needed", "unconfirmed", "blocked", "call_limit", "stopped", "pending"}
# 실제로 호출했으나 서비스 활용 신청(승인)이 없어 거절(STOCK-05A) — 실패·자료 없음과 구분
PERMISSION = {"needs_permission"}
# 실패로 세는 것(재검증 대상)
FAILED = {"auth_failed", "rate_limited", "http200_error", "provider_error", "network", "invalid", "not_allowed", "nas_failed"}

# 오류 분류(STOCK-03 provider_hub 의 error_type 문구와 같은 말)
ERROR_TYPE = {
    "no_cred": "인증정보 누락", "needs_permission": "서비스 활용 신청 필요(인증키는 다른 서비스에서 유효할 수 있음)", "auth_failed": "잘못된 인증정보", "rate_limited": "호출 한도 초과", "http200_error": "응답 형식 오류(HTTP 200)",
    "provider_error": "공급처 오류(원인 미확인)", "network": "네트워크 오류", "invalid": "잘못된 요청", "not_allowed": "허용 목록 밖",
    "nas_failed": "NAS 연결 실패", "empty": "조회 결과 없음", "stored_empty": "저장 자료 없음",
}

# 추출 방식(어댑터 능력)
CAP = {
    "external": "외부 추출 가능",
    "stored": "기존 DB 조회",
    "stored_nas": "기존 DB 조회(NAS)",
    "worker_needed": "워커 연동 필요",
    "needs_check": "구현 확인 필요",
    "not_supported": "지원하지 않음",
    "unconfirmed": "공급처 미확정",
}


class ExtractError(Exception):
    """어댑터 오류. code 는 STATUS 키, message 는 비밀값을 가린 문구."""

    def __init__(self, code: str, message: str, *, calls: int = 0, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.calls = calls
        self.retry_after = retry_after     # 공급처가 Retry-After 로 알려 준 대기 초(없으면 None)


@dataclass
class Fetch:
    rows: list[dict[str, Any]] = field(default_factory=list)
    calls: int = 0
    pages: int = 0
    has_more: bool | None = None          # 다음 페이지·연속 조회가 남았는지(모르면 None)
    raw_order: str = "unknown"            # 공급처 응답 순서: asc·desc·mixed·unknown
    unit_source: str | None = None        # 응답에서 읽은 단위(없으면 None — 등록 단위와 구분)
    max_rows_per_call: int | None = None  # 이번 실행에서 관측한 1회 최대 반환 건수(공식 한도 아님)
    meta: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def order_of(dates: list[str]) -> str:
    ds = [d for d in dates if d]
    if len(ds) < 2:
        return "unknown"
    if all(a <= b for a, b in zip(ds, ds[1:])):
        return "asc"
    if all(a >= b for a, b in zip(ds, ds[1:])):
        return "desc"
    return "mixed"


def num(v: Any) -> float | None:
    """문자열 숫자 → float. 숫자가 아니면(결측 '.' 등) None. 0 으로 바꾸지 않는다."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        s = str(v).strip().replace(",", "")
        if s in ("", ".", "-", "NaN", "nan", "null", "None"):
            return None
        try:
            x = float(s)
        except ValueError:
            return None
    if x != x or x in (float("inf"), float("-inf")):
        return None
    return x


def iso_day(s: Any) -> str | None:
    """YYYYMMDD·YYYY-MM-DD → YYYY-MM-DD. 형식이 틀리면 None(형식 오류로 센다)."""
    t = str(s or "").strip()
    if len(t) == 8 and t.isdigit():
        t = f"{t[:4]}-{t[4:6]}-{t[6:]}"
    if len(t) == 10 and t[4] == "-" and t[7] == "-":
        from datetime import date

        try:
            date.fromisoformat(t)
            return t
        except ValueError:
            return None
    return None


def period_start(s: Any, cycle: str) -> str | None:
    """ECOS 등 기간 표기(YYYYMM·YYYYQn·YYYY·YYYYMMDD) → 기간 시작일. 기준기간이며 발표일이 아니다."""
    t = str(s or "").strip()
    if cycle == "D":
        return iso_day(t)
    if cycle == "M" and len(t) == 6 and t.isdigit() and 1 <= int(t[4:]) <= 12:
        return f"{t[:4]}-{t[4:]}-01"
    if cycle == "Q" and len(t) == 6 and t[:4].isdigit() and t[4] == "Q" and t[5] in "1234":
        return f"{t[:4]}-{(int(t[5]) - 1) * 3 + 1:02d}-01"
    if cycle == "A" and len(t) == 4 and t.isdigit():
        return f"{t}-01-01"
    if cycle == "SM" and len(t) == 7 and t[:6].isdigit() and t[6] in "12":   # 반월(S1·S2 표기는 확인 필요)
        return f"{t[:4]}-{t[4:6]}-{'01' if t[6] == '1' else '16'}"
    return None
