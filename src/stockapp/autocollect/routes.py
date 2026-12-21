"""/api/data/autocollect/* · /api/data/gaps/* (STOCK-07, 관리자만) + 내부 실행 신호 md-auto(n8n, 기존 /api/internal/jobs/<job> 토큰 그대로).

GET 은 운영 DB 만 읽는다(외부 공급처·NAS 연결 없음). 쓰기는 운영 DB(일정 설정·대기열·무시 요청)에만 — NAS 쓰기·외부 호출은 수집 워커.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from ..backfill import store as S
from .gap_service import GapService
from .service import AutoService


def register(app: Any, *, db: Any, bf: Any, settings: Any, require_admin: Callable[[Request], None], admin_sub: Callable[[Request], str | None],
             nocache: Callable[[Any], JSONResponse]) -> AutoService:
    svc = AutoService(db=db, bf=bf, enabled=bool(getattr(settings, "md_auto_enabled", True)), scheduler=getattr(settings, "md_auto_scheduler", "n8n"),
                      tick_min=int(getattr(settings, "md_auto_tick_min", 15)), log_days=int(getattr(settings, "md_auto_log_days", 45)))
    gsvc = GapService(svc)

    def log(kind: str, detail: str) -> None:
        try:
            db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), kind, detail[:500]))
        except Exception:  # noqa: BLE001
            pass

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except S.Conflict as e:
            raise HTTPException(409, str(e)) from None
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 항목: {str(e)[:80]}") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    def sel(body: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if body.get("links"):
            out["links"] = [{"series_id": str(x["series_id"]), "provider_id": str(x["provider_id"])} for x in body["links"][:300]]
        for k in ("provider", "group", "scope"):
            if body.get(k):
                out[k] = str(body[k])
        return out

    # ------------------------------------------------------------ 자동 수집 관리(/data/schedule)
    @app.get("/api/data/autocollect/overview")
    def ac_overview(request: Request) -> JSONResponse:
        require_admin(request)
        return call(svc.overview)

    @app.post("/api/data/autocollect/preview")
    def ac_preview(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """실행 계획 미리보기(외부 호출 0·NAS 0·쓰기 0)."""
        require_admin(request)
        return call(lambda: svc.preview(body.get("providers") or None, body.get("series") or None))

    @app.post("/api/data/autocollect/enable")
    def ac_enable(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.set_enabled(bool(body.get("enabled")), by=who, **sel(body))
            log("md-auto", f"자동 수집 {'활성화' if body.get('enabled') else '중지'} {r['changed']}개(거절 {len(r['refused'])})")
            return r
        return call(run)

    @app.post("/api/data/autocollect/schedule")
    def ac_schedule(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.set_schedule(body.get("change") or {}, by=who, **sel(body))
            log("md-auto", f"일정 변경 {r['changed']}개: {', '.join(r['change'])}")
            return r
        return call(run)

    @app.post("/api/data/autocollect/restore")
    def ac_restore(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        admin_sub(request)
        return call(lambda: svc.restore_defaults(**sel(body)))

    @app.post("/api/data/autocollect/run-now")
    def ac_run_now(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.run_now(by=who, **sel(body))
            log("md-auto", f"즉시 수집 {r['tasks']}개(거절 {len(r['refused'])})")
            return r
        return call(run)

    @app.post("/api/data/autocollect/retry-failed")
    def ac_retry(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: svc.retry_failed(by=who, **sel(body or {})))

    @app.post("/api/data/autocollect/pause")
    def ac_pause(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.pause_all(bool(body.get("paused")), str(body.get("reason") or ""))
            log("md-auto", "전체 일시정지" if body.get("paused") else "전체 재개")
            return r
        return call(run)

    @app.post("/api/data/autocollect/tick")
    def ac_tick(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """관리자가 화면에서 '지금 자동 수집 판단 실행'(n8n 신호와 같은 동작, 대기열 등록만)."""
        admin_sub(request)
        return call(lambda: svc.tick(trigger="admin", providers=(body or {}).get("providers") or None, series=(body or {}).get("series") or None))

    @app.get("/api/data/autocollect/report")
    def ac_report(request: Request, period: str = "today", format: str = "json") -> Any:
        require_admin(request)
        if format == "md":
            try:
                return PlainTextResponse(svc.report_markdown(period), media_type="text/markdown; charset=utf-8",
                                         headers={"Content-Disposition": f'attachment; filename="auto-collection-{period}.md"', "Cache-Control": "no-store"})
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        return call(lambda: svc.report(period))

    @app.get("/api/data/autocollect/readiness")
    def ac_readiness(request: Request) -> JSONResponse:
        require_admin(request)
        return call(lambda: svc.overview()["readiness"])

    @app.get("/api/data/autocollect/calendar")
    def ac_calendar(request: Request) -> JSONResponse:
        require_admin(request)
        return call(svc.calendar_view)

    @app.get("/api/data/autocollect/link")
    def ac_link(request: Request, series_id: str, provider_id: str) -> JSONResponse:
        require_admin(request)

        def run() -> dict[str, Any]:
            r = next((x for x in svc.plan_rows() if x["series_id"] == series_id and x["provider_id"] == provider_id), None)
            if r is None:
                raise KeyError(f"{series_id}/{provider_id}")
            ev = S.link_events(db, series_id, provider_id, 40)
            return {"row": r, "events": ev, "tasks": [t for t in S.tasks(db, series_id=series_id, limit=40) if t["provider_id"] == provider_id][:20]}
        return call(run)

    # ------------------------------------------------------------ 누락 데이터 관리(/data/gaps)
    @app.get("/api/data/gaps/overview")
    def gaps_overview(request: Request) -> JSONResponse:
        require_admin(request)
        return call(gsvc.overview)

    @app.post("/api/data/gaps/scan")
    def gaps_scan(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: gsvc.scan(body, who))

    @app.post("/api/data/gaps/recollect")
    def gaps_recollect(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: gsvc.recollect(body, who))

    @app.post("/api/data/gaps/ignore")
    def gaps_ignore(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        admin_sub(request)
        return call(lambda: gsvc.note(body, "ignore"))

    @app.post("/api/data/gaps/unignore")
    def gaps_unignore(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        admin_sub(request)
        return call(lambda: gsvc.note(body, "unignore"))

    @app.post("/api/data/gaps/auto-repair")
    def gaps_auto_repair(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: svc.set_schedule({"auto_repair": bool(body.get("enabled"))}, by=who, **sel(body)))

    @app.get("/api/data/gaps/history")
    def gaps_history(request: Request, series_id: str, provider_id: str) -> JSONResponse:
        require_admin(request)
        return call(lambda: gsvc.history(series_id, provider_id))

    # ------------------------------------------------------------ 내부 실행 신호(n8n → /api/internal/jobs/md-auto, 기존 토큰 검사 그대로)
    def internal(payload: dict[str, Any] | None) -> dict[str, Any]:
        if svc.scheduler != "n8n":
            return {"ok": True, "skipped": "scheduler", "message": "일정 주체가 수집 워커(STOCKAPP_MD_AUTO_SCHEDULER=worker)라 n8n 신호는 무시합니다"}
        p = payload or {}
        return svc.tick(trigger="n8n", providers=p.get("providers") or None, series=p.get("series") or None, dry_run=bool(p.get("dry_run")))

    app.state.extra_jobs["md-auto"] = internal
    app.state.gaps = gsvc
    return svc
