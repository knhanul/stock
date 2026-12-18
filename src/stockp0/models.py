"""0차 검증 도구의 공통 자료형."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class DataOrigin(str, Enum):
    """자료 출처. 실행별로 분리하고 결과 파일에 반드시 표시한다."""

    SYNTHETIC = "synthetic"      # 도구가 만든 합성 자료
    MOCK_SERVER = "mock_server"  # 증권사 모의투자 서버
    LIVE = "live"                # 실계좌(운영) 서버 실시세
    RECORDED = "recorded"        # 허용된 녹화 자료 재생


class ExchangeScope(str, Enum):
    KRX = "KRX"
    NXT = "NXT"
    INTEGRATED = "INTEGRATED"  # 통합(SOR). KRX·NXT와 합산하지 않는다.


@dataclass(frozen=True)
class Unsupported:
    """공식 명세로 확인되지 않았거나 0차 범위 밖인 기능. 가짜 성공 대신 반환한다."""

    feature: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"supported": False, "feature": self.feature, "reason": self.reason}


@dataclass
class RankingRow:
    symbol: str
    name: str
    rank: int
    prev_rank: int | None
    price: int | None
    change_rate: float | None
    volume: int | None
    trade_value_million_krw: int | None


@dataclass
class RankingSnapshot:
    provider: str
    exchange: str
    market: str
    rows: list[RankingRow]
    pages: int
    complete: bool  # 연속조회가 남았는데 중단했으면 False
    recv_wall_ns: int
    rtt_ms: float | None


@dataclass
class ThemeGroup:
    theme_id: str
    name: str
    member_count: int | None  # 공급원이 말한 전체 종목 수
    main_symbols: str | None = None


@dataclass
class ThemeMembership:
    """1차 테마 소속 스냅샷 초안 형식."""

    provider: str
    theme_id: str
    symbol: str
    observed_wall_ns: int          # 관측(수신) 시각
    provider_basis_date: str | None  # 공급원 기준일. 제공되지 않으면 None (임의로 채우지 않는다)
    first_available_wall_ns: int   # 이 도구가 처음 이용 가능해진 시각
    composition_version: str       # 수신 응답 내용 해시
    query_complete: bool           # 조회 완전성. False면 빠진 종목을 '탈퇴'로 보지 않는다


@dataclass
class MinuteBar:
    symbol: str
    bar_time: str  # 공급원 표기 그대로 (예: YYYYMMDDHHmmss)
    open: int | None
    high: int | None
    low: int | None
    close: int | None
    volume: int | None


@dataclass
class MarketEvent:
    """실시간 체결/호가 이벤트 1건.

    source_time: 공급원 제공 시각 문자열 그대로(키움 0B '20' = HHmmss, 초 단위).
    provider_seq: 공급원 발행 순번. 키움 0B/0D 명세에는 없다 → None.
    local_seq: 로컬 수신 순서(연결 간에도 단조 증가).
    """

    provider: str
    exchange: str
    symbol: str
    event_type: str  # trade | quote
    source_time: str | None
    source_time_precision: str  # "s" 등. 제공되지 않으면 "unknown"
    recv_wall_ns: int
    recv_mono_ns: int
    local_seq: int
    processed_mono_ns: int | None = None
    available_wall_ns: int | None = None
    provider_seq: str | None = None
    session_code: str | None = None
    price: int | None = None
    qty: int | None = None
    strength: float | None = None  # 키움 0B 228 체결강도(당일 누적 매수÷매도 체결량×100, %)
    payload_version: str = "v1"
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
