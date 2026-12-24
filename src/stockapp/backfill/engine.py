"""과거 데이터 수집 워커(STOCK-06 6·7·8·12절). 웹 서버와 다른 프로세스(`stockapp md-backfill worker`)에서 돈다.

한 task(공급처 연결 1개)를 최근 → 과거 방향의 구간으로 나눠, 구간마다
  1 데이터 수신(기존 ProviderAdapter, 허용 목록 전송 계층) → 2 품질 검증 → 3 표준화 → 4 NAS 트랜잭션 저장(mdnas.upsert_*, 1MiB 묶음)
  → 5 저장 결과 검증(키·row_hash 다시 읽기) → 6 완료 구간 기록(OVH bf_task.cursor_from + NAS md_collection.cursor_pos) → 7 다음 구간
NAS 가 끊기면 task 를 'NAS 연결 대기'로 두고(마지막 성공 구간 유지, 받은 값은 버림 — OVH 에 쌓지 않음) 재연결 뒤 이어받는다.
동시 실행 1개(bf_lock), 공급처별 호출 간격·하루 상한, 장중 쉬는 시간(설정)으로 기존 토스 백필·실시간 수집에 영향을 줄인다.
같은 구간을 다시 받아도 NAS 는 같은 값이면 쓰지 않고(중복 0), 바뀐 값은 md_value_revision 에 이전 값을 남긴다.
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from stockp0.secrets import REDACTOR

from .. import mdcatalog, mdnas
from ..extract import allowlist as AL
from ..extract.adapters import ADAPTERS, FRED_BASE, Ctx, FredAdapter, _fred_err
from ..extract.model import ExtractError, Fetch, iso_day, num
from ..extract.sources import Source, registered
from . import plan as P
from . import store as S
from .standardize import clean, expected_hash, key_of, response_sig, to_md

log = logging.getLogger("stockapp.backfill")
KST = ZoneInfo("Asia/Seoul")
JOB_KIND = "backfill"
GAP_MIN_UNKNOWN_DAYS = 3   # 달력 없는 시장의 평일 빈 날이 이보다 짧으면 휴장일 가능성이 커서 기록하지 않음
NAS_ERR = ("connect", "disconnected", "timeout", "auth", "cooldown", "not_configured")
BASE_MODES = ("full", "missing_only", "gaps", "recollect")   # 이 워커가 처리하는 task 방식(확장 워커는 MODES 를 늘린다)
RETRY_AFTER_MAX_S = 600


class NasDown(Exception):
    def __init__(self, kind: str, msg: str) -> None:
        super().__init__(msg)
        self.kind = kind


class Pause(Exception):
    """관리자 일시정지·중지·쉬는 시간·하루 상한 — task 를 오류로 만들지 않고 멈춤."""

    def __init__(self, state: str, why: str) -> None:
        super().__init__(why)
        self.state = state


class TaskError(Exception):
    def __init__(self, kind: str, msg: str, *, retryable: bool = True) -> None:
        super().__init__(msg)
        self.kind = kind
        self.retryable = retryable


def sources_by_link() -> dict[tuple[str, str], Source]:
    out: dict[tuple[str, str], Source] = {}
    for s in registered():
        out.setdefault((s.series_id, s.provider_id), s)
    return out


def in_quiet(spec: str, now: datetime) -> bool:
    """'HH:MM-HH:MM'(한국 시각, 평일만). 빈 값이면 쉬는 시간 없음."""
    if not spec:
        return False
    k = now.astimezone(KST)
    if k.weekday() >= 5:
        return False
    a, b = spec.split("-")
    hm = k.strftime("%H:%M")
    return a <= hm < b if a <= b else (hm >= a or hm < b)


def fetch_fred_vintages(src: Source, a: date, b: date, ctx: Ctx) -> Fetch:
    """ALFRED 발표판 전체(realtime 1776-07-04 ~ 9999-12-31, FRED 문서의 전체 기간 표기)를 기준기간 [a, b] 에 대해 받는다.
    같은 기준기간의 발표판마다 한 행 — 수정 발표를 지우지 않는다. 경로는 허용 목록의 series/observations 그대로."""
    code = AL.check_code("fred", src.params.get("series") or "")
    key = FredAdapter()._key(ctx)
    f = Fetch()
    offset = 0
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for _ in range(5):
        q = {"series_id": code, "api_key": key, "file_type": "json", "sort_order": "asc", "limit": 100000, "offset": offset,
             "observation_start": a.isoformat(), "observation_end": b.isoformat(), "realtime_start": "1776-07-04", "realtime_end": "9999-12-31"}
        resp = ctx.get("fred", f"{FRED_BASE}/series/observations?{urllib.parse.urlencode(q)}")
        f.calls += 1
        f.pages += 1
        err = _fred_err(resp, f.calls)
        if err:
            raise err
        obs = (resp.body or {}).get("observations")
        if not isinstance(obs, list):
            raise ExtractError("http200_error", "observations 목록 없음", calls=f.calls)
        for o in obs:
            d = iso_day(o.get("date"))
            rs = iso_day(o.get("realtime_start"))
            if not d or not rs:
                f.meta["invalid_dates"] = f.meta.get("invalid_dates", 0) + 1
                continue
            seen[(d, rs)] = {"date": d, "value": num(o.get("value")), "realtime_start": rs, "realtime_end": o.get("realtime_end")}
        total = int((resp.body or {}).get("count") or 0)
        offset += len(obs)
        if not obs or offset >= total:
            f.has_more = False
            break
        f.has_more = True
    f.rows = [seen[k] for k in sorted(seen)]
    f.raw_order = "asc"
    f.notes.append("ALFRED 발표판(기준기간 × 발표일) — 결측 '.' 은 NULL")
    return f


class Worker:
    MODES: tuple[str, ...] = BASE_MODES
    # 쉬는 시간에도 처리할 방식(확장 워커용). 기본은 없음 = 쉬는 시간에는 모두 쉼(STOCK-06 동작 그대로)
    QUIET_EXEMPT: tuple[str, ...] = ()

    def __init__(self, *, db: Any, connect_nas: Callable[[], Any] | None, ctx_factory: Callable[[AL.Budget], Ctx], hub: Any = None,
                 external_allowed: Callable[[], tuple[bool, str]] = lambda: (False, "외부 호출 차단"), intensity: str = "normal",
                 quiet: str = "", max_packet: int | None = None, poll_s: float = 10.0, nas_backoff_s: float = 60.0,
                 sleep: Callable[[float], None] = time.sleep, wall: Callable[[], float] = time.time,
                 today: Callable[[], date] | None = None, daily_caps: dict[str, int] | None = None, yahoo_store: Any = None) -> None:
        self.db, self.connect_nas, self.ctx_factory, self.hub = db, connect_nas, ctx_factory, hub
        self.external_allowed = external_allowed
        self.intensity = intensity if intensity in ("low", "normal") else "normal"
        self.quiet, self.max_packet = quiet, max_packet
        self.poll_s, self.nas_backoff_s = poll_s, nas_backoff_s
        self.sleep, self.wall = sleep, wall
        self.today = today or (lambda: datetime.now(KST).date())
        self.caps = daily_caps or {p: pr.daily_cap for p, pr in P.PROFILES.items()}
        self.yahoo = yahoo_store
        self.index_code = "001"               # 키움 지수 분봉의 업종코드(설정 live_index_code, 구성할 때 바꿈)
        self.stop_event = threading.Event()
        self.owner: str | None = None
        self.nas_down_until = 0.0
        self.nas_fail = 0
        self._src = sources_by_link()
        self._nas: Any = None

    # ------------------------------------------------------------ 공통
    def _interval(self, pid: str) -> float:
        p = P.PROFILES.get(pid)
        base = p.min_interval_s if p else 1.0
        return base * (2.0 if self.intensity == "low" else 1.0)

    def _calls_today(self) -> dict[str, int]:
        m = S.load_meta(self.db, S.META_CALLS) or {}
        d = self.today().isoformat()
        return dict(m.get("calls") or {}) if m.get("date") == d else {}

    def _add_calls(self, pid: str, n: int) -> None:
        if n <= 0:
            return
        d = self.today().isoformat()
        c = self._calls_today()
        c[pid] = c.get(pid, 0) + n
        S.save_meta(self.db, S.META_CALLS, {"date": d, "calls": c})

    def _budget(self, pid: str) -> AL.Budget:
        left = max(0, int(self.caps.get(pid, 0)) - self._calls_today().get(pid, 0))
        return AL.Budget({pid: left}, {pid: self._interval(pid)}, stop=self.stop_event, sleep=self.sleep)

    def nas(self) -> Any:
        if self._nas is not None:
            return self._nas
        if self.connect_nas is None:
            raise NasDown("not_configured", "NAS 접속 정보 미설정(NAS_STOCK_DB_*)")
        try:
            self._nas = self.connect_nas()
        except Exception as e:  # noqa: BLE001
            raise NasDown(mdnas.classify(e), mdnas.safe_error(e)) from None
        if self.max_packet:
            self._nas.max_packet = self.max_packet
        return self._nas

    def _drop_nas(self) -> None:
        try:
            if self._nas is not None:
                self._nas.close()
        except Exception:  # noqa: BLE001
            pass
        self._nas = None

    def _nas_call(self, fn: Callable[[Any], Any]) -> Any:
        """NAS 작업 하나. 연결 계열 오류는 NasDown(일시정지·이어받기), SQL 오류는 TaskError."""
        nas = self.nas()
        try:
            return fn(nas)
        except (NasDown, Pause, TaskError):
            raise
        except mdnas.PacketTooLarge as e:
            self._rollback()
            raise TaskError("packet", str(e), retryable=False) from None
        except Exception as e:  # noqa: BLE001
            kind = mdnas.classify(e)
            self._rollback()
            if kind in NAS_ERR:
                self._drop_nas()
                raise NasDown(kind, mdnas.safe_error(e)) from None
            raise TaskError("nas_" + kind, mdnas.safe_error(e), retryable=kind != "schema") from None

    def _rollback(self) -> None:
        try:
            if self._nas is not None:
                self._nas.rollback()
        except Exception:  # noqa: BLE001
            self._drop_nas()

    # ------------------------------------------------------------ 작업 고르기·실행 반복
    def claim(self) -> dict[str, Any] | None:
        exhausted = [p for p, n in self._calls_today().items() if n >= int(self.caps.get(p, 0))]
        modes = self.MODES
        if self.QUIET_EXEMPT and in_quiet(self.quiet, datetime.fromtimestamp(self.wall(), KST)):
            modes = tuple(m for m in self.MODES if m in self.QUIET_EXEMPT)
        q = ("SELECT t.* FROM bf_task t JOIN bf_job j ON t.job_id=j.id WHERE t.state='queued' AND j.state IN ('queued','running') "
             f"AND t.mode IN ({','.join('?' * len(modes))})")
        a: list[Any] = list(modes)
        if exhausted:
            q += f" AND t.provider_id NOT IN ({','.join('?' * len(exhausted))})"
            a += exhausted
        with self.db.tx():
            r = self.db.one(q + " ORDER BY t.priority, t.id LIMIT 1", a)
            if not r:
                return None
            now = int(self.wall())
            self.db.execute("UPDATE bf_task SET state='running', started_at=COALESCE(started_at, ?), updated_at=? WHERE id=? AND state='queued'",
                            (now, now, r["id"]))
            self.db.execute("UPDATE bf_job SET state='running', updated_at=? WHERE id=? AND state='queued'", (now, r["job_id"]))
        r["state"] = "running"
        return r

    def run(self, *, once: bool = False, max_loops: int | None = None) -> dict[str, Any]:
        self.owner = S.acquire_lock(self.db)
        S.recover_running(self.db)
        done = 0
        loops = 0
        try:
            while not self.stop_event.is_set():
                loops += 1
                if max_loops is not None and loops > max_loops:
                    break
                S.heartbeat(self.db, self.owner, {"intensity": self.intensity, "quiet": self.quiet, "nas_down": self.nas_down_until > self.wall(),
                                                  "calls_today": self._calls_today()})
                if not self.QUIET_EXEMPT and in_quiet(self.quiet, datetime.fromtimestamp(self.wall(), KST)):
                    if once:
                        break
                    self.sleep(min(self.poll_s * 6, 300))
                    continue
                if self.nas_down_until and self.wall() < self.nas_down_until:
                    if once:
                        break
                    self.sleep(min(self.poll_s, self.nas_down_until - self.wall()))
                    continue
                if self.nas_down_until:
                    if not self._try_reconnect():
                        if once:
                            break
                        continue
                t = self.claim()
                if t is None:
                    if once:
                        break
                    self.sleep(self.poll_s)
                    continue
                self.run_task(t)
                S.refresh_job(self.db, t["job_id"])
                done += 1
        finally:
            self._drop_nas()
            S.release_lock(self.db, self.owner)
        return {"tasks_run": done}

    def _try_reconnect(self) -> bool:
        try:
            self._nas_call(lambda nas: nas.query("SELECT 1"))
        except NasDown:
            self.nas_fail += 1
            self.nas_down_until = self.wall() + min(self.nas_backoff_s * (2 ** min(self.nas_fail, 4)), 1800)
            return False
        self.nas_fail = 0
        self.nas_down_until = 0.0
        n = self.db.execute("UPDATE bf_task SET state='queued', updated_at=? WHERE state='waiting_nas'", (int(self.wall()),))
        log.info("NAS 재연결 — NAS 대기 task %d개 이어받기", n)
        return True

    # ------------------------------------------------------------ task 하나
    def run_task(self, t: dict[str, Any]) -> None:
        tid = int(t["id"])
        try:
            if t["provider_id"] == "yahoo" and t["mode"] != "scan":
                from .yahoo_migrate import run_task as _ym

                self._before_yahoo(t)
                _ym(self, t)
                return
            from . import convert

            if convert.is_convert(t):
                convert.run_task(self, t)
                return
            self._run_collect(t)
        except Pause as p:
            S.update_task(self.db, tid, state=p.state)
            S.add_event(self.db, t, "pause", detail=str(p))
        except NasDown as e:
            self.nas_fail += 1
            self.nas_down_until = self.wall() + self.nas_backoff_s
            S.update_task(self.db, tid, state="waiting_nas", error_kind="nas_" + e.kind, last_error=REDACTOR.text(str(e))[:300])
            S.add_event(self.db, t, "nas_down", detail=f"{e.kind}: {REDACTOR.text(str(e))[:200]} — 마지막 성공 구간 유지, 재연결 후 이어받기")
        except TaskError as e:
            now = int(self.wall())
            S.update_task(self.db, tid, state="failed", error_kind=e.kind, last_error=REDACTOR.text(str(e))[:300], finished_at=now)
            S.add_event(self.db, t, "error", detail=f"{e.kind}: {REDACTOR.text(str(e))[:300]}" + ("" if e.retryable else " (재시도해도 같은 결과 예상)"))
            self._finish_run(t, "failed", str(e))
        except Exception as e:  # noqa: BLE001 - 예상 밖 오류도 이 task 만 실패
            log.exception("backfill task %s", tid)
            S.update_task(self.db, tid, state="failed", error_kind="unexpected", last_error=f"예상 밖 오류: {type(e).__name__}", finished_at=int(self.wall()))
            S.add_event(self.db, t, "error", detail=f"예상 밖 오류: {type(e).__name__}")

    def _finish_run(self, t: dict[str, Any], state: str, err: str | None = None) -> None:
        cur = S.get_task(self.db, int(t["id"])) or t
        if not cur.get("run_id"):
            return
        try:
            self._nas_call(lambda nas: mdnas.finish(nas, cur["run_id"], state, error=err))
        except (NasDown, TaskError):
            pass

    def _control(self, t: dict[str, Any]) -> None:
        """구간 사이마다: 관리자 일시정지·중지, 쉬는 시간."""
        j = S.job(self.db, t["job_id"]) or {}
        cur = S.get_task(self.db, int(t["id"])) or {}
        if j.get("state") == "stopped" or cur.get("state") == "stopped":
            raise Pause("stopped", "관리자 중지 — 지금까지 저장한 구간은 그대로")
        if j.get("state") == "paused" or cur.get("state") == "paused":
            raise Pause("paused", "관리자 일시정지 — 이어받기로 계속")
        if self.stop_event.is_set():
            raise Pause("queued", "워커 종료 — 다음 실행에서 이어받기")
        if t.get("mode") not in self.QUIET_EXEMPT and in_quiet(self.quiet, datetime.fromtimestamp(self.wall(), KST)):
            raise Pause("queued", f"쉬는 시간({self.quiet} 한국 시각) — 끝나면 이어받기")

    def _job_kind(self, t: dict[str, Any]) -> str:
        """NAS md_collection.job_kind(확장 워커가 자동 수집을 'auto' 로 구분)."""
        return JOB_KIND

    def _before_yahoo(self, t: dict[str, Any]) -> None:
        """yahoo.db → NAS 적재 전에 할 일. 기본은 없음(기존 자료 이관은 야후를 부르지 않는다). 확장 워커가 매일 자동 수집에서 새 자료를 먼저 받는다."""

    def _permission(self, t: dict[str, Any]) -> None:
        if self.hub is None:
            raise TaskError("terms", "공급처 이용 정책을 읽을 수 없음(공급처 정보 없음)", retryable=False)
        from .policy import collect_permission

        p = collect_permission(self.hub, t["series_id"], t["provider_id"], need_collect=True)
        if not p["ok"]:
            raise TaskError("terms", "공급처 이용 정책으로 막힘: " + " / ".join(p["reasons"]), retryable=False)

    def _run_collect(self, t: dict[str, Any]) -> None:
        tid = int(t["id"])
        src = self._src.get((t["series_id"], t["provider_id"]))
        if src is None or src.cap != "external" or t["provider_id"] not in P.SUPPORTED_BACKFILL:
            raise TaskError("not_supported", "이 공급처 연결은 외부 수집 대상이 아닙니다", retryable=False)
        self._permission(t)
        ok, why = self.external_allowed()
        if not ok:
            raise TaskError("blocked", why, retryable=False)
        s = mdcatalog.SERIES_BY_ID[t["series_id"]]
        vintage = t["provider_id"] == "fred" and s.store_kind == "economic"
        # NAS 수집 기록(이어받기): 같은 작업 키의 미완료 실행이 있으면 그 cursor 도 본다
        run = self._nas_call(lambda nas: mdnas.start_or_resume(nas, job_kind=self._job_kind(t), provider_id=t["provider_id"], series_id=t["series_id"],
                                                              target_from=t["target_from"], target_to=t["target_to"], now=int(self.wall())))
        cursor = t.get("cursor_from")
        if run.get("cursor_pos") and (cursor is None or str(run["cursor_pos"]) < cursor) and iso_day(run["cursor_pos"]):
            cursor = str(run["cursor_pos"])
        S.update_task(self.db, tid, run_id=run["run_id"], cursor_from=cursor, state="running", error_kind=None, attempts=int(t.get("attempts") or 0) + 1)
        if run.get("resumed"):
            S.add_event(self.db, t, "resume", detail=f"이어받기(NAS 수집 기록 {run['run_id'][:8]}, 위치 {cursor or '처음'})")
        self._dispatch(t, src, s, vintage, cursor)

    def _dispatch(self, t: dict[str, Any], src: Source, s: Any, vintage: bool, cursor: str | None) -> None:
        """task 방식별 실행(확장 워커가 자동 수집 방식을 더한다)."""
        if t["mode"] == "gaps":
            self._run_gaps(t, src, s, vintage)
        else:
            self._run_range(t, src, s, vintage, cursor)

    def _run_range(self, t: dict[str, Any], src: Source, s: Any, vintage: bool, cursor: str | None) -> None:
        tid = int(t["id"])
        days = P.seg_days(t["provider_id"], s.frequency)
        prev_sig = None
        empty_streak = int(t.get("empty_streak") or 0)
        stop_n = P.EMPTY_STOP if s.frequency == "D" else P.EMPTY_STOP_LOWFREQ
        while True:
            self._control(t)
            seg = P.next_segment(t["target_from"], t["target_to"], cursor, days)
            if seg is None:
                break
            if t["mode"] == "missing_only" and self._complete(t, s, seg):
                cursor = seg[0]
                S.update_task(self.db, tid, cursor_from=cursor)
                S.bump_task(self.db, tid, segments_done=1)
                S.add_event(self.db, t, "skip", seg=seg, detail="NAS 에 이미 있음 — 외부 호출 없이 건너뜀")
                continue
            res = self._segment(t, src, s, seg, vintage, prev_sig)
            prev_sig = res["sig"] or prev_sig
            cursor = res["covered_from"]
            if res["n"] == 0:
                empty_streak += 1
            else:
                empty_streak = 0
            S.update_task(self.db, tid, cursor_from=cursor, empty_streak=empty_streak)
            if empty_streak >= stop_n:
                cur = S.get_task(self.db, tid) or {}
                pe = cur.get("got_from")
                S.update_task(self.db, tid, provider_end=pe)
                S.add_event(self.db, t, "provider_end", seg=seg,
                            detail=f"빈 구간 {empty_streak}번 연속 — 공급처 제공 범위 끝으로 판정(가장 이른 수신일 {pe or '없음'})")
                break
        self._complete_task(t, s)

    def _run_gaps(self, t: dict[str, Any], src: Source, s: Any, vintage: bool) -> None:
        gaps = self._nas_call(lambda nas: nas.query(
            "SELECT gap_from, gap_to, gap_kind, attempts FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' AND gap_kind='missing' "
            "AND gap_to >= %s AND gap_from <= %s ORDER BY gap_from DESC", (t["series_id"], t["provider_id"], t["target_from"], t["target_to"])))
        if not gaps:
            S.add_event(self.db, t, "skip", detail="열린 누락 구간 없음")
        days = P.seg_days(t["provider_id"], s.frequency)
        for gf, gt, kind, att in gaps:
            a, b = str(mdnas._norm(gf))[:10], str(mdnas._norm(gt))[:10]
            cur = None
            got = 0
            while True:
                self._control(t)
                seg = P.next_segment(a, b, cur, days)
                if seg is None:
                    break
                res = self._segment(t, src, s, seg, vintage, None)
                got += res["n"]
                cur = res["covered_from"]
            now = int(self.wall())
            self._nas_call(lambda nas: (nas.execute(
                "UPDATE md_gap SET attempts=attempts+1, last_attempt_at=%s, state=%s, reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s "
                "AND gap_from=%s AND gap_kind=%s", (now, "open" if got else "provider_absent",
                                                   None if got else "다시 받아도 공급처 응답에 자료 없음(휴장·미제공 가능)", now, t["series_id"],
                                                   t["provider_id"], a, kind)), nas.commit()))
        self._complete_task(t, s, gaps_range=True)

    # ------------------------------------------------------------ 구간 하나
    def _fetch(self, t: dict[str, Any], src: Source, a: date, b: date, vintage: bool) -> Fetch:
        pid = t["provider_id"]
        tries = 0
        while True:
            budget = self._budget(pid)
            ctx = self.ctx_factory(budget)
            try:
                f = fetch_fred_vintages(src, a, b, ctx) if vintage else \
                    ADAPTERS[pid].fetch(src, a, b, ctx, **({"with_info": False} if pid == "fred" else {}))
                self._add_calls(pid, budget.used.get(pid, 0))
                return f
            except AL.CallLimit:
                self._add_calls(pid, budget.used.get(pid, 0))
                raise Pause("queued", f"{pid} 하루 호출 상한({self.caps.get(pid)}회) 도달 — 내일 이어받기") from None
            except AL.Stopped:
                self._add_calls(pid, budget.used.get(pid, 0))
                raise Pause("queued", "워커 종료 — 다음 실행에서 이어받기") from None
            except ExtractError as e:
                self._add_calls(pid, budget.used.get(pid, 0))
                tries += 1
                if e.code == "empty":
                    return Fetch(rows=[], has_more=False)
                if e.code == "rate_limited" and tries <= 3:
                    ra = getattr(e, "retry_after", None)    # 공급처가 정한 대기시간이 있으면 그것을 따른다(상한 10분)
                    self.sleep(min(float(ra), RETRY_AFTER_MAX_S) if ra else 30 * tries)
                    continue
                if e.code in ("network", "provider_error", "http200_error") and tries <= 2:
                    self.sleep(5 * tries * tries)
                    continue
                if e.code == "auth_failed" and "토큰 만료" in e.message and tries <= 1:
                    continue
                retry = e.code not in ("invalid", "not_allowed", "not_supported", "needs_check", "worker_needed", "needs_permission", "blocked")
                raise TaskError(e.code, REDACTOR.text(e.message)[:300], retryable=retry) from None

    def _segment(self, t: dict[str, Any], src: Source, s: Any, seg: tuple[str, str], vintage: bool, prev_sig: str | None) -> dict[str, Any]:
        tid = int(t["id"])
        a, b = date.fromisoformat(seg[0]), date.fromisoformat(seg[1])
        f = self._fetch(t, src, a, b, vintage)
        S.bump_task(self.db, tid, calls=f.calls)
        rows, cnt = clean(f.rows, seg[0], seg[1], vintage=vintage)
        sig = response_sig(rows)
        if rows and prev_sig and sig == prev_sig:
            raise TaskError("repeat", f"구간 {seg[0]}~{seg[1]} 응답이 바로 앞 구간과 똑같음 — 공급처 페이지 반복·기간 무시 가능성(저장하지 않고 멈춤)",
                            retryable=False)
        outside = cnt["outside"] + int(f.meta.get("outside") or 0)
        if not rows and outside:
            raise TaskError("out_of_range", f"응답 {outside}건이 모두 요청 기간 {seg[0]}~{seg[1]} 밖 — 공급처가 기간을 무시한 것으로 보고 저장하지 않음",
                            retryable=False)
        cnt["outside"] = outside
        covered_from = seg[0]
        if rows and (f.has_more or (f.has_more is None and src.params.get("op") == "investor")):
            covered_from = min(r["date"] for r in rows)     # 페이지 한도로 덜 받았으면 받은 데까지만 완료로
            if covered_from <= seg[0]:
                covered_from = seg[0]
        now = int(self.wall())
        prev_close = None
        if s.store_kind == "daily" and rows:
            # 구간 첫날 바로 앞 거래일 종가(이미 NAS 에 있을 때만) — 큰 변동(이상치 후보) 판정용
            prv = self._nas_call(lambda nas: nas.query("SELECT c FROM md_daily WHERE series_id=%s AND provider_id=%s AND adjust='none' AND trade_date < %s "
                                                      "ORDER BY trade_date DESC LIMIT 1", (t["series_id"], t["provider_id"], seg[0])))
            prev_close = None if not prv or prv[0][0] is None else float(prv[0][0])
        table, md_rows, q = to_md(t["series_id"], t["provider_id"], rows, fetched_at=now, today=self.today(), prev_close=prev_close,
                                  vintage=vintage, unit=src.unit)
        if s.store_kind == "economic" and not vintage and md_rows:
            md_rows = self._drop_same_snapshot(t, md_rows)
        res = mdnas.WriteResult()
        if md_rows:
            run_id = (S.get_task(self.db, tid) or {}).get("run_id")

            def write(nas: Any) -> mdnas.WriteResult:
                fn = {"md_daily": mdnas.upsert_daily, "md_observation": mdnas.upsert_observation, "md_economic": mdnas.upsert_economic}[table]
                return fn(nas, md_rows, run_id=run_id, now=now)
            res = self._nas_call(write)
            self._verify(t, table, md_rows, seg)
        n = len(rows)
        got_from = min((r["date"] for r in rows), default=None)
        got_to = max((r["date"] for r in rows), default=None)
        cur = S.get_task(self.db, tid) or {}
        upd: dict[str, Any] = {"last_ok_at": now}
        if got_from and (not cur.get("got_from") or got_from < cur["got_from"]):
            upd["got_from"] = got_from
        if got_to and (not cur.get("got_to") or got_to > cur["got_to"]):
            upd["got_to"] = got_to
        S.update_task(self.db, tid, **upd)
        S.bump_task(self.db, tid, segments_done=1, rows_new=res.new, rows_same=res.same, rows_changed=res.changed, rows_flagged=res.flagged + len(q["outlier"]) + len(q["ohlc_bad"]))
        if cur.get("run_id"):
            self._nas_call(lambda nas: mdnas.checkpoint(nas, cur["run_id"], covered_from, {**res.as_dict(), "fail": 0}, now=now))
        warn = []
        for k, label in (("outside", "요청 기간 밖"), ("no_date", "날짜 없음·형식 오류"), ("dup", "같은 날 중복")):
            if cnt[k]:
                warn.append(f"{label} {cnt[k]}건 제외")
        if q["ohlc_bad"]:
            warn.append(f"시가·고가·저가·종가 관계 오류 {len(q['ohlc_bad'])}건(값 그대로, quality=suspect)")
        if q["vol_bad"]:
            warn.append(f"거래량 오류 {len(q['vol_bad'])}건(값 그대로, quality=suspect)")
        if q["outlier"]:
            warn.append(f"큰 변동(이상치 후보) {len(q['outlier'])}건 — 오류 아님, 확인용 표시(quality=outlier)")
        if q["missing_value"]:
            warn.append(f"결측값 {q['missing_value']}건(0 으로 바꾸지 않음)")
        if f.has_more and covered_from > seg[0]:
            warn.append(f"페이지 한도로 {covered_from} 까지만 받음 — 다음 구간에서 이어 받음")
        S.add_event(self.db, t, "segment", seg=seg, n=n, detail={"new": res.new, "same": res.same, "changed": res.changed, "flagged": res.flagged,
                                                                 "calls": f.calls, "got": [got_from, got_to], "warn": warn})
        return {"n": n, "covered_from": covered_from, "sig": sig, "res": res}

    def _drop_same_snapshot(self, t: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """발표일 미상 스냅샷: 같은 기준기간의 가장 최근 저장값과 같으면 새 발표판 행을 만들지 않는다(반복 수집 중복 0).
        값이 달라졌으면 수신일 기준 새 행(수정 관측)으로 남긴다 — 이전 값은 그대로 있어 수정 이력이 된다."""
        periods = sorted({r["period_start"] for r in rows})
        ph = ", ".join(["%s"] * len(periods))
        have = self._nas_call(lambda nas: nas.query(
            f"SELECT period_start, realtime_start, value FROM md_economic WHERE series_id=%s AND provider_id=%s AND period_start IN ({ph})",
            (t["series_id"], t["provider_id"], *periods)))
        last: dict[str, tuple[str, Any]] = {}
        for p, rs, v in have:
            p, rs = str(mdnas._norm(p))[:10], str(mdnas._norm(rs))[:10]
            if p not in last or rs > last[p][0]:
                last[p] = (rs, v)
        out = []
        for r in rows:
            old = last.get(r["period_start"])
            if old is not None:
                ov, nv = old[1], r.get("value")
                same = (ov is None and nv is None) or (ov is not None and nv is not None and abs(float(ov) - float(nv)) < 1e-12)
                if same:
                    continue
                if old[0] >= r["realtime_start"]:      # 같은 날 다시 받은 값이 다름 → 같은 행 갱신(이전 값은 수정 이력으로)
                    r = {**r, "realtime_start": old[0]}
            out.append(r)
        return out

    def _verify(self, t: dict[str, Any], table: str, rows: list[dict[str, Any]], seg: tuple[str, str]) -> None:
        """저장 결과 검증: 방금 쓴 키를 다시 읽어 row_hash 가 기대값과 같은지(값 비교). 다르면 이 task 를 멈춘다."""
        dcol = {"md_daily": "trade_date", "md_observation": "obs_date", "md_economic": "period_start"}[table]
        extra = ", realtime_start" if table == "md_economic" else ""
        cond = " AND adjust='none'" if table == "md_daily" else ""
        lo = min(str(key_of(table, r)[0]) for r in rows)
        hi = max(str(key_of(table, r)[0]) for r in rows)
        got = self._nas_call(lambda nas: nas.query(f"SELECT {dcol}{extra}, row_hash FROM {table} WHERE series_id=%s AND provider_id=%s{cond} "
                                                   f"AND {dcol} BETWEEN %s AND %s", (t["series_id"], t["provider_id"], lo, hi)))
        have = {tuple(str(mdnas._norm(x))[:10] for x in g[:-1]): g[-1] for g in got}
        bad = [k for r in rows if have.get(k := key_of(table, r)) != expected_hash(table, r)]
        if bad:
            raise TaskError("verify", f"저장 결과 검증 실패 {len(bad)}건(예: {bad[0]}) — NAS 값이 보낸 값과 다름", retryable=True)

    def _complete(self, t: dict[str, Any], s: Any, seg: tuple[str, str]) -> bool:
        """없는 데이터만 수집: NAS 에 이 구간이 다 있으면 True(외부 호출 안 함). 달력이 없으면 평일의 90% 이상이면 있다고 본다."""
        table, dcol = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}[s.store_kind]

        def q(nas: Any) -> tuple[int, int, int | None]:
            n = nas.query(f"SELECT COUNT(DISTINCT {dcol}) FROM {table} WHERE series_id=%s AND provider_id=%s AND {dcol} BETWEEN %s AND %s",
                          (t["series_id"], t["provider_id"], seg[0], seg[1]))[0][0]
            g = nas.query("SELECT COUNT(*) FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' AND gap_kind='missing' "
                          "AND gap_to >= %s AND gap_from <= %s", (t["series_id"], t["provider_id"], seg[0], seg[1]))[0][0]
            cal = None
            if s.calendar_id == "KRX" and s.frequency == "D":
                cal = nas.query("SELECT COUNT(*) FROM md_market_calendar WHERE market_id='KRX' AND is_open=1 AND trade_date BETWEEN %s AND %s",
                                (seg[0], seg[1]))[0][0]
            return int(n or 0), int(g or 0), (int(cal) if cal else None)
        n, g, cal = self._nas_call(q)
        if g or not n:
            return False
        a, b = date.fromisoformat(seg[0]), date.fromisoformat(seg[1])
        if s.frequency == "D":
            if cal:
                return n >= cal
            wd = sum(1 for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5)
            return n >= int(wd * 0.9)
        exp = len(mdnas.expected_periods(s.frequency, seg[0], seg[1], None)["expected"]) if s.frequency in ("M", "Q", "W") else 1
        return n >= exp

    # ------------------------------------------------------------ task 마무리: 누락 구간 계산·기록, NAS 보유 요약
    def _complete_task(self, t: dict[str, Any], s: Any, *, gaps_range: bool = False) -> None:
        tid = int(t["id"])
        cur = S.get_task(self.db, tid) or t
        n_gaps = self.detect_gaps(cur, s)
        state = "done" if not n_gaps else "partial"
        now = int(self.wall())
        S.update_task(self.db, tid, state=state, gaps_open=n_gaps, finished_at=now, error_kind=None)
        S.add_event(self.db, cur, "done", n=n_gaps, detail=("완료" if not n_gaps else f"완료 — 누락 구간 {n_gaps}개 남음(누락 구간만 수집으로 다시)")
                    + (f" · 공급처 제공 범위 끝 {cur['provider_end']}" if cur.get("provider_end") else ""))
        self._finish_run(cur, "done")
        self.snapshot_link(t["series_id"], t["provider_id"], s.store_kind)

    def detect_gaps(self, t: dict[str, Any], s: Any) -> int:
        """수신 범위 안의 누락을 md_gap 에 기록. 휴장일·발표 주기와 구분: KRX 는 NAS 달력, 그 밖 시장은 '확인 불가'(짧은 빈 날은 기록 안 함).
        최근 제공 지연(오늘에 가까운 끝)·제공 시작 이전은 누락으로 보지 않는다(받은 가장 이른 날 ~ 받은 가장 늦은 날만)."""
        a, b = t.get("got_from"), t.get("got_to")
        if not a or not b:
            return 0
        a, b = max(a, t["target_from"]), min(b, t["target_to"])
        table, dcol = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}[s.store_kind]

        def work(nas: Any) -> int:
            have = [str(mdnas._norm(r[0]))[:10] for r in nas.query(
                f"SELECT DISTINCT {dcol} FROM {table} WHERE series_id=%s AND provider_id=%s AND {dcol} BETWEEN %s AND %s",
                (t["series_id"], t["provider_id"], a, b))]
            cal = None
            if s.frequency == "D" and s.calendar_id == "KRX":
                rows = nas.query("SELECT trade_date, is_open FROM md_market_calendar WHERE market_id='KRX' AND trade_date BETWEEN %s AND %s", (a, b))
                if rows:
                    cal = {str(mdnas._norm(d))[:10]: (None if o is None else int(o)) for d, o in rows}
                    # 달력이 이 범위를 다 덮지 않으면(운영 달력은 토스 일봉 기준 최근 몇 년만) 앞부분은 '확인 불가'로 둔다
            freq = s.frequency if s.frequency in ("D", "W", "M", "Q") else "M"
            g = mdnas.find_gaps(freq, a, b, have, cal if cal is not None else ({} if freq == "D" else None))
            g["calendar_unknown"] = [x for x in g["calendar_unknown"]
                                     if sum(1 for i in range((date.fromisoformat(x[1]) - date.fromisoformat(x[0])).days + 1)
                                            if (date.fromisoformat(x[0]) + timedelta(days=i)).weekday() < 5) >= GAP_MIN_UNKNOWN_DAYS]
            now = int(self.wall())
            new = {(x[0], "missing") for x in g["missing"]} | {(x[0], "calendar_unknown") for x in g["calendar_unknown"]}
            old = nas.query("SELECT gap_from, gap_kind FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' AND gap_from BETWEEN %s AND %s",
                            (t["series_id"], t["provider_id"], a, b))
            closed = [(str(mdnas._norm(x[0]))[:10], x[1]) for x in old if (str(mdnas._norm(x[0]))[:10], x[1]) not in new]
            mdnas.record_gaps(nas, t["series_id"], t["provider_id"], g, recollectable="yes", now=now)
            for gf, gk in closed:
                nas.execute("UPDATE md_gap SET state='filled', updated_at=%s WHERE series_id=%s AND provider_id=%s AND gap_from=%s AND gap_kind=%s",
                            (now, t["series_id"], t["provider_id"], gf, gk))
            nas.commit()
            return len(g["missing"])
        return int(self._nas_call(work))

    def snapshot_link(self, sid: str, pid: str, store_kind: str) -> None:
        """화면용 NAS 보유 요약(연결 하나)을 OVH meta 에 남긴다 — 화면은 NAS 에 연결하지 않고 이 값을 읽는다."""
        table, dcol = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}[store_kind]
        try:
            n, a, b = self._nas_call(lambda nas: nas.query(f"SELECT COUNT(*), MIN({dcol}), MAX({dcol}) FROM {table} WHERE series_id=%s AND provider_id=%s",
                                                           (sid, pid))[0])
            g = self._nas_call(lambda nas: nas.query("SELECT COUNT(*) FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' AND gap_kind='missing'",
                                                     (sid, pid))[0][0])
        except (NasDown, TaskError):
            return
        snap = S.load_meta(self.db, S.META_NAS) or {"links": {}}
        snap.setdefault("links", {})[f"{sid}|{pid}"] = {"table": table, "rows": int(n or 0), "first": str(mdnas._norm(a))[:10] if a else None,
                                                        "last": str(mdnas._norm(b))[:10] if b else None, "gaps_open": int(g or 0), "at": int(self.wall())}
        snap["at"] = int(self.wall())
        S.save_meta(self.db, S.META_NAS, snap)


def nas_snapshot(nas: Any, *, killer: Callable[[], Any] | None = None, limit_s: float = 10.0) -> dict[str, Any]:
    """NAS 보유 요약 전체(읽기 전용): 연결별 건수·기간·열린 누락 수, md 표 크기(information_schema 추정). 워커 시작·관리자 새로고침 때."""
    links: dict[str, dict[str, Any]] = {}
    for h in mdnas.md_holdings(nas, killer=killer, limit_s=limit_s):
        links[f"{h['series_id']}|{h['provider_id']}"] = {"table": h["table"], "rows": h["rows"], "first": h["first"], "last": h["last"], "gaps_open": 0}
    for sid, pid, n in mdnas.timed_query(nas, "SELECT series_id, provider_id, COUNT(*) FROM md_gap WHERE state='open' AND gap_kind='missing' "
                                              "GROUP BY series_id, provider_id", limit_s=limit_s, killer=killer):
        links.setdefault(f"{sid}|{pid}", {"rows": 0, "first": None, "last": None})["gaps_open"] = int(n)
    tables = mdnas.list_tables(nas)
    size = {t: {"rows_est": (tables.get(t) or {}).get("rows"), "bytes": ((tables.get(t) or {}).get("data_bytes") or 0) + ((tables.get(t) or {}).get("index_bytes") or 0)}
            for t in ("md_daily", "md_observation", "md_economic", "md_value_revision", "md_gap", "md_collection")}
    return {"links": links, "tables": size, "at": int(time.time()),
            "basis": "건수는 md_* 실제 COUNT(지표별), 용량은 information_schema 추정(InnoDB)"}
