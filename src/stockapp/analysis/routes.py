"""/api/market-analysis/* — 로그인 회원만(로그인 없이 보기에서는 auth.GUEST_BLOCK_GET 이 막음: 공급처 원본·야후 파생값 외부 공개 금지).

GET 은 운영 DB 캐시만 읽는다. NAS 읽기는 '분석 실행'(POST) 뿐이고 외부 공급처 호출은 없다."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Body, HTTPException
from fastapi.responses import JSONResponse

from .service import AnalysisService, NotReady


def register(app: Any, *, svc: AnalysisService, nocache: Callable[[Any], JSONResponse]) -> AnalysisService:
    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except NotReady as e:
            return nocache({"empty": True, "code": e.code, "reason": str(e)})
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 결과: {str(e)[:80]}") from None

    @app.get("/api/market-analysis/state")
    def an_state() -> JSONResponse:
        """마지막으로 계산한 시장 상태(NAS 접속 없음)."""
        return call(lambda: svc.latest("state") or {"empty": True, "code": "none", "reason": "아직 분석한 결과가 없습니다."})

    @app.post("/api/market-analysis/state")
    def an_state_run(body: dict[str, Any] = Body(default={})) -> JSONResponse:
        return call(lambda: svc.run_state(body))

    return svc
