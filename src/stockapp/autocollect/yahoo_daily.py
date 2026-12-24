"""야후 원자재 9종 매일 자동 수집(D-172, 사용자 결정). 수집 워커가 자동 수집 task 를 실행할 때만 부른다.

- 순서: 야후에서 최근 구간을 받아 yahoo.db 에 저장(기존 화면·시장 이야기가 읽는 곳) → 기존 이관 경로(yahoo_migrate.run_task)가 NAS 에 적재.
  yahoo.db 저장을 먼저 하므로 NAS 가 끊겨 있어도 그날 값은 남는다.
- 목표일(마감이 지난 거래일) 뒤의 행은 저장하지 않는다. 장이 열려 있는 동안의 값이 종가로 남지 않게 하기 위해서다.
- 요청은 허용 목록 전송 계층과 하루 호출 상한(backfill.plan.PROFILES)을 거친다. 외부 공개·외부 AI 전달 금지(D-029)는 그대로다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from ..backfill import store as S
from ..backfill.engine import Pause, TaskError
from ..backfill.yahoo_migrate import PID, symbol_map
from ..extract import allowlist as AL
from ..yahoo import YahooClient, YahooError, YahooStore
from . import state as A

_KIND = {"no_data": "empty"}      # YahooError.kind → 수집 오류 분류(그 밖에는 이름이 같다)


class _Metered:
    """요청마다 호출 상한·간격을 세는 전송 계층. YahooClient 가 전송 예외를 통신 오류로 바꾸므로 상한·중지는 따로 남긴다."""

    def __init__(self, inner: Any, budget: AL.Budget) -> None:
        self.inner, self.budget = inner, budget
        self.stopped: Exception | None = None

    def request(self, *a: Any) -> Any:
        try:
            self.budget.spend(PID)
        except (AL.CallLimit, AL.Stopped) as e:
            self.stopped = e
            raise
        return self.inner.request(*a)


def _epoch(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def collect(w: Any, t: dict[str, Any]) -> None:
    w._permission(t)
    ok, why = w.external_allowed()
    if not ok:
        raise TaskError("blocked", why, retryable=False)
    sid = t["series_id"]
    sym = {v: k for k, v in symbol_map().items()}.get(sid)
    path = getattr(w.yahoo, "path", None)
    if not sym or not path:
        raise TaskError("not_supported", "야후 자동 수집 대상 지표가 아니거나 yahoo.db 경로가 없음", retryable=False)
    cfg = A.config(w.db, sid, PID)
    store = YahooStore(path)
    try:
        held = store.q("SELECT MIN(trade_date) AS a, MAX(trade_date) AS b FROM yahoo_daily WHERE symbol=?", (sym,))[0]
        frm, to = date.fromisoformat(t["target_from"]), date.fromisoformat(t["target_to"])
        if t["mode"] == "auto" and held["b"]:      # yahoo.db 가 NAS 보다 뒤처져 있으면 그 사이도 메운다
            frm = min(frm, date.fromisoformat(held["b"]) - timedelta(days=int(cfg.get("overlap") or 0)))
        frm = min(max(frm, to - timedelta(days=int(cfg.get("max_catchup_days") or 400))), to)
        n = _receive(w, t, store, sym, frm, to)
    finally:
        store.close()
    if t["mode"] == "auto":
        # NAS 에 이 연결의 자료가 없으면 yahoo.db 보유분 전체를 함께 옮긴다(최근 한 달만 들어가 분석 이력이 짧아지지 않게)
        first = frm.isoformat() if w._last_date(sid, PID) else min(held["a"] or frm.isoformat(), frm.isoformat())
        if first < t["target_from"]:
            S.update_task(w.db, int(t["id"]), target_from=first)
            t["target_from"] = first
    S.add_event(w.db, t, "plan", seg=(frm.isoformat(), to.isoformat()), n=n, detail=f"야후에서 {n}일 받아 yahoo.db 에 저장 → NAS 적재 {t['target_from']}~{t['target_to']}")


def _receive(w: Any, t: dict[str, Any], store: YahooStore, sym: str, frm: date, to: date) -> int:
    budget = w._budget(PID)
    tr = _Metered(w.ctx_factory(budget).tr, budget)
    now = int(w.wall())
    try:
        got = YahooClient(tr, sleep=w.sleep).fetch(sym, _epoch(frm - timedelta(days=1)), _epoch(to + timedelta(days=2)))
        rows = [r for r in got["rows"] if frm.isoformat() <= r["date"] <= to.isoformat()]
        if not rows:
            raise YahooError("받은 일별 자료가 없습니다", kind="no_data")
    except YahooError as e:
        if isinstance(tr.stopped, AL.CallLimit):
            raise Pause("queued", f"야후 하루 호출 상한({w.caps.get(PID)}회) 도달 — 내일 이어받기") from None
        if tr.stopped is not None:
            raise Pause("queued", "워커 종료 — 다음 실행에서 이어받기") from None
        store.mark_failed(sym, "자동", str(e), now)
        raise TaskError(_KIND.get(e.kind, e.kind), str(e)) from None
    finally:
        used = budget.used.get(PID, 0)
        w._add_calls(PID, used)
        S.bump_task(w.db, int(t["id"]), calls=used)
    store.save(sym, rows, got["meta"], "자동", now)
    return len(rows)
