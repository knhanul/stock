"""선택적 진단 모드(--diagnostics). 기본 실행 경로에는 관여하지 않는다.

남기는 것: 허용된 집계 통계만. 원문 메시지·종목별 가격·종목 코드·인증값은 보관하지 않는다.

구간(bin) 규칙
- 기준점은 측정 창 시작 시각(단조 시계 mono_ns)이다. k번째 구간은 [start + k·w, start + (k+1)·w) 반열림 구간.
- 귀속 기준은 '수신 시각'(연결 객체가 메시지 도착 순간에 찍은 단조 시각)이다. 처리 시각이 아니다.
- 창 시작~끝 사이의 빈 구간은 0으로 센다(최대·p95 계산에 포함). 창 끝 직전의 덜 찬 마지막 구간은
  최대에는 포함하고 p95에서는 제외한다(부분 구간이 분포를 낮추지 않게).
- 창 시작 전에 도착한 메시지(로그인 응답 등)는 pre_window로 따로 센다.

지연 표본은 메모리 상한이 있다. 표본이 상한(sample_cap) 이하이면 정확한 백분위를, 넘으면 고정 크기
로그 히스토그램(10배당 20구간, 상대 오차 ≤ 12.2%)의 구간 상단값을 쓴다. 어느 쪽인지 결과에 적는다.
"""

from __future__ import annotations

import math
import time
from typing import Any

from .metrics import UNMEASURED, percentile

DIAG_VERSION = "diag-1"
_BUCKETS_PER_DECADE = 20
_MIN_NS = 100            # 0.1µs 미만은 첫 구간
_MAX_DECADES = 11        # 100ns ~ 10,000s


class BoundedHistogram:
    """정확 표본(상한까지) + 고정 크기 로그 히스토그램. 메모리는 sample_cap과 구간 수로 제한된다."""

    def __init__(self, sample_cap: int = 20_000) -> None:
        self.sample_cap = sample_cap
        self.samples: list[int] = []
        self.buckets = [0] * (_BUCKETS_PER_DECADE * _MAX_DECADES + 2)
        self.n = 0
        self.min: int | None = None
        self.max: int | None = None
        self.sum = 0

    @staticmethod
    def _idx(v: int) -> int:
        if v < _MIN_NS:
            return 0
        i = int(math.log10(v / _MIN_NS) * _BUCKETS_PER_DECADE) + 1
        return min(i, _BUCKETS_PER_DECADE * _MAX_DECADES + 1)

    @staticmethod
    def _upper(i: int) -> float:
        return _MIN_NS * 10 ** (i / _BUCKETS_PER_DECADE)

    def add(self, v: int) -> None:
        v = max(0, int(v))
        self.n += 1
        self.sum += v
        self.min = v if self.min is None or v < self.min else self.min
        self.max = v if self.max is None or v > self.max else self.max
        self.buckets[self._idx(v)] += 1
        if len(self.samples) < self.sample_cap:
            self.samples.append(v)

    def _pct_ns(self, q: float) -> float:
        if self.n <= self.sample_cap:
            return float(percentile(sorted(self.samples), q))
        k = max(1, math.ceil(q / 100.0 * self.n))
        acc = 0
        for i, c in enumerate(self.buckets):
            acc += c
            if acc >= k:
                return min(self._upper(i), float(self.max or 0))
        return float(self.max or 0)

    def summary_ms(self, reason_if_empty: str) -> dict[str, Any]:
        if self.n == 0:
            return {"status": UNMEASURED, "reason": reason_if_empty, "n": 0}
        exact = self.n <= self.sample_cap
        return {"status": "measured", "unit": "ms", "n": self.n,
                "median": round(self._pct_ns(50) / 1e6, 3), "p95": round(self._pct_ns(95) / 1e6, 3),
                "p99": round(self._pct_ns(99) / 1e6, 3), "max": round((self.max or 0) / 1e6, 3),
                "min": round((self.min or 0) / 1e6, 3), "mean": round(self.sum / self.n / 1e6, 3),
                "percentile_method": "exact(nearest-rank)" if exact else "log-histogram upper edge(≤12.2% 상대오차)"}

    def summary_count(self, reason_if_empty: str) -> dict[str, Any]:
        if self.n == 0:
            return {"status": UNMEASURED, "reason": reason_if_empty, "n": 0}
        return {"status": "measured", "unit": "건", "n": self.n, "median": self._pct_ns(50), "p95": self._pct_ns(95),
                "max": self.max, "mean": round(self.sum / self.n, 3)}

    def memory_items(self) -> int:
        return len(self.samples) + len(self.buckets)


class BinCounter:
    """수신 시각 기준 고정 폭 구간별 건수. 구간 수 상한을 넘으면 넘친 건수만 센다."""

    def __init__(self, width_ns: int, max_bins: int) -> None:
        self.width_ns, self.max_bins = width_ns, max_bins
        self.counts: dict[int, int] = {}
        self.overflow = 0

    def add(self, offset_ns: int, n: int = 1) -> None:
        k = offset_ns // self.width_ns
        if k >= self.max_bins:
            self.overflow += n
            return
        self.counts[k] = self.counts.get(k, 0) + n

    def summary(self, span_ns: int) -> dict[str, Any]:
        full_bins = min(span_ns // self.width_ns, self.max_bins)
        total_bins = min(math.ceil(span_ns / self.width_ns), self.max_bins) if span_ns > 0 else 0
        series = [self.counts.get(k, 0) for k in range(total_bins)]
        full = series[:full_bins]
        width_s = self.width_ns / 1e9
        if not series:
            return {"status": UNMEASURED, "reason": "관측 창 길이 0", "bin_s": width_s}
        peaks = sorted(range(len(series)), key=lambda k: (-series[k], k))[:5]
        return {
            "status": "measured", "bin_s": width_s, "bins": total_bins, "full_bins": full_bins,
            "partial_last_bin": total_bins > full_bins,
            "empty_bins": sum(1 for x in series if x == 0),
            "max": max(series), "p95": percentile(sorted(full), 95) if full else None,
            "median": percentile(sorted(full), 50) if full else None,
            "mean_per_bin": round(sum(series) / len(series), 3),
            "peak_bins": [{"offset_s": round(k * width_s, 3), "count": series[k]} for k in peaks if series[k] > 0],
            "overflow_beyond_max_bins": self.overflow,
        }


class LiveDiagnostics:
    """stockp0 live/합성 측정 경로용 진단 수집기. 주 스레드에서 O(1)로만 갱신해 수신을 막지 않는다."""

    def __init__(self, *, sample_cap: int = 20_000, max_seconds: int = 7_200) -> None:
        self.start_mono: int | None = None
        self.end_mono: int | None = None
        self.pre_window_messages = 0
        self.messages = 0
        self.events = 0
        self.msg_1s = BinCounter(1_000_000_000, max_seconds)
        self.msg_100ms = BinCounter(100_000_000, max_seconds * 10)
        self.ev_1s = BinCounter(1_000_000_000, max_seconds)
        self.ev_100ms = BinCounter(100_000_000, max_seconds * 10)
        mk = lambda: BoundedHistogram(sample_cap)  # noqa: E731
        self.stage = {
            "reader_to_main": mk(),       # 수신 스레드 도착 기록 → 주 스레드가 꺼낸 시각(단조 시계)
            "reader_to_main_perf": mk(),  # 같은 구간, perf_counter_ns(연결 객체가 기록한 경우만)
            "classify_parse": mk(),       # 메시지 분류·파싱(perf_counter_ns)
            "handle_event": mk(),         # 이벤트당 품질 표시·보관(perf_counter_ns)
            "recv_to_processed": mk(),    # 기존 processing_ms와 같은 정의(단조 시계)
        }
        self.stall = {"rank_poll": mk(), "theme_poll": mk()}  # 주 루프가 수신을 멈추고 REST 조회한 시간
        self.stall_total_ns = 0
        self.backlog = BoundedHistogram(sample_cap)
        self.backlog_max: int | None = None
        self.backlog_supported: bool | None = None
        self.clock_res = {
            "monotonic": time.get_clock_info("monotonic").resolution,
            "perf_counter": time.get_clock_info("perf_counter").resolution,
            "monotonic_impl": time.get_clock_info("monotonic").implementation,
        }

    # ---- 측정 창 ----
    def start(self, mono_ns: int) -> None:
        self.start_mono = mono_ns

    def stop(self, mono_ns: int) -> None:
        self.end_mono = mono_ns

    # ---- 수신 ----
    def on_message(self, recv_mono_ns: int, dequeue_mono_ns: int, perf_recv: int | None, perf_deq: int | None,
                   backlog: int | None) -> None:
        if self.start_mono is None or recv_mono_ns < self.start_mono:
            self.pre_window_messages += 1
            return
        self.messages += 1
        off = recv_mono_ns - self.start_mono
        self.msg_1s.add(off)
        self.msg_100ms.add(off)
        self.stage["reader_to_main"].add(dequeue_mono_ns - recv_mono_ns)
        if perf_recv is not None and perf_deq is not None:
            self.stage["reader_to_main_perf"].add(perf_deq - perf_recv)
        if backlog is None:
            if self.backlog_supported is None:
                self.backlog_supported = False
        else:
            self.backlog_supported = True
            self.backlog.add(backlog)
            self.backlog_max = backlog if self.backlog_max is None else max(self.backlog_max, backlog)

    def on_parsed(self, recv_mono_ns: int, n_events: int, parse_ns: int) -> None:
        if self.start_mono is None or recv_mono_ns < self.start_mono:
            return
        self.stage["classify_parse"].add(parse_ns)
        if n_events:
            self.events += n_events
            off = recv_mono_ns - self.start_mono
            self.ev_1s.add(off, n_events)
            self.ev_100ms.add(off, n_events)

    def on_event(self, recv_mono_ns: int, processed_mono_ns: int, handle_ns: int) -> None:
        if self.start_mono is None or recv_mono_ns < self.start_mono:
            return
        self.stage["handle_event"].add(handle_ns)
        self.stage["recv_to_processed"].add(processed_mono_ns - recv_mono_ns)

    def on_stall(self, kind: str, ns: int) -> None:
        if self.start_mono is None:
            return
        self.stall.setdefault(kind, BoundedHistogram(self.backlog.sample_cap)).add(ns)
        self.stall_total_ns += max(0, ns)

    def memory_items(self) -> int:
        h = list(self.stage.values()) + list(self.stall.values()) + [self.backlog]
        bins = sum(len(b.counts) for b in (self.msg_1s, self.msg_100ms, self.ev_1s, self.ev_100ms))
        return sum(x.memory_items() for x in h) + bins

    # ---- 결과 ----
    def report(self) -> dict[str, Any]:
        if self.start_mono is None:
            return {"diag_version": DIAG_VERSION, "status": UNMEASURED, "reason": "측정 창이 시작되지 않음"}
        end = self.end_mono if self.end_mono is not None else self.start_mono
        span = max(0, end - self.start_mono)
        st = self.stage
        unmeasured_backlog = {"status": UNMEASURED, "reason": "연결 객체가 수신 전달 큐 길이를 제공하지 않음(합성 연결 등)"}
        return {
            "diag_version": DIAG_VERSION,
            "kind": "집계 통계만(원문·종목별 가격·종목 코드·인증값 없음)",
            "window_s": round(span / 1e9, 3),
            "bin_rule": "수신 시각 기준 반열림 구간 [시작+k·폭, 시작+(k+1)·폭). 빈 구간은 0으로 포함. 덜 찬 마지막 구간은 최대에 포함, p95에서 제외",
            "clock": {"bins_and_reader_to_main": "time.monotonic_ns(Clock.mono_ns)", "stage_durations": "time.perf_counter_ns",
                      "resolution_s": self.clock_res,
                      "note": "해상도보다 작은 값은 0으로 보일 수 있다. 0ms를 무지연으로 해석하지 않는다"},
            "counts": {"messages": self.messages, "events": self.events, "pre_window_messages": self.pre_window_messages},
            "messages_per_bin": {"1s": self.msg_1s.summary(span), "100ms": self.msg_100ms.summary(span)},
            "events_per_bin": {"1s": self.ev_1s.summary(span), "100ms": self.ev_100ms.summary(span)},
            "stages_ms": {
                "reader_to_main": st["reader_to_main"].summary_ms("메시지 없음"),
                "reader_to_main_perf": st["reader_to_main_perf"].summary_ms("연결 객체가 perf_counter 도착 시각을 기록하지 않음(합성 연결 등)"),
                "classify_parse": st["classify_parse"].summary_ms("메시지 없음"),
                "handle_event": st["handle_event"].summary_ms("이벤트 없음"),
                "recv_to_processed": st["recv_to_processed"].summary_ms("이벤트 없음"),
            },
            "stage_definitions": {
                "reader_to_main": "수신 스레드가 도착 시각을 찍은 뒤 주 스레드가 꺼낼 때까지(주 루프 정체가 여기에 나타남)",
                "classify_parse": "메시지 분류와 이벤트 변환",
                "handle_event": "이벤트당 품질 표시·보관",
                "recv_to_processed": "도착→처리 완료(기존 processing_ms와 같은 정의)",
            },
            "loop_stall_ms": {k: v.summary_ms("해당 조회 없음") for k, v in self.stall.items()}
            | {"total_s": round(self.stall_total_ns / 1e9, 3),
               "note": "주 루프가 REST 조회(연속조회·재시도·한도 대기 포함) 중이라 수신 메시지를 꺼내지 못한 시간(단조 시계)"},
            "receive_handoff_queue": ({"status": "measured", "max": self.backlog_max,
                                       "at_dequeue": self.backlog.summary_count("표본 없음")}
                                      if self.backlog_supported else unmeasured_backlog)
            | {"definition": "수신 스레드→주 스레드 전달용 메모리 큐(무제한). 저장 큐가 아님"},
            "storage_queue": {"status": "해당 없음", "reason": "0차 stockp0 경로에는 저장 큐가 없다. 수치를 만들지 않는다"},
            "unmeasured_stages": [
                {"stage": "원천 발생→수신", "reason": "공급원 시각이 초 단위(HHmmss)라 ms 구간 산출 불가"},
                {"stage": "소켓 수신→수신 스레드 기록", "reason": "운영체제 버퍼 체류 시간은 관측 불가"},
                {"stage": "저장", "reason": "0차 경로에 저장 단계 없음"},
                {"stage": "화면 반영", "reason": "0차 경로에 화면 없음"},
            ],
            "memory_bound": {"items_held": self.memory_items(), "sample_cap_per_series": self.backlog.sample_cap},
        }

