"""/api/data/catalog/* (STOCK-09, 관리자만). GET 은 운영 DB 집계만 읽고 NAS·외부에 접속하지 않는다."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse

from .items import CATEGORIES
from .service import Busy, CatalogService

P = "/api/data/catalog"


def register(app: Any, *, svc: CatalogService, require_admin: Callable[[Request], None], nocache: Callable[[Any], JSONResponse]) -> CatalogService:
    @app.get(P)
    def dc_overview(request: Request) -> JSONResponse:
        require_admin(request)
        return nocache(svc.overview())

    @app.get(P + "/years")
    def dc_years(request: Request, y0: int = 2000, y1: int = 9999, category: str | None = None) -> JSONResponse:
        require_admin(request)
        if category and category not in CATEGORIES:
            raise HTTPException(400, "없는 분류입니다")
        return nocache(svc.years(y0, y1, category))

    @app.get(P + "/help")
    def dc_help(request: Request) -> JSONResponse:
        require_admin(request)
        return nocache(svc.help())

    @app.get(P + "/status")
    def dc_status(request: Request) -> JSONResponse:
        require_admin(request)
        return nocache(svc.status())

    @app.post(P + "/refresh")
    def dc_refresh(request: Request, body: dict[str, Any] = Body(default={})) -> JSONResponse:
        """보유 집계 갱신(NAS 읽기만, 뒤에서 실행)."""
        require_admin(request)
        try:
            return nocache(svc.refresh(full=bool(body.get("full"))))
        except Busy as e:
            raise HTTPException(409, str(e)) from None

    @app.get(P + "/items/{item}")
    def dc_item(request: Request, item: str) -> JSONResponse:
        require_admin(request)
        try:
            return nocache(svc.detail(item))
        except KeyError:
            raise HTTPException(404, "등록되지 않은 데이터입니다") from None

    @app.get(P + "/items/{item}/months")
    def dc_months(request: Request, item: str, year: int) -> JSONResponse:
        require_admin(request)
        if not 1950 <= year <= 2100:
            raise HTTPException(400, "연도를 확인해 주세요")
        try:
            return nocache(svc.months(item, year))
        except KeyError:
            raise HTTPException(404, "등록되지 않은 데이터입니다") from None

    return svc
