"""데이터 품질 판정.

- 이벤트 표시: 역순(out_of_order), 직전과 동일값(same_as_previous), 전일·오래된 자료(stale).
  발행 순번이 없으면 동일값이라도 삭제하지 않고 표시만 한다.
- 지표 판단: 필수 입력이 오래됐거나 없으면 '알 수 없음'으로 전환하고 신규 충족 알림을 보류한다.
- 무거래와 통신 장애를 연결 상태·다른 종목 수신 상황으로 구분한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .clock import KST, Clock
from .models import MarketEvent

# 실시간 이벤트의 공급원 시각과 수신 시각 차가 이 값을 넘으면 오래된 자료로 본다.
DEFAULT_MAX_EVENT_AGE_S = 120.0
INVALID_FLAGS = {"stale"}


def hhmmss_to_seconds(v: str | None) -> int | None:
    if not v or len(v) < 6 or not v[:6].isdigit():
        return None
    h, m, s = int(v[0:2]), int(v[2:4]), int(v[4:6])
    return h * 3600 + m * 60 + s


class EventQuality:
    def __init__(self, clock: Clock, max_age_s: float = DEFAULT_MAX_EVENT_AGE_S) -> None:
        self.clock = clock
        self.max_age_s = max_age_s
        self._last: dict[tuple[str, str], MarketEvent] = {}
        self.data_ages_s: list[float] = []

    def annotate(self, ev: MarketEvent) -> None:
        key = (ev.symbol, ev.event_type)
        prev = self._last.get(key)
        src = hhmmss_to_seconds(ev.source_time)
        recv_kst = datetime.fromtimestamp(ev.recv_wall_ns / 1e9, tz=KST)
        recv_sec = recv_kst.hour * 3600 + recv_kst.minute * 60 + recv_kst.second
        if src is not None:
            # 공급원 시각은 HHmmss(날짜 없음). 수신일과 같은 날로 가정하고 나이를 계산한다.
            age = recv_sec - src
            if age < -60 or age > self.max_age_s:
                ev.flags.append("stale")  # 전일 자료로 보이거나 허용 지연 초과
            else:
                self.data_ages_s.append(float(age))
        else:
            ev.flags.append("source_time_missing")
        if prev is not None:
            psrc = hhmmss_to_seconds(prev.source_time)
            if src is not None and psrc is not None and src < psrc:
                ev.flags.append("out_of_order")
            if (ev.event_type == "trade" and ev.provider_seq is None
                    and (prev.source_time, prev.price, prev.qty) == (ev.source_time, ev.price, ev.qty)):
                ev.flags.append("same_as_previous")  # 별개 체결일 수 있으므로 보존
        if "stale" not in ev.flags:
            if prev is None or "out_of_order" not in ev.flags:
                self._last[key] = ev

    @staticmethod
    def is_invalid(ev: MarketEvent) -> bool:
        return bool(INVALID_FLAGS & set(ev.flags))


# ---------------- 지표 판단 보류 ----------------


@dataclass
class InputValue:
    value: Any
    as_of_wall_ns: int  # 해당 값의 공급원 시각(없으면 수신 시각)
    nature: str = "provisional"  # provisional(잠정) | final(확정) | reference_prev_day(전일 참고)


@dataclass
class IndicatorSpec:
    name: str
    required: dict[str, float]  # 입력 이름 → 허용 지연(초)


@dataclass
class Judgement:
    indicator: str
    status: str  # ok | unknown
    alert_allowed: bool
    reasons: list[str] = field(default_factory=list)


def evaluate(spec: IndicatorSpec, inputs: dict[str, InputValue | None], now_wall_ns: int) -> Judgement:
    reasons: list[str] = []
    for name, max_age in spec.required.items():
        iv = inputs.get(name)
        if iv is None or iv.value is None:
            reasons.append(f"필수 입력 누락: {name}")
            continue
        if iv.nature == "reference_prev_day":
            reasons.append(f"{name}: 전일 확정값은 참고용이며 현재 판단 입력으로 쓰지 않음")
            continue
        age = (now_wall_ns - iv.as_of_wall_ns) / 1e9
        if age > max_age:
            reasons.append(f"{name}: 데이터 나이 {age:.1f}s > 허용 {max_age:.1f}s")
    if reasons:
        return Judgement(spec.name, "unknown", False, reasons)
    return Judgement(spec.name, "ok", True, [])


class AlertGate:
    """같은 상태의 반복 알림과 판단 불가 상태의 신규 알림을 막는다(0차는 기록만, 발송 없음)."""

    def __init__(self) -> None:
        self._last_state: dict[str, str] = {}
        self.emitted: list[tuple[str, str]] = []
        self.suppressed: list[tuple[str, str]] = []

    def offer(self, key: str, state: str, judgement: Judgement) -> bool:
        if not judgement.alert_allowed:
            self.suppressed.append((key, f"판단 보류: {'; '.join(judgement.reasons)}"))
            return False
        if self._last_state.get(key) == state:
            self.suppressed.append((key, "동일 상태 반복"))
            return False
        self._last_state[key] = state
        self.emitted.append((key, state))
        return True


# ---------------- 무거래 vs 통신 장애 ----------------


def classify_silence(symbol_silent_s: float, connection_alive: bool, other_symbols_recent_s: float | None, threshold_s: float = 30.0) -> str:
    """symbol_silent_s: 해당 종목 마지막 수신 후 경과. other_symbols_recent_s: 다른 종목 마지막 수신 후 경과."""
    if symbol_silent_s < threshold_s:
        return "receiving"
    if not connection_alive:
        return "connection_lost"
    if other_symbols_recent_s is not None and other_symbols_recent_s < threshold_s:
        return "no_trade_likely"  # 연결 정상·다른 종목 수신 중 → 정상 무체결 가능성
    return "suspected_outage"  # 연결은 열려 있으나 아무 종목도 수신 없음
