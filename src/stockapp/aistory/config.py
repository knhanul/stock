"""AI 작업 설정(초기값). STOCKAPP_MD_AI_CONFIG=<JSON 파일> → 관리자 화면(meta 'ai.settings') 순서로 LIMITS 의 같은 이름만 덮어쓴다."""

from __future__ import annotations

import json
import re
from typing import Any

PROMPT_VER = "p1"
META_SETTINGS = "ai.settings"
META_CLIENT = "ai.client"
AGENT = "stock-research"                 # 금융 조사 전용(웹 검색·읽기만). 다른 에이전트로 자동 전환하지 않는다(D-129)
AGENT_RESERVED = ("main", "iyagitock")   # 다른 용도의 에이전트: 금융 작업에 쓰지 않는다
AGENT_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def agent_problem(agent: str) -> str | None:
    """에이전트 이름을 쓸 수 없는 이유. None 이면 정상."""
    if not agent:
        return "에이전트 이름이 비어 있습니다(STOCKAPP_MD_AI_AGENT)"
    if not AGENT_RE.fullmatch(agent):
        return "에이전트 이름 형식이 잘못되었습니다(STOCKAPP_MD_AI_AGENT)"
    if agent in AGENT_RESERVED:
        return f"{agent} 은 다른 용도의 에이전트라 금융 조사에 쓰지 않습니다(STOCKAPP_MD_AI_AGENT)"
    return None

# (기본값, 최소, 최대, 설명). 모두 설정으로 바꿀 수 있다
LIMIT_SPEC: dict[str, tuple[Any, Any, Any, str]] = {
    "auto_enabled": (False, None, None, "자동 조사 켜기(끄면 사람이 누른 조사만)"),
    "paused": (False, None, None, "작업 전달 멈춤(대기열은 유지)"),
    "daily_max": (10, 0, 200, "하루에 AI 로 보내는 최대 요청 수(재시도 포함)"),
    "auto_daily_max": (6, 0, 200, "하루에 자동으로 만드는 최대 작업 수"),
    "member_daily_max": (5, 0, 200, "하루에 화면에서 회원이 요청하는 최대 작업 수"),
    "auto_cases": (3, 0, 20, "비슷한 과거 날 가운데 자동으로 조사할 대표 사례 수"),
    "max_attempts": (3, 1, 10, "작업 하나의 최대 시도 횟수"),
    "retry_wait_min": (15, 0, 1440, "실패 뒤 다시 시도하기까지 기다리는 시간(분, 시도마다 두 배)"),
    "lease_min": (20, 5, 180, "가져간 작업의 처리 제한시간(분)"),
    "run_timeout_s": (900, 60, 7200, "AI 응답 제한시간(초)"),
    "concurrency": (1, 1, 3, "동시에 처리하는 작업 수"),
    "expire_h": (48, 1, 720, "대기 작업 만료(시간)"),
    "offline_min": (15, 2, 1440, "이 시간(분) 동안 조회가 없으면 '연결 대기'"),
    "lookback_days": (3, 1, 7, "과거 사건 조사 기본 범위(그날과 직전 며칠)"),
    "upcoming_days": (14, 1, 60, "예정 일정 조사 범위(일)"),
}

# 작업 종류: 전송 모드(research = 사건 조사 전용, narrative = 시장 해설), 우선순위(작을수록 먼저), 재사용 기간(시간, None = 계속), 최대 사건 수
KINDS: dict[str, dict[str, Any]] = {
    "DAILY_BRIEF": {"name": "오늘의 주요 사건", "mode": "research", "priority": 3, "reuse_h": 4, "max_events": 8},
    "OVERNIGHT_US": {"name": "간밤 미국 시장 사건", "mode": "research", "priority": 2, "reuse_h": None, "max_events": 6},
    "HISTORICAL_EVENT": {"name": "과거 날짜의 사건", "mode": "research", "priority": 5, "reuse_h": None, "max_events": 8},
    "EVENT_BACKGROUND": {"name": "사건 배경 조사", "mode": "research", "priority": 6, "reuse_h": None, "max_events": 1},
    "UPCOMING_EVENT": {"name": "예정된 주요 일정", "mode": "research", "priority": 4, "reuse_h": 20, "max_events": 10},
    "STORY_SUMMARY": {"name": "시장 이야기 작성", "mode": "narrative", "priority": 4, "reuse_h": None, "max_events": 0},
}

CATEGORIES: dict[str, str] = {
    "fed": "미국 연준 통화정책", "bok": "한국은행 통화정책", "central_bank": "주요국 금리 결정", "indicator": "경제지표 발표", "crisis": "금융기관 위기",
    "geopolitics": "지정학적 사건", "war": "전쟁·국제분쟁", "energy": "유가·에너지 공급", "trade": "무역분쟁·관세", "semis": "반도체 산업", "earnings": "주요 기업 실적",
    "policy": "국내외 정책", "market_rule": "금융시장 제도 변경", "disaster": "자연재해·감염병", "industry": "주요 산업 변화", "other": "기타",
}
MARKETS: dict[str, str] = {
    "us_equity": "미국 증시", "kr_equity": "국내 증시", "global_equity": "세계 증시", "semis": "반도체", "rates": "금리", "fx": "환율", "energy": "원유·에너지",
    "metals": "산업금속", "gold": "금·안전자산",
}
COUNTRIES: dict[str, str] = {
    "US": "미국", "KR": "한국", "CN": "중국", "JP": "일본", "EU": "유럽연합", "GB": "영국", "DE": "독일", "FR": "프랑스", "TW": "대만", "HK": "홍콩", "RU": "러시아", "UA": "우크라이나",
    "SA": "사우디아라비아", "IR": "이란", "IL": "이스라엘", "GLOBAL": "세계",
}
SOURCE_TYPES: dict[str, str] = {"official": "정부·중앙은행 발표", "statistics": "통계기관·거래소", "filing": "기업 공시", "press": "신뢰할 수 있는 언론"}

EVIDENCE: dict[str, str] = {"official": "공식 자료 확인", "multi": "복수 출처 확인", "single": "단일 출처 확인", "check": "추가 확인 필요", "none": "출처 미확인"}
EVIDENCE_ORDER = {"none": 0, "check": 1, "single": 2, "multi": 3, "official": 4}
CONFIRMED = ("official", "multi", "single")          # 확인된 사건으로 보여 줄 수 있는 수준

# 서버가 아는 공식 기관 주소(끝 일치). AI 가 '공식'이라고 적은 것은 믿지 않는다. 순위 1 정부·중앙은행 / 2 통계기관·거래소 / 3 공시
OFFICIAL_HOSTS: tuple[tuple[str, int], ...] = (
    ("sec.gov", 3), ("dart.fss.or.kr", 3), ("kind.krx.co.kr", 3),
    ("bls.gov", 2), ("bea.gov", 2), ("census.gov", 2), ("kostat.go.kr", 2), ("krx.co.kr", 2), ("nyse.com", 2), ("nasdaq.com", 2), ("cmegroup.com", 2), ("eia.gov", 2), ("opec.org", 2),
    ("federalreserve.gov", 1), ("newyorkfed.org", 1), ("stlouisfed.org", 1), ("federalreservehistory.org", 1), ("bok.or.kr", 1), ("ecb.europa.eu", 1), ("boj.or.jp", 1),
    ("bankofengland.co.uk", 1), ("pbc.gov.cn", 1), ("europa.eu", 1), ("imf.org", 1), ("bis.org", 1), ("worldbank.org", 1), ("who.int", 1), ("fss.or.kr", 1), ("korea.kr", 1),
    (".gov", 1), (".go.kr", 1), (".gov.uk", 1), (".go.jp", 1), (".gov.cn", 1),
)

STATE_KO = {"none": "조사 전", "queued": "조사 대기", "running": "조사 중", "done": "조사 완료", "partial": "일부 확인", "needs_check": "추가 확인 필요", "offline": "연결 대기",
            "failed": "실패", "cancelled": "취소됨"}
# 내부 오류 문구 대신 화면에 보일 이유
ERROR_KO = {"bad_json": "AI 답의 형식이 맞지 않았습니다", "timeout": "정해진 시간 안에 답이 오지 않았습니다", "agent": "조사 에이전트가 답하지 못했습니다", "agent_denied": "누니맥에서 허용한 에이전트와 달라 실행하지 않았습니다", "limit": "AI 사용량 한도에 걸렸습니다",
            "lease": "처리 중 연결이 끊겼습니다", "expired": "기다리는 동안 유효 시간이 지났습니다", "rejected": "답의 내용이 검사를 통과하지 못했습니다"}


def _check(over: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in over.items():
        if k not in LIMIT_SPEC:
            raise ValueError(f"알 수 없는 AI 설정: {str(k)[:40]}")
        d, lo, hi, name = LIMIT_SPEC[k]
        if isinstance(d, bool):
            if not isinstance(v, bool):
                raise ValueError(f"{name}: 켜기·끄기 값이어야 합니다")
        elif isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ValueError(f"{name}: {lo}~{hi} 사이 정수")
        out[k] = v
    return out


def load(path: str | None = None, override: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = {k: v[0] for k, v in LIMIT_SPEC.items()}
    if path:
        with open(path, encoding="utf-8") as f:
            cfg.update(_check(json.load(f)))
    cfg.update(_check(override or {}))
    return cfg
