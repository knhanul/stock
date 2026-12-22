"""관리자 AI 관리(/api/data/ai/*)와 누니맥 연동(/api/internal/ai/*).

연동 API 는 전용 토큰(X-AI-Client-Token = STOCKAPP_AI_CLIENT_TOKEN)만 받는다. n8n 내부 토큰과 섞어 쓰지 않는다. 토큰이 없거나 짧으면 꺼진 상태(503)다.
"""

from __future__ import annotations

import hmac
from typing import Any, Callable, Mapping

from fastapi import Body, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from . import config as C
from .queue import Conflict
from .service import CLIENT_RE, AiStoryService

TOKEN_ENV = "STOCKAPP_AI_CLIENT_TOKEN"


def register(app: Any, *, svc: AiStoryService, env: Mapping[str, Any], require_admin: Callable[[Request], None], admin_sub: Callable[[Request], str | None],
             nocache: Callable[[Any], JSONResponse]) -> AiStoryService:
    from stockp0.secrets import REDACTOR

    want = str(env.get(TOKEN_ENV) or "").strip()
    if want:
        REDACTOR.register(want)

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except Conflict as e:
            raise HTTPException(409, str(e)) from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 항목: {str(e)[:80]}") from None

    # ------------------------------------------------------------ 누니맥 연동 프로그램
    def client(token: str | None) -> None:
        if len(want) < 24:
            raise HTTPException(503, f"AI 연동 꺼짐({TOKEN_ENV} 미설정 또는 24자 미만)")
        if not token or not hmac.compare_digest(token.encode(), want.encode()):
            raise HTTPException(401, "연동 토큰 불일치")

    @app.post("/api/internal/ai/tasks/claim")
    def ai_claim(body: dict[str, Any] = Body(default={}), x_ai_client_token: str | None = Header(default=None)) -> JSONResponse:
        client(x_ai_client_token)
        cid = str(body.get("client_id") or "")
        if not CLIENT_RE.fullmatch(cid):
            raise HTTPException(400, "client_id 형식 오류")
        return call(lambda: svc.poll(cid, str(body.get("version") or "")[:40] or None, str(body["agent"])[:64] if body.get("agent") is not None else None))

    @app.post("/api/internal/ai/tasks/{tid}/heartbeat")
    def ai_heartbeat(tid: int, body: dict[str, Any] = Body(...), x_ai_client_token: str | None = Header(default=None)) -> JSONResponse:
        client(x_ai_client_token)
        return call(lambda: {"lease_until": svc.queue.extend(tid, str(body.get("claim_token") or ""), svc.cfg(), svc.now())})

    @app.post("/api/internal/ai/tasks/{tid}/result")
    def ai_result(tid: int, body: dict[str, Any] = Body(...), x_ai_client_token: str | None = Header(default=None)) -> JSONResponse:
        client(x_ai_client_token)
        return call(lambda: svc.submit(tid, body))

    @app.post("/api/internal/ai/tasks/{tid}/fail")
    def ai_fail(tid: int, body: dict[str, Any] = Body(...), x_ai_client_token: str | None = Header(default=None)) -> JSONResponse:
        client(x_ai_client_token)
        return call(lambda: {"state": svc.queue.fail(tid, str(body.get("claim_token") or ""), str(body.get("error_kind") or "agent"), svc.cfg(), svc.now())})

    # ------------------------------------------------------------ 관리자(/data/ai)
    @app.get("/api/data/ai/overview")
    def ai_overview(request: Request) -> JSONResponse:
        require_admin(request)
        return call(lambda: {**svc.overview(), "token_ready": len(want) >= 24, "token_env": TOKEN_ENV})

    @app.post("/api/data/ai/settings")
    def ai_settings(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        admin_sub(request)
        return call(lambda: {"cfg": svc.set_cfg(body)})

    @app.post("/api/data/ai/preview")
    def ai_preview(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """실제로 나갈 요청문 전체와 뺀 자료(보내지도 저장하지도 않음)."""
        require_admin(request)
        return call(lambda: svc.prepare(str(body.get("kind") or ""), body))

    @app.post("/api/data/ai/tasks")
    def ai_create(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        who = admin_sub(request)
        return call(lambda: svc.request(str(body.get("kind") or ""), body, origin="admin", by=who, force=body.get("force") is True))

    @app.post("/api/data/ai/tasks/{tid}/{action}")
    def ai_task_action(tid: int, action: str, request: Request) -> JSONResponse:
        admin_sub(request)

        def run() -> dict[str, Any]:
            if action == "cancel":
                svc.queue.cancel(tid, svc.now())
            elif action == "retry":
                svc.queue.retry(tid, svc.cfg(), svc.now())
            else:
                raise KeyError(action)
            return {"task": svc.task_view(svc.queue.get(tid))}
        return call(run)

    @app.get("/api/data/ai/results/{rid}")
    def ai_result_view(rid: str, request: Request) -> JSONResponse:
        require_admin(request)
        return call(lambda: svc.result_view(rid))

    @app.post("/api/data/ai/events/{eid}/review")
    def ai_review(eid: str, request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """재검토: state(none·confirmed·hidden) 또는 source(url_hash)+ok."""
        admin_sub(request)

        def run() -> dict[str, Any]:
            if body.get("source"):
                svc.events.confirm_source(eid, str(body["source"]), body.get("ok") is True, svc.now())
            else:
                svc.events.review(eid, str(body.get("state") or ""), svc.now())
            return {"event": svc.events.view(svc.events.get(eid))}
        return call(run)

    app.state.ai_labels = C.STATE_KO
    return svc
