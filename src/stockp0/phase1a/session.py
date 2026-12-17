"""1A 진입점: 합성 시장(SyntheticMarket)만 만들어 수집·저장·복구를 검증한다.

외부에서 공급원·세션·이벤트 목록을 넘겨받는 경로가 없다. 시나리오 이름만 받고 모든 객체를 여기서 만든다.
실제 인증정보를 읽지 않으며 네트워크를 쓰지 않는다.
"""

from __future__ import annotations

import dataclasses
import json
import os
import time
from datetime import datetime
from typing import Any, Callable

from ..clock import KST
from ..measurement import MeasurementRun, RunConfig
from ..models import MarketEvent
from ..pipeline import summarize_session
from ..runner import SYNTHETIC_SCENARIOS, build_synthetic
from ..synthetic import SyntheticKiwoomWs
from .ingest import Ingest, IngestConfig
from .model import ORIGIN, normalize, utc_to_kst_iso
from .store import OriginRejected, SqliteStore, check_db_path
from .verify import verify_run

DEFAULT_BASE = os.path.join("runs", "phase1a", "synthetic")


class SimulatedCrash(Exception):
    """강제 종료 시험: 프로세스가 죽은 것처럼 정리 없이 멈춘다."""


class _RestRecorder:
    """MeasurementRun이 쓰는 REST 객체를 감싸 순위 스냅샷과 테마 구성 버전을 저장한다(동작은 그대로 위임)."""

    def __init__(self, rest, store: SqliteStore, run_id: str, clock) -> None:
        self._rest, self._store, self._run_id, self._clock = rest, store, run_id, clock
        self._member_count: dict[str, int | None] = {}
        self.snapshots = 0
        self.theme_versions_new = 0
        self.theme_queries = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._rest, name)

    def trade_value_ranking(self, **kw):
        snap = self._rest.trade_value_ranking(**kw)
        now = self._clock.wall_ns()
        self._store.add_ranking_snapshot(
            self._run_id, exchange=snap.exchange, market=snap.market, observed_utc_ns=snap.recv_wall_ns, first_available_utc_ns=now,
            pages=snap.pages, complete=snap.complete,
            rows=[(r.rank, r.symbol, r.trade_value_million_krw, r.change_rate) for r in snap.rows])
        self.snapshots += 1
        return snap

    def themes_of_symbol(self, symbol: str, **kw):
        groups, complete = self._rest.themes_of_symbol(symbol, **kw)
        for g in groups:
            self._member_count[g.theme_id] = g.member_count
        return groups, complete

    def theme_members(self, theme_id: str, **kw):
        members, rows, complete = self._rest.theme_members(theme_id, **kw)
        now = self._clock.wall_ns()
        syms = [m.symbol for m in members]
        h = members[0].composition_version if members else "empty"
        import hashlib

        full_hash = hashlib.sha256(json.dumps({"members": sorted(set(syms)), "complete": complete}).encode()).hexdigest()
        _, new = self._store.add_theme_version(
            self._run_id, theme_id, members=syms, composition_hash=full_hash, observed_utc_ns=now, first_available_utc_ns=now,
            provider_member_count=self._member_count.get(theme_id), query_complete=complete, provider_basis_date=None)
        self.theme_queries += 1
        self.theme_versions_new += int(new)
        _ = h
        return members, rows, complete


class _Collector:
    """RealtimeSession.on_event 연결점: 정규화·회차 귀속 후 큐에 넣는다."""

    def __init__(self, ingest: Ingest, run_id: str, epoch: int, session, clock, market: str,
                 sync_lookup_s: float = 0.0, crash_after: int | None = None, pace: bool = False) -> None:
        self.pace = pace
        self._pace0: tuple[int, int] | None = None
        self.ingest, self.run_id, self.epoch, self.session, self.clock, self.market = ingest, run_id, epoch, session, clock, market
        self.mr: MeasurementRun | None = None
        self.sync_lookup_s = sync_lookup_s
        self.crash_after = crash_after
        self.rounds: dict[str, dict[str, Any]] = {}
        self.offset = clock.wall_ns() - clock.mono_ns()
        self.unattributed = 0

    def wall(self, mono: int | None) -> int | None:
        return None if mono is None else mono + self.offset

    def _round_for(self, ev: MarketEvent) -> str | None:
        rec = self.session.subscribed.get(ev.symbol)
        rd = self.mr.active.get(ev.symbol) if self.mr else None
        if rec is None or rd is None or rec.acked_mono_ns is None or ev.recv_mono_ns < rec.acked_mono_ns \
                or rec.requested_mono_ns < rd.rank_request_mono:
            self.unattributed += 1
            return None
        rid = f"{ev.symbol}#{rd.round_no}"
        if rid not in self.rounds:
            self.rounds[rid] = {"run_id": self.run_id, "round_id": rid, "symbol": ev.symbol, "round_no": rd.round_no,
                                "kind": rd.kind, "discovered_utc_ns": self.wall(rd.discovered_mono),
                                "ack_utc_ns": self.wall(rec.acked_mono_ns), "removed_utc_ns": None, "status": rec.status, "reason": None}
        return rid

    def rounds_for(self, batch) -> list[dict[str, Any]]:
        ids = {e.round_id for e in batch if e.round_id}
        return [self.rounds[i] for i in ids]

    def __call__(self, ev: MarketEvent) -> None:
        if self.pace:  # 실시간 속도 재현: 가상 수신 시각만큼 실제로 기다린 뒤 처리
            if self._pace0 is None:
                self._pace0 = (time.perf_counter_ns(), ev.recv_mono_ns)
            ahead = (ev.recv_mono_ns - self._pace0[1]) - (time.perf_counter_ns() - self._pace0[0])
            if ahead > 0:
                time.sleep(ahead / 1e9)
        t_in = time.perf_counter_ns()
        if self.crash_after is not None and self.ingest.stats.received >= self.crash_after:
            raise SimulatedCrash("주입: 강제 종료")
        if self.sync_lookup_s:
            time.sleep(self.sync_lookup_s)  # 수신 경로의 동기 조회를 흉내 냄(병목 구분 시험)
        se = normalize(ev, origin=ORIGIN, epoch=self.epoch, market=self.market, round_id=self._round_for(ev))
        se.t_in = t_in
        self.ingest.put(se)


def _new_run_id(scenario: str) -> str:
    return datetime.now(tz=KST).strftime("%Y%m%dT%H%M%S") + f"_{scenario}_{os.getpid() % 10000:04d}{time.perf_counter_ns() % 1000:03d}"


def run_session(scenario: str = "baseline", *, base: str = DEFAULT_BASE, window_s: float = 600.0, top_n: int = 3,
                seed: int = 7, rate_multiplier: float = 1.0, ingest_cfg: IngestConfig | None = None,
                faults=None, sync_lookup_s: float = 0.0, crash_after: int | None = None, abort_at_end: bool = False,
                resume_run_id: str | None = None, db_name: str = "store.db", pace: bool = False,
                ranking_script: list[list[str]] | None = None, store=None, scenario_obj=None) -> dict[str, Any]:
    """합성 세션 1회를 수집·저장하고 재독출로 대조한다. 결과 요약(dict)을 반환하고 report.json에도 쓴다."""
    if scenario not in SYNTHETIC_SCENARIOS:
        raise OriginRejected(f"알 수 없는 합성 시나리오: {scenario!r}")
    sc = dataclasses.replace(scenario_obj or SYNTHETIC_SCENARIOS[scenario], rate_multiplier=rate_multiplier)
    if ranking_script is not None:
        sc = dataclasses.replace(sc, ranking_script=ranking_script)
    clock, market, rest, session, server = build_synthetic(sc, seed=seed)
    if not isinstance(server, SyntheticKiwoomWs):  # 방어: 합성 서버가 아니면 진행하지 않음
        raise OriginRejected("합성 서버가 아님")

    db_path = check_db_path(os.path.join(base, db_name))
    own_store = store is None  # (1B) 외부 저장소(PostgreSQL 등)를 받으면 닫지 않는다
    if own_store:
        store = SqliteStore(db_path, faults=faults)
    else:
        db_path = f"{getattr(store, 'dialect', 'external')}:{getattr(store, 'path', 'stock1a')}"
    run_id = resume_run_id or _new_run_id(scenario)
    cfg = RunConfig(window_s=window_s, top_n=top_n)
    resumed_info = None
    if resume_run_id:
        resumed_info = _mark_abnormal_previous(store, run_id, clock.wall_ns())
    else:
        store.create_run(run_id, origin=ORIGIN, provider="kiwoom(synthetic)", scenario=scenario, seed=seed,
                         config={"window_s": window_s, "top_n": top_n, "rate_multiplier": rate_multiplier,
                                 "ingest": dataclasses.asdict(ingest_cfg or IngestConfig())}, started_utc_ns=clock.wall_ns())
    epoch = store.start_epoch(run_id, clock.wall_ns())
    ingest = Ingest(store, run_id, ingest_cfg, now_utc_ns=clock.wall_ns)
    col = _Collector(ingest, run_id, epoch, session, clock, cfg.market, sync_lookup_s, crash_after, pace)
    ingest.rounds_for = col.rounds_for
    session.on_event = col
    rrest = _RestRecorder(rest, store, run_id, clock)
    mr = MeasurementRun(rrest, session, clock, cfg)
    col.mr = mr

    crashed = False
    t0 = time.perf_counter_ns()
    measurement: dict[str, Any] = {}
    try:
        session.open()
        measurement = mr.run()
    except SimulatedCrash:
        crashed = True
    t_collect = (time.perf_counter_ns() - t0) / 1e9

    if crashed:
        # 프로세스가 죽은 상황: 큐에 남은 것은 사라지고, 실행 상태도 갱신하지 못한다
        ingest.close(abort=True)
        if own_store:
            store.close()
        return {"run_id": run_id, "epoch": epoch, "crashed": True, "db_path": db_path,
                "received_before_crash": ingest.stats.received}

    try:
        session.close()
    except Exception:  # noqa: BLE001
        pass
    closing = ingest.close(abort=abort_at_end)
    end_wall = clock.wall_ns()

    # 회차 최종 정보와 공백 기록
    _finalize_rounds(store, run_id, col, mr, end_wall)
    gaps = _record_gaps(store, run_id, col, mr, session, ingest)
    store.end_epoch(run_id, epoch, end_wall, "정상 종료" if closing["drained"] and not abort_at_end else "종료(미처리 있음)")

    ver = verify_run(store, run_id, epoch=epoch, expected_digest=ingest.input_digest(), expected_count=ingest.stats.enqueued)
    ing = ingest.report()
    storage_ok = ver["match"] and ing["counts"]["lost_total"] == 0 and ing["counts"]["conflicts"] == 0 and closing["drained"]
    reasons = []
    if not storage_ok:
        reasons.append("저장 무손실을 확인하지 못함(미저장 범위·충돌·대조 불일치 참조)")
    if resumed_info:
        reasons.append("이전 회차 비정상 종료: 마지막 저장 위치 이후 수신분은 미상")
    conn_gaps = [g for g in gaps if g["kind"] == "connection"]
    if conn_gaps:
        reasons.append(f"수신 공백 {len(conn_gaps)}건(끊긴 동안 시장 이벤트 수는 미상)")
    status = "completed" if storage_ok and not resumed_info else "incomplete"
    store.finish_run(run_id, status, "; ".join(reasons) or None, end_wall)

    out = {
        "run_id": run_id, "origin": ORIGIN, "scenario": scenario, "seed": seed, "rate_multiplier": rate_multiplier, "paced_real_time": pace,
        "epoch": epoch, "db_path": db_path, "status": status, "status_reasons": reasons,
        "virtual": {"window_s": window_s, "start_kst": measurement.get("window", {}).get("start_kst"),
                    "end_kst": utc_to_kst_iso(end_wall),
                    "note": "가상 시계 기준 시간. 실제 경과시간이 아니다"},
        "real": {"collect_s": round(t_collect, 3), "note": "실제 실행시간(이 컴퓨터). 가상 600초를 실제 600초 부하로 해석하지 않음"},
        "rank_polls": measurement.get("rank_poll", {}).get("successes"),
        "theme_polls": measurement.get("theme_poll", {}).get("successes"),
        "ranking_snapshots": rrest.snapshots, "theme_member_queries": rrest.theme_queries,
        "theme_versions_new": rrest.theme_versions_new,
        "round_counts": measurement.get("round_counts"),
        "session": {k: v for k, v in summarize_session(session).items()
                    if k in ("events", "events_by_type", "invalid_events", "unattributed_events", "flags", "gave_up")},
        "unattributed_stored": col.unattributed,
        "ingest": ing, "closing": closing, "verify": ver, "gaps": gaps, "resumed_from_abnormal_end": resumed_info,
    }
    if own_store:
        store.close()
    rdir = os.path.join(os.path.abspath(base), run_id)
    os.makedirs(rdir, exist_ok=True)
    with open(os.path.join(rdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    out["report_path"] = os.path.join(rdir, "report.json")
    return out


def _finalize_rounds(store: SqliteStore, run_id: str, col: _Collector, mr: MeasurementRun, end_wall: int) -> None:
    rows = []
    for rd in mr.rounds:
        rid = f"{rd.symbol}#{rd.round_no}"
        s = rd.sub
        kind = "existing" if rd.existing_subscription else rd.kind
        rows.append({"run_id": run_id, "round_id": rid, "symbol": rd.symbol, "round_no": rd.round_no, "kind": kind,
                     "discovered_utc_ns": col.wall(rd.discovered_mono), "ack_utc_ns": col.wall(s.acked_mono_ns) if s else None,
                     "removed_utc_ns": col.wall(rd.exited_mono), "status": s.status if s else "not_requested",
                     "reason": rd.exit_reason or (s.reject_reason if s else None)})
    store.upsert_rounds(rows)


def _record_gaps(store: SqliteStore, run_id: str, col: _Collector, mr: MeasurementRun, session, ingest: Ingest) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(kind: str, **kw: Any) -> None:
        store.add_gap(run_id, kind, **kw)
        out.append({"kind": kind, **{k: v for k, v in kw.items() if v is not None}})

    for r in session.stats.reconnects:
        add("connection", start_utc_ns=col.wall(r.disconnected_mono_ns), end_utc_ns=col.wall(r.first_valid_data_mono_ns),
            reconnected_utc_ns=col.wall(r.reconnected_mono_ns), resubscribed_utc_ns=col.wall(r.resubscribed_mono_ns),
            first_valid_utc_ns=col.wall(r.first_valid_data_mono_ns), market_events_missed=None, recovered=False,
            note=("복귀" if r.first_valid_data_mono_ns else "복귀 못 함") + ". 끊긴 동안 시장 이벤트 수 미상, 틱·호가 복구 없음")
    by_sym: dict[str, list] = {}
    for rd in mr.rounds:
        by_sym.setdefault(rd.symbol, []).append(rd)
    for sym, rds in by_sym.items():
        for a, b in zip(rds, rds[1:] + [None]):
            if a.exited_mono is None:
                continue
            add("unsubscribed", symbol=sym, start_utc_ns=col.wall(a.exited_mono), end_utc_ns=col.wall(b.discovered_mono) if b else None,
                market_events_missed=None, recovered=False,
                note="순위 이탈로 구독 해제. " + ("재진입 전까지 관측 없음" if b else "이후 관측 없음"))
    for lr in ingest.stats.lost:
        add(lr.kind, start_utc_ns=lr.first_recv_utc_ns, end_utc_ns=lr.last_recv_utc_ns, first_lost_event_id=lr.first_event_id,
            last_lost_event_id=lr.last_event_id, lost_event_count=lr.count, recovered=False, note=lr.reason)
    return out


def _mark_abnormal_previous(store: SqliteStore, run_id: str, now_utc_ns: int) -> dict[str, Any] | None:
    """재시작 시: 끝나지 않은 이전 epoch를 비정상 종료로 표시. 마지막 저장 위치 이후는 미상."""
    if store.run_origin(run_id) != ORIGIN:
        raise OriginRejected("재개할 합성 실행이 없음")
    open_eps = [e for e in store.rows("run_epochs", run_id, "epoch") if e["ended_utc_ns"] is None]
    cp = store.checkpoint(run_id)
    info = None
    for e in open_eps:
        store.end_epoch(run_id, e["epoch"], now_utc_ns, "비정상 종료(재시작 시 확인)")
        info = {"epoch": e["epoch"], "checkpoint": cp}
        store.add_gap(run_id, "abnormal_end", start_utc_ns=cp["committed_utc_ns"] if cp else e["started_utc_ns"],
                      first_lost_event_id=None, lost_event_count=None, market_events_missed=None, recovered=False,
                      note=f"epoch {e['epoch']} 비정상 종료. 마지막 저장 위치 {cp['last_event_id'] if cp else '없음'} 이후 수신분 수는 미상")
    return info
