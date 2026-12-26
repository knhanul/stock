"""/api/market-analysis/* — 시험 운영 중 과거 유사 시장 화면의 조회만 로그인 없이 허용(auth.GUEST_STORY_READ). 그 밖의 조회와 분석 실행은 로그인 필요.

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

    # ---- 과거 유사 시장(STOCK-11)
    @app.get("/api/market-analysis/options")
    def an_options() -> JSONResponse:
        return call(svc.catalog)

    @app.get("/api/market-analysis/latest")
    def an_latest() -> JSONResponse:
        return call(lambda: svc.latest_similar() or {"empty": True, "code": "none", "reason": "아직 분석한 결과가 없습니다. 조건을 고르고 '분석 실행'을 눌러 주세요."})

    @app.post("/api/market-analysis/run")
    def an_run(body: dict[str, Any] = Body(default={})) -> JSONResponse:
        return call(lambda: svc.run_similar(body))

    @app.get("/api/market-analysis/result/{key}")
    def an_result(key: str) -> JSONResponse:
        return call(lambda: svc.result(key))

    @app.get("/api/market-analysis/brief/{key}")
    def an_brief(key: str, audience: str = "internal") -> JSONResponse:
        """STOCK-12 전달용 구조화 결과. 보내지 않고 만들기만 한다. 외부용은 이용조건 확인된 값만."""
        if audience not in ("internal", "external"):
            raise HTTPException(400, "audience 는 internal·external")
        return call(lambda: svc.brief(key, external=audience == "external"))

    return svc
