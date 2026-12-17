"""0C 측정 실행: 하나의 공통 관측 창(기본 600초) 안에서
순위 폴링·테마 순위 폴링·실시간 수신을 함께 돌리고, 후보별 편입 회차를 종단 추적한다.

시간 기준
- 모든 구간은 단조 시계(ns)로 잰다. 벽시계는 KST 표시용이다.
- 발견 시점(t0) = 후보를 처음 포함한 순위 응답의 수신 시각.
- 원천 발생→발견은 순위 응답에 기준 시각이 없어 '미측정'.
- 실시간 메시지의 도착 시각은 연결 객체가 도착 순간에 찍는다(REST 조회 중 도착분도 실제 시각).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .clock import Clock, ns_to_kst_iso
from .corise import CoRisePolicy, CoRiseResult, MemberObs, evaluate_corise, market_dedup
from .metrics import gaps, summarize
from .providers.base import ProviderError, to_float
from .quality import classify_silence
from .ratelimit import RateBudgetExceeded
from .realtime import RealtimeSession, SubscriptionRecord

FULL_WINDOW_S = 600.0


@dataclass
class RunConfig:
    window_s: float = FULL_WINDOW_S
    rank_interval_s: float = 10.0
    theme_interval_s: float = 30.0
    top_n: int = 3
    themes_per_candidate: int = 1
    exchange: str = "KRX"
    market: str = "000"
    flow: str = "parallel"  # parallel: 발견 즉시 구독 후 테마 확인 / sequential: 테마 확인 후 구독
    segment: str = "adhoc"  # early | regular | adhoc
    rank_targets_s: tuple[float, float] = (5.0, 15.0)
    theme_targets_s: tuple[float, float] = (10.0, 30.0)
    corise: CoRisePolicy = field(default_factory=CoRisePolicy)

    @property
    def mode(self) -> str:
        return "full" if self.window_s >= FULL_WINDOW_S else "short_test"


@dataclass
class Round:
    symbol: str
    round_no: int
    kind: str  # new | reentry
    rank_request_mono: int
    discovered_mono: int
    rank_position: int
    theme_identified_mono: int | None = None
    members_done_mono: int | None = None
    peers_data_mono: int | None = None
    corise_judgeable_mono: int | None = None
    corise: list[CoRiseResult] = field(default_factory=list)
    themes_found: int | None = None
    sub: SubscriptionRecord | None = None
    sub_request_mono: int | None = None
    exited_mono: int | None = None
    exit_reason: str | None = None
    existing_subscription: bool = False
    prev_exit_mono: int | None = None
    cand_rate: float | None = None
    notes: list[str] = field(default_factory=list)

    def _d(self, t: int | None) -> float | None:
        return None if t is None else round((t - self.discovered_mono) / 1e6, 3)

    def to_dict(self, window_end_mono: int, session: RealtimeSession) -> dict[str, Any]:
        s = self.sub
        existing = self.existing_subscription or bool(s and s.already_subscribed)
        ack = s.acked_mono_ns if s else None
        ft = s.first_trade_mono_ns if s else None
        fq = s.first_quote_mono_ns if s else None
        if existing:
            # 발견 전부터 구독 중이던 종목: 첫 수신이 발견보다 앞서므로 발견→첫 수신 시간을 만들지 않는다
            ft = fq = None
            note = "기존 구독 종목: 발견→첫 체결·호가 시간은 산출하지 않음(신규 등록과 분리)"
            if note not in self.notes:
                self.notes.append(note)
        steps = [
            ("rank_request", self.rank_request_mono), ("discovered(rank_response)", self.discovered_mono),
            ("subscribe_request", self.sub_request_mono), ("subscribe_ack", ack),
            ("theme_identified", self.theme_identified_mono), ("members_done", self.members_done_mono),
            ("peers_comparable_data", self.peers_data_mono), ("corise_judgeable", self.corise_judgeable_mono),
            ("first_valid_quote", fq), ("first_valid_trade", ft), ("exited", self.exited_mono),
        ]
        ordered = [{"step": n, "t_from_discovery_ms": self._d(t)} for n, t in sorted(((n, t) for n, t in steps if t is not None), key=lambda x: x[1])]
        all_ready = None
        missing = [n for n, t in (("first_valid_trade", ft), ("first_valid_quote", fq), ("corise_judgeable", self.corise_judgeable_mono)) if t is None]
        if not missing:
            all_ready = self._d(max(ft, fq, self.corise_judgeable_mono))  # type: ignore[type-var]
        end = self.exited_mono or window_end_mono
        no_trade = None
        if ft is None and ack is not None and not existing:
            wait_s = (end - ack) / 1e9
            others = session.stats.last_event_mono_ns
            other_recent = None if others is None else (end - others) / 1e9
            no_trade = {"waited_s": round(wait_s, 3),
                        "classification": classify_silence(wait_s, session.connected or self.exited_mono is not None, other_recent),
                        "note": "무거래 대기는 통신 지연과 구분한다. 체결·전체 시간은 null"}
        return {
            "symbol": self.symbol,
            "round": self.round_no,
            "kind": self.kind,
            "rank_position": self.rank_position,
            "ordered_steps": ordered,
            "source_to_discovery": {"status": "미측정", "reason": "순위 응답에 원천 기준 시각 없음"},
            "discovery_to_subscribe_request_ms": self._d(self.sub_request_mono),
            "subscribe_request_to_ack_ms": None if (ack is None or self.sub_request_mono is None) else round((ack - self.sub_request_mono) / 1e6, 3),
            "subscription_kind": "existing" if existing else ("reentry" if self.kind == "reentry" else "new"),
            "subscription_status": s.status if s else "not_requested",
            "subscription_reason": s.reject_reason if s else None,
            "discovery_to_first_trade_ms": self._d(ft),
            "discovery_to_first_quote_ms": self._d(fq),
            "discovery_to_corise_judgeable_ms": self._d(self.corise_judgeable_mono),
            "all_three_ready_ms": all_ready,
            "all_three_missing": missing,
            "corise": [c.to_dict() for c in self.corise],
            "themes_found": self.themes_found,
            "no_trade": no_trade,
            "exited_ms": self._d(self.exited_mono),
            "exit_reason": self.exit_reason,
            "observation_stopped_after_exit": self.exited_mono is not None,
            "unobserved_gap_since_prev_exit_ms": None if self.prev_exit_mono is None else round((self.discovered_mono - self.prev_exit_mono) / 1e6, 3),
            "gap_note": "이전 회차 이탈~이번 발견 사이에는 구독하지 않아 관측 공백(이전 회차 이벤트는 재사용하지 않음)" if self.prev_exit_mono else None,
            "trades_in_round": s.trades if s else 0,
            "quotes_in_round": s.quotes if s else 0,
            "notes": self.notes,
        }


class PollStats:
    def __init__(self, name: str, clock: Clock, interval_s: float, targets: tuple[float, float], target_status: str) -> None:
        self.name, self.clock, self.interval_s, self.targets, self.target_status = name, clock, interval_s, targets, target_status
        self.requests = 0
        self.successes = 0
        self.failures: Counter[str] = Counter()
        self.success_mono: list[int] = []
        self.first_wall: int | None = None
        self.last_wall: int | None = None
        self.rtts: list[float] = []
        self.content: list[tuple[int, tuple]] = []
        self.overruns = 0

    def ok(self, mono: int, rtt_ms: float | None, content: tuple) -> None:
        self.successes += 1
        self.success_mono.append(mono)
        w = self.clock.wall_ns()
        self.first_wall = self.first_wall or w
        self.last_wall = w
        if rtt_ms is not None:
            self.rtts.append(rtt_ms)
        self.content.append((mono, content))

    def fail(self, reason: str) -> None:
        self.failures[reason[:120]] += 1

    def to_dict(self, start_mono: int, end_mono: int) -> dict[str, Any]:
        changes = [self.content[0][0]] + [t for (t, c), (_, pc) in zip(self.content[1:], self.content[:-1]) if c != pc] if self.content else []
        ch = summarize(gaps(changes), unit="s", reason_if_empty="관찰 창 안에서 내용 변화가 2회 미만")
        bounds = [start_mono] + self.success_mono + [end_mono]
        lo, hi = self.targets
        if self.target_status != "verifiable":
            verdict = f"미확인({self.target_status})"
        elif ch["status"] != "measured":
            verdict = "미확인(값 변화 표본 부족. 변화가 없다는 것만으로 갱신 실패로 보지 않음)"
        elif ch["median"] <= hi:
            verdict = "관측된 값 변경 간격이 목표 이내"
        else:
            verdict = "관측된 값 변경 간격이 목표보다 김(원천 갱신 주기인지 시장 변화 부재인지 구분 불가)"
        return {
            "name": self.name,
            "request_interval_s": self.interval_s,
            "requests": self.requests,
            "successes": self.successes,
            "failures": dict(self.failures),
            "first_success_kst": ns_to_kst_iso(self.first_wall) if self.first_wall else None,
            "last_success_kst": ns_to_kst_iso(self.last_wall) if self.last_wall else None,
            "last_success_from_start_s": round((self.success_mono[-1] - start_mono) / 1e9, 3) if self.success_mono else None,
            "max_gap_between_successes_s": round(max(gaps(bounds)), 3) if len(bounds) > 1 else None,
            "schedule_overruns": self.overruns,
            "rtt_ms": summarize(self.rtts, unit="ms", reason_if_empty="성공 응답 없음"),
            "value_change_interval_s": ch,
            "data_age": {"status": "미측정", "reason": "응답에 원천 기준 시각 필드 없음"},
            "target_s": list(self.targets),
            "verdict": verdict,
        }


class MeasurementRun:
    def __init__(self, rest, session: RealtimeSession, clock: Clock, cfg: RunConfig) -> None:
        self.rest, self.session, self.clock, self.cfg = rest, session, clock, cfg
        self.rounds: list[Round] = []
        self.active: dict[str, Round] = {}
        self.round_counter: Counter[str] = Counter()
        self.rank = PollStats("종목 순위(ka10032 거래대금 상위)", clock, cfg.rank_interval_s, cfg.rank_targets_s, "verifiable")
        # 테마 '순위'의 산식(테마 등락률 계산 방법)은 명세에 없다 → 목표 판정은 미확인으로 둔다
        self.theme = PollStats("테마 순위(ka90001 등락률 상위)", clock, cfg.theme_interval_s, cfg.theme_targets_s, "테마 등락률 산식 미확인")
        self.partial_reasons: list[str] = []
        self.ranking_scope: dict[str, Any] = {}

    # ----- 폴링 -----
    def _poll_rank(self) -> None:
        self.rank.requests += 1
        t_req = self.clock.mono_ns()
        try:
            snap = self.rest.trade_value_ranking(market=self.cfg.market, exchange=self.cfg.exchange, max_pages=1)
        except (ProviderError, RateBudgetExceeded) as e:
            self.rank.fail(getattr(e, "safe_message", str(e)))
            return
        t_resp = self.clock.mono_ns()
        self.rank.ok(t_resp, snap.rtt_ms, tuple((r.symbol, r.trade_value_million_krw, r.rank) for r in snap.rows))
        self.ranking_scope = {"rows": len(snap.rows), "pages": snap.pages, "complete": snap.complete,
                              "note": f"상위 {len(snap.rows)}종목만 관측(연속조회 {snap.pages}페이지). 범위 밖은 사각지대. 독립 기준이 없어 누락률은 산출하지 않음"}
        top = [r.symbol for r in snap.rows[: self.cfg.top_n]]
        pos = {r.symbol: r.rank for r in snap.rows}
        rates = {r.symbol: r.change_rate for r in snap.rows}
        exited = [s for s in self.active if s not in top]
        if exited:
            recs = self.session.unsubscribe(exited, reason="순위 이탈")
            for s in exited:
                rd = self.active.pop(s)
                rd.exited_mono, rd.exit_reason = self.clock.mono_ns(), "순위 이탈(구독 해제, 이후 관측 중단)"
        new = [s for s in top if s not in self.active]
        if not new:
            return
        rounds = []
        for s in new:
            self.round_counter[s] += 1
            n = self.round_counter[s]
            rd = Round(s, n, "new" if n == 1 else "reentry", t_req, t_resp, pos.get(s, 0))
            rd.cand_rate = rates.get(s)
            if n > 1:
                prev = next((r for r in reversed(self.rounds) if r.symbol == s), None)
                rd.prev_exit_mono = prev.exited_mono if prev else None
            self.rounds.append(rd)
            self.active[s] = rd
            rounds.append(rd)
        if self.cfg.flow == "parallel":
            self._subscribe(rounds)
            self._themes(rounds)
        else:
            self._themes(rounds)
            self._subscribe(rounds)

    def _subscribe(self, rounds: list[Round]) -> None:
        t = self.clock.mono_ns()
        for rd in rounds:
            rd.sub_request_mono = t
            prev = self.session.subscribed.get(rd.symbol)
            rd.existing_subscription = bool(prev and prev.status == "ok")
        try:
            recs = self.session.subscribe([rd.symbol for rd in rounds])
        except Exception as e:  # noqa: BLE001 - 연결 문제는 회차 메모로 남기고 계속
            for rd in rounds:
                rd.notes.append(f"구독 요청 실패: {type(e).__name__}")
            return
        by = {r.symbol: r for r in recs}
        for rd in rounds:
            rd.sub = by.get(rd.symbol)

    def _themes(self, rounds: list[Round]) -> None:
        for rd in rounds:
            try:
                themes, _ = self.rest.themes_of_symbol(rd.symbol, exchange=self.cfg.exchange)
            except (ProviderError, RateBudgetExceeded) as e:
                rd.notes.append(f"테마 식별 실패: {getattr(e, 'safe_message', str(e))[:80]}")
                continue
            rd.theme_identified_mono = self.clock.mono_ns()
            rd.themes_found = len(themes)
            if not themes:
                rd.notes.append("소속 테마 없음 → 동반 상승 판단 불가")
                continue
            for th in themes[: self.cfg.themes_per_candidate]:
                try:
                    members, rows, complete = self.rest.theme_members(th.theme_id, exchange=self.cfg.exchange)
                except (ProviderError, RateBudgetExceeded) as e:
                    rd.notes.append(f"테마 구성 조회 실패({th.theme_id}): 누락을 탈퇴로 기록하지 않음")
                    rd.corise.append(evaluate_corise(th.theme_id, rd.symbol, [], [], provider_member_count=th.member_count,
                                                     query_complete=False, policy=self.cfg.corise, ref_mono_ns=self.clock.mono_ns()))
                    continue
                t_m = self.clock.mono_ns()
                rd.members_done_mono = t_m
                obs = [MemberObs(str(r.get("stk_cd")), to_float(r.get("flu_rt")), t_m, exchange=self.cfg.exchange) for r in rows]
                if obs:
                    rd.peers_data_mono = rd.peers_data_mono or t_m
                cand = next((o for o in obs if o.symbol == rd.symbol), None)
                if cand is None and rd.cand_rate is not None:
                    cand = MemberObs(rd.symbol, rd.cand_rate, rd.discovered_mono, exchange=self.cfg.exchange)
                res = evaluate_corise(th.theme_id, rd.symbol, [m.symbol for m in members], obs,
                                      provider_member_count=th.member_count, query_complete=complete, policy=self.cfg.corise,
                                      ref_mono_ns=t_m, candidate_obs=cand, now_wall_ns=self.clock.wall_ns())
                rd.corise.append(res)
                if res.judgeable and rd.corise_judgeable_mono is None:
                    rd.corise_judgeable_mono = self.clock.mono_ns()

    def _poll_theme(self) -> None:
        self.theme.requests += 1
        t0 = self.clock.mono_ns()
        try:
            groups, _ = self.rest.theme_groups(exchange=self.cfg.exchange)
        except (ProviderError, RateBudgetExceeded) as e:
            self.theme.fail(getattr(e, "safe_message", str(e)))
            return
        t1 = self.clock.mono_ns()
        # 연속조회·토큰·재시도를 포함한 왕복 시간(단일 HTTP RTT보다 클 수 있음)
        self.theme.ok(t1, (t1 - t0) / 1e6, tuple((g.theme_id, g.member_count, g.main_symbols) for g in groups))

    # ----- 실행 -----
    def run(self) -> dict[str, Any]:
        c = self.clock
        start = c.mono_ns()
        start_wall = c.wall_ns()
        end = start + int(self.cfg.window_s * 1e9)
        next_rank, next_theme = start, start + int(min(1.0, self.cfg.theme_interval_s / 2) * 1e9)
        rank_ns, theme_ns = int(self.cfg.rank_interval_s * 1e9), int(self.cfg.theme_interval_s * 1e9)
        interrupted = False
        diag = getattr(self.session, "diag", None)
        if diag is not None:
            diag.start(start)
        try:
            while c.mono_ns() < end:
                if self.session.stats.gave_up:
                    self.partial_reasons.append("실시간 재접속 실패로 수신 중단")
                    break
                now = c.mono_ns()
                if now >= next_rank:
                    if diag is None:
                        self._poll_rank()
                    else:
                        p0 = c.mono_ns()
                        self._poll_rank()
                        diag.on_stall("rank_poll", c.mono_ns() - p0)
                    next_rank += rank_ns
                    while next_rank <= c.mono_ns():
                        next_rank += rank_ns
                        self.rank.overruns += 1
                elif now >= next_theme:
                    if diag is None:
                        self._poll_theme()
                    else:
                        p0 = c.mono_ns()
                        self._poll_theme()
                        diag.on_stall("theme_poll", c.mono_ns() - p0)
                    next_theme += theme_ns
                    while next_theme <= c.mono_ns():
                        next_theme += theme_ns
                        self.theme.overruns += 1
                else:
                    self.session.pump_until(min(next_rank, next_theme, end))
        except KeyboardInterrupt:
            interrupted = True
            self.partial_reasons.append("사용자 중단(Ctrl+C)")
        actual_end = c.mono_ns()
        if diag is not None:
            diag.stop(min(actual_end, end))
        actual_s = (actual_end - start) / 1e9
        if actual_s + 1e-6 < self.cfg.window_s and not self.partial_reasons:
            self.partial_reasons.append("관측 창보다 일찍 종료")
        win_end = min(actual_end, end)
        rounds = [r.to_dict(win_end, self.session) for r in self.rounds]
        return {
            "window": {
                "mode": self.cfg.mode,
                "segment": self.cfg.segment,
                "planned_s": self.cfg.window_s,
                "actual_s": round(actual_s, 3),
                "start_kst": ns_to_kst_iso(start_wall),
                "end_kst": ns_to_kst_iso(c.wall_ns()),
                "partial": bool(self.partial_reasons) or interrupted,
                "partial_reasons": self.partial_reasons,
                "note": "순위 폴링·테마 폴링·실시간 수신을 같은 창에서 병행" + ("" if self.cfg.mode == "full" else ". 짧은 시험 모드(600초 측정으로 보고 금지)"),
            },
            "config": {"rank_interval_s": self.cfg.rank_interval_s, "theme_interval_s": self.cfg.theme_interval_s,
                       "top_n": self.cfg.top_n, "exchange": self.cfg.exchange, "market": self.cfg.market, "flow": self.cfg.flow,
                       "corise_policy": self.cfg.corise.to_dict()},
            "ranking_scope": self.ranking_scope,
            "rank_poll": self.rank.to_dict(start, win_end),
            "theme_poll": self.theme.to_dict(start, win_end),
            "rounds": rounds,
            "round_counts": dict(Counter(r["kind"] for r in rounds)),
            "corise_market_dedup": market_dedup([cr for r in self.rounds for cr in r.corise]),
            "end_to_end_summary": {
                k: summarize([r[k] for r in rounds], unit="ms", reason_if_empty="해당 값이 있는 회차 없음")
                for k in ("discovery_to_first_quote_ms", "discovery_to_first_trade_ms", "discovery_to_corise_judgeable_ms", "all_three_ready_ms")
            },
            "missing_rate": {"status": "미측정", "reason": "독립 기준 원천·발행 순번 없음"},
        }
