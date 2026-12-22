"""/api/data/storage/manage/* (STOCK-08, 관리자만). GET 은 NAS 에 접속하지 않는다."""

from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse

from .service import Conflict, StorageManager

P = "/api/data/storage/manage"


def register(app: Any, *, svc: StorageManager, db: Any, md_svc: Any, require_admin: Callable[[Request], None], admin_sub: Callable[[Request], str | None],
             nocache: Callable[[Any], JSONResponse]) -> StorageManager:
    def log(detail: str) -> None:
        db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), "storage-manage", detail[:500]))

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except Conflict as e:
            raise HTTPException(409, str(e)) from None
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None

    def dates(body: dict[str, Any]) -> list[str]:
        v = body.get("dates")
        if not isinstance(v, list):
            raise ValueError("dates 는 날짜 목록이어야 합니다")
        return [str(x)[:10] for x in v[:60]]

    @app.get(P)
    def sm_overview(request: Request) -> JSONResponse:
        require_admin(request)
        return call(svc.overview)

    @app.post(P + "/preview")
    def sm_preview(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        require_admin(request)
        return call(lambda: svc.preview(int(body["keep_days"]) if body.get("keep_days") else None))

    @app.put(P + "/policy")
    def sm_policy(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def fn() -> Any:
            r = svc.set_policy(int(body.get("keep_days") or 0), who)
            log(f"토스 1분봉 정리 기준 보관기간 → {r['keep_days']}거래일(자동 삭제 없음)")
            return r
        return call(fn)

    @app.post(P + "/verify")
    def sm_verify(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: svc.start("verify", {"dates": svc._dates({"dates": dates(body)})}, who))

    @app.post(P + "/resend")
    def sm_resend(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def fn() -> Any:
            r = svc.start("resend", {"dates": svc._dates({"dates": dates(body)})}, who)
            log(f"토스 1분봉 차이 난 종목 다시 보내기 {', '.join(r['params']['dates'])}")
            return r
        return call(fn)

    @app.post(P + "/cleanup")
    def sm_cleanup(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)

        def fn() -> Any:
            r = svc.request_cleanup(keep=int(body.get("keep_days") or 0), dates=dates(body), token=str(body.get("token") or ""),
                                    confirm=str(body.get("confirm") or ""), by=who)
            log(f"토스 1분봉 로컬 정리 실행 {', '.join(r['params']['dates'])}")
            return r
        return call(fn)

    @app.post(P + "/measure")
    def sm_measure(request: Request) -> JSONResponse:
        require_admin(request)
        return call(lambda: {"saved": svc.measure(), "trend": svc.trend()})

    @app.post("/api/data/history/minutes")
    def sm_minutes(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """토스 1분봉 통합 조회: 최근은 OVH, 정리한 날·지난 날은 NAS. 못 읽은 기간은 missing 으로 알린다."""
        require_admin(request)
        from .. import mdquery
        from ..mdnas import NasUnavailable, timed_query

        def fn() -> Any:
            sym, a, b = str(body.get("symbol") or "").strip().upper()[:20], str(body.get("from") or ""), str(body.get("to") or "")
            if not sym.isalnum():
                raise ValueError("종목코드를 확인하세요")

            def q(sql: str, p: tuple) -> list[tuple]:
                return md_svc.read(lambda nas, lim, k: timed_query(nas, sql, p, limit_s=lim, killer=k))
            r = mdquery.read_minute_range(sym, a, b, local_path=svc.toss, nas_query=q if md_svc.enabled and md_svc.configured else None)
            limit = max(1, min(int(body.get("limit") or 5000), 20000))
            return {**r, "rows": r["rows"][:limit], "total_rows": len(r["rows"]), "truncated": len(r["rows"]) > limit}
        try:
            return call(fn)
        except NasUnavailable as e:
            raise HTTPException(503, str(e)) from None

    return svc
