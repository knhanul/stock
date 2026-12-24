"""홈 첫 화면용 읽기 전용 요약: 장 구분(서버 시계·거래일 달력)과 관찰 상태.

아무것도 쓰지 않는다. 관찰은 /watch 와 같은 계산(monitor.watch_view)을 알림 생성 없이 실행한다.
관찰 목록은 사용자별 주인이 없는 공용 목록이므로, 로그인하지 않은 손님에게는 항목도 개수도 돌려주지 않는다.
"""

from __future__ import annotations

import threading
import time
from datetime import date
from typing import Any

from . import monitor, watchlist
from .marketstory import cal as mcal
from .repo import Ctx, Repo
from .timeutil import kst

PHASE_KO = {"pre": "장전", "intraday": "장중", "post": "장 마감 뒤", "closed": "휴장"}
CAL_TTL_S = 300
TOP_WATCH = 3


class CalendarCache:
    """거래일 달력은 하루에 거의 바뀌지 않으므로 몇 분 동안 재사용한다(홈 갱신마다 전체 날짜를 훑지 않음)."""

    def __init__(self, db: Any, ttl_s: int = CAL_TTL_S) -> None:
        self.db, self.ttl_s = db, ttl_s
        self._lock = threading.Lock()
        self._at = 0.0
        self._cal: Any = None

    def get(self) -> Any:
        with self._lock:
            if self._cal is None or time.monotonic() - self._at > self.ttl_s:
                self._cal, self._at = mcal.load(self.db), time.monotonic()
            return self._cal


def session(repo: Repo, ctx: Ctx, cal: Any) -> dict[str, Any]:
    """기준 시각의 장 구분. 실시간은 서버 시계의 오늘, 시각 고정·재생은 고른 날짜로 판단한다."""
    now = kst(ctx.as_of)
    today = now[:10] if ctx.mode == "live" else ctx.date
    b = mcal.basis(cal, date.fromisoformat(today))
    minute = int(now[11:13]) * 60 + int(now[14:16])
    if b["status"] == "closed":
        phase = "closed"
    else:
        phase = "pre" if minute < 540 else "intraday" if minute < 930 else "post"
    waiting = phase in ("intraday", "post") and ctx.date != today     # 거래 시간인데 오늘 자료가 아직 없음
    return {"today": today, "date": ctx.date, "as_of_kst": now, "phase": phase, "label": PHASE_KO[phase], "waiting": waiting,
            "calendar": b["status"], "calendar_label": b["label"], "replayable": ctx.date in repo.days()}


def _line(it: dict[str, Any]) -> dict[str, Any]:
    last = it["transitions"][-1] if it["transitions"] else None
    return {"watch_id": it["watch_id"], "symbol": it["symbol"], "name": it["name"], "strategy_name": it["strategy_name"], "version": it["version"],
            "last_price": it["last_price"], "change_pct": it["change_pct"], "state": it["state"], "bucket": it["bucket"], "last_change_kst": it["last_change_kst"], "change_reason": (last or {}).get("reason") or None,
            "remaining": it["remaining"], "hold_reason": it["hold_reason"], "data_state": it["data_state"]["state"]}


def watch_summary(repo: Repo, ctx: Ctx, *, allowed: bool) -> dict[str, Any]:
    """관찰 요약(최근에 상태가 바뀐 순 3건). 알림 행·반복 억제 수를 만들거나 바꾸지 않는다."""
    if not allowed:
        return {"allowed": False}
    ws = watchlist.active(repo.db, ctx.date, carry=repo.watch_carry)
    items = [monitor.watch_view(repo, ctx, w, make_alerts=False) for w in ws]
    for it in items:
        it["bucket"] = monitor._bucket(it)
    counts = {b: sum(1 for it in items if it["bucket"] == b) for b in ("충족", "근접", "무효", "지연", "관찰 중")}
    items.sort(key=lambda it: (it["last_change_kst"] or "", -it["watch_id"]), reverse=True)
    return {"allowed": True, "total": len(items), "summary": counts, "items": [_line(it) for it in items[:TOP_WATCH]]}
