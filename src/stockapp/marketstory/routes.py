"""/api/market-stories/* — 시험 운영 중 화면 조회는 로그인 없이 보기에서도 허용(auth.GUEST_STORY_READ). 만들기·계산·조사 요청은 로그인 필요.

GET 은 운영 DB 만 읽는다. NAS 를 읽는 것은 이야기 만들기·사건 앞뒤 변화 계산(POST)뿐이고 외부 AI 는 어디에서도 직접 부르지 않는다."""

from __future__ import annotations

import threading
from typing import Any, Callable

from fastapi import Body, HTTPException
from fastapi.responses import JSONResponse

from ..aistory import config as C
from ..aistory.policy import Refused
from ..aistory.queue import Conflict
from ..analysis.service import NotReady
from .service import MarketStoryService


def register(app: Any, *, svc: MarketStoryService, nocache: Callable[[Any], JSONResponse]) -> MarketStoryService:
    busy = threading.Lock()

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except NotReady as e:
            return nocache({"empty": True, "code": e.code, "reason": str(e)})
        except Conflict as e:
            raise HTTPException(409, str(e)) from None
        except (ValueError, Refused) as e:
            raise HTTPException(400, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 자료: {str(e)[:80]}") from None

    def ev() -> Any:
        if svc.ai is None:
            raise HTTPException(404, "사건 기록 기능이 꺼져 있습니다")
        return svc.ai

    @app.get("/api/market-stories/story")
    def ms_story(date: str | None = None, t: str | None = None, phase: str | None = None, id: str | None = None) -> JSONResponse:
        return call(lambda: svc.story({"date": date, "t": t, "phase": phase, "id": id}))

    @app.post("/api/market-stories/build")
    def ms_build(body: dict[str, Any] = Body(default={})) -> JSONResponse:
        def go() -> dict[str, Any]:
            if not busy.acquire(blocking=False):
                raise NotReady("busy", "다른 이야기를 만드는 중입니다. 잠시 뒤 다시 눌러 주세요.")
            try:
                return svc.generate({"date": body.get("date"), "phase": body.get("phase"), "time": body.get("time")}, by="member")
            finally:
                busy.release()
        return call(go)

    @app.get("/api/market-stories/archive")
    def ms_archive(month: str | None = None) -> JSONResponse:
        return call(lambda: svc.archive(month))

    @app.get("/api/market-stories/events")
    def ms_events(year: int | None = None, country: str | None = None, category: str | None = None, market: str | None = None, importance: int | None = None, q: str | None = None,
                  page: int = 1) -> JSONResponse:
        a = ev()
        if year is not None and not 1950 <= year <= 2100:
            raise HTTPException(400, "연도 범위 오류")
        return call(lambda: {**a.events.search(year=year, country=country, category=category, market=market, importance=importance, q=q, page=max(1, min(page, 10000))),
                             "options": {"countries": C.COUNTRIES, "categories": C.CATEGORIES, "markets": C.MARKETS}})

    @app.get("/api/market-stories/events/{eid}")
    def ms_event(eid: str) -> JSONResponse:
        ev()
        return call(lambda: svc.event_detail(eid))

    @app.post("/api/market-stories/events/{eid}/market")
    def ms_event_market(eid: str) -> JSONResponse:
        ev()
        return call(lambda: svc.event_market(eid))

    @app.post("/api/market-stories/research")
    def ms_research(body: dict[str, Any] = Body(...)) -> JSONResponse:
        ev()
        return call(lambda: svc.research(str(body.get("date") or "")))

    return svc
