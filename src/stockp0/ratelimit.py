"""요청 속도 제한과 제한된 재시도.

문서상 한도를 하드코딩하지 않는다. 호출 간격은 실행 인자로 받고, 기본값은 보수적으로 둔다.
한도를 찾으려고 일부러 초과하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .clock import Clock


class RateLimiter:
    """최소 호출 간격 방식. 여러 요청 사이 간격을 interval_s 이상으로 유지한다."""

    def __init__(self, clock: Clock, min_interval_s: float) -> None:
        if min_interval_s < 0:
            raise ValueError("min_interval_s는 0 이상")
        self.clock = clock
        self.min_interval_ns = int(min_interval_s * 1e9)
        self._last_ns: int | None = None
        self.waited_s_total = 0.0
        self.calls = 0

    def acquire(self) -> float:
        now = self.clock.mono_ns()
        waited = 0.0
        if self._last_ns is not None:
            gap = now - self._last_ns
            if gap < self.min_interval_ns:
                waited = (self.min_interval_ns - gap) / 1e9
                self.clock.sleep(waited)
        self._last_ns = self.clock.mono_ns()
        self.waited_s_total += waited
        self.calls += 1
        return waited


@dataclass
class RetryPolicy:
    max_attempts: int = 3          # 첫 시도 포함
    base_backoff_s: float = 1.0
    max_backoff_s: float = 8.0

    def backoff(self, attempt: int) -> float:
        # attempt: 1부터. 지수 대기, 상한 적용. 무작위 지터는 재현성을 위해 쓰지 않는다.
        return min(self.max_backoff_s, self.base_backoff_s * (2 ** (attempt - 1)))


@dataclass
class RetryLog:
    attempts: int = 0
    rate_limited: int = 0
    timeouts: int = 0
    waits_s: list[float] = field(default_factory=list)
