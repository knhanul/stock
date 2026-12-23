"""/api/data/backfill/* · /api/data/terms/* (STOCK-06). 관리자만(STOCKAPP_OPS_ADMIN_SUBS, 설정이 없으면 차단 — api._require_admin).

GET 은 운영 DB 만 읽는다(외부 공급처·NAS 연결 없음). NAS 읽기는 POST 버튼(상세 NAS·새로고침·야후 미리보기·검증)에서만, 읽기 전용.
웹은 NAS 에 쓰지 않는다 — 수집 요청은 대기열(bf_job·bf_task)에만 넣고, 수집 워커 프로세스가 적재한다.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import mdnas
from . import policy as POL
from . import store as S
from .service import BackfillService


def register(app: Any, *, db: Any, hub: Any, xsvc: Any, md_svc: Any, settings: Any, require_admin: Callable[[Request], None],
             admin_sub: Callable[[Request], str | None], nocache: Callable[[Any], JSONResponse], yahoo_path: str | None) -> BackfillService:
    svc = BackfillService(db=db, xsvc=xsvc, hub=hub, md_svc=md_svc, yahoo_path=yahoo_path, enabled=bool(getattr(settings, "md_backfill_enabled", True)),
                          settings={"intensity": getattr(settings, "md_backfill_intensity", "normal"), "quiet": getattr(settings, "md_backfill_quiet", ""),
                                    "enabled": bool(getattr(settings, "md_backfill_enabled", True)), "index_code": getattr(settings, "live_index_code", "001")})

    def log(kind: str, detail: str) -> None:
        try:
            db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), kind, detail[:500]))
        except Exception:  # noqa: BLE001
            pass

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except mdnas.NasUnavailable as e:
            raise HTTPException(503, {"error_kind": e.kind, "error_kind_ko": mdnas.ERROR_KIND_KO.get(e.kind, e.kind),
                                      "message": f"NAS 확인 실패 — {mdnas.ERROR_KIND_KO.get(e.kind, e.kind)}"}) from None
        except S.Conflict as e:
            raise HTTPException(409, str(e)) from None
        except PermissionError as e:
            raise HTTPException(409, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 항목: {str(e)[:80]}") from None
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # ------------------------------------------------------------ 과거 데이터 수집 화면
    @app.get("/api/data/backfill/overview")
    def bf_overview(request: Request) -> JSONResponse:
        """요약·대상 목록·작업·워커 상태(외부 호출·NAS 0)."""
        require_admin(request)
        return call(svc.overview)

    @app.post("/api/data/backfill/plan")
    def bf_plan(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """계획 미리보기(외부 호출·NAS 0)."""
        require_admin(request)
        return call(lambda: svc.plan(body))

    @app.post("/api/data/backfill/jobs")
    def bf_enqueue(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.enqueue(body, who)
            log("md-backfill", f"수집 요청 {r['job_id']} task {r['tasks']}개({body.get('scope') or 'selected'}, {body.get('period')}, {body.get('mode')})")
            return r
        return call(run)

    @app.get("/api/data/backfill/jobs/{job_id}")
    def bf_job(job_id: str, request: Request) -> JSONResponse:
        require_admin(request)
        return call(lambda: svc.job_detail(job_id))

    @app.post("/api/data/backfill/jobs/{job_id}/{action}")
    def bf_control(job_id: str, action: str, request: Request) -> JSONResponse:
        admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.control(job_id, action)
            log("md-backfill", f"{job_id} {action} ({r['tasks_changed']}개)")
            return r
        return call(run)

    @app.get("/api/data/backfill/detail")
    def bf_detail(request: Request, series_id: str, provider_id: str) -> JSONResponse:
        """지표 상세(운영 DB 의 수집 이력·오류만, NAS 0)."""
        require_admin(request)
        return call(lambda: svc.detail(series_id, provider_id))

    @app.post("/api/data/backfill/detail/nas")
    def bf_detail_nas(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """지표 상세의 NAS 읽기(관리자 버튼): summary(연도별 건수·누락·수집 기록) · page(값 목록 100행 이하) · chart(최대 600점)."""
        require_admin(request)
        return call(lambda: svc.detail_nas(str(body.get("series_id") or ""), str(body.get("provider_id") or ""), str(body.get("what") or "summary"),
                                           body.get("args") or {}))

    @app.post("/api/data/backfill/nas-refresh")
    def bf_nas_refresh(request: Request) -> JSONResponse:
        """NAS 보유 요약 새로고침(관리자 버튼, 읽기 전용)."""
        admin_sub(request)
        return call(svc.refresh_snapshot)

    @app.post("/api/data/backfill/yahoo/preview")
    def bf_yahoo_preview(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """yahoo.db → NAS 이관 미리보기(yahoo.db 읽기 전용, NAS 읽기 전용). 야후에 요청하지 않음."""
        require_admin(request)
        return call(lambda: svc.yahoo_preview(with_nas=bool((body or {}).get("with_nas", True))))

    @app.post("/api/data/backfill/yahoo/verify")
    def bf_yahoo_verify(request: Request) -> JSONResponse:
        require_admin(request)
        return call(svc.yahoo_verify)

    @app.post("/api/data/backfill/convert/preview")
    def bf_convert_preview(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """보유 분봉 → 일별 집계 미리보기(NAS·운영 DB 읽기 전용)."""
        require_admin(request)
        return call(lambda: svc.convert_preview(body or {}))

    @app.post("/api/data/backfill/convert/run")
    def bf_convert_run(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """변환 대기 작업 만들기(NAS 쓰기는 수집 워커). 장기 저장이 막힌 공급처면 이유와 함께 거절."""
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = svc.convert_enqueue(body or {}, who)
            log("md-backfill", f"보유 분봉 변환 요청 {r['job_id']} task {r['tasks']}개")
            return r
        return call(run)

    # ------------------------------------------------------------ 이용조건 일괄 관리(데이터 공급처 화면)
    @app.get("/api/data/terms/candidates")
    def terms_candidates(request: Request) -> JSONResponse:
        """정책 후보(그록봇 조사, 검토용)와 현재 값 비교 — 자동 적용 없음."""
        require_admin(request)
        return call(lambda: {"providers": POL.candidates_view(hub), "rule": "후보는 검토용입니다. 미리보기 → 확인 값으로 적용할 때만 기록됩니다. 미확인은 허용으로 바꾸지 않습니다."})

    @app.post("/api/data/terms/candidate-changes")
    def terms_candidate_changes(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """후보를 변경 목록으로(쓰기 없음). 개별 검토 대상은 include_review=true 일 때만."""
        require_admin(request)
        return call(lambda: {"changes": POL.candidate_changes(str(body.get("provider") or ""), include_review=bool(body.get("include_review")),
                                                              items=body.get("items") or None)})

    @app.post("/api/data/terms/preview")
    def terms_preview(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        require_admin(request)
        return call(lambda: POL.preview(hub, xsvc, body.get("changes") or []))

    @app.post("/api/data/terms/apply")
    def terms_apply(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def run() -> dict[str, Any]:
            r = POL.apply(hub, body.get("changes") or [], str(body.get("token") or ""), who)
            log("provider-terms", f"이용조건 일괄 적용 {r['applied']}건({', '.join(r['providers'])})")
            return r
        return call(run)

    return svc
