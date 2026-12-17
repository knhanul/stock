"""0C 측정 흐름.

발견(거래대금 순위) → 테마 확인 → 테마 구성·동반 상승 확인 → 구독 요청 → 승인 → 첫 체결·호가.
각 단계 시각은 단조 시계로 잰다. 공급원 시각은 초 단위이므로 밀리초 정확도를 주장하지 않는다.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .clock import Clock, ns_to_kst_iso
from .metrics import gaps, summarize
from .models import MarketEvent
from .realtime import RealtimeSession


def _ms(a: int | None, b: int | None) -> float | None:
    return None if a is None or b is None else round((b - a) / 1e6, 3)


def run_discovery(rest, session: RealtimeSession, clock: Clock, *, top_n: int = 3, themes_per_candidate: int = 1,
                  observe_s: float = 30.0, exchange: str = "KRX", ranking_pages: int = 1) -> dict[str, Any]:
    t0 = clock.mono_ns()
    started_wall = clock.wall_ns()
    snap = rest.trade_value_ranking(exchange=exchange, max_pages=ranking_pages)
    t_rank = clock.mono_ns()
    candidates = [r.symbol for r in snap.rows[:top_n]]
    already = {s for s in candidates if s in session.subscribed and session.subscribed[s].status == "ok"}

    per: dict[str, dict[str, Any]] = {}
    membership: dict[str, set[str]] = defaultdict(set)
    for sym in candidates:
        a = clock.mono_ns()
        themes, themes_complete = rest.themes_of_symbol(sym, exchange=exchange)
        b = clock.mono_ns()
        theme_info = []
        for th in themes[:themes_per_candidate]:
            m0 = clock.mono_ns()
            members, rows, complete = rest.theme_members(th.theme_id, exchange=exchange)
            m1 = clock.mono_ns()
            rising = sum(1 for r in rows if (r.get("flu_rt") or "").startswith("+") and r.get("flu_rt") not in ("+0.00",))
            for m in members:
                membership[m.symbol].add(th.theme_id)
            theme_info.append({
                "theme_id": th.theme_id,
                "observed_members": len(members),
                "provider_member_count": th.member_count,
                "query_complete": complete,
                "rising_observed": rising,
                "members_query_ms": _ms(m0, m1),
                "composition_version": members[0].composition_version if members else None,
                "note": None if complete else "부분 조회: 누락 종목을 테마 탈퇴로 처리하지 않음",
            })
        per[sym] = {
            "symbol": sym,
            "theme_lookup_ms": _ms(a, b),
            "themes_found": len(themes),
            "themes_query_complete": themes_complete,
            "themes": theme_info,
        }
    t_sub_req = clock.mono_ns()
    subs = session.subscribe(candidates)
    t_sub_done = clock.mono_ns()
    session.run(observe_s)

    for r in subs:
        d = per.setdefault(r.symbol, {"symbol": r.symbol})
        d["subscription"] = r.to_dict()
        # 최초 구독 기록 기준(재접속 후 재구독 기록과 섞지 않는다). 기존 구독이면 세션의 기록을 쓴다.
        live_rec = session.subscribed.get(r.symbol, r) if r.already_subscribed else r
        d["subscription"]["ack_to_first_trade_ms"] = _ms(live_rec.acked_mono_ns, live_rec.first_trade_mono_ns)
        d["subscription"]["ack_to_first_quote_ms"] = _ms(live_rec.acked_mono_ns, live_rec.first_quote_mono_ns)
        d["discovery_to_first_trade_ms"] = _ms(t0, live_rec.first_trade_mono_ns)
        d["discovery_to_first_quote_ms"] = _ms(t0, live_rec.first_quote_mono_ns)
        if live_rec.first_trade_mono_ns is None:
            d["first_trade_note"] = "관찰 시간 안에 유효 체결 없음(무거래 또는 미수신). 0으로 기록하지 않음"

    overlap = {s: sorted(t) for s, t in membership.items() if len(t) > 1}
    return {
        "started_kst": ns_to_kst_iso(started_wall),
        "exchange": exchange,
        "ranking": {
            "rows_received": len(snap.rows),
            "pages": snap.pages,
            "complete": snap.complete,
            "rtt_ms": snap.rtt_ms,
            "query_ms": _ms(t0, t_rank),
            "scope_note": f"거래대금 상위 {len(snap.rows)}종목까지만 관측(연속조회 {snap.pages}페이지). 그 밖의 종목은 사각지대",
        },
        "candidates": candidates,
        "already_subscribed": sorted(already),
        "steps_ms": {
            "ranking": _ms(t0, t_rank),
            "themes_and_members": _ms(t_rank, t_sub_req),
            "subscribe_request_to_all_acks": _ms(t_sub_req, t_sub_done),
        },
        "per_candidate": per,
        "multi_theme_symbols": overlap,
        "multi_theme_note": "여러 테마 소속 종목은 시장 합계에 한 번만 반영해야 함(1차 이후 집계 규칙)",
        "observe_s": observe_s,
    }


def poll_ranking(rest, clock: Clock, *, interval_s: float, duration_s: float, top_n: int = 20, exchange: str = "KRX",
                 target_s: tuple[float, float] = (5.0, 15.0)) -> dict[str, Any]:
    """목표 주기로 순위를 조회하고, '요청 주기'와 '값이 실제로 바뀐 주기'를 분리해 기록한다."""
    end = clock.mono_ns() + int(duration_s * 1e9)
    polls: list[tuple[int, tuple]] = []
    rtts: list[float] = []
    entered: Counter[str] = Counter()
    exited: Counter[str] = Counter()
    prev_top: list[str] | None = None
    while clock.mono_ns() < end:
        t_req = clock.mono_ns()
        snap = rest.trade_value_ranking(exchange=exchange)
        if snap.rtt_ms is not None:
            rtts.append(snap.rtt_ms)
        content = tuple((r.symbol, r.trade_value_million_krw, r.rank) for r in snap.rows)
        polls.append((clock.mono_ns(), content))
        top = [r.symbol for r in snap.rows[:top_n]]
        if prev_top is not None:
            for s in set(top) - set(prev_top):
                entered[s] += 1
            for s in set(prev_top) - set(top):
                exited[s] += 1
        prev_top = top
        nxt = t_req + int(interval_s * 1e9)
        clock.sleep(max(0.0, (nxt - clock.mono_ns()) / 1e9))
    change_times = [polls[0][0]] + [t for (t, c), (_, pc) in zip(polls[1:], polls[:-1]) if c != pc] if polls else []
    change_intervals = gaps(change_times)
    ch = summarize(change_intervals, unit="s", reason_if_empty="관찰 시간 동안 순위 내용 변화가 2회 미만")
    lo, hi = target_s
    if ch["status"] != "measured":
        verdict = "미확인"
    elif ch["median"] <= hi:
        verdict = "목표 범위 충족(값 변경 주기 기준)"
    else:
        verdict = "미달(요청은 목표 주기로 했으나 값 변경이 더 느림)"
    return {
        "request_interval_s": interval_s,
        "polls": len(polls),
        "rtt_ms": summarize(rtts, unit="ms", reason_if_empty="응답 없음"),
        "value_change_interval_s": ch,
        "data_age": {"status": "미측정", "reason": "ka10032 응답에 공급원 기준 시각 필드가 없음"},
        "target_s": list(target_s),
        "verdict": verdict,
        "top_n": top_n,
        "entered_top_n": dict(entered),
        "exited_top_n": dict(exited),
        "blind_spot_note": f"폴링 간격 {interval_s}s 동안 진입 후 이탈한 종목은 관측되지 않는다. 상위 {top_n} 밖은 관측 범위 밖",
    }


def summarize_session(session: RealtimeSession) -> dict[str, Any]:
    evs = session.events
    flags = Counter(f for e in evs for f in e.flags)
    by_symbol: dict[str, list[int]] = defaultdict(list)
    proc = []
    for e in evs:
        if "stale" not in e.flags:
            by_symbol[(e.symbol, e.event_type)].append(e.recv_mono_ns)
        if e.processed_mono_ns is not None:
            proc.append((e.processed_mono_ns - e.recv_mono_ns) / 1e6)
    all_gaps = [g for v in by_symbol.values() for g in gaps(v)]
    max_gap = {f"{k[0]}:{k[1]}": round(max(gaps(v)), 3) for k, v in by_symbol.items() if len(v) > 1}
    return {
        "messages": session.stats.messages,
        "pings": session.stats.pings,
        "events": len(evs),
        "events_by_type": dict(Counter(e.event_type for e in evs)),
        "invalid_events": session.stats.invalid_events,
        "flags": dict(flags),
        "kept_same_as_previous": flags.get("same_as_previous", 0),
        "kept_out_of_order": flags.get("out_of_order", 0),
        "inter_arrival_s": summarize(all_gaps, unit="s", reason_if_empty="종목별 유효 이벤트가 2건 미만"),
        "max_gap_by_symbol_s": max_gap,
        "data_age_s": summarize(session.quality.data_ages_s, unit="s",
                                reason_if_empty="공급원 시각이 있는 유효 이벤트 없음") | {
            "precision_note": "공급원 시각이 HHmmss(초 단위)라 나이는 ±1초 오차. 밀리초 정확도 아님"},
        "processing_ms": summarize(proc, unit="ms", reason_if_empty="처리 이벤트 없음"),
        "reconnects": [r.to_dict() for r in session.stats.reconnects],
        "gave_up": session.stats.gave_up,
        "subscriptions": {s: r.to_dict() for s, r in session.subscribed.items()},
    }


def compare_providers(a: list[MarketEvent], b: list[MarketEvent]) -> dict[str, Any]:
    """같은 종목·같은 공급원 시각·가격·수량 체결을 짝지어 수신 시각 차(a-b)를 잰다.

    발행 순번이 없으므로 같은 키가 여러 건이면 순서대로 짝짓는다. 짝이 안 맞은 건수는 누락률로 해석하지 않는다.
    """
    def key(e: MarketEvent):
        return (e.symbol, e.source_time, e.price, abs(e.qty or 0))

    qa: dict[Any, list[MarketEvent]] = defaultdict(list)
    for e in a:
        if e.event_type == "trade" and "stale" not in e.flags:
            qa[key(e)].append(e)
    diffs = []
    matched = 0
    unmatched_b = 0
    for e in b:
        if e.event_type != "trade" or "stale" in e.flags:
            continue
        lst = qa.get(key(e))
        if lst:
            x = lst.pop(0)
            matched += 1
            diffs.append((x.recv_wall_ns - e.recv_wall_ns) / 1e6)
        else:
            unmatched_b += 1
    unmatched_a = sum(len(v) for v in qa.values())
    return {
        "matched": matched,
        "unmatched_a": unmatched_a,
        "unmatched_b": unmatched_b,
        "recv_diff_ms_a_minus_b": summarize(diffs, unit="ms", reason_if_empty="짝지어진 체결 없음"),
        "note": "벽시계 기준 비교(같은 호스트). 짝이 없는 건은 필드 정의 차이·구독 시점 차이일 수 있어 누락률로 보지 않음",
    }
