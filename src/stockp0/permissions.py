"""공급원별 이용 권한 정책.

기본값은 모든 공급원·모든 용도 '미확인(unknown)'이다. 약관·문의 회신으로 근거를 확인한 사람만
STOCKP0_PERMISSIONS_FILE(JSON)로 바꿀 수 있고, 근거 없이 허용으로 바꾸지 않는다.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from typing import Any


class Permission(str, Enum):
    ALLOWED = "allowed"
    CONDITIONAL = "conditional"
    FORBIDDEN = "forbidden"
    UNKNOWN = "unknown"


USES = [
    "personal_intraday_query",  # 개인 장중 조회
    "short_term_recording",     # 원천 시세 단기 녹화
    "long_term_storage_nas",    # 장기 보관·NAS 복사
    "replay",                   # 과거 재생
    "derived_storage",          # 파생값 저장
    "third_party_display",      # 제3자 화면 제공
    "external_ai_transfer",     # 외부 AI 전송
]

USE_KO = {
    "personal_intraday_query": "개인 장중 조회",
    "short_term_recording": "원천 시세 단기 녹화",
    "long_term_storage_nas": "장기 보관·NAS 복사",
    "replay": "과거 재생",
    "derived_storage": "파생값 저장",
    "third_party_display": "제3자 화면 제공",
    "external_ai_transfer": "외부 AI 전송",
}


@dataclass
class PermissionEntry:
    status: Permission
    basis: str  # 근거(문서명·조항·확인일) 또는 '문서에 언급 없음'
    conditions: str = ""
    retention_days: int | None = None


def default_policy() -> dict[str, dict[str, PermissionEntry]]:
    unknown = lambda: PermissionEntry(Permission.UNKNOWN, "공식 약관 본문 미검토 또는 문서에 언급 없음 (evidence.md 참조)")  # noqa: E731
    pol = {p: {u: unknown() for u in USES} for p in ("kiwoom", "kis")}
    for p in ("kiwoom", "kis"):
        # 개인 고객에게 시세 조회 API를 제공하는 서비스 자체가 공개 명세로 확인됨.
        # 단, 약관 본문의 세부 조건은 미검토 → '조건부'. 결과에는 시세 값 대신 측정 통계만 남긴다.
        pol[p]["personal_intraday_query"] = PermissionEntry(
            Permission.CONDITIONAL,
            "공개 API 명세(K2/S1)로 개인 시세 조회 서비스 확인. 약관 세부 조항 미검토",
            conditions="메모리 처리, 원천 시세 값은 결과 파일·로그·Git에 남기지 않음, 한정 종목·시간",
        )
    # 합성 자료는 도구가 만든 것이므로 모든 용도 허용
    pol["synthetic"] = {u: PermissionEntry(Permission.ALLOWED, "도구가 생성한 합성 자료", retention_days=None) for u in USES}
    return pol


def load_policy(path: str | None = None) -> dict[str, dict[str, PermissionEntry]]:
    pol = default_policy()
    path = path or os.environ.get("STOCKP0_PERMISSIONS_FILE")
    if not path:
        return pol
    with open(path, encoding="utf-8") as f:
        raw: dict[str, Any] = json.load(f)
    for provider, uses in raw.items():
        if provider == "synthetic":
            continue  # 합성 정책은 고정
        for use, e in uses.items():
            if use not in USES:
                raise ValueError(f"알 수 없는 용도: {use}")
            status = Permission(e["status"])
            basis = str(e.get("basis", "")).strip()
            if status in (Permission.ALLOWED, Permission.CONDITIONAL) and not basis:
                raise ValueError(f"{provider}.{use}: 허용/조건부에는 근거(basis)가 필요합니다")
            pol.setdefault(provider, {})[use] = PermissionEntry(status, basis, e.get("conditions", ""), e.get("retention_days"))
    return pol
