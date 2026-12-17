"""세션 요약과 공급원 비교.

(R1) 이전의 순차 실행 함수(run_discovery → poll_ranking)는 실시간 관찰 뒤에 순위 폴링을 따로 돌려
총 소요가 관찰+폴링 시간이 되는 결함이 있어 제거했다. 측정은 measurement.MeasurementRun이 맡는다.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .metrics import gaps, summarize
from .models import MarketEvent, MinuteBar
from .realtime import RealtimeSession


def summarize_session(session: RealtimeSession) -> dict[str, Any]:
    evs = session.events
    flags = Counter(f for e in evs for f in e.flags)
    by_key: dict[tuple[str, str], list[int]] = defaultdict(list)
    proc = []
    for e in evs:
        if "stale" not in e.flags:
            by_key[(e.symbol, e.event_type)].append(e.recv_mono_ns)
        if e.processed_mono_ns is not None:
            proc.append((e.processed_mono_ns - e.recv_mono_ns) / 1e6)
    all_gaps = [g for v in by_key.values() for g in gaps(v)]
    return {
        "messages": session.stats.messages,
        "pings": session.stats.pings,
        "events": len(evs),
        "events_by_type": dict(Counter(e.event_type for e in evs)),
        "symbols_observed": len({e.symbol for e in evs}),
        "invalid_events": session.stats.invalid_events,
        "unattributed_events": session.stats.unattributed_events,
        "flags": dict(flags),
        "kept_same_as_previous": flags.get("same_as_previous", 0),
        "kept_out_of_order": flags.get("out_of_order", 0),
        "inter_arrival_s": summarize(all_gaps, unit="s", reason_if_empty="종목별 유효 이벤트가 2건 미만"),
        "max_gap_by_symbol_s": {f"{k[0]}:{k[1]}": round(max(gaps(v)), 3) for k, v in by_key.items() if len(v) > 1},
        "data_age_s": summarize(session.quality.data_ages_s, unit="s", reason_if_empty="공급원 시각이 있는 유효 이벤트 없음")
        | {"precision_note": "공급원 시각이 HHmmss(초 단위)라 나이는 ±1초 오차. 밀리초 정확도 아님"},
        "processing_ms": summarize(proc, unit="ms", reason_if_empty="처리 이벤트 없음"),
        "reconnects": [r.to_dict() for r in session.stats.reconnects],
        "gave_up": session.stats.gave_up,
        "subscriptions_active": {s: r.to_dict() for s, r in session.subscribed.items()},
        "subscriptions_history": [r.to_dict() for r in session.history],
    }


def compare_providers(a: list[MarketEvent], b: list[MarketEvent]) -> dict[str, Any]:
    """같은 종목·공급원 시각(초)·가격·수량 체결을 짝짓는다.

    공통 식별자(체결 번호)가 없으므로 양쪽에서 키가 각각 정확히 1건인 경우만 '유일 매칭'으로 쓰고,
    같은 키가 여러 건이면 '모호'로 제외한다(원본 이벤트는 그대로 보존). 도착 차이는 추정치다.
    """
    def key(e: MarketEvent):
        return (e.symbol, e.source_time, e.price, abs(e.qty or 0))

    def index(evs: list[MarketEvent]) -> dict[Any, list[MarketEvent]]:
        d: dict[Any, list[MarketEvent]] = defaultdict(list)
        for e in evs:
            if e.event_type == "trade" and "stale" not in e.flags:
                d[key(e)].append(e)
        return d

    ia, ib = index(a), index(b)
    diffs, unique, ambiguous_keys = [], 0, 0
    for k in set(ia) & set(ib):
        if len(ia[k]) == 1 and len(ib[k]) == 1:
            unique += 1
            diffs.append((ia[k][0].recv_wall_ns - ib[k][0].recv_wall_ns) / 1e6)
        else:
            ambiguous_keys += 1
    amb_a = sum(len(ia[k]) for k in set(ia) & set(ib) if not (len(ia[k]) == 1 and len(ib[k]) == 1))
    return {
        "unique_matches": unique,
        "ambiguous_keys": ambiguous_keys,
        "ambiguous_events_a": amb_a,
        "unmatched_a": sum(len(v) for k, v in ia.items() if k not in ib),
        "unmatched_b": sum(len(v) for k, v in ib.items() if k not in ia),
        "recv_diff_ms_a_minus_b_estimate": summarize(diffs, unit="ms", reason_if_empty="유일 매칭 체결 없음"),
        "note": "공통 체결 식별자가 없어 유일 매칭만 사용한 추정치. 미일치·모호 건을 누락률로 해석하지 않음",
    }


def _minute_key(t: str) -> str:
    digits = "".join(ch for ch in t if ch.isdigit())
    return digits[:12]  # YYYYMMDDHHMM


def compare_bars(a: list[MinuteBar], b: list[MinuteBar], *, completed_before: str) -> dict[str, Any]:
    """완성된 1분봉끼리 비교한다. completed_before(YYYYMMDDHHMM) 이전 분만 쓴다.

    분봉 시각 표기가 시작/종료 중 어느 기준인지 공급원별로 확인되지 않아, 같은 시각과 1분 어긋난 시각
    일치율을 함께 보고한다.
    """
    def idx(bars):
        return {_minute_key(x.bar_time): x for x in bars if _minute_key(x.bar_time) and _minute_key(x.bar_time) < completed_before}

    ia, ib = idx(a), idx(b)

    def shift(k: str, m: int) -> str:
        from datetime import datetime, timedelta

        return (datetime.strptime(k, "%Y%m%d%H%M") + timedelta(minutes=m)).strftime("%Y%m%d%H%M")

    def score(off: int) -> dict[str, int]:
        eq = diff = 0
        for k, x in ia.items():
            y = ib.get(shift(k, off))
            if y is None:
                continue
            if (x.open, x.high, x.low, x.close) == (y.open, y.high, y.low, y.close):
                eq += 1
            else:
                diff += 1
        return {"ohlc_equal": eq, "ohlc_diff": diff}

    return {
        "bars_a": len(ia), "bars_b": len(ib), "same_time": score(0), "a_plus_1min": score(1), "a_minus_1min": score(-1),
        "volume_note": "거래량은 공급원 정의(통합/KRX, 시간외 포함 여부)가 다를 수 있어 비교에서 제외",
        "completed_before": completed_before,
    }
