"""자동 수집 워커(STOCK-07) — STOCK-06 수집 워커(backfill.engine.Worker)를 그대로 쓰고 방식 세 가지만 더한다.

  auto    증분 수집: 실행 직전에 NAS 최종일을 다시 보고 기간을 정한다(최종일 − 중첩 조회 ~ 받을 수 있어야 하는 날).
          받은 뒤 최근 탐색 구간(lookback)의 중간 누락을 찾아(md_gap) 확정·의심 누락을 바로 다시 받는다.
  repair  과거 누락 복구(우선순위 4): 열린 누락만 다시 받는다(확정 3회·의심 1회까지).
  scan    누락 탐색만(외부 호출 0): 관리자 '누락 탐색' 버튼.

공통(재사용): 구간 = NAS 트랜잭션 1개, 저장 뒤 row_hash 검증, OVH bf_task.cursor_from + NAS md_collection 이어받기, NAS 끊김 → NAS 대기,
공급처별 호출 간격·하루 상한, 동시 실행 1개(bf_lock 'md-backfill-worker' — md-backfill worker 와 함께 돌 수 없음).
추가: 과거 일괄 수집 task 가 구간 사이에서 더 급한 자동 수집 task 를 보면 양보(이어받기 위치 유지), 끝난 task 는 자동 수집 상태에 반영.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .. import mdcatalog, mdnas
from ..backfill import store as S
from ..backfill.engine import BASE_MODES, NasDown, Pause, TaskError, Worker
from . import gaps as G
from . import state as A
from .markets import KST, MARKETS, calendar_rows_to_cache
from .planner import period_add, period_start

log = logging.getLogger("stockapp.autocollect")
AUTO_MODES = ("auto", "repair", "scan")
CAL_REFRESH_S = 6 * 3600
REPAIR_MAX_GAPS = 10


class AutoWorker(Worker):
    MODES = BASE_MODES + AUTO_MODES
    # 쉬는 시간(--quiet, 장중 과거 수집 멈춤)은 장기 백필에만 적용 — 매일 자동 수집·누락 복구·탐색은 계속
    QUIET_EXEMPT = AUTO_MODES

    def __init__(self, *a: Any, after_task: Callable[[], Any] | None = None, tick: Callable[[], Any] | None = None, tick_every_s: float = 0,
                 after_idle: Callable[[], Any] | None = None, extra: Callable[[Callable[[Callable[[Any], Any]], Any]], Any] | None = None, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.after_task = after_task
        self.tick_fn = tick
        self.tick_every_s = tick_every_s
        self.after_idle = after_idle          # 대기 작업이 모두 끝난 뒤 한 번(분석 재계산 등, 붙이는 쪽이 정함)
        self.extra = extra                    # 짧은 부가 일(시장 일정 확인). 인자는 NAS 조회를 돌리는 함수
        self._last_extra = 0.0
        self._idle_due, self._idle_retry_at = True, 0.0
        self._last_tick = 0.0
        self._last_cal = 0.0
        self._ctx: tuple[Any, Any, bool] | None = None

    # ------------------------------------------------------------ 반복 고리 확장
    def claim(self) -> dict[str, Any] | None:
        self._housekeeping()
        t = super().claim()
        if t is None and self.after_idle and self._idle_due and self.wall() >= self._idle_retry_at:
            try:
                ok = (self.after_idle() or {}).get("ok")
            except Exception as e:  # noqa: BLE001
                log.warning("수집 뒤 작업 실패: %s", type(e).__name__)
                ok = False
            self._idle_due, self._idle_retry_at = not ok, self.wall() + 1800      # 실패하면 30분 뒤 다시
        return t

    def _housekeeping(self) -> None:
        now = self.wall()
        if self.tick_fn and self.tick_every_s and now - self._last_tick >= self.tick_every_s:
            self._last_tick = now
            try:
                self.tick_fn()          # 일정 주체가 'worker' 로 설정된 때만(기본은 n8n)
            except Exception as e:  # noqa: BLE001
                log.warning("자동 수집 실행 신호 실패: %s", type(e).__name__)
        if now - self._last_cal >= CAL_REFRESH_S and not (self.nas_down_until and now < self.nas_down_until):
            self._last_cal = now
            try:
                self.refresh_calendar()
            except (NasDown, TaskError):
                pass
        if not (self.nas_down_until and now < self.nas_down_until):
            try:
                self._apply_gap_notes()       # 관리자 무시·해제 요청(운영 DB) → NAS md_gap
            except (NasDown, TaskError):
                pass

        if self.extra and now - self._last_extra >= 60:
            self._last_extra = now
            try:
                self.extra(self._nas_call)
            except Exception as e:  # noqa: BLE001 - 시장 일정 확인 실패가 수집을 멈추지 않게
                log.warning("시장 일정 확인 실패: %s", type(e).__name__)

    def run_task(self, t: dict[str, Any]) -> None:
        self._idle_due, self._idle_retry_at = True, 0.0
        super().run_task(t)
        if self.after_task:
            try:
                self.after_task()
            except Exception as e:  # noqa: BLE001
                log.warning("자동 수집 상태 반영 실패: %s", type(e).__name__)

    def _job_kind(self, t: dict[str, Any]) -> str:
        return "auto" if t.get("mode") in AUTO_MODES else super()._job_kind(t)

    def _control(self, t: dict[str, Any]) -> None:
        super()._control(t)
        # 과거 일괄 수집(우선순위 1~3) 도중 더 급한 자동 수집이 대기 중이면 양보 — 지금까지 저장한 구간은 그대로, 다음에 이어받기
        pr = int(t.get("priority") or 3)
        if pr > 0:
            ph = ",".join("?" * len(self.MODES))
            n = self.db.scalar(f"SELECT COUNT(*) FROM bf_task x JOIN bf_job j ON x.job_id=j.id WHERE x.state='queued' AND j.state IN ('queued','running') "
                               f"AND x.priority < ? AND x.mode IN ({ph})", (min(pr, 0), *self.MODES))
            if n:
                raise Pause("queued", "더 급한 자동 수집 작업 먼저(과거 수집은 이어받기 위치 유지)")

    # ------------------------------------------------------------ 방식별 실행
    def _run_collect(self, t: dict[str, Any]) -> None:
        if t["mode"] == "scan":
            self._scan_task(t)
            return
        if t["mode"] == "auto" and not t.get("cursor_from") and not int(t.get("attempts") or 0):
            self._refine(t)
        super()._run_collect(t)

    def _before_yahoo(self, t: dict[str, Any]) -> None:
        if t["mode"] in ("auto", "repair"):
            from .yahoo_daily import collect

            collect(self, t)

    def _dispatch(self, t: dict[str, Any], src: Any, s: Any, vintage: bool, cursor: str | None) -> None:
        self._ctx = (src, s, vintage)
        if t["mode"] == "repair":
            self._complete_task(t, s)
            return
        super()._dispatch(t, src, s, vintage, cursor)

    def _last_date(self, sid: str, pid: str) -> str | None:
        s = mdcatalog.SERIES_BY_ID[sid]
        table, dcol = G.TABLE[s.store_kind]
        v = self._nas_call(lambda nas: nas.query(f"SELECT MAX({dcol}) FROM {table} WHERE series_id=%s AND provider_id=%s", (sid, pid))[0][0])
        return str(mdnas._norm(v))[:10] if v else None

    def _refine(self, t: dict[str, Any]) -> None:
        """실행 직전 기간 재계산: NAS 최종일(마지막 정상 저장) − 중첩 조회 ~ 목표일. 계획 때 본 요약이 낡았어도 미수집분만 받는다."""
        sid, pid = t["series_id"], t["provider_id"]
        s = mdcatalog.SERIES_BY_ID[sid]
        cfg = A.config(self.db, sid, pid)
        last = self._last_date(sid, pid)
        to = date.fromisoformat(t["target_to"])
        ov = int(cfg.get("overlap") or 0)
        if last:
            ld = date.fromisoformat(last)
            frm = ld - timedelta(days=ov) if s.frequency == "D" else period_add(s.frequency if s.frequency in ("W", "Q") else "M",
                                                                                    period_start(s.frequency if s.frequency in ("W", "Q") else "M", ld), -ov)
        else:
            frm = to - timedelta(days=int(cfg.get("initial_days") or 31))
        mx = int(cfg.get("max_catchup_days") or 400)
        if (to - frm).days > mx:
            frm = to - timedelta(days=mx)
        frm = min(frm, to)
        if frm.isoformat() != t["target_from"]:
            S.update_task(self.db, int(t["id"]), target_from=frm.isoformat())
            S.add_event(self.db, t, "plan", detail=f"NAS 최종일 {last or '없음'} 기준 기간 {frm.isoformat()}~{t['target_to']}(중첩 {ov})")
            t["target_from"] = frm.isoformat()

    # ------------------------------------------------------------ 마무리: 누락 탐색·즉시 복구
    def _complete_task(self, t: dict[str, Any], s: Any, *, gaps_range: bool = False) -> None:
        if t.get("mode") not in ("auto", "repair"):
            super()._complete_task(t, s, gaps_range=gaps_range)
            return
        tid = int(t["id"])
        sid, pid = t["series_id"], t["provider_id"]
        cfg = A.config(self.db, sid, pid)
        to = t["target_to"]
        if t["mode"] == "repair":
            a = t["target_from"]
        else:
            a = (date.fromisoformat(to) - timedelta(days=int(cfg.get("lookback_days") or 90))).isoformat()
        now = int(self.wall())
        r1 = self._nas_call(lambda nas: G.scan(nas, sid, pid, a, to, expected_to=to, now=now))
        S.add_event(self.db, t, "gap_scan", n=len(r1["missing"]) + len(r1["suspect"]),
                    detail={"range": [a, to], "missing": r1["missing"][:10], "suspect": r1["suspect"][:10], "holiday_days": r1["holiday_days"],
                            "filled": r1["filled"]})
        repaired = 0
        if cfg.get("auto_repair", True) and self._ctx is not None:
            src, ser, vintage = self._ctx
            todo = self._nas_call(lambda nas: G.open_gaps(nas, sid, pid, a, to, REPAIR_MAX_GAPS))
            tried = []
            for g in todo:
                self._control(t)
                limited = False
                try:
                    res = self._segment(t, src, ser, (g["from"], g["to"]), vintage, None)
                    got = res["n"]
                except Pause:
                    raise
                except TaskError as e:
                    if e.kind != "rate_limited":
                        raise
                    got, limited = 0, True
                tried.append((g, got, limited))
            if tried:
                r2 = self._nas_call(lambda nas: G.scan(nas, sid, pid, a, to, expected_to=to, now=int(self.wall())))
                repaired = r2["filled"]
                still = {(x[0]) for x in r2["missing"]} | {(x[0]) for x in r2["suspect"]}
                for g, got, limited in tried:
                    if g["from"] in still:
                        self._nas_call(lambda nas, g=g, got=got, limited=limited: G.mark_attempt(nas, sid, pid, g, got=got, now=int(self.wall()), limited=limited))
                S.add_event(self.db, t, "gap_repair", n=repaired, detail=f"누락 {len(tried)}개 다시 받음 → 복구 {repaired}개")
        left = self._nas_call(lambda nas: nas.query("SELECT COUNT(*) FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' AND gap_kind='missing' "
                                                    "AND gap_from BETWEEN %s AND %s", (sid, pid, a, to))[0][0])
        state = "done" if not left else "partial"
        S.update_task(self.db, tid, state=state, gaps_open=int(left or 0), finished_at=int(self.wall()), error_kind=None)
        S.add_event(self.db, t, "done", n=int(left or 0), detail=f"완료 — 최근 누락 {left}개 남음" if left else "완료")
        self._finish_run(t, "done")
        self.snapshot_link(sid, pid, s.store_kind)
        self._gaps_snapshot(sid, pid)

    def _scan_task(self, t: dict[str, Any]) -> None:
        """누락 탐색만(외부 호출 없음)."""
        tid = int(t["id"])
        sid, pid = t["series_id"], t["provider_id"]
        S.update_task(self.db, tid, state="running", attempts=int(t.get("attempts") or 0) + 1)
        r = self._nas_call(lambda nas: G.scan(nas, sid, pid, t["target_from"], t["target_to"], now=int(self.wall())))
        n = len(r["missing"]) + len(r["suspect"])
        S.add_event(self.db, t, "gap_scan", n=n, detail={"range": [t["target_from"], t["target_to"]], "missing": r["missing"][:10],
                                                         "suspect": r["suspect"][:10], "holiday_days": r["holiday_days"], "filled": r["filled"],
                                                         "note": r.get("note")})
        S.update_task(self.db, tid, state="done", gaps_open=len(r["missing"]), finished_at=int(self.wall()), last_ok_at=int(self.wall()))
        self._gaps_snapshot(sid, pid)

    # ------------------------------------------------------------ 요약을 OVH meta 로(화면은 NAS 에 연결하지 않음)
    def _gaps_snapshot(self, sid: str, pid: str) -> None:
        try:
            summ = self._nas_call(lambda nas: G.link_summary(nas, sid, pid))
        except (NasDown, TaskError):
            return
        cache = A.gaps_cache(self.db)
        links = cache.setdefault("links", {})
        links[f"{sid}|{pid}"] = summ
        cache["counts"] = G.totals(links)
        cache["at"] = int(self.wall())
        S.save_meta(self.db, A.META_GAPS, cache)

    def refresh_calendar(self, *, back_days: int = 120, ahead_days: int = 40) -> dict[str, Any]:
        """NAS md_market_calendar 의 최근 구간만 OVH meta 로(시장 수 × 160일 이하)."""
        today = datetime.fromtimestamp(self.wall(), KST).date()
        a, b = (today - timedelta(days=back_days)).isoformat(), (today + timedelta(days=ahead_days)).isoformat()
        ids = [m.id for m in MARKETS]
        ph = ", ".join(["%s"] * len(ids))
        rows = self._nas_call(lambda nas: nas.query(f"SELECT market_id, trade_date, is_open, close_local, early_close, verify_status FROM md_market_calendar "
                                                    f"WHERE market_id IN ({ph}) AND trade_date BETWEEN %s AND %s", (*ids, a, b)))
        data = calendar_rows_to_cache(rows)
        S.save_meta(self.db, A.META_CALENDAR, {"markets": data, "at": int(self.wall()), "range": [a, b]})
        return {"markets": {k: len(v) for k, v in data.items()}, "range": [a, b]}

    def _apply_gap_notes(self) -> int:
        notes = A.gap_notes(self.db, pending_only=True)
        if not notes:
            return 0
        done = self._nas_call(lambda nas: G.apply_notes(nas, notes, int(self.wall())))
        for i in done:
            self.db.execute("UPDATE ac_gap_note SET applied_at=? WHERE id=?", (int(self.wall()), i))
        for k in {(n["series_id"], n["provider_id"]) for n in notes}:
            self._gaps_snapshot(*k)
        return len(done)


_ = time
