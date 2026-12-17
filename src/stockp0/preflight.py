"""실행 전 확인. 불명확한 작업만 차단하고 사유를 남긴다. 실제 키 값은 출력하지 않는다."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .config import KIS_HOSTS, ProviderCredentials
from .market_calendar import load_holidays, session_info
from .measurement import FULL_WINDOW_S
from .permissions import Permission, load_policy

MAX_SYMBOLS = 5


@dataclass
class Check:
    item: str
    status: str  # ok | blocked | unknown | info
    detail: str


def preflight(provider: str, creds: ProviderCredentials, *, now: datetime, segment: str, window_s: float, top_n: int,
              auth_only: bool = False, assume_trading_day: bool = False, allow_off_session: bool = False,
              compare_kis: bool = False) -> dict[str, Any]:
    checks: list[Check] = []
    checks.append(Check("환경", "info", f"{provider} env={creds.env} ({'운영' if creds.env == 'real' else '모의'})"))
    checks.append(Check("인증정보", "ok" if creds.configured else "blocked", "설정됨" if creds.configured else "미설정(.env.example의 변수 이름 참조)"))
    pol = load_policy()
    q = pol[provider]["personal_intraday_query"]
    checks.append(Check("개인 장중 조회 권한", "ok" if q.status in (Permission.ALLOWED, Permission.CONDITIONAL) else "blocked",
                        f"{q.status.value}: {q.basis}"))
    rec = pol[provider]["short_term_recording"]
    checks.append(Check("원천 녹화 권한", "info", f"{rec.status.value} → 녹화 기본 OFF, 결과에는 비시세 통계만"))
    si = session_info(now, load_holidays())
    if auth_only:
        checks.append(Check("거래 세션", "info", f"인증만 확인(세션 무관) {si.now_kst} phase={si.phase}"))
    else:
        if not si.in_regular_session:
            st = "ok" if (allow_off_session and creds.env == "mock") else "blocked"
            checks.append(Check("거래 세션", st, f"정규장 아님({si.now_kst}, phase={si.phase}). 장외 대기·예약 없음"
                                + (" / 모의 서버 점검 허용" if st == "ok" else "")))
        elif not si.confirmed and not assume_trading_day:
            checks.append(Check("거래 세션", "blocked", "휴장일 목록 미설정으로 개장일 미확인. STOCKP0_HOLIDAYS_FILE 지정 또는 --assume-trading-day"))
        else:
            checks.append(Check("거래 세션", "ok", f"{si.now_kst} phase={si.phase}" + ("" if si.confirmed else " (사용자 확인으로 개장일 가정)")))
        checks.append(Check("단축장·개장 지연", "unknown", "도구가 판단하지 않음. 당일 공지 확인"))
        if segment == "early" and si.phase not in ("early", "pre_open"):
            checks.append(Check("구간", "unknown", f"장 초반 구간 요청이나 현재 phase={si.phase} → 결과에 구간 불일치 표시"))
    checks.append(Check("대상 시장", "info", "KRX 정규장, 거래대금 상위 전체시장(000). NXT·통합은 합산하지 않음"))
    checks.append(Check("기간", "ok" if window_s >= FULL_WINDOW_S else "info",
                        f"{window_s:.0f}s " + ("(정식 600초 측정)" if window_s >= FULL_WINDOW_S else "(짧은 시험 모드: 600초 측정으로 보고 금지)")))
    checks.append(Check("종목 수", "ok" if top_n <= MAX_SYMBOLS else "blocked", f"{top_n} (상한 {MAX_SYMBOLS}, 구독 한도 탐색 금지)"))
    if compare_kis:
        ws = KIS_HOSTS[creds.env if provider == "kis" else "real"][1]
        checks.append(Check("KIS 실시간", "blocked" if not ws.startswith("wss://") else "ok",
                            "공식 예제의 실시간 주소가 ws://(평문) → 인증값을 평문으로 보내지 않음. 완성 분봉 비교만 수행"))
    blocked = [c for c in checks if c.status == "blocked" and c.item != "KIS 실시간"]
    return {"ok": not blocked, "checks": [asdict(c) for c in checks], "blocked": [asdict(c) for c in blocked], "session": asdict(si)}
