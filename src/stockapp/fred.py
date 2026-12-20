"""FRED 연결 확인(STOCK-03). 버튼을 눌렀을 때만 소량 조회한다. 과거 전체 수집·ALFRED 적재는 하지 않는다(후속 단계).

근거(공식 문서, 2026-12-20 확인)
- https://fred.stlouisfed.org/docs/api/fred/series_observations.html
  GET https://api.stlouisfed.org/fred/series/observations?series_id=..&api_key=..&file_type=json (API v1: api_key 는 주소 인자)
  선택 인자 sort_order(asc·desc), limit(1~100000). 응답 observations[] 의 date·value(문자열).
- https://fred.stlouisfed.org/docs/api/fred/errors.html
  오류 본문 {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered."}
  상태 400·404·423·429·500, 분당 120회 초과 시 429.
- 결측 표기: 공식 문서에서 표기 방식을 확인하지 못했다. 숫자로 읽을 수 없는 값('.' 등)은 결측으로 세고 0 으로 바꾸지 않는다.

비밀값: api_key 는 주소에만 들어가므로 오류 문구·로그에 주소를 넣지 않고, 넣더라도 REDACTOR·정규식으로 가린다.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from typing import Any

from stockp0.http import Transport, TransportTimeout
from stockp0.secrets import REDACTOR

API_URL = "https://api.stlouisfed.org/fred/series/observations"
ENV = "FRED_API_KEY"
PROBES = ("DGS10", "DGS2", "DFF")
TIMEOUT_S = 10.0
LIMIT = 5
_KEY_IN_TEXT = re.compile(r"(api_key=)[^&\s\"']+", re.I)


def scrub(s: str) -> str:
    return _KEY_IN_TEXT.sub(r"\1***", REDACTOR.text(str(s)))[:300]


def parse_value(v: Any) -> float | None:
    """관측값 문자열 → 숫자. 숫자가 아니면(결측) None. 0 으로 바꾸지 않는다."""
    if v is None:
        return None
    try:
        x = float(str(v).strip())
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _res(outcome: str, auth: str, data: str, message: str, hint: str = "", detail: dict[str, Any] | None = None,
         error_type: str | None = None) -> dict[str, Any]:
    r = {"outcome": outcome, "auth": auth, "data": data, "message": scrub(message), "hint": hint, "detail": detail or {}}
    if error_type:
        r["error_type"] = error_type
    return r


def check(key: str, transport: Transport, *, series: tuple[str, ...] = PROBES, timeout_s: float = TIMEOUT_S) -> dict[str, Any]:
    """series 를 순서대로 최근 관측값 LIMIT 개 조회. 숫자 관측값이 있는 첫 시리즈에서 멈춘다(호출 최대 len(series) 회)."""
    if not key:
        return _res("no_key", "시도 안 함", "시도 안 함", "FRED API Key 가 설정되지 않았습니다",
                    f"데이터 공급처 화면에서 등록하거나 서버 환경변수 {ENV} 를 설정하세요.", error_type="인증정보 누락")
    REDACTOR.register(key, urllib.parse.quote(key, safe=""))
    tried: list[dict[str, Any]] = []
    auth_ok = False
    for sid in series:
        q = urllib.parse.urlencode({"series_id": sid, "api_key": key, "file_type": "json", "sort_order": "desc", "limit": LIMIT})
        try:
            resp = transport.request("GET", f"{API_URL}?{q}", {"Accept": "application/json"}, None, timeout_s)
        except (TransportTimeout, TimeoutError) as e:
            return _res("network", "확인 불가", "시도 안 함", f"응답 시간 초과({timeout_s:.0f}초): {type(e).__name__}", "잠시 뒤 다시 확인하세요",
                        error_type="응답 시간 초과")
        except Exception as e:  # noqa: BLE001 - 주소(키 포함)를 문구에 넣지 않는다
            return _res("network", "확인 불가", "시도 안 함", f"통신 오류: {type(e).__name__}", "서버의 외부 연결(방화벽·DNS)을 확인하세요",
                        error_type="네트워크 오류")
        b = resp.body if isinstance(resp.body, dict) else None
        if b is not None and "error_code" in b or resp.status != 200:
            msg = str((b or {}).get("error_message") or (resp.body if isinstance(resp.body, str) else "") or "")[:200]
            code = (b or {}).get("error_code", resp.status)
            low = msg.lower()
            if resp.status == 429 or code == 429:
                return _res("rate_limited", "확인 불가", "실패", f"status=429 {msg}", "FRED 는 분당 120회까지 허용합니다. 잠시 뒤 다시 확인하세요",
                            error_type="호출 한도 초과")
            if "api_key" in low:
                return _res("auth_failed", "실패", "시도 안 함", f"status={resp.status} {msg}",
                            "FRED 계정(fredaccount)에서 발급한 32자 API Key 를 그대로 넣었는지 확인하세요", error_type="잘못된 인증정보")
            if resp.status == 400 and "series" in low:
                tried.append({"series": sid, "status": "없는 시리즈", "message": scrub(msg)})
                auth_ok = True
                continue
            if resp.status == 423:
                return _res("permission", "확인 불가", "실패", f"status=423 {msg}", "FRED 가 요청을 잠갔습니다(Locked). 잠시 뒤 다시 확인하세요",
                            error_type="권한 부족")
            return _res("provider_error", "확인 불가", "실패", f"status={resp.status} {msg or '오류 본문 없음'}", error_type="공급처 오류(원인 미확인)")
        if b is None or not isinstance(b.get("observations"), list):
            return _res("provider_error", "성공(응답 수신)", "실패", "HTTP 200 이지만 observations 목록이 없습니다(응답 구조 변경 가능성)",
                        "공식 문서의 응답 구조와 비교가 필요합니다", error_type="응답 형식 변경")
        auth_ok = True
        obs = b["observations"]
        vals = [(o.get("date"), parse_value(o.get("value"))) for o in obs if isinstance(o, dict)]
        good = [(d, v) for d, v in vals if v is not None and d]
        missing = len(vals) - len(good)
        tried.append({"series": sid, "received": len(vals), "numeric": len(good), "missing": missing})
        if good:
            last_d, last_v = max(good, key=lambda x: x[0])
            return _res("ok", "성공(키 유효)", f"수신 성공 {len(good)}건" + (f"(결측 {missing}건 제외)" if missing else ""),
                        f"{sid} 최근 기준일 {last_d} 값 {last_v}", detail={"probe": f"series/observations {sid}", "series": sid,
                                                                           "base_date": last_d, "received": len(vals), "missing": missing,
                                                                           "tried": tried})
    if auth_ok:
        return _res("no_data", "성공(키 유효)", "자료 없음", "응답은 정상이지만 숫자 관측값이 없습니다(모두 결측 또는 빈 목록)",
                    detail={"tried": tried}, error_type="조회 결과 없음")
    return _res("provider_error", "확인 불가", "실패", "확인할 시리즈가 없습니다", error_type="공급처 오류(원인 미확인)")
