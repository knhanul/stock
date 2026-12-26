"""/api/market-stories/calendar* (회원) · /api/data/market-calendar* (관리자). GET 은 운영 DB 와 규칙 파일만 읽고 수집을 부르지 않는다."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Body, HTTPException, Request
from fastapi.responses import JSONResponse

from ..backfill import store as S
from . import days, jobs, manual, sources, stats, store
from .service import CalendarService, kst


def register(app: Any, *, svc: CalendarService, require_admin: Callable[[Request], None], admin_sub: Callable[[Request], str | None], nocache: Callable[[Any], JSONResponse]) -> CalendarService:
    db = svc.db

    def call(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return nocache(fn())
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"없는 일정: {str(e)[:80]}") from None

    @app.get("/api/market-stories/calendar")
    def mc_list(start: str, end: str, date: str | None = None, t: str | None = None) -> JSONResponse:
        return call(lambda: svc.listing(start, end, d=date, t=t))

    @app.get("/api/market-stories/calendar/detail")
    def mc_detail(sid: str, date: str | None = None, t: str | None = None) -> JSONResponse:
        return call(lambda: svc.detail(sid[:80], d=date, t=t))

    @app.get("/api/market-stories/calendar/stats")
    def mc_stats(type: str, index: str = "KOSPI", years: int = 5, day: str | None = None, date: str | None = None, t: str | None = None) -> JSONResponse:
        return call(lambda: svc.stats(type, index, years, day=day, d=date, t=t))

    @app.get("/api/market-stories/calendar/tags")
    def mc_tags(dates: str) -> JSONResponse:
        return call(lambda: svc.day_tags([x for x in dates.split(",") if x]))

    # ------------------------------------------------------------ 관리자(자동 수집 화면의 '시장 일정')
    @app.get("/api/data/market-calendar")
    def mc_status(request: Request) -> JSONResponse:
        require_admin(request)

        def go() -> dict[str, Any]:
            m = jobs.status(db)
            f = lambda x: kst(x, "%Y-%m-%d %H:%M") if x else None  # noqa: E731
            src = [{"key": k, "name": v.get("name"), "last_try_kst": f(v.get("last_try")), "last_ok_kst": f(v.get("last_ok")), "error": v.get("error"), "blocked": v.get("blocked"), "until": v.get("until"), "n": v.get("n"),
                    "changed": v.get("changed"), "missing": v.get("missing") or []} for k, v in (m.get("sources") or {}).items()]
            r, st, now = m.get("last_result") or {}, m.get("stats") or {}, svc.now()
            unknown = svc.listing(kst(now), kst(now + 61 * 86400))["calendar_unknown"]
            return {"ready": store.has_tables(db), "last_try_kst": f(m.get("last_try")), "last_ok_kst": f(m.get("last_ok")), "next": f"매일 {jobs.COLLECT}(실패하면 {'·'.join(jobs.RETRY)} 다시), 만기일 비교 자료는 거래일 {jobs.STATS_FROM}부터",
                    "sources": src, "conflicts": r.get("conflicts") or [], "calendar_conflicts": m.get("calendar_conflicts") or [], "changes": r.get("changes") or [], "unknown_from": unknown[0] if unknown else None, "unknown_days": len(unknown),
                    "stats": {"at_kst": f(st.get("at")), "ok_kst": f(st.get("ok_at")), "error": st.get("error"), "complete": st.get("complete"), "coverage": days.coverage(db)["coverage"] if store.has_tables(db) else {}},
                    "nas": {**(m.get("nas") or {}), "at": f((m.get("nas") or {}).get("at"))}, "request": S.load_meta(db, jobs.META_REQUEST) or None, "preview": S.load_meta(db, "mc.preview"), "file_only": [v[0] for v in sources.FILE_ONLY.values()]}
        return call(go)

    @app.post("/api/data/market-calendar/request")
    def mc_request(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """다시 확인(collect)·미리보기(preview)·비교 자료 다시 계산(stats). 실제 외부 확인은 수집 워커가 한다."""
        who = admin_sub(request)
        return call(lambda: jobs.request(db, str(body.get("kind") or ""), svc.now(), who))

    @app.post("/api/data/market-calendar/import")
    def mc_import(request: Request, body: dict[str, Any] = Body(...)) -> JSONResponse:
        """확인한 일정 파일 넣기. apply 가 참일 때만 쓴다."""
        admin_sub(request)
        text = str(body.get("text") or "")
        if len(text) > 200_000:
            raise HTTPException(413, "파일이 너무 큽니다")
        return call(lambda: manual.load(db, text, svc.now(), apply=bool(body.get("apply"))))

    return svc
