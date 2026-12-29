"""통합 API(FastAPI). 모든 응답은 맥락(출처·기준 시각·수신 상태·관측 범위·자료 버전)을 함께 돌려준다.

- STOCKAPP_MODE=synthetic(기본): 합성 자료·합성 시계. 실제 증권사·외부 AI·실제 알림 경로는 연결하지 않는다.
- STOCKAPP_MODE=live: 수집 워커(stockapp collect)가 OVH DB에 쌓은 실시세를 실제 시계로 읽는다. 화면 서버는 증권사·NAS에 직접 붙지 않는다
  (장중 조회는 OVH 로컬 DB만 읽어 NAS/VPN 상태와 격리). 합성 시계 조작·피드 장면 주입은 막는다.
- 기준 시각: mode=live 는 서버 시계(합성: live_start_hhmm·live_speed, 실시세: 실제 시각), mode=fixed|replay 는 요청의 date·t.
- 내부 배치 API(/api/internal/jobs/<job>)는 X-Internal-Token(STOCKAPP_INTERNAL_TOKEN)으로만 열린다.
- 서버 오류는 오류 그대로(HTTP 5xx와 메시지) 돌려준다. 합성 값으로 바꾸지 않는다.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import threading
import time
import traceback
from dataclasses import asdict, fields
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import hmac

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, admin, ai, auth, batch, dataarea, dbview, discovery, experiment, lab, macro, monitor, ops, pastdays, provider_hub, provider_keys, provider_registry, replay, story, sysdiag, yahoo
from .db import Database, open_db
from .engine.conditions import analyze
from .engine.evaluate import evaluate_at, symbol_data_state
from .engine.indicators import IND, LEVEL_ORDER
from .market import market_snapshot, theme_detail, theme_label, with_wide
from .repo import Ctx, Feed, Repo
from .settings import Settings
from .timeutil import MINUTES, at, date_of, day_open_ts, kst
from .trendbt import TrendBacktester
from .trendview import TrendView
from .wide import WideMarket

STATIC_DIR = os.path.join(os.path.dirname(__file__), "web", "static")
FEED_SCENARIOS = {"normal": "정상", "delayed": "지연(2분 늦게 도착)", "disconnected": "끊김(전환 시각 이후 수신 없음)", "empty": "빈 데이터(수신 0건)"}


class AppClock:
    """합성 '오늘'의 시계. 실제 시계 대신 설정한 시작 시각부터 배속으로 흐른다. 일시정지·이동 가능."""

    def __init__(self, date: str, start_hhmm: str, speed: float, wall=time.time) -> None:
        self.date = date
        self.wall = wall
        self.speed = speed
        self._base = at(date, start_hhmm)
        self._t0 = wall()
        self.paused = False

    def now(self) -> int:
        if self.paused:
            return self._base
        v = self._base + int((self.wall() - self._t0) * self.speed)
        return min(v, day_open_ts(self.date) + MINUTES * 60 + 600)

    def set(self, ts: int) -> None:
        self._base, self._t0 = ts, self.wall()

    def pause(self) -> None:
        if not self.paused:
            self._base = self.now()
            self.paused = True

    def resume(self) -> None:
        if self.paused:
            self._t0 = self.wall()
            self.paused = False

    def info(self) -> dict[str, Any]:
        return {"date": self.date, "now": self.now(), "now_kst": kst(self.now()), "speed": self.speed, "paused": self.paused,
                "note": "합성 시계(실제 시각 아님)"}


class RealClock:
    """실시세 모드 시계: 실제 시각. 조작할 수 없다."""

    def __init__(self, repo: Repo, wall=time.time) -> None:
        self.repo = repo
        self.wall = wall
        self.paused = False

    @property
    def date(self) -> str:
        return self.repo.live_date

    def now(self) -> int:
        return int(self.wall())

    def info(self) -> dict[str, Any]:
        return {"date": self.date, "now": self.now(), "now_kst": kst(self.now()), "speed": 1.0, "paused": False, "note": "실제 시각(실시세)"}


ORIGIN_LABEL = {"synthetic": "합성 자료(실제 시장 아님)", "live": "실시세(키움 주력·한투 보조, 조회 전용)"}
VERIFICATION = {"synthetic": "합성 검증(실제 운영 검증 아님)", "live": "실시세 수집 자료(품질은 stockapp quality·reconcile 로 대조)"}


class State:
    def __init__(self, settings: Settings, db: Database | None = None, *, wall=time.time) -> None:
        self.settings = settings
        self.db = db or open_db(settings)
        self.live = settings.is_live
        self.repo = Repo(self.db, live_date=settings.live_date, bar_latency_s=settings.bar_latency_s, seed=settings.seed,
                         origin=settings.mode, today=lambda: date_of(int(wall())))
        self.repo.watch_carry = settings.watch_carry
        if self.live:
            init = self.repo.init_live()
            self.repo.assert_origin()
        else:
            init = self.repo.init_synthetic()
            self.repo.assert_synthetic()
        lab.seed_builtins(self.repo)
        self.clock = RealClock(self.repo, wall) if self.live else AppClock(settings.live_date, settings.live_start_hhmm, settings.live_speed, wall)
        self.feed = Feed()
        self.lock = threading.RLock()
        self.started = int(time.time())
        self.init_info = init
        self.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (self.started, "start", f"서버 시작 {__version__}"))

    def ctx(self, date: str | None, t: str | None, mode: str | None, scope: str | None = None) -> Ctx:
        mode = mode or "live"
        scope = scope or self.settings.observation_scope
        self.repo.maybe_refresh()
        if mode == "live":
            return Ctx(self.repo.live_date, self.clock.now(), self.feed, "live", scope)
        if not date:
            raise HTTPException(400, "date 필요(fixed·replay)")
        if date not in self.repo.days() and not self.repo.is_past(date):
            days = self.repo.days()
            older = self.live and days and date < days[0]
            raise HTTPException(404, f"거래일 자료 없음: {date}" + (
                " (이 서버의 보관 기간보다 앞선 날입니다. NAS 보관 여부는 데이터 관리 > 저장공간 관리에서 NAS 확인을 하면 알 수 있습니다)" if older else ""))
        if self.live and date != self.repo.live_date:
            self.repo.preload([date])   # 화면 잠금 밖에서 NAS 읽기(로컬만으로 충분하면 접속하지 않음)
        try:
            ts = at(date, t or "15:31")
        except ValueError as e:
            raise HTTPException(400, f"시각 형식 오류(HH:MM[:SS]): {t}") from e
        feed = self.feed if (mode == "fixed" and date == self.repo.live_date) else Feed()
        return Ctx(date, ts, feed, "replay" if mode == "replay" else "fixed", scope)

    def context(self, ctx: Ctx) -> dict[str, Any]:
        fs = self.repo.feed_status(ctx, self.settings.stale_after_s, self.settings.disconnected_after_s)
        o = self.repo.origin
        return {"origin": o, "origin_label": ORIGIN_LABEL[o], "date": ctx.date, "as_of": ctx.as_of,
                "as_of_kst": kst(ctx.as_of), "mode": ctx.mode,
                "mode_label": {"live": "실시간(실제 시각)" if self.live else "실시간(합성 시계)", "fixed": "시각 고정", "replay": "재생"}[ctx.mode],
                "feed": fs, "feed_scenario": ctx.feed.scenario, "scope": ctx.scope,
                "scope_label": "전체 시장" if ctx.scope == "full" else f"상위 {ctx.scope.split(':')[1]}종목만 관측(전체 시장 아님)",
                "data_version": self.repo.data_version, "app_version": __version__,
                "verification": VERIFICATION[o]}

    def collector(self, db: Database | None = None) -> dict[str, Any]:
        """수집 워커(별도 프로세스)가 meta 에 남긴 상태. 하트비트가 오래되면 '응답 없음'으로 본다."""
        from .live.store import HotStore

        if not self.live:
            return {"state": "synthetic", "note": "합성 모드: 실시세 수집기 없음"}
        stt = HotStore(db or self.db).get_status()
        if not stt:
            return {"state": "not_started", "note": "수집 기록 없음(stockapp collect 미실행)"}
        age = int(time.time()) - int(stt.get("updated_at") or 0)
        limit = max(30, 6 * int(stt.get("heartbeat_s") or 5))
        keep = {k: stt.get(k) for k in ("state", "ws", "date", "universe", "reconnects", "gaps", "events", "last_event_ts",
                                         "refetch_pending", "recent_errors", "next_open", "next_check")}
        return keep | {"heartbeat_age_s": age, "alive": age <= limit if stt.get("state") not in ("idle", "stopped") else age <= 900}


def _ok(state: State, ctx: Ctx | None, data: Any) -> dict[str, Any]:
    return {"context": state.context(ctx) if ctx else {"origin": state.repo.origin, "data_version": state.repo.data_version}, "data": data}


def jsonable(o: Any) -> Any:
    import json as _j

    return _j.loads(_j.dumps(o, ensure_ascii=False, default=str))


_LIGHT = ThreadPoolExecutor(max_workers=4, thread_name_prefix="light")


async def _light(fn, *args):
    """가벼운 동기 작업을 공용 스레드풀이 아닌 전용 스레드에서 실행(무거운 요청이 스레드풀을 다 써도 응답)."""
    return await asyncio.get_running_loop().run_in_executor(_LIGHT, functools.partial(fn, *args))


class HealthProbe:
    """헬스 응답용 수집 상태 읽기. 실시세 SQLite 는 별도 읽기 전용 연결을 전용 스레드에서 쓴다(공유 연결의 잠금을 기다리지 않음)."""

    def __init__(self, st: "State", timeout_s: float = 1.0, ttl_s: float = 1.0) -> None:
        self.st, self.timeout_s, self.ttl_s = st, timeout_s, ttl_s
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="health")
        self._db: Database | None = None
        self._last: dict[str, Any] | None = None
        self._at = 0.0

    def _reader(self) -> Database:
        if self._db is None:
            src = self.st.db
            if src.backend == "sqlite" and src.path:
                self._db = Database.sqlite_reader(src.path)
            else:
                self._db = src
        return self._db

    def _read(self) -> dict[str, Any]:
        from .live.store import HotStore

        st = self.st
        if not st.live:
            return {"collector": st.collector(), "last_bar_ts": None}
        db = self._reader()
        lb = HotStore(db).last_bar_ts()
        return {"collector": st.collector(db), "last_bar_ts": lb}

    async def get(self) -> dict[str, Any]:
        st = self.st
        now = time.monotonic()
        part, note = self._last, None
        if part is None or now - self._at >= self.ttl_s:
            try:
                part = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(self.pool, self._read), self.timeout_s)
                self._last, self._at = part, now
            except Exception as e:  # noqa: BLE001 - 헬스는 늘 답한다(상태 읽기 실패는 그대로 표시)
                note = f"수집 상태 읽기 지연·실패: {type(e).__name__}"
                part = self._last or {"collector": None, "last_bar_ts": None}
        lb = part["last_bar_ts"]
        out = {"ok": True, "origin": st.repo.origin, "mode": st.settings.mode, "version": __version__, "pid": os.getpid(),
               "collector": part["collector"], "last_bar_ts": lb, "last_bar_kst": kst(lb) if lb else None}
        if note:
            out["note"] = note
        return out


class _AdminDenied(Exception):
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        super().__init__(body.get("code"))
        self.status, self.body = status, body


def create_app(settings: Settings | None = None, *, db: Database | None = None, wall=time.time,
               auth_env: dict[str, str] | None = None, auth_fetch=None, provider_env: dict[str, str] | None = None) -> FastAPI:
    settings = settings or Settings()
    st = State(settings, db, wall=wall)
    app = FastAPI(title="이야기가 있는 스톡" + ("(실시세)" if settings.is_live else "(합성)"), version=__version__)
    app.state.st = st
    # 누니 ID(카카오) 로그인 — STOCKAPP_AUTH_MODE=nuni_id 일 때만 잠금. 화면 catch-all 보다 먼저 등록해야 한다.
    # 데이터 관리 관리자 판정(STOCK-02, D-021). 공급처 키와 같은 환경(auth_env + provider_env)에서 STOCKAPP_OPS_ADMIN_SUBS 를 읽는다.
    keys_env = {**(os.environ if auth_env is None else auth_env), **(provider_env or {})}
    _acfg = auth.config(auth_env)
    policy = admin.AdminPolicy(keys_env, _acfg, settings.mode)
    app.state.admin = policy
    app.state.auth = auth.install(app, env=auth_env, fetch=auth_fetch,
                                  me_extra=lambda request: policy.me_fields(request.cookies.get(auth.SESSION_COOKIE)))
    policy.auth_cfg = app.state.auth

    if policy.strict:
        # 엄격 모드(기본 꺼짐): 기존 운영 API 에도 같은 관리자 판정. 로그인 미들웨어보다 바깥에서 돈다.
        @app.middleware("http")
        async def _ops_admin_strict(request: Request, call_next: Any) -> Any:
            if request.url.path.startswith(admin.STRICT_PREFIXES):
                code, why, _ = policy.check(request.cookies.get(auth.SESSION_COOKIE))
                if code != 200:
                    return JSONResponse(policy.error_body(why), status_code=code, headers={"Cache-Control": "no-store"})
            return await call_next(request)

    @app.exception_handler(lab.Blocked)
    async def _blocked(_: Request, e: lab.Blocked) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "실행 차단", "reason": e.analysis["label"], "analysis": e.analysis})

    @app.exception_handler(pastdays.PastUnavailable)
    async def _past_unavailable(_r, exc):
        return JSONResponse(status_code=503, content={"detail": str(exc), "kind": "nas_unavailable"})

    @app.exception_handler(KeyError)
    async def _nf(_: Request, e: KeyError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "찾을 수 없음", "reason": str(e)})

    @app.exception_handler(Exception)
    async def _err(_: Request, e: Exception) -> JSONResponse:
        from stockp0.secrets import REDACTOR

        msg = REDACTOR.text(repr(e))  # 비밀값(공급처 키·토큰)이 예외 문구에 섞여도 가린다
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "error", msg[:500]))
        return JSONResponse(status_code=500, content={"error": "서버 오류", "reason": msg[:300],
                                                      "note": "오류를 합성 값으로 바꾸지 않고 그대로 표시합니다",
                                                      "trace": [REDACTOR.text(x) for x in traceback.format_exc().splitlines()[-3:]]})

    def C(date: str | None, t: str | None, mode: str | None, scope: str | None = None) -> Ctx:
        return st.ctx(date, t, mode, scope)

    # ------------------------------------------------------------ 기본
    probe = HealthProbe(st)
    wide = WideMarket(st.settings)
    trend = TrendView(st.settings)
    tbt = TrendBacktester(st.settings, st.db)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        """헬스 체크: 이벤트 루프에서 바로 답한다. 무거운 조회가 스레드풀·st.lock·공유 DB 연결을 잡고 있어도 막히지 않도록
        전용 스레드 1개와 별도 읽기 전용 연결로 수집 상태만 읽는다(최대 1초 대기, 넘으면 직전 값)."""
        return await probe.get()

    # ------------------------------------------------------------ 내부 배치(n8n)
    def _check_token(token: str | None) -> None:
        want = os.environ.get("STOCKAPP_INTERNAL_TOKEN", "")
        if not want:
            raise HTTPException(503, "내부 작업 API 꺼짐(STOCKAPP_INTERNAL_TOKEN 미설정)")
        if not token or not hmac.compare_digest(token.encode(), want.encode()):
            raise HTTPException(401, "내부 토큰 불일치")

    job_lock = threading.Lock()

    @app.post("/api/internal/jobs/{job}")
    def internal_job(job: str, payload: dict[str, Any] | None = Body(default=None), x_internal_token: str | None = Header(default=None)) -> JSONResponse:
        from . import jobs as jobs_mod

        _check_token(x_internal_token)
        extra = app.state.extra_jobs.get(job)
        if extra is not None:
            # 신규 모듈이 등록한 가벼운 작업(STOCK-07 md-auto: 대기열 등록만, 자체 잠금·실행 기록 ac_run). 기존 작업 잠금과 별개
            try:
                r = extra(payload if isinstance(payload, dict) else None)
            except PermissionError as e:
                return JSONResponse(status_code=409, content={"ok": False, "job": job, "error": str(e)})
            return JSONResponse(status_code=200 if r.get("ok") else 500, content=jsonable({"job": job, **r}))
        if job not in jobs_mod.JOBS:
            raise HTTPException(404, f"없는 작업: {job} (가능: {', '.join([*jobs_mod.JOBS, *app.state.extra_jobs])})")
        if not job_lock.acquire(blocking=False):
            return JSONResponse(status_code=409, content={"ok": False, "job": job, "error": "다른 내부 작업 실행 중"})
        try:
            # 화면 연결과 분리된 연결로 실행(긴 작업이 화면 조회를 막지 않게)
            db2 = Database("sqlite", path=st.db.path) if st.db.backend == "sqlite" else Database("postgres", dsn=settings.pg_dsn)
            body_kw: dict[str, Any] = {}
            if job == "backfill" and isinstance(payload, dict):
                for k in ("days", "date_from", "date_to", "top_n", "symbols", "with_index", "max_pages"):
                    if k in payload and payload[k] is not None:
                        body_kw[k] = payload[k]
            try:
                kw = {**body_kw, **app.state.job_overrides.get(job, {})}
                r = jobs_mod.run_job(job, settings, triggered_by="api", db=db2, **kw)
            finally:
                if db2 is not st.db:
                    db2.close()
        except jobs_mod.JobBusy as e:
            return JSONResponse(status_code=409, content={"ok": False, "job": job, "error": str(e)})
        finally:
            job_lock.release()
        if job == "archive-nas" and st.live and settings.md_nas_enabled and nas_cfg.configured:
            # 이관 뒤 NAS 상태를 읽기 전용으로 한 번 확인(화면이 새 이관일·대조 결과를 알도록). 실패해도 이관 결과에는 영향 없음
            try:
                _nas_check()
            except Exception:  # noqa: BLE001
                pass
        st.repo.invalidate()
        return JSONResponse(status_code=200 if r.get("ok") else 500, content=jsonable(r))

    @app.get("/api/internal/jobs")
    def internal_jobs(x_internal_token: str | None = Header(default=None)) -> dict[str, Any]:
        from . import jobs as jobs_mod

        _check_token(x_internal_token)
        return {"jobs": [*jobs_mod.JOBS, *app.state.extra_jobs], "recent": jobs_mod.recent_runs(st.db)}

    app.state.job_overrides = {}
    app.state.extra_jobs = {}  # 신규 모듈이 붙이는 내부 작업(이름 → 함수). 기존 jobs.py 는 신규 모듈을 모른다  # 시험용: {"sync-master": {"source": 모의 공급원}}

    def _context(date: str | None, t: str | None, mode: str | None, scope: str | None) -> dict[str, Any]:
        ctx = C(date, t, mode, scope)
        return _ok(st, ctx, {"clock": st.clock.info(), "days": st.repo.days(), "past_days": st.repo.past_days(), "live_date": st.repo.live_date,
                             "feed_scenarios": FEED_SCENARIOS})

    @app.get("/api/context")
    async def context(date: str | None = None, t: str | None = None, mode: str | None = None, scope: str | None = None) -> dict[str, Any]:
        # st.lock 을 쓰지 않는 가벼운 조회: 공용 스레드풀(무거운 화면 요청이 차지) 대신 전용 스레드에서 처리한다
        return await _light(_context, date, t, mode, scope)

    @app.get("/api/meta")
    def meta(date: str | None = None) -> dict[str, Any]:
        """화면 표시용 이름표(테마·종목·전략)와 그 날짜의 테마 구성. 선택 요약과 테마 전환 시 선택 규칙에 쓴다."""
        d = date if date in st.repo.all_days() else st.repo.live_date
        end = day_open_ts(d) + MINUTES * 60 + 3600
        with st.lock:
            members = {t: st.repo.members(t, d, end) for t in st.repo.themes()}
            strategies = [{"strategy_id": x["strategy_id"], "name": x["name"], "latest": x["latest"], "builtin": x["builtin"]}
                          for x in lab.list_all(st.repo)]
        return _ok(st, None, {"date": d, "themes": {t: theme_label(n) for t, n in st.repo.themes().items()}, "theme_members": members,
                              "symbols": {k: {"name": v["name"], "kind": v["kind"], "market": v["market"]} for k, v in st.repo.symbols().items()},
                              "strategies": strategies,
                              "selection_rule": "테마를 바꾸면 그 테마(그날 구성)에 속하지 않은 종목 선택은 해제합니다. 전략·버전·기준 시각은 유지합니다."})

    @app.post("/api/clock")
    def clock(body: dict = Body(...)) -> dict[str, Any]:
        if st.live:
            raise HTTPException(409, "실시세 모드에서는 시계를 바꿀 수 없음(실제 시각)")
        a = body.get("action")
        if a == "pause":
            st.clock.pause()
        elif a == "resume":
            st.clock.resume()
        elif a == "set":
            st.clock.set(at(st.settings.live_date, body["t"]))
        elif a == "speed":
            now = st.clock.now()
            st.clock.speed = float(body["speed"])
            st.clock.set(now)
        else:
            raise HTTPException(400, "action: pause|resume|set|speed")
        return st.clock.info()

    @app.post("/api/feed")
    def feed(body: dict = Body(...)) -> dict[str, Any]:
        if st.live:
            raise HTTPException(409, "실시세 모드에서는 피드 장면을 주입할 수 없음")
        sc = body.get("scenario", "normal")
        if sc not in FEED_SCENARIOS:
            raise HTTPException(400, f"알 수 없는 피드 장면: {sc}")
        now = st.clock.now()
        st.feed = Feed(sc, int(body.get("delay_s", 120)) if sc == "delayed" else 0,
                       int(body.get("disconnect_ts") or now) if sc == "disconnected" else None)
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "feed", f"피드 장면 → {sc}"))
        return {"feed": asdict(st.feed), "label": FEED_SCENARIOS[sc]}

    @app.get("/api/settings")
    def settings_view() -> dict[str, Any]:
        s = st.settings
        provisional = ["rank_refresh_s", "theme_refresh_s", "market_comment_refresh_s", "alert_cooldown_min", "stale_after_s",
                       "disconnected_after_s", "bar_latency_s"]
        return _ok(st, None, {"settings": s.to_dict(), "blocked": s.blocked_features(), "measured": s.measured,
                "provisional": [{"name": n, "value": getattr(s, n), "env": f"STOCKAPP_{n.upper()}",
                                 "state": "실측 확정" if s.measured else "임시값(실측 후 조정)"} for n in provisional],
                "all_env": [f"STOCKAPP_{f.name.upper()}" for f in fields(Settings)]})

    # ------------------------------------------------------------ 1·2차 시장·테마
    @app.get("/api/market")
    def market(date: str | None = None, t: str | None = None, mode: str | None = None, scope: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode, scope)
        with st.lock:
            snap = market_snapshot(st.repo, ctx, ctx.scope)
            w = wide.get(ctx, st.repo)  # 전 종목(토스 현재가 표) — 실시세·오늘·full 일 때만. 스냅샷 캐시와 따로
            tr = trend.market(ctx, st.repo)  # 전 종목 장중 추세(분봉 최대 10분 지연) — 같은 조건
            snap = with_wide(st.repo, ctx, snap, w)  # 대표 수치를 전 종목 기준 하나로(실시간 분봉 기준은 *_realtime)
            extra = {k: v for k, v in (("wide", w), ("trend", tr)) if v is not None}
            return _ok(st, ctx, {**snap, **extra} if extra else snap)

    @app.get("/api/themes/{theme_id}")
    def theme(theme_id: str, date: str | None = None, t: str | None = None, mode: str | None = None, scope: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode, scope)
        if theme_id not in st.repo.themes():
            raise KeyError(theme_id)
        with st.lock:
            d = theme_detail(st.repo, ctx, theme_id, ctx.scope)
            tr = trend.theme(ctx, st.repo, theme_id)
            for r in d["members"]:   # 실시간 분봉이 없는 종목은 표시용 값만 따로 붙인다(기존 키와 집계는 그대로)
                if r["missing"] and (x := flow.late(ctx, r["symbol"])):
                    r["late"] = x
            return _ok(st, ctx, {**d, "trend": tr} if tr is not None else d)

    # ------------------------------------------------------------ 3차 발굴
    def _filters(q: dict[str, Any]) -> discovery.Filters:
        f = discovery.Filters()
        if q.get("kinds"):
            f.kinds = [k for k in str(q["kinds"]).split(",") if k]
        for k, typ in (("min_value_rank", int), ("min_rel_volume", float), ("min_rel_strength", float)):
            if q.get(k) not in (None, ""):
                setattr(f, k, typ(q[k]))
        if q.get("exclude_halted") not in (None, ""):
            f.exclude_halted = str(q["exclude_halted"]).lower() in ("1", "true")
        return f

    @app.get("/api/discovery")
    def disc(request: Request, date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        f = _filters(dict(request.query_params))
        with st.lock:
            d = discovery.discover(st.repo, ctx, f)
            tr = trend.discovery(C(date, t, mode, "full"), st.repo)
            return _ok(st, ctx, {**d, "trend": tr} if tr is not None else d)

    @app.post("/api/discovery/snapshot")
    def disc_snap(request: Request, date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        with st.lock:
            return _ok(st, ctx, discovery.save_snapshot(st.repo, ctx, _filters(dict(request.query_params))))

    @app.get("/api/discovery/snapshot/{snap_id}")
    def disc_snap_get(snap_id: int) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, discovery.replay_snapshot(st.repo, snap_id))

    # ------------------------------------------------------------ 종목·4차 기법 평가
    @app.get("/api/symbols")
    def symbols() -> dict[str, Any]:
        return _ok(st, None, list(st.repo.symbols().values()))

    @app.get("/api/symbols/{symbol}")
    def symbol(symbol: str, sid: str = "builtin:orb_story", version: int | None = None, date: str | None = None, t: str | None = None,
               mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        info = st.repo.symbols().get(symbol)
        if not info:
            raise KeyError(symbol)
        with st.lock:
            s = lab.get(st.repo, sid, version)
            ev = evaluate_at(st.repo, ctx, s["spec"], symbol, analysis=s["analysis"])
            themes = [{"theme_id": t_, "name": theme_label(st.repo.themes()[t_])} for t_ in st.repo.themes_of(symbol, ctx.date, ctx.as_of)]
            story_ = discovery.symbol_story(st.repo, ctx, symbol)
            return _ok(st, ctx, {"symbol": info, "themes": themes, "data_state": symbol_data_state(st.repo, ctx, symbol),
                                 "discovery": story_, "watches": monitor.watches_for(st.repo, symbol, ctx.date),
                                 "listed": symbol in st.repo.listed_on(ctx.date),
                                 "strategy": {"strategy_id": sid, "version": s["version"], "name": s["name"], "status": s["status"],
                                              "label": s["analysis"]["label"]}, "evaluation": ev})

    @app.get("/api/story/{symbol}")
    def story_view(symbol: str, or_window: int = 5, hold_min: int = 10, relvol: float = 2.0, date: str | None = None, t: str | None = None,
                   mode: str | None = None, sid: str | None = None, version: int | None = None, example: bool = False) -> dict[str, Any]:
        """종목 장면 차트. sid가 있으면 그 전략·버전으로(공통 평가 엔진), 없으면 기존 ORB 예시(매개변수 호환)."""
        ctx = C(date, t, mode)
        if symbol not in st.repo.symbols():
            raise KeyError(symbol)
        with st.lock:
            if sid:
                g = lab.get(st.repo, sid, version)
                return _ok(st, ctx, story.build_for(st.repo, ctx, symbol, g["spec"], strategy_id=sid, version=g["version"], name=g["name"], example=example))
            return _ok(st, ctx, story.build(st.repo, ctx, symbol, or_window=or_window, hold_min=hold_min, relvol=relvol))

    @app.post("/api/story/{symbol}")
    def story_draft(symbol: str, body: dict = Body(...)) -> dict[str, Any]:
        """편집 초안(저장 전 spec)으로 같은 기준 시각의 종목 장면 차트. 저장하지 않는다."""
        ctx = C(body.get("date"), body.get("t"), body.get("mode"))
        if symbol not in st.repo.symbols():
            raise KeyError(symbol)
        spec = body.get("spec")
        if not isinstance(spec, dict) or "root" not in spec:
            raise HTTPException(400, "spec(root 포함) 필요")
        with st.lock:
            return _ok(st, ctx, story.build_for(st.repo, ctx, symbol, spec, strategy_id=body.get("sid"), version=body.get("base_version"),
                                                name=(spec.get("name") or body.get("sid") or "편집 초안"), draft=True))

    # ------------------------------------------------------------ 7차 연구소
    @app.get("/api/indicators")
    def indicators() -> dict[str, Any]:
        return _ok(st, None, [{"name": d.name, "label": d.ko, "unit": d.unit, "level": d.level, "target": d.scope, "source": d.source,
                               "params": d.params, "note": d.note,
                               "supported": LEVEL_ORDER[d.level] <= LEVEL_ORDER[st.repo.data_level]} for d in IND.values()])

    @app.get("/api/strategies")
    def strategies() -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, lab.list_all(st.repo))

    @app.get("/api/strategy")
    def strategy(sid: str, version: int | None = None) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, lab.get(st.repo, sid, version) | {"versions": lab.versions(st.repo, sid)})

    @app.post("/api/strategy")
    def strategy_create(body: dict = Body(...)) -> dict[str, Any]:
        name = (body.get("name") or "").strip()
        if not name:
            raise HTTPException(400, "이름 필요")
        with st.lock:
            r = lab.create(st.repo, name, body["spec"], note=body.get("note", ""))
            return _ok(st, None, r | {"strategy": lab.get(st.repo, r["strategy_id"], r["version"])})

    @app.post("/api/strategy/version")
    def strategy_save(body: dict = Body(...)) -> JSONResponse:
        with st.lock:
            r = lab.save_version(st.repo, body["sid"], body["spec"], base_version=int(body["base_version"]), note=body.get("note", ""))
            if not r["ok"]:
                return JSONResponse(status_code=409, content={"error": "동시 편집 충돌", "reason": r["reason"]})
            return JSONResponse(_ok(st, None, r | {"strategy": lab.get(st.repo, body["sid"], r["version"])}))

    @app.post("/api/strategy/restore")
    def strategy_restore(body: dict = Body(...)) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, lab.restore(st.repo, body["sid"], int(body["version"])))

    @app.get("/api/strategy/compare")
    def strategy_compare(sid: str, a: int, b: int) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, lab.compare(st.repo, sid, a, b))

    @app.post("/api/lab/check")
    def lab_check(body: dict = Body(...)) -> dict[str, Any]:
        """편집 초안 검사: 자연어 요약·입력 위치별 문제·바로 바꿀 값. 저장하지 않는다."""
        return _ok(st, None, lab.check(body.get("spec"), data_level=st.repo.data_level))

    @app.post("/api/lab/diff")
    def lab_diff(body: dict = Body(...)) -> dict[str, Any]:
        """저장 전 변경표(기준 버전 → 초안)."""
        with st.lock:
            base = lab.get(st.repo, body["sid"], int(body["base_version"]))
        return _ok(st, None, {"base_version": base["version"], "rows": lab.spec_diff(base["spec"], body["spec"])})

    # ------------------------------------------------------------ 추세 백테스트(지연 재현) — 화면 잠금(st.lock) 없이 백그라운드
    @app.get("/api/lab/trend-bt/days")
    def tbt_days() -> dict[str, Any]:
        return _ok(st, None, {"days": tbt.available_days(), "defaults": {"delay_min": 15, "step_min": 10, "start": "09:40", "end": "14:30",
                                                                          "liquidity_min": 3e7, "cost_pct": 0.21}})

    @app.post("/api/lab/trend-bt")
    def tbt_start(body: dict = Body(...)) -> dict[str, Any]:
        from .trendbt import BusyError

        try:
            return _ok(st, None, tbt.start(body))
        except BusyError as e:
            raise HTTPException(429, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/lab/trend-bt")
    def tbt_list() -> dict[str, Any]:
        return _ok(st, None, tbt.list())

    @app.get("/api/lab/trend-bt/{rid}")
    def tbt_get(rid: str) -> dict[str, Any]:
        return _ok(st, None, tbt.get(rid))

    @app.get("/api/lab/guide")
    def lab_guide(sid: str, version: int | None = None) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, lab.guide(st.repo, sid, version))

    @app.post("/api/analyze")
    def analyze_spec(body: dict = Body(...)) -> dict[str, Any]:
        return _ok(st, None, analyze(body["spec"], data_level=st.repo.data_level))

    @app.get("/api/evaluate")
    def evaluate(sid: str, symbol: str, version: int | None = None, date: str | None = None, t: str | None = None,
                 mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        with st.lock:
            s = lab.get(st.repo, sid, version)
            return _ok(st, ctx, evaluate_at(st.repo, ctx, s["spec"], symbol, analysis=s["analysis"]) | {"strategy_version": s["version"]})

    # ------------------------------------------------------------ 5차 관찰
    @app.get("/api/monitor")
    def monitor_view(date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        with st.lock:
            return _ok(st, ctx, monitor.monitor(st.repo, ctx, st.settings.alert_cooldown_min) | {
                "auto_alerts": app.state.alert_watch.info(), "pin_room": live_quotes.pin_room})

    # 실시간 현재가(D-175): 보이는 종목만, 잠금·무거운 계산 없이
    from .livequote import LiveQuotes, parse_symbols
    live_quotes = LiveQuotes(st)

    @app.get("/api/live/quotes")
    async def live_quotes_view(symbols: str = "") -> dict[str, Any]:
        return {"data": await _light(live_quotes.get, parse_symbols(symbols))}

    # 보고 있는 종목의 임시 구독 요청과 장중 보조 자료(STOCK-RT-02)
    from .symbolflow import SymbolFlow
    flow = SymbolFlow(st, live_quotes.reader)
    st.repo.quote_hint = lambda ctx, symbol: wide.quote(ctx, symbol) or flow.hint(ctx, symbol)   # 시각 고정에서는 토스 분봉이 단서
    # 장전·장후 시세와 과거 같은 시각 비교(STOCK-FLOW-01)
    from .extended import Extended
    from .live.quotes import quotes_db_path as _qpath
    from .pastcompare import PastCompare
    ext, past_cmp = Extended(st), PastCompare(_qpath(st.settings))

    def _market_context(date: str | None, t: str | None, mode: str | None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        past = None
        tr = trend.market(ctx, st.repo)
        if tr and tr["status"] == "ok" and tr.get("regime") and not tr["final"]:
            r, w = tr["regime"], wide.get(ctx, st.repo) or {}
            k = (w.get("indices") or {}).get("KOSPI") or {}
            past = past_cmp.compare(ctx.date, ctx.as_of - max(0, tr["age_s"]), {**{x: r[x] for x in ("up30", "above_vwap", "mkt_ret30")},
                                    "idx_pct": k.get("change_pct") if k.get("date") == ctx.date else None})
        return _ok(st, ctx, {"ext": ext.market(ctx), "past": past})

    @app.get("/api/market/context")
    async def market_context(date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """시장 현황에 덧붙이는 장전·장후 요약과 과거 같은 시각 비교. 실시간 화면에서만 내용이 있다."""
        return await _light(_market_context, date, t, mode)

    def _flow_rank(date: str | None, t: str | None, mode: str | None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        return _ok(st, ctx, flow.ranking(ctx))

    @app.get("/api/flows")
    async def flows(date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """실시간으로 받은 종목의 매수·매도 체결대금 순위(외국인·기관 순매수가 아님)."""
        return await _light(_flow_rank, date, t, mode)

    @app.post("/api/live/view")
    async def live_view(body: dict = Body(...)) -> dict[str, Any]:
        """종목 화면을 열어 둔 동안 1분마다 부른다. 로그인 없이 보기에서는 공통 규칙대로 막힌다."""
        return {"data": {"enabled": await _light(live_quotes.seen, str(body.get("symbol") or ""))}}

    def _live_detail(symbol: str, date: str | None, t: str | None, mode: str | None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        if symbol not in st.repo.symbols():
            raise KeyError(symbol)
        return _ok(st, ctx, {"symbol": symbol, "flow": flow.side(ctx, symbol), "trend": trend.symbol(ctx, st.repo, symbol),
                             "ext": ext.symbol(ctx, symbol), "book": flow.book(ctx, symbol)})

    @app.get("/api/live/detail/{symbol}")
    async def live_detail(symbol: str, date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """매수·매도 체결대금(그 시각까지 받은 것만)과 전 종목 추세 한 줄(오늘 실시간일 때만)."""
        return await _light(_live_detail, symbol, date, t, mode)

    # 관찰 알림 자동 판정(D-174): 스레드 시작은 stockapp serve 가 한다
    from .alertwatch import AlertWatcher
    app.state.alert_watch = AlertWatcher(st)

    def _alerts_recent() -> dict[str, Any]:
        ctx = C(None, None, "live")
        names = st.repo.symbols()
        rows = [a for a in monitor.alert_log(st.repo, ctx.date, upto_ts=ctx.as_of) if a["state"] in ("충족", "무효")]
        return _ok(st, ctx, {"date": ctx.date, "alerts": [{k: a[k] for k in ("alert_key", "watch_id", "symbol", "state", "kst", "created_at")}
                                                          | {"name": names.get(a["symbol"], {}).get("name", a["symbol"])} for a in rows[-50:]]})

    @app.get("/api/alerts/recent")
    async def alerts_recent(request: Request) -> Any:
        """오늘 기록된 충족·무효 알림(모든 화면의 새 알림 표시용). 읽기만 하고 무거운 계산과 잠금을 쓰지 않는다. 로그인 회원만."""
        cfg = app.state.auth
        if auth.enabled(cfg) and auth.session_user(request.cookies.get(auth.SESSION_COOKIE), cfg) is None:
            return {"data": {"allowed": False, "alerts": []}}
        return await _light(_alerts_recent)

    # 홈 첫 화면(STOCK-UX-HOME-01): 장 구분과 관찰 요약만. 알림을 만들지 않는 읽기 전용 경로
    from . import homeview
    home_cal = homeview.CalendarCache(st.db)

    @app.get("/api/home")
    def home_view(request: Request, date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        cfg = app.state.auth
        allowed = not auth.enabled(cfg) or auth.session_user(request.cookies.get(auth.SESSION_COOKIE), cfg) is not None
        with st.lock:
            data: dict[str, Any] = {"session": homeview.session(st.repo, ctx, home_cal.get())}
            try:
                data["watch"] = homeview.watch_summary(st.repo, ctx, allowed=allowed)
            except (KeyError, ValueError) as e:   # 관찰 하나의 문제로 홈 전체가 비지 않게 한다(값을 지어내지 않고 못 읽었다고 알림)
                logging.getLogger("stockapp").warning("home watch summary: %r", e)
                data["watch"] = {"allowed": True, "error": "관찰 상태를 계산하지 못했습니다"}
            return _ok(st, ctx, data)

    # ------------------------------------------------------------ 내 기록(D-187): 저장된 관찰·실험·메모만 읽는다
    if st.settings.recap_enabled:
        from . import recap

        def _owner(request: Request) -> str:
            cfg = app.state.auth
            if not auth.enabled(cfg):
                return "local"
            u = auth.session_user(request.cookies.get(auth.SESSION_COOKIE), cfg)
            if u is None:
                raise HTTPException(401, "로그인하면 내 기록을 볼 수 있습니다")
            return u["sub"]

        @app.get("/api/recap")
        def recap_view(request: Request, days: int = 20) -> dict[str, Any]:
            owner = _owner(request)
            with st.lock:
                return _ok(st, None, recap.view(st.repo, owner, days))

        @app.post("/api/recap/note")
        def recap_note(request: Request, body: dict = Body(...)) -> dict[str, Any]:
            owner = _owner(request)
            try:
                with st.lock:
                    return _ok(st, None, recap.save_note(st.repo, owner, str(body.get("date") or ""), str(body.get("body") or "")))
            except ValueError as e:
                raise HTTPException(400, str(e)) from None

    @app.post("/api/watch")
    def watch_add(body: dict = Body(...)) -> dict[str, Any]:
        with st.lock:
            ver = int(body.get("version") or lab.latest_version(st.repo, body["sid"]))
            r = monitor.add_watch(st.repo, body["symbol"], body["sid"], ver, body.get("date") or st.repo.live_date)
            s_ = lab.get(st.repo, body["sid"], ver)
            return _ok(st, None, r | {"symbol": body["symbol"], "strategy_id": body["sid"], "version": ver, "strategy_name": s_["name"],
                                      "date": body.get("date") or st.repo.live_date})

    @app.delete("/api/watch/{wid}")
    def watch_del(wid: int) -> dict[str, Any]:
        with st.lock:
            monitor.remove_watch(st.repo, wid)
        return {"ok": True, "undo": f"/api/watch/{wid}/restore"}

    @app.post("/api/watch/{wid}/restore")
    def watch_restore(wid: int) -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, monitor.restore_watch(st.repo, wid))

    @app.get("/api/bars/{symbol}")
    def bars(symbol: str, date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """기준 시각까지 이용 가능한 분봉(미래 봉 없음). 관찰 상세의 작은 차트용."""
        ctx = C(date, t, mode)
        if symbol not in st.repo.symbols():
            raise KeyError(symbol)
        with st.lock:
            k = st.repo.cutoff(ctx, symbol)
            b = st.repo.day(ctx.date).get(symbol)
            rows = [] if b is None else [{"i": i, "t": f"{9 + i // 60:02d}:{i % 60:02d}", "c": b.c[i], "v": b.v[i]} for i in range(k) if b.c[i] is not None]
        return _ok(st, ctx, {"symbol": symbol, **flow.bars(ctx, symbol, rows)})

    @app.get("/api/alerts")
    def alerts(date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """알림 이력. 관찰 목록과 같은 맥락(날짜·기준 시각)을 쓴다. 기준 시각 이후 알림은 보이지 않는다."""
        if date and not mode:
            mode = "fixed"
        ctx = C(date, t, mode)
        with st.lock:
            return _ok(st, ctx, {"date": ctx.date, "alerts": monitor.alert_log(st.repo, ctx.date, upto_ts=ctx.as_of),
                                 "delivery": "로컬 이력만(실제 발송 차단)"})

    # ------------------------------------------------------------ 8차 실험
    def _cost_fill(body: dict) -> tuple[experiment.CostModel, experiment.FillModel]:
        c = experiment.CostModel(**{k: v for k, v in (body.get("cost") or {}).items() if k in {f.name for f in fields(experiment.CostModel)}})
        f = experiment.FillModel(**{k: v for k, v in (body.get("fill") or {}).items() if k in {f.name for f in fields(experiment.FillModel)}})
        return c, f

    def _preload(date_from: str, date_to: str) -> None:
        try:
            st.repo.preload_range(date_from, date_to)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/experiments")
    def exp_run(body: dict = Body(...)) -> dict[str, Any]:
        cost, fill = _cost_fill(body)
        _preload(body["date_from"], body["date_to"])
        with st.lock:
            r = experiment.run(st.repo, symbol=body["symbol"], date_from=body["date_from"], date_to=body["date_to"], strategy_id=body["sid"],
                               version=body.get("version"), capital=float(body.get("capital", 10_000_000)), cost=cost, fill=fill,
                               exit_rule=body.get("exit"))
        return _ok(st, None, r)

    @app.get("/api/experiments")
    def exp_list() -> dict[str, Any]:
        import json as _j

        rows = st.db.query("SELECT exp_id, created_at, params, result_hash FROM experiments ORDER BY exp_id DESC LIMIT 50")
        return _ok(st, None, [{"exp_id": r["exp_id"], "created_at": r["created_at"], "params": _j.loads(r["params"]), "result_hash": r["result_hash"],
                               "calc": experiment.calc_status(_j.loads(r["params"]))} for r in rows])

    @app.get("/api/experiments/{exp_id}")
    def exp_get(exp_id: int) -> dict[str, Any]:
        import json as _j

        r = st.db.one("SELECT result FROM experiments WHERE exp_id=?", (exp_id,))
        if not r:
            raise KeyError(exp_id)
        res = _j.loads(r["result"])
        if res.get("status") == "완료" and "report" not in res:  # 이전 기록: 표시용 보고를 다시 만든다(거래·해시는 그대로)
            res["report"] = experiment.report(res["trades"], capital=res["params"].get("capital", 10_000_000), allocation=experiment.allocation_rule(res["trades"]))
        return _ok(st, None, res | {"exp_id": exp_id, "calc": experiment.calc_status(res.get("params"))})

    # ------------------------------------------------------------ 9차 재생
    @app.get("/api/replay/frame")
    def replay_frame(date: str, t: str, sid: str | None = None, version: int | None = None) -> dict[str, Any]:
        ctx = C(date, t, "replay")
        with st.lock:
            return _ok(st, ctx, replay.frame(st.repo, date, ctx.as_of, strategy_id=sid, version=version, scope=ctx.scope))

    @app.get("/api/replay/events")
    def replay_events(date: str, t: str = "09:00", sid: str | None = None, version: int | None = None,
                      reveal: str = "training") -> dict[str, Any]:
        """기본(모의훈련): 기준 시각까지 알 수 있었던 사건만. reveal=review(전체 복기)는 명시적으로 요청할 때만 미래 사건을 표시한다."""
        if reveal not in ("training", "review"):
            raise HTTPException(400, "reveal: training|review")
        ctx = C(date, t, "replay")
        with st.lock:
            ev = replay.events(st.repo, date, ctx.as_of, strategy_id=sid, version=version, reveal=reveal)
            ver = lab.get(st.repo, sid, version)["version"] if sid else None
        return _ok(st, ctx, {"events": ev, "reveal": reveal, "strategy_id": sid, "version": ver,
                             "reveal_label": "전체 복기(미래 사건 포함·별도 표시)" if reveal == "review" else "모의훈련(기준 시각까지)"})

    @app.get("/api/replay/step")
    def replay_step(date: str, t: str, dir: str = "next", unit: str = "bar", reveal: str = "training", sid: str | None = None,
                    version: int | None = None) -> dict[str, Any]:
        """미래 자료를 보지 않고 한 단계 이동한 기준 시각을 돌려준다(다음 봉 = 도착 예정 시각, 이전 = 실제 이용 가능 시각)."""
        ctx = C(date, t, "replay")
        with st.lock:
            return _ok(st, ctx, replay.step(st.repo, date, ctx.as_of, direction=dir, unit=unit, reveal=reveal, strategy_id=sid, version=version))

    @app.post("/api/replay/record")
    def replay_record(body: dict = Body(...)) -> dict[str, Any]:
        _preload(body["date"], body["date"])
        with st.lock:
            return _ok(st, None, replay.record(st.repo, body["date"], body["sid"], body["symbols"], version=body.get("version"),
                                               until_m=int(body.get("until_m", MINUTES))))

    @app.get("/api/replay/verify/{rec_id}")
    def replay_verify(rec_id: str) -> dict[str, Any]:
        for d, in st.db.rows("SELECT DISTINCT date FROM recorded_signals WHERE rec_id=?", (rec_id,)):
            _preload(d, d)
        with st.lock:
            return _ok(st, None, replay.verify(st.repo, rec_id))

    @app.get("/api/replay/records")
    def replay_records() -> dict[str, Any]:
        rows = st.db.query("SELECT rec_id, date, strategy_id, version, COUNT(*) AS n FROM recorded_signals GROUP BY rec_id, date, strategy_id, version "
                           "ORDER BY rec_id DESC")
        return _ok(st, None, rows)

    # ------------------------------------------------------------ 10차 일괄 검증
    @app.post("/api/batch")
    def batch_run(body: dict = Body(...)) -> dict[str, Any]:
        cost, fill = _cost_fill(body)
        f = _filters(body.get("filters") or {})
        _preload(body["date_from"], body["date_to"])
        with st.lock:
            r = batch.run(st.repo, strategy_id=body["sid"], version=body.get("version"), date_from=body["date_from"], date_to=body["date_to"],
                          split_date=body["split_date"], universe=body.get("universe", "candidates"), filters=f, cost=cost, fill=fill)
        return _ok(st, None, r)

    @app.get("/api/batch")
    def batch_list() -> dict[str, Any]:
        import json as _j

        rows = st.db.query("SELECT run_id, created_at, params, result_hash FROM batch_runs ORDER BY run_id DESC LIMIT 50")
        return _ok(st, None, [{"run_id": r["run_id"], "created_at": r["created_at"], "params": _j.loads(r["params"]), "result_hash": r["result_hash"],
                               "calc": experiment.calc_status(_j.loads(r["params"]))} for r in rows])

    @app.get("/api/batch/{run_id}")
    def batch_get(run_id: int) -> dict[str, Any]:
        import json as _j

        r = st.db.one("SELECT result FROM batch_runs WHERE run_id=?", (run_id,))
        if not r:
            raise KeyError(run_id)
        return _ok(st, None, _batch_loaded(run_id, _j.loads(r["result"])))

    def _batch_loaded(run_id: int, res: dict) -> dict:
        if res.get("status") == "완료" and "period_reports" not in res:  # 이전 기록 보강(거래·해시 불변)
            cap = res["params"].get("capital", 10_000_000)
            res["report"] = experiment.report(res["trades"], capital=cap, allocation=experiment.allocation_rule([], multi_symbol=True))
            res["period_reports"] = {p: experiment.report([t for t in res["trades"] if t["period"] == p], capital=cap,
                                                          allocation=experiment.allocation_rule([], multi_symbol=True)) for p in ("개발", "검증")}
            res["cases"] = batch._cases(res["trades"])
        return res | {"run_id": run_id, "calc": experiment.calc_status(res.get("params"))}

    @app.post("/api/batch/compare")
    def batch_compare(body: dict = Body(...)) -> dict[str, Any]:
        """저장된 두 일괄 검증 비교: 기준 차이(기간·분리일·대상·비용 등)를 먼저, 같은 전략이면 조건 차이, 개발·검증 구간 분리."""
        import json as _j

        out = []
        for k in ("run_a", "run_b"):
            r = st.db.one("SELECT result FROM batch_runs WHERE run_id=?", (int(body[k]),))
            if not r:
                raise KeyError(body[k])
            out.append(_batch_loaded(int(body[k]), _j.loads(r["result"])))
        a, b = out
        with st.lock:
            sa = lab.get(st.repo, a["params"]["strategy_id"], a["params"]["version"])["spec"]
            sb = lab.get(st.repo, b["params"]["strategy_id"], b["params"]["version"])["spec"]
        return _ok(st, None, batch.compare_runs(a, b, sa, sb))

    # ------------------------------------------------------------ 11차 AI(기본 꺼짐)
    @app.get("/api/ai/market")
    def ai_market(date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        ctx = C(date, t, mode)
        with st.lock:
            return _ok(st, ctx, ai.explain_market(st.repo, ctx, st.settings))

    @app.post("/api/ai/mock")
    def ai_mock(body: dict = Body(...), date: str | None = None, t: str | None = None, mode: str | None = None) -> dict[str, Any]:
        """모의 응답기로 어댑터의 검증·대체 동작을 확인한다(외부 통신 없음)."""
        ctx = C(date, t, mode)
        s2 = Settings(**{f.name: getattr(st.settings, f.name) for f in fields(Settings)})
        s2.ai_enabled = True
        s2.ai_endpoint = "mock://openclaw"
        with st.lock:
            r = ai.explain_market(st.repo, ctx, s2, transport=ai.MockTransport(body.get("mode", "echo")))
        return _ok(st, ctx, r | {"mock": True, "label": "모의 응답기 시험(실제 AI 아님)"})

    @app.get("/api/ai/logs")
    def ai_logs() -> dict[str, Any]:
        return _ok(st, None, st.db.query("SELECT id, created_at, kind, verdict, reason FROM ai_logs ORDER BY id DESC LIMIT 50"))

    # ------------------------------------------------------------ 12차 운영
    @app.get("/api/ops/status")
    def ops_status() -> dict[str, Any]:
        dbp = st.db.path
        return _ok(st, None, {"version": __version__, "pid": os.getpid(), "started_kst": kst(st.started), "uptime_s": int(time.time()) - st.started,
                              "rss_mb": ops.rss_mb(), "db_backend": st.db.backend, "db_path": dbp,
                              "integrity": ops.integrity(dbp) if st.db.backend == "sqlite" else {"ok": None, "reason": "PostgreSQL: 별도 점검"},
                              "tables": st.db.table_counts(), "clock": st.clock.info(), "feed": asdict(st.feed), "init": st.init_info,
                              "log": st.db.query("SELECT created_at, kind, detail FROM ops_log ORDER BY id DESC LIMIT 20"),
                              "unverified": ["실제 장중 안정성(실측 전)", "운영 PostgreSQL 위치(격리 임시 클러스터 시험만 완료)",
                                             "이용 권한(저장·재생·제3자·AI)"]})

    @app.get("/api/ops/quality")
    def ops_quality() -> dict[str, Any]:
        with st.lock:
            return _ok(st, None, ops.quality(st.repo))

    @app.post("/api/ops/backup")
    def ops_backup() -> dict[str, Any]:
        if st.db.backend != "sqlite":
            raise HTTPException(400, "백업은 SQLite 합성 DB만 지원(PostgreSQL은 운영 도구로 별도)")
        with st.lock:
            r = ops.backup(st.db.path, os.path.join(st.settings.data_dir, "backups"))
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "backup", r["backup"]))
        return _ok(st, None, r)

    # ------------------------------------------------------------ 운영 > 데이터 공급처 연결(키 등록·연결 확인)
    # provider_env: 공급처 키·서버 측 암호화 키를 읽을 환경(기본 os.environ, 시험에서 주입)
    key_store = provider_keys.ProviderKeyStore(st.db, os.environ if provider_env is None else provider_env)

    def _keys_actor(request: Request) -> str:
        """공급처 키 API(/api/ops/providers*) 권한. STOCK-03: 로그인 켜진 서버는 데이터 관리와 같은 관리자 판정(AdminPolicy).
        관리자 설정(STOCKAPP_OPS_ADMIN_SUBS)이 없으면 막는다(이전: 설정이 없으면 허용 회원 전체 허용).
        로그인 없는 서버(STOCKAPP_AUTH_MODE=none)는 기존대로 STOCKAPP_PROVIDER_KEYS_ALLOW_NO_AUTH=1 일 때만(로컬 개발용)."""
        cfg = app.state.auth
        if auth.enabled(cfg):
            code, why, sub = policy.check(request.cookies.get(auth.SESSION_COOKIE))
            if code != 200:
                raise _AdminDenied(code, policy.error_body(why))
            return sub or "admin"
        if str(keys_env.get(provider_keys.NO_AUTH_ENV, "") or "").lower() in ("1", "true", "yes", "on"):
            return "local(no-auth)"
        raise HTTPException(403, "로그인(STOCKAPP_AUTH_MODE=nuni_id)이 켜진 서버에서만 공급처 키를 보고 바꿀 수 있습니다. "
                                 f"로컬 개발은 {provider_keys.NO_AUTH_ENV}=1")

    def _reflect(data: dict[str, Any]) -> dict[str, Any]:
        """프로세스별 반영 상태. 웹 서버는 다음 호출부터 바로, 수집기는 시작할 때 읽은 개정 번호와 비교해 재시작 필요를 표시."""
        from .live.store import HotStore

        col = HotStore(st.db).get_status() if st.live else None
        alive = bool(col) and st.collector().get("alive") and col.get("state") != "stopped"
        restart: list[str] = []
        for p in data["providers"]:
            for u in p["used_by"]:
                if u["process"] == "web":
                    u["state"], u["note"] = "즉시 반영", "저장 후 다음 호출부터 새 설정(같은 키면 발급된 토큰을 그대로 씀)"
                    continue
                if not st.live:
                    u["state"], u["note"] = "해당 없음", "합성 모드: 수집기 없음"
                    continue
                if not col:
                    u["state"], u["note"] = "수집기 기록 없음", "수집기를 시작할 때 이 설정을 읽습니다"
                    continue
                c = (col.get("cred") or {}).get(p["id"])
                if c is None:
                    same = p["source"] == "env" and not p["has_screen"] and p["revision"] == 0
                    u["state"] = "반영됨(환경변수)" if same else "재시작 필요"
                    u["note"] = "실행 중인 수집기는 이 기능 이전 버전이라 서버 환경변수만 읽습니다" + ("" if same else " → 다시 시작해야 화면 설정을 씁니다")
                elif int(c.get("revision") or 0) == p["revision"] and c.get("source") == p["source"]:
                    u["state"], u["note"] = "반영됨", f"수집기 시작 때 읽은 설정과 같음({ {'screen': '화면 등록', 'env': '환경변수', 'none': '미설정'}[p['source']] })"
                else:
                    u["state"] = "재시작 필요" if alive else "다음 시작 때 반영"
                    u["note"] = ("수집기는 시작할 때 읽은 키를 계속 씁니다(실행 중 교체하지 않음 — 토큰·실시간 세션 보호). "
                                 "반영하려면 장 마감 뒤 등 적절한 때에 수집기(story-stock-collector)를 직접 다시 시작하세요")
                if u["state"] == "재시작 필요" and "수집기(story-stock-collector)" not in restart:
                    restart.append("수집기(story-stock-collector)")
        data["restart_needed"] = restart
        data["restart_note"] = "키를 저장해도 서비스를 자동으로 다시 시작하지 않습니다."
        return data

    def _keys_status() -> dict[str, Any]:
        d = key_store.status_all()
        d["mode"] = st.settings.mode
        d["call_allowed"], d["call_blocked_reason"] = macro_svc.allowed()
        d["kiwoom_check_note"] = ("키움 연결 확인은 웹 서버에서 토큰을 발급하지 않고 수집기(story-stock-collector)가 남긴 상태 기록으로 판단합니다(STOCK-03). "
                                  "외부 호출이 없어 수집기 토큰·실시간 세션에 영향을 주지 않습니다.")
        d["unified_note"] = "데이터 관리 > 데이터 공급처(/data/providers)와 같은 인증정보 저장소를 씁니다. 어느 화면에서 바꿔도 같은 값입니다."
        return _reflect(d)

    @app.get("/api/ops/providers")
    def providers_status(request: Request) -> JSONResponse:
        try:
            _keys_actor(request)
        except HTTPException as e:
            if e.status_code == 403 and not auth.enabled(app.state.auth):
                # 로그인 없는 서버: 상태 자료는 주지 않고 잠김 이유만(화면이 오류 대신 안내를 그린다)
                return JSONResponse(_ok(st, None, {"locked": True, "reason": e.detail}), headers={"Cache-Control": "no-store"})
            raise
        return JSONResponse(_ok(st, None, _keys_status()), headers={"Cache-Control": "no-store"})

    @app.post("/api/ops/providers/{pid}")
    def providers_save(pid: str, request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = _keys_actor(request)
        if pid not in provider_keys.PROVIDERS:
            raise HTTPException(404, "없는 공급처")
        try:
            r = key_store.save(pid, body.get("values") or {}, by=who)
        except provider_keys.KeysUnavailable as e:
            raise HTTPException(409, str(e)) from None
        except provider_keys.InvalidInput as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)",
                      (int(time.time()), "provider-keys", f"{pid} 저장: {', '.join(r['changed'])}"))  # 항목 이름만(값 없음)
        d = _keys_status()
        d["saved"] = {"provider": pid, "changed": r["changed"], "notes": r["notes"]}
        return JSONResponse(_ok(st, None, d), headers={"Cache-Control": "no-store"})

    @app.delete("/api/ops/providers/{pid}")
    def providers_delete(pid: str, request: Request, confirm: str = Query("")) -> JSONResponse:
        who = _keys_actor(request)
        if pid not in provider_keys.PROVIDERS:
            raise HTTPException(404, "없는 공급처")
        if confirm != pid:
            raise HTTPException(400, "삭제 확인이 필요합니다(confirm=<공급처 id>)")
        try:
            key_store.delete(pid, by=who)
        except provider_keys.InvalidInput as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "provider-keys", f"{pid} 화면 등록값 삭제"))
        d = _keys_status()
        d["deleted"] = pid
        return JSONResponse(_ok(st, None, d), headers={"Cache-Control": "no-store"})

    @app.post("/api/ops/providers/{pid}/check")
    def providers_check(pid: str, request: Request) -> JSONResponse:
        who = _keys_actor(request)
        if pid not in provider_keys.PROVIDERS:
            raise HTTPException(404, "없는 공급처")
        try:
            r = hub.check(pid, by=who)  # 데이터 관리 화면과 같은 연결 확인(키움은 수집기 기록, 토큰 발급 없음). st.lock 을 잡지 않는다
        except provider_hub.Busy as e:
            raise HTTPException(429, str(e)) from None
        return JSONResponse(_ok(st, None, {"result": r, "status": _keys_status()}), headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ 운영 > DB 보기(읽기 전용, 임의 SQL 없음)
    from . import archive as _archive
    nas_cfg = _archive.nas_config(keys_env)   # 기존 이관용 NAS_STOCK_DB_* 재사용(값은 응답에 싣지 않음)
    db_viewer = dbview.DbViewer(st.settings, st.db.path, nas_configured=nas_cfg.configured,
                                nas_connect=lambda: _archive.connect_mysql(nas_cfg, connect_timeout=5, read_timeout=int(dbview.NAS_TIME_LIMIT_S) + 10))
    app.state.dbview = db_viewer

    def _db_actor(request: Request) -> None:
        """DB 보기 권한: 로그인 켜진 서버는 로그인 회원(STOCKAPP_OPS_ADMIN_SUBS 가 있으면 그 회원만). 손님·비로그인은 미들웨어가 먼저 막는다.
        로그인 없는 서버는 합성(시험) 모드에서만 연다 — 실시세 자료가 로그인 없이 보이지 않게."""
        cfg = app.state.auth
        if auth.enabled(cfg):
            u = auth.session_user(request.cookies.get(auth.SESSION_COOKIE), cfg)
            if not u:
                raise HTTPException(401, "로그인 필요")
            admins = {x.strip().lower() for x in str(keys_env.get(provider_keys.ADMIN_ENV, "") or "").replace(" ", ",").split(",") if x.strip()}
            if admins and u["sub"] not in admins:
                raise HTTPException(403, "DB 보기 권한이 없는 계정입니다(STOCKAPP_OPS_ADMIN_SUBS)")
            return
        if st.settings.mode == "live":
            raise HTTPException(403, "로그인(STOCKAPP_AUTH_MODE=nuni_id)이 켜진 서버에서만 실시세 DB를 볼 수 있습니다")

    def _db_call(fn):
        try:
            return fn()
        except dbview.Busy as e:
            raise HTTPException(429, str(e)) from None
        except dbview.TooSlow as e:
            raise HTTPException(408, str(e)) from None
        except dbview.BadRequest as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/ops/db")
    def db_sources(request: Request) -> JSONResponse:
        _db_actor(request)
        return JSONResponse(_ok(st, None, {"sources": db_viewer.sources(), "limits": {"max_limit": dbview.MAX_LIMIT, "max_offset": dbview.MAX_OFFSET,
                                                                                         "time_limit_s": db_viewer.time_limit_s,
                                                                                         "nas_time_limit_s": db_viewer.nas_time_limit_s,
                                                                                         "nas_big_rows": dbview.NAS_BIG_ROWS, "nas_big_max_offset": dbview.NAS_BIG_MAX_OFFSET}}),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/ops/db/{sid}/tables")
    def db_tables(sid: str, request: Request) -> JSONResponse:
        _db_actor(request)
        return JSONResponse(_ok(st, None, _db_call(lambda: db_viewer.tables(sid))), headers={"Cache-Control": "no-store"})

    @app.post("/api/ops/db/{sid}/rows")
    def db_rows(sid: str, request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """조회 조건이 길어 POST 로 받지만 읽기만 한다."""
        _db_actor(request)
        table = body.get("table")
        filters = body.get("filters") or []
        if not isinstance(table, str) or not isinstance(filters, list) or not all(isinstance(f, dict) for f in filters):
            raise HTTPException(400, "table(문자열)과 filters(목록)가 필요합니다")
        try:
            limit, offset = int(body.get("limit", 50)), int(body.get("offset", 0))
        except (TypeError, ValueError):
            raise HTTPException(400, "limit·offset 은 정수") from None
        order = body.get("order") or None
        if order is not None and not isinstance(order, str):
            raise HTTPException(400, "order 는 컬럼 이름")
        r = _db_call(lambda: db_viewer.rows(sid, table, limit=limit, offset=offset, order=order, desc=bool(body.get("desc", True)), filters=filters))
        return JSONResponse(_ok(st, None, r), headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ 운영 > 매크로 데이터 연결·추출(조회 버튼을 누를 때만 외부 호출)
    # 웹 프로세스의 외부 조회는 허용 목록(STOCK-05 extract.allowlist)을 거친다 — 목록 밖 경로·주문·계좌 경로는 나가기 전에 막힘
    from .extract import allowlist as _allow
    from stockp0.http import UrllibTransport as _Urllib

    web_transport = _allow.GuardedTransport(_Urllib())
    macro_svc = macro.MacroService(st.settings, kiwoom_stored=macro.stored_kospi_daily(st.db), keys=key_store, environ=provider_env,
                                   transport=web_transport)
    app.state.macro = macro_svc

    @app.get("/api/ops/macro/catalog")
    def macro_catalog() -> dict[str, Any]:
        return _ok(st, None, macro_svc.catalog())

    @app.post("/api/ops/macro/run")
    def macro_run(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        ids, days = body.get("ids") or [], body.get("days")
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids) or not isinstance(days, int):
            raise HTTPException(400, "ids(문자열 목록)와 days(7·30·90)가 필요합니다")
        try:
            return _ok(st, None, macro_svc.run(ids, days))  # st.lock 을 잡지 않는다(시장 화면을 막지 않음)
        except macro.Busy as e:
            raise HTTPException(429, str(e)) from e
        except PermissionError as e:
            raise HTTPException(403, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/ops/macro/csv")
    def macro_csv(body: dict[str, Any] = Body(...)) -> Response:
        """화면에 있는 조회 결과를 CSV(UTF-8 BOM)로 바꾼다. 외부 호출 없음."""
        if not isinstance(body.get("indicators"), list):
            raise HTTPException(400, "조회 결과(indicators)가 필요합니다")
        name = time.strftime("macro-%Y%m%d-%H%M%S.csv", time.localtime(body.get("requested_at") or time.time()))
        return Response(macro.to_csv(body), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    # ------------------------------------------------------------ 운영 > 야후 파이낸스 원자재(조회·DB 저장·저장 자료 읽기)
    # 저장은 화면 DB와 분리한 <data_dir>/yahoo.db. 야후 호출은 버튼을 눌렀을 때(POST sync)만 한다.
    yahoo_svc = yahoo.YahooService(st.settings.data_dir, wall=wall)
    app.state.yahoo = yahoo_svc

    @app.get("/api/ops/yahoo/catalog")
    def yahoo_catalog() -> dict[str, Any]:
        return _ok(st, None, yahoo_svc.catalog())

    @app.get("/api/ops/yahoo/stored")
    def yahoo_stored(symbols: str | None = None, period: str = "1y") -> dict[str, Any]:
        try:
            syms = [x for x in symbols.split(",") if x] if symbols else None
            return _ok(st, None, yahoo_svc.stored(syms, period))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/ops/yahoo/sync")
    def yahoo_sync(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        try:
            return _ok(st, None, yahoo_svc.sync(body.get("symbols"), str(body.get("period") or "1y")))
        except yahoo.Busy as e:
            raise HTTPException(429, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    # ------------------------------------------------------------ 데이터 공급처 통합 관리(STOCK-03): 상태 계산 한 곳
    from .live.store import HotStore as _HotStore
    from .live.tossfeed import toss_db_path as _toss_db_path

    hub = provider_hub.ProviderHub(
        st.db, key_store, macro_svc, env=keys_env, yahoo_status=lambda: yahoo_svc.store.status(), collector=st.collector,
        collector_raw=lambda: _HotStore(st.db).get_status() if st.live else None,
        toss_status=lambda: provider_hub.read_toss_status(_toss_db_path(st.settings)) if st.live else None, wall=time.time,
        transport=web_transport)
    app.state.hub = hub

    # ------------------------------------------------------------ 데이터 관리(STOCK-02): 관리자만, 저장된 상태만 읽음
    def _require_admin(request: Request) -> None:
        """신규 /api/data/* 공통 권한 검사. 관리자 설정이 없으면 기본 차단(D-021). 시장 기준 시각은 받지 않음(D-011)."""
        if not policy.area_on:
            raise HTTPException(404, "데이터 관리 영역이 꺼져 있습니다(STOCKAPP_DATA_AREA=0)")
        code, why, _ = policy.check(request.cookies.get(auth.SESSION_COOKIE))
        if code != 200:
            raise _AdminDenied(code, policy.error_body(why))
        bad = [k for k in dataarea.TIME_PARAMS if k in request.query_params]
        if bad:
            raise HTTPException(400, "데이터 관리는 실제 현재 시각 기준입니다. 시장 기준 시각(" + ", ".join(bad) + ")을 받지 않습니다")

    @app.exception_handler(_AdminDenied)
    async def _admin_denied(_: Request, e: _AdminDenied) -> JSONResponse:
        return JSONResponse(status_code=e.status, content=e.body, headers={"Cache-Control": "no-store"})

    @app.get("/api/data/overview")
    def data_overview(request: Request) -> JSONResponse:
        _require_admin(request)
        d = dataarea.overview(mode=st.settings.mode, version=__version__, started=st.started, now=time.time,
                              db_backend=st.db.backend, db_path=st.db.path, keys_status=key_store.status_all(),
                              provider_rows=(rows := hub.rows()), provider_summary=hub.summary(rows), collector=st.collector(),
                              policy={"admin_configured": policy.configured, "strict": policy.strict,
                                      "ops_policy": "기존 운영·설정 API 에도 관리자 판정 적용(엄격 모드)" if policy.strict else
                                      "기존 운영·설정 API 는 기존 판정 유지(공급처 키·DB 보기는 관리자 설정이 있으면 관리자만, 그 밖의 운영 기능은 로그인 회원)"})
        return JSONResponse(_ok(st, None, d), headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ 데이터 관리 > 데이터 공급처(STOCK-03). 모두 관리자만(_require_admin)
    def _nocache(d: Any) -> JSONResponse:
        return JSONResponse(_ok(st, None, d), headers={"Cache-Control": "no-store"})

    def _admin_sub(request: Request) -> str:
        _require_admin(request)
        _, _, sub = policy.check(request.cookies.get(auth.SESSION_COOKIE))
        return sub or "local(no-auth)"

    def _pdef(pid: str) -> provider_registry.ProviderDef:
        d = provider_registry.BY_ID.get(pid)
        if d is None:
            raise HTTPException(404, "없는 공급처")
        return d

    @app.get("/api/data/clock")
    def data_clock(request: Request) -> JSONResponse:
        """운영 시각 줄용 서버 시각(화면은 처음과 5분마다만 부르고 그 사이는 브라우저에서 흐르게 한다)."""
        _require_admin(request)
        t = time.time()
        return _nocache({"now_ms": int(t * 1000), "now_kst": kst(int(t)), "tz": "Asia/Seoul"})

    @app.get("/api/data/providers")
    def data_providers(request: Request) -> JSONResponse:
        _require_admin(request)
        return _nocache(hub.overview())

    @app.get("/api/data/providers/{pid}")
    def data_provider(pid: str, request: Request) -> JSONResponse:
        _require_admin(request)
        _pdef(pid)
        return _nocache(hub.detail(pid))

    @app.get("/api/data/providers/{pid}/history")
    def data_provider_history(pid: str, request: Request, service: str | None = None, limit: int = Query(50, ge=1, le=200)) -> JSONResponse:
        _require_admin(request)
        _pdef(pid)
        return _nocache({"history": hub.history(pid, limit, service)})

    @app.post("/api/data/providers/{pid}/credentials")
    def data_provider_save(pid: str, request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = _admin_sub(request)
        d = _pdef(pid)
        if d.cred_mode != "keys":
            raise HTTPException(400, "이 공급처는 화면에서 인증정보를 등록하지 않습니다(" + ("워커 환경변수" if d.cred_mode == "worker_env" else "인증키 불필요") + ")")
        try:
            r = key_store.save(pid, body.get("values") or {}, by=who)
        except provider_keys.KeysUnavailable as e:
            raise HTTPException(409, str(e)) from None
        except provider_keys.InvalidInput as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)",
                      (int(time.time()), "provider-keys", f"{pid} 저장(데이터 관리): {', '.join(r['changed'])}"))  # 항목 이름만
        out = hub.detail(pid)
        out["saved"] = {"provider": pid, "changed": r["changed"], "notes": r["notes"]}
        return _nocache(out)

    @app.delete("/api/data/providers/{pid}/credentials")
    def data_provider_delete(pid: str, request: Request, confirm: str = Query("")) -> JSONResponse:
        who = _admin_sub(request)
        d = _pdef(pid)
        if d.cred_mode != "keys":
            raise HTTPException(400, "이 공급처는 화면 등록값이 없습니다")
        if confirm != pid:
            raise HTTPException(400, "삭제 확인이 필요합니다(confirm=<공급처 id>)")
        try:
            key_store.delete(pid, by=who)
        except provider_keys.InvalidInput as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "provider-keys", f"{pid} 화면 등록값 삭제(데이터 관리)"))
        out = hub.detail(pid)
        out["deleted"] = pid
        return _nocache(out)

    @app.post("/api/data/providers/{pid}/check")
    def data_provider_check(pid: str, request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        who = _admin_sub(request)
        _pdef(pid)
        svc = body.get("service") if isinstance(body, dict) else None
        try:
            r = hub.check(pid, service=svc or None, by=who, external_ok=auth.enabled(app.state.auth))
        except provider_hub.Busy as e:
            raise HTTPException(429, str(e)) from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return _nocache({"result": r, "detail": hub.detail(pid)})

    @app.put("/api/data/providers/{pid}/terms")
    def data_provider_terms(pid: str, request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = _admin_sub(request)
        _pdef(pid)
        try:
            t = hub.set_terms(pid, body.get("changes"), by=who)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "provider-terms", f"{pid} 이용조건 변경"))
        return _nocache({"terms": t})

    # ------------------------------------------------------------ 데이터 관리 > 시스템 관리 > 저장공간 관리(STOCK-04). 관리자만·조회 전용
    # NAS 는 관리자 버튼(POST nas-check)으로만 읽기 전용 확인. 웹은 NAS 에 쓰지 않는다(스키마 적용·기준정보 등록은 CLI stockapp nas-md).
    from . import mdcatalog, mdnas
    from . import storage as _storage
    _s = st.settings
    md_svc = mdnas.MdNasService(
        enabled=_s.md_nas_enabled, configured=nas_cfg.configured, db=st.db, query_limit_s=_s.md_nas_query_timeout_s,
        connect=(lambda: _archive.connect_mysql(nas_cfg, connect_timeout=_s.md_nas_connect_timeout_s,
                                                read_timeout=int(_s.md_nas_query_timeout_s) + 5)) if nas_cfg.configured else None,
        gate=mdnas.NasGate(cooldown_s=_s.md_nas_cooldown_s))
    app.state.mdnas = md_svc
    tbt.nas_read = md_svc.read
    if st.live:
        st.repo.past = pastdays.PastDays(st.db, md_svc.read)
        st.repo.past.remember((md_svc.saved()["last_ok"] or {}).get("archive_days") or [])
    app.state.nas_checked = []   # NAS 상태 확인이 끝난 뒤 부를 함수(측정 기록 등 신규 모듈)

    def _nas_check() -> dict[str, Any]:
        r = md_svc.check()
        if r.get("ok"):
            if st.repo.past is not None:
                st.repo.past.remember(r.get("archive_days") or [])
                st.repo.invalidate()
            for fn in app.state.nas_checked:
                fn(r)
        return r

    def _storage_report() -> dict[str, Any]:
        paths = sysdiag.file_paths(_s, st.db.path if st.db.backend == "sqlite" else None)
        saved = md_svc.saved()
        snap = saved["last_ok"]
        local = _storage.local_report(paths=paths, data_dir=_s.data_dir, levels=_s.storage_levels, toss_keep_days=_s.toss_keep_1m_days,
                                      hot_keep_days=_s.hot_retention_days, nas_snapshot=snap, temp_max_mb=_s.md_temp_max_mb)
        yb = sysdiag.yahoo_baseline(paths["yahoo"]) if paths.get("yahoo") else {}
        ycounts = {i["symbol"]: i for i in (yb.get("items") or []) if i.get("rows")}
        return {"generated_kst": sysdiag.kst(int(time.time())), "read_only": True,
                "settings": {"md_nas_enabled": _s.md_nas_enabled, "nas_configured": nas_cfg.configured, "storage_levels": _s.storage_levels,
                             "md_temp_max_mb": _s.md_temp_max_mb, "md_nas_cooldown_s": _s.md_nas_cooldown_s,
                             "md_nas_query_timeout_s": _s.md_nas_query_timeout_s, "toss_keep_1m_days": _s.toss_keep_1m_days,
                             "hot_retention_days": _s.hot_retention_days, "toss_disk_max_pct": _s.toss_disk_max_pct,
                             "toss_deep_disk_max_pct": _s.toss_deep_disk_max_pct},
                "local": local, "nas": saved,
                "stores": _storage_stores(local, saved),
                "holdings": _storage.holdings_table(snap, ycounts),
                "catalog": _storage_catalog(local, snap),
                "retention": [{**r.__dict__, "current_setting": {"kr.stock.toss_bars_1m.recent": f"toss_keep_1m_days={_s.toss_keep_1m_days}",
                                                                 "kr.stock.bars_1m.kiwoom": f"hot_retention_days={_s.hot_retention_days}",
                                                                 "kr.index.minute": f"hot_retention_days={_s.hot_retention_days}"}.get(r.dataset_key)}
                              for r in mdcatalog.RETENTION],
                "dependencies": list(mdcatalog.LOCAL_DEPENDENCIES),
                "markets": [m.__dict__ for m in mdcatalog.MARKETS],
                "series_count": len(mdcatalog.SERIES), "core15": mdcatalog.CORE15}

    def _storage_stores(local: dict[str, Any], saved: dict[str, Any]) -> list[dict[str, Any]]:
        files = local["files"]
        ok = saved.get("last_ok") or {}
        last = saved.get("last") or {}
        nas_bytes = sum((t.get("data_bytes") or 0) + (t.get("index_bytes") or 0) for t in (ok.get("tables_existing") or []) + (ok.get("tables_md") or [])
                        if t.get("exists")) if ok else None
        nas_rows = sum(t.get("rows") or 0 for t in (ok.get("tables_existing") or []) + (ok.get("tables_md") or []) if t.get("exists")) if ok else None
        tl = [x for x in (ok.get("archive_tables") or []) if x.get("tbl") == "toss_bars_1m"]
        return [
            {"name": "OVH SQLite", "role": "실시간·임시 저장, 사용자 데이터, 최근 분석 캐시", "db_type": "SQLite(WAL)", "conn": "정상" if files[0].get("exists") else "확인 필요",
             "bytes": local["stock_total_bytes"], "rows": None, "rows_note": "큰 파일은 세지 않음(파일별 표 참고)",
             "first": local["candidates"]["toss_bars_1m"]["first"], "last": local["candidates"]["toss_bars_1m"]["last"],
             "checked_kst": sysdiag.kst(int(time.time())), "caution": "디스크는 다른 웹서비스와 함께 씀 — 스톡 몫 " + (f"{local['stock_share_pct']}%" if local.get("stock_share_pct") is not None else "미확인")},
            {"name": "OVH 메모리 캐시", "role": "화면 계산 결과·최근 조회 캐시(재시작하면 비워짐)", "db_type": "프로세스 메모리", "conn": "해당 없음", "bytes": None, "rows": None,
             "rows_note": "측정하지 않음", "first": None, "last": None, "checked_kst": None, "caution": "보관 용도 아님"},
            {"name": "NAS MySQL(nuni_stock)", "role": "금융데이터 통합·장기 원본", "db_type": f"MySQL {ok.get('version') or '미확인'}",
             "conn": ("정상" if last.get("ok") else ("미설정" if last.get("error_kind") in ("not_configured", "disabled") else "실패")) if last else (
                 "미설정" if not saved.get("configured") else "확인 안 함"),
             "bytes": nas_bytes, "rows": nas_rows, "rows_note": "information_schema 추정치 합(중복 저장분 포함, 합산 비교 금지)" if ok else "확인 전",
             "first": None, "last": (tl[0]["last_date"] if tl else ok.get("archive_last_date")), "checked_kst": sysdiag.kst(int(ok["checked_at"])) if ok.get("checked_at") else None,
             "caution": "마지막 성공 확인 기준(지금 상태와 다를 수 있음). 재수집 가능한 자료는 별도 대규모 백업 없음(D-055)"},
        ]

    def _storage_catalog(local: dict[str, Any], snap: dict[str, Any] | None) -> list[dict[str, Any]]:
        fu = {f["name"]: f for f in local["files"]}
        nt = {t["table"]: t for t in ((snap or {}).get("tables_existing") or []) + ((snap or {}).get("tables_md") or [])}
        out = []
        for x in mdcatalog.STORAGE:
            m: dict[str, Any] = {"bytes": None, "rows": None, "count_method": "미측정", "exists": None}
            if x.store_kind == "ovh_sqlite" and x.file:
                f = fu.get(x.file) or {}
                m = {"bytes": f.get("total_bytes"), "rows": None, "count_method": "파일 단위 용량(표별 행 수는 시스템 진단)", "exists": f.get("exists")}
            elif x.store_kind == "nas_mysql" and x.table:
                t = nt.get(x.table)
                if t is not None:
                    m = {"bytes": ((t.get("data_bytes") or 0) + (t.get("index_bytes") or 0)) if t.get("exists") else None, "rows": t.get("rows"),
                         "count_method": "information_schema 추정" if t.get("exists") else "표 없음", "exists": t.get("exists")}
            out.append({"dataset_key": x.dataset_key, "store": mdcatalog.STORE_KINDS[x.store_kind], "location": x.location, "category": x.category,
                        "description": x.description, "origin": x.origin, "temp": x.temp, "cache": x.cache,
                        "recollectable": mdcatalog.RECOLLECT.get(x.recollectable, x.recollectable), "used_by": x.used_by, "note": x.note, **m})
        return out

    def storage_summary() -> dict[str, Any]:
        """시스템 진단·내려받기에 넣는 요약(허용 목록 sysdiag.EXPORT_SPEC['storage'])."""
        paths = sysdiag.file_paths(_s, st.db.path if st.db.backend == "sqlite" else None)
        saved = md_svc.saved()
        ok, last = saved.get("last_ok") or {}, saved.get("last") or {}
        loc = _storage.local_report(paths=paths, data_dir=_s.data_dir, levels=_s.storage_levels, toss_keep_days=_s.toss_keep_1m_days,
                                    hot_keep_days=_s.hot_retention_days, nas_snapshot=ok or None, temp_max_mb=_s.md_temp_max_mb)
        return {"enabled": _s.md_nas_enabled, "nas_configured": nas_cfg.configured,
                "schema_version": ok.get("schema_version"), "schema_latest": mdnas.SCHEMA_VERSION_LATEST,
                "nas_last_check_kst": sysdiag.kst(int(last["checked_at"])) if last.get("checked_at") else None,
                "nas_last_ok_kst": sysdiag.kst(int(ok["checked_at"])) if ok.get("checked_at") else None,
                "nas_last_error_kind": last.get("error_kind"), "nas_version": ok.get("version"), "nas_charset_server": ok.get("charset_server"),
                "md_tables_present": sum(1 for t in ok.get("tables_md") or [] if t.get("exists")) if ok else None,
                "existing_tables_present": sum(1 for t in ok.get("tables_existing") or [] if t.get("exists")) if ok else None,
                "disk_level": loc["level"], "stock_total_bytes": loc["stock_total_bytes"], "stock_share_pct": loc["stock_share_pct"],
                "sqlite_reusable_bytes": loc["reclaim"]["sqlite_reusable_bytes"], "wal_bytes": loc["reclaim"]["wal_bytes"],
                "toss_held_days": loc["candidates"]["toss_bars_1m"]["held_days"], "toss_keep_days": _s.toss_keep_1m_days, "auto_delete": False,
                "files": [{k: f.get(k) for k in ("name", "main_bytes", "wal_bytes", "shm_bytes", "reusable_bytes")} for f in loc["files"] if f.get("exists")]}

    @app.get("/api/data/storage")
    def data_storage(request: Request) -> JSONResponse:
        """통합 저장 현황·보유 현황·보관정책·OVH 저장공간·NAS 연결 상태(저장된 결과). 외부·NAS 호출 없음."""
        _require_admin(request)
        return _nocache(_storage_report())

    @app.post("/api/data/storage/nas-check")
    def data_storage_nas_check(request: Request) -> JSONResponse:
        """관리자 버튼: 설정된 NAS 에 읽기 전용으로 접속해 버전·스키마·표 현황·md 보유 현황 확인(제한시간·쉬는 시간 적용). 결과는 운영 DB meta 에 저장."""
        _require_admin(request)
        try:
            r = _nas_check()
        except mdnas.NasUnavailable as e:
            raise HTTPException(429, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)",
                      (int(time.time()), "md-nas-check", "NAS 금융데이터 상태 확인 " + ("성공" if r.get("ok") else f"실패 {r.get('error_kind')}")))
        return _nocache({"result": {k: v for k, v in r.items() if k not in ("archive_recent_toss",)}})

    # ------------------------------------------------------------ 저장공간 관리: 보관기간·상세 대조·로컬 정리(STOCK-08). 관리자만
    from .storagemgr import routes as _sm_routes
    from .storagemgr.service import StorageManager as _StorageManager

    _nas_live = st.live and _s.md_nas_enabled and nas_cfg.configured
    storage_mgr = app.state.storage_mgr = _sm_routes.register(app, db=st.db, md_svc=md_svc, require_admin=_require_admin, admin_sub=_admin_sub, nocache=_nocache,
        svc=_StorageManager(
            db=st.db, settings=_s, md_saved=md_svc.saved, tbt_running=lambda: tbt.running, wall=wall,
            nas_open=(lambda: _archive.NasStore(_archive.connect_mysql(nas_cfg, connect_timeout=_s.md_nas_connect_timeout_s, read_timeout=600), "mysql")) if _nas_live else None,
            nas_killer=(lambda: _archive.connect_mysql(nas_cfg, connect_timeout=_s.md_nas_connect_timeout_s, read_timeout=15)) if _nas_live else None,
            open_db=(lambda: Database("sqlite", path=st.db.path)) if st.db.backend == "sqlite" and st.db.path not in (None, "", ":memory:") else None))
    storage_mgr.recover()
    app.state.nas_checked.append(lambda _r: storage_mgr.measure())

    # ------------------------------------------------------------ 데이터 관리 > 시스템 관리 > 시스템 진단(STOCK-03A). 관리자만·조회 전용
    # 외부 공급처 호출 없음. NAS 접속은 POST nas-check(관리자 버튼)로만, 설정된 NAS 한 곳에만. 임의 명령·파일 탐색·Docker 소켓 없음.
    sysd = sysdiag.SystemDiagnostics(
        settings=st.settings, db=st.db, policy=policy, started=st.started, static_dir=STATIC_DIR, env=keys_env,
        collector=st.collector, collector_raw=lambda: _HotStore(st.db).get_status() if st.live else None,
        toss_status=lambda: provider_hub.read_toss_status(_toss_db_path(st.settings)) if st.live else None,
        provider_rows=lambda: hub.rows(with_dims=True), provider_summary=hub.summary,
        keys_ready=lambda: bool(key_store.status_all().get("crypto", {}).get("ready")),
        nas_configured=nas_cfg.configured,
        nas_connect=lambda: _archive.connect_mysql(nas_cfg, connect_timeout=5, read_timeout=10),
        route_paths=lambda: [getattr(r, "path", "") for r in app.routes], auth_enabled=lambda: auth.enabled(app.state.auth),
        storage_summary=storage_summary, nas_saved=md_svc.saved)
    app.state.sysdiag = sysd

    def _sysdiag_report(request: Request) -> dict[str, Any]:
        _require_admin(request)
        _, why, _ = policy.check(request.cookies.get(auth.SESSION_COOKIE))
        try:
            return sysd.report(viewer_reason=why)
        except sysdiag.Busy as e:
            raise HTTPException(429, str(e)) from None

    @app.get("/api/data/system")
    def data_system(request: Request) -> JSONResponse:
        return _nocache(_sysdiag_report(request))

    @app.get("/api/data/system/export")
    def data_system_export(request: Request, format: str = Query("json", pattern="^(json|md)$")) -> Response:
        """진단 결과 내려받기. 허용 목록(sysdiag.EXPORT_SPEC) 필드만 담는다."""
        e = sysdiag.export_json(_sysdiag_report(request))
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        if format == "md":
            body, mt, ext = sysdiag.export_markdown(e), "text/markdown; charset=utf-8", "md"
        else:
            import json as _json

            body, mt, ext = _json.dumps(e, ensure_ascii=False, indent=2), "application/json; charset=utf-8", "json"
        return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="stockapp-sysdiag-{stamp}.{ext}"',
                                                      "Cache-Control": "no-store"})

    @app.post("/api/data/system/nas-check")
    def data_system_nas_check(request: Request) -> JSONResponse:
        """관리자가 버튼을 눌렀을 때만 설정된 NAS MySQL 에 짧게 접속(SELECT VERSION()). 주소·포트를 받지 않는다."""
        _require_admin(request)
        try:
            r = sysd.check_nas()
        except sysdiag.Busy as e:
            raise HTTPException(429, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)",
                      (int(time.time()), "sysdiag-nas", "NAS 연결 확인 " + ("성공" if r.get("ok") else f"실패 {r.get('error_type')}")))
        return _nocache({"result": r})

    # ------------------------------------------------------------ 데이터 관리 > 수집 관리 > 데이터 추출 검증(STOCK-05). 관리자만
    # 화면을 열 때(GET)는 외부 공급처·NAS 에 연결하지 않는다. 외부 호출은 POST run(관리자 실행 버튼)에서만, 허용 목록 경로만.
    from .extract import report as _xreport
    from .extract import service as _xsvc
    from .live.quotes import quotes_db_path as _quotes_path

    def _ext_allowed() -> tuple[bool, str]:
        if not auth.enabled(app.state.auth):
            return False, "로그인 없는 서버에서는 실제 공급처에 연결하지 않습니다(시험용 설정만)"
        return macro_svc.allowed()

    xsvc = _xsvc.ExtractService(
        db=st.db, hub=hub, macro_svc=macro_svc, keys=key_store, yahoo_store=yahoo_svc.store,
        quotes_path=_quotes_path(st.settings) if st.live else None, md_svc=md_svc, transport=web_transport, external_allowed=_ext_allowed,
        collector=st.collector, toss_status=lambda: provider_hub.read_toss_status(_toss_db_path(st.settings)) if st.live else None,
        mode=st.settings.mode, enabled=st.settings.extract_enabled)
    app.state.extract = xsvc
    hub.dims_all = xsvc.dims_all

    def _xjob(jid: str):
        try:
            return xsvc.job(jid)
        except KeyError:
            raise HTTPException(404, "없는 실행(서버를 다시 시작하면 실행 결과는 지워지고 메타데이터 이력만 남습니다)") from None

    @app.get("/api/data/extract/catalog")
    def data_extract_catalog(request: Request) -> JSONResponse:
        """지표·공급처·추출 방식·최근 검증 메타데이터·공급처 상태(외부 호출·NAS 접속 없음)."""
        _require_admin(request)
        return _nocache(xsvc.catalog())

    @app.post("/api/data/extract/plan")
    def data_extract_plan(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """실행 전 계획: 대상 목록·예상 외부 호출 수(외부 호출 없음)."""
        _require_admin(request)
        try:
            return _nocache(xsvc.plan(body))
        except (ValueError, _allow.NotAllowed) as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/data/extract/run")
    def data_extract_run(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = _admin_sub(request)
        try:
            j = xsvc.start(body, by=who)
        except _xsvc.Busy as e:
            raise HTTPException(429, str(e)) from None
        except PermissionError as e:
            raise HTTPException(403, str(e)) from None
        except (ValueError, _allow.NotAllowed) as e:
            raise HTTPException(400, str(e)) from None
        st.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)",
                      (int(time.time()), "extract-run", f"데이터 추출 검증 실행 {j['id']} {body.get('mode')} {len(j['items'])}개"))
        return _nocache(j)

    @app.get("/api/data/extract/jobs/{jid}")
    def data_extract_job(jid: str, request: Request) -> JSONResponse:
        _require_admin(request)
        return _nocache(_xjob(jid).view())

    @app.post("/api/data/extract/jobs/{jid}/stop")
    def data_extract_stop(jid: str, request: Request) -> JSONResponse:
        _require_admin(request)
        _xjob(jid)
        return _nocache(xsvc.stop(jid))

    @app.post("/api/data/extract/jobs/{jid}/retry")
    def data_extract_retry(jid: str, request: Request) -> JSONResponse:
        who = _admin_sub(request)
        _xjob(jid)
        try:
            return _nocache(xsvc.retry_failed(jid, by=who))
        except _xsvc.Busy as e:
            raise HTTPException(429, str(e)) from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/data/extract/jobs/{jid}/item")
    def data_extract_item(jid: str, request: Request, key: str = Query(..., max_length=200)) -> JSONResponse:
        _require_admin(request)
        _xjob(jid)
        try:
            return _nocache(xsvc.item_detail(jid, key))
        except KeyError:
            raise HTTPException(404, "이 실행에 없는 항목") from None

    @app.get("/api/data/extract/jobs/{jid}/download")
    def data_extract_download(jid: str, request: Request, key: str = Query(..., max_length=200),
                              format: str = Query("csv", pattern="^(csv|json)$")) -> Response:
        """추출 자료 내려받기(개인 내부 활용). 이용조건에서 개인 조회가 '금지 확인'이면 막는다."""
        _require_admin(request)
        _xjob(jid)
        try:
            d = xsvc.item_detail(jid, key)
        except KeyError:
            raise HTTPException(404, "이 실행에 없는 항목") from None
        if not d["terms"]["download_allowed"]:
            raise HTTPException(403, "이 공급처 이용조건(개인 조회 금지 확인)으로 내려받기를 막았습니다")
        it = d["item"]
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        safe = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in f"{it['series_id']}-{it['provider_id']}")[:60]
        note = d["terms"]["note"]
        if format == "json":
            import json as _json

            body = _json.dumps({"series_id": it["series_id"], "provider": it["provider_id"], "code": it.get("code"), "unit": it.get("unit"),
                                "unit_source": it.get("unit_source"), "requested": [it.get("from"), it.get("to")], "received": [it.get("first"), it.get("last")],
                                "status": it.get("status_label"), "quality": (it.get("quality") or {}).get("summary"), "terms_note": note,
                                "rows": d["rows"]}, ensure_ascii=False, indent=1)
            return Response(body, media_type="application/json; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="extract-{safe}-{stamp}.json"', "Cache-Control": "no-store"})
        import csv as _csv
        import io as _io

        buf = _io.StringIO()
        w = _csv.writer(buf)
        w.writerow([f"# {it['series_id']} · {it['provider_id']} · 단위 {it.get('unit') or '미확인'} · {note}"])
        cols = ["date", "period", "value", "open", "high", "low", "volume", "realtime_start", "realtime_end"]
        use = [c for c in cols if any(r.get(c) is not None for r in d["rows"])] or ["date", "value"]
        w.writerow(use)
        for r in d["rows"]:
            w.writerow(["" if r.get(c) is None else r.get(c) for c in use])
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="extract-{safe}-{stamp}.csv"', "Cache-Control": "no-store"})

    @app.get("/api/data/extract/candidates")
    def data_extract_candidates(request: Request) -> JSONResponse:
        """장기 수집 후보·NAS 적재 준비 상태(STOCK-05A, 외부 호출·NAS 접속 없음)."""
        _require_admin(request)
        return _nocache(xsvc.candidates())

    @app.get("/api/data/extract/candidates/export")
    def data_extract_candidates_export(request: Request, format: str = Query("md", pattern="^(json|md)$")) -> Response:
        """대량 수집 가능 후보 목록 내려받기(시세 값 없음). 파일명 stock-06-candidates-YYYYMMDD-HHMMSS.{md|json}."""
        _require_admin(request)
        from stockp0.secrets import REDACTOR as _red

        from .extract import readiness as _rd

        c = xsvc.candidates()
        now = sysdiag.kst(int(time.time()))
        body = _rd.export_md(c, now) if format == "md" else _rd.export_json(c, now)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        mt = "text/markdown; charset=utf-8" if format == "md" else "application/json; charset=utf-8"
        return Response(_red.text(body), media_type=mt,
                        headers={"Content-Disposition": f'attachment; filename="stock-06-candidates-{stamp}.{format}"', "Cache-Control": "no-store"})

    @app.get("/api/data/extract/history")
    def data_extract_history(request: Request, limit: int = 100, series_id: str | None = Query(None, max_length=80)) -> JSONResponse:
        _require_admin(request)
        return _nocache({"history": xsvc.history(limit, series_id)})

    @app.get("/api/data/extract/report")
    def data_extract_report(request: Request, format: str = Query("md", pattern="^(json|md)$"), job: str | None = Query(None, max_length=60)) -> Response:
        """검증 보고서(시세 값 없음). 파일명 stock-extraction-check-YYYYMMDD-HHMMSS.{md|json}."""
        _require_admin(request)
        jv = _xjob(job).view() if job else None
        r = _xreport.build(xsvc.catalog(), jv, sysdiag.kst(int(time.time())))
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        if format == "md":
            body, mt = _xreport.markdown(r), "text/markdown; charset=utf-8"
        else:
            import json as _json

            body, mt = _json.dumps(r, ensure_ascii=False, indent=2), "application/json; charset=utf-8"
        return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="stock-extraction-check-{stamp}.{format}"',
                                                      "Cache-Control": "no-store"})

    def _x_ext(fn):
        try:
            return _nocache(fn())
        except PermissionError as e:
            raise HTTPException(403, str(e)) from None
        except _allow.NotAllowed as e:
            raise HTTPException(400, str(e)) from None
        except (_allow.CallLimit, _allow.Stopped) as e:
            raise HTTPException(429, str(e)) from None
        except Exception as e:  # noqa: BLE001
            from .extract.model import ExtractError as _XE

            if isinstance(e, _XE):
                raise HTTPException(502 if e.code not in ("no_cred", "invalid") else 400, f"{e.code}: {e.message}") from None
            raise

    @app.post("/api/data/extract/ecos/items")
    def data_extract_ecos_items(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """ECOS 통계표 항목 목록(관리자 버튼, 외부 호출 1회) — 통계 코드를 하드코딩하지 않고 확인하기 위함."""
        _require_admin(request)
        return _x_ext(lambda: _xsvc.ecos_items(xsvc, str(body.get("table") or "")))

    @app.post("/api/data/extract/ecos/tables")
    def data_extract_ecos_tables(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        _require_admin(request)
        return _x_ext(lambda: _xsvc.ecos_tables(xsvc, str(body.get("keyword") or "")))

    @app.post("/api/data/extract/fred/vintages")
    def data_extract_fred_vintages(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """ALFRED 발표판 날짜 목록(관리자 버튼, 외부 호출 1회)."""
        _require_admin(request)
        return _x_ext(lambda: _xsvc.fred_vintages(xsvc, str(body.get("series") or "")))

    # ------------------------------------------------------------ 데이터 관리 > 수집 관리 > 과거 데이터 수집(STOCK-06). 관리자만
    # 화면·계획은 외부 호출·NAS 0. 수집 요청은 운영 DB 대기열에만 넣고, 수신·NAS 적재는 별도 프로세스(stockapp md-backfill worker).
    from .backfill import routes as _bf_routes

    app.state.backfill = _bf_routes.register(app, db=st.db, hub=hub, xsvc=xsvc, md_svc=md_svc, settings=st.settings, require_admin=_require_admin,
                                             admin_sub=_admin_sub, nocache=_nocache, yahoo_path=yahoo_svc.store.path)

    # ------------------------------------------------------------ 데이터 관리 > 수집 관리 > 자동 수집 관리·누락 데이터 관리(STOCK-07). 관리자만
    # 화면·계획은 외부 호출·NAS 0. 실행 신호(n8n md-auto)는 대기열 등록만, 수신·NAS 적재·누락 기록은 수집 워커(stockapp md-auto worker).
    if st.settings.md_auto_enabled:
        from .autocollect import routes as _ac_routes

        app.state.autocollect = _ac_routes.register(app, db=st.db, bf=app.state.backfill, settings=st.settings, require_admin=_require_admin,
                                                    admin_sub=_admin_sub, nocache=_nocache)

    # ------------------------------------------------------------ 데이터 사전·보유 현황·관리 도움말(STOCK-09). 관리자만. 화면은 운영 DB 집계만 읽음
    if st.settings.data_catalog_enabled:
        from .analysis import config as _dc_cfg
        from .datacatalog import routes as _dc_routes
        from .datacatalog.service import CatalogService as _CatalogService

        _ac = getattr(app.state, "autocollect", None)

        def _dc_auto() -> dict[str, Any]:
            o = _ac.overview()
            return {"enabled": o["summary"]["enabled"], "collectable": o["summary"]["collectable"], "gaps": o["summary"]["gaps"],
                    "tick": o["last_tick"]["at_kst"], "paused": bool(o["paused"].get("paused")),
                    "worker": "실행 중" if (o.get("worker") or {}).get("alive") else "꺼짐"}

        def _dc_storage() -> list[dict[str, Any]]:
            paths = sysdiag.file_paths(_s, st.db.path if st.db.backend == "sqlite" else None)
            saved = md_svc.saved()
            return _storage_stores(_storage.local_report(paths=paths, data_dir=_s.data_dir, levels=_s.storage_levels, toss_keep_days=_s.toss_keep_1m_days,
                                                         hot_keep_days=_s.hot_retention_days, nas_snapshot=saved["last_ok"], temp_max_mb=_s.md_temp_max_mb), saved)

        catalog = app.state.data_catalog = _dc_routes.register(app, require_admin=_require_admin, nocache=_nocache, svc=_CatalogService(
            db=st.db, settings=_s, md_svc=md_svc, hub=hub, analysis_cfg=_dc_cfg.load(_s.md_analysis_config or None), wall=wall,
            auto_rows=_ac.plan_rows if _ac is not None and _ac.ready else None, auto_info=_dc_auto if _ac is not None else None, storage=_dc_storage,
            keep_days=lambda: storage_mgr.policy()["keep_days"], paths=sysdiag.file_paths(_s, st.db.path if st.db.backend == "sqlite" else None),
            open_db=(lambda: Database("sqlite", path=st.db.path)) if st.db.backend == "sqlite" and st.db.path not in (None, "", ":memory:") else None))

        def _dc_after_check(_r: dict[str, Any]) -> None:
            try:
                catalog.refresh()
            except RuntimeError:
                pass
        if st.live:
            app.state.nas_checked.append(_dc_after_check)      # NAS 상태 확인(매일 이관 뒤 포함)에 이어 바뀐 달만 다시 집계

    # ------------------------------------------------------------ AI 시장 사건 조사(STOCK-12). 웹은 AI 를 부르지 않는다(누니맥이 가져감)
    from .backfill.policy import link_datasets as _link_datasets

    def _ai_ok(sid: str, pid: str) -> bool:
        """외부 AI 전송 허용이 확인된 공급처·데이터 항목인지(항목을 모르면 차단)."""
        ds = _link_datasets().get((sid, pid))
        try:
            return ds is not None and hub.terms_allow(pid, "external_ai", ds)
        except (KeyError, ValueError):
            return False

    ai_svc = None
    if st.settings.md_ai_enabled:
        from .aistory import routes as _ai_routes
        from .aistory.service import AiStoryService as _AiStoryService

        ai_svc = app.state.aistory = _ai_routes.register(
            app, svc=_AiStoryService(db=st.db, cfg_path=st.settings.md_ai_config or None, now=wall, permitted=_ai_ok, agent=st.settings.md_ai_agent), env=keys_env,
            require_admin=_require_admin, admin_sub=_admin_sub, nocache=_nocache)

    # ------------------------------------------------------------ 시장 분석(STOCK-10·11). GET 은 저장된 결과만, NAS 읽기는 '분석 실행' 때만
    if st.settings.md_analysis_enabled:
        from .analysis import config as _an_config
        from .analysis import routes as _an_routes
        from .analysis.service import AnalysisService as _AnalysisService
        from .marketstory.factory import legacy_source as _legacy_source
        from .yahoo import DB_FILE as _YAHOO_FILE

        def _index_now(as_of: int) -> dict[str, Any] | None:
            """장중 코스피·코스닥(받은 시각 ≤ 기준시각). 합성 지수는 실제 시장 분석에 섞지 않는다."""
            if not st.live:
                return None
            from .live.quotes import quotes_db_path as _quotes_path
            from .marketstory import cal as _ms_cal
            from .marketstory import live as _ms_live

            return _ms_live.index_now(as_of, rows=lambda d: [(m, *x) for m, x in enumerate(st.repo.index_day(d)) if x is not None], cal=_ms_cal.load(st.db),
                                      quotes_path=_quotes_path(st.settings), index_code=str(st.settings.live_index_code))

        app.state.analysis = _an_routes.register(app, nocache=_nocache, svc=_AnalysisService(
            db=st.db, md=md_svc, cfg=_an_config.load(st.settings.md_analysis_config or None), now=st.clock.now, intraday=_index_now, permitted=_ai_ok,
            cache_keep=st.settings.md_analysis_cache_keep, events=ai_svc.case_events if ai_svc else None,
            legacy=_legacy_source(st.settings, st.db, hub, os.path.join(st.settings.data_dir, _YAHOO_FILE))))

        # -------------------------------------------------------- 시장 이야기(STOCK-13). GET 은 저장된 이야기만, 외부 AI 호출 없음
        if st.settings.md_story_enabled:
            from .marketstory import cal as _ms_cal
            from .marketstory import routes as _ms_routes
            from .marketstory.factory import calendar_service as _calendar_service
            from .marketstory.service import MarketStoryService as _MarketStoryService

            sched = _calendar_service(st.settings, st.db, ai_svc, st.clock.now)
            if sched is not None:
                from .marketcalendar import routes as _mc_routes

                app.state.marketcalendar = _mc_routes.register(app, svc=sched, require_admin=_require_admin, admin_sub=_admin_sub, nocache=_nocache)

            app.state.marketstory = _ms_routes.register(app, nocache=_nocache, svc=_MarketStoryService(
                db=st.db, analysis=app.state.analysis, ai=ai_svc, cal=lambda: _ms_cal.load(st.db), now=st.clock.now, schedule=sched))
            # 정해진 시각 생성(D-176): 스레드 시작은 stockapp serve 가 한다
            from .marketstory.schedule import StorySchedule as _StorySchedule
            from .marketstory.schedule import parse_times as _parse_times

            app.state.story_schedule = _StorySchedule(app.state.marketstory, _parse_times(st.settings.md_story_times), live=st.live)
            app.state.marketstory.next_auto = app.state.story_schedule.next_time

            @app.get("/api/data/story-readiness")
            def data_story_readiness(request: Request) -> JSONResponse:
                """시장 이야기 준비 진단(관리자, 운영 DB 기록만 — NAS·외부 호출 없음)."""
                from .marketstory import diag as _ms_diag

                _require_admin(request)
                ms = app.state.marketstory
                return _nocache(_ms_diag.report(db=st.db, catalog=xsvc.catalog(), analysis=app.state.analysis, ai=ai_svc, cal_basis=_ms_cal.basis(ms.cal(), ms.today()), now=ms.now(),
                                                 schedule=app.state.story_schedule.report()))

    # ------------------------------------------------------------ 정적 화면
    if os.path.isdir(STATIC_DIR) and os.path.exists(os.path.join(STATIC_DIR, "index.html")):
        assets = os.path.join(STATIC_DIR, "assets")
        if os.path.isdir(assets):
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        pwa_files = {
            "manifest.webmanifest": "application/manifest+json",
            "sw.js": "application/javascript; charset=utf-8",
            "pwa-192x192.png": "image/png",
            "pwa-512x512.png": "image/png",
            "pwa-maskable-512x512.png": "image/png",
            "apple-touch-icon.png": "image/png",
        }

        def add_pwa_route(name: str, media_type: str) -> None:
            def serve_pwa() -> FileResponse:
                file = os.path.join(STATIC_DIR, name)
                if not os.path.isfile(file):
                    raise HTTPException(404, "없는 파일")
                headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
                if name == "sw.js":
                    headers["Service-Worker-Allowed"] = "/"
                return FileResponse(file, media_type=media_type, headers=headers)

            app.add_api_route("/" + name, serve_pwa, methods=["GET", "HEAD"], include_in_schema=False)

        for pwa_name, pwa_type in pwa_files.items():
            add_pwa_route(pwa_name, pwa_type)

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404, "없는 API")
            p = os.path.join(STATIC_DIR, path)
            if path and os.path.isfile(p):
                return FileResponse(p)
            # 첫 문서는 늘 서버에 새 판이 있는지 묻게 한다(배포 뒤에도 휴대폰이 예전 화면을 보이지 않게). 이름에 해시가 있는 assets 는 그대로 둔다
            return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers={"Cache-Control": "no-cache"})
    else:
        @app.get("/", include_in_schema=False)
        def no_ui() -> dict[str, Any]:
            return {"note": "화면 빌드 없음. web/ 에서 npm run build 후 다시 시작", "api": "/docs"}

    return app
