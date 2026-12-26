"""`stockapp md-auto` (STOCK-07). 자동 수집·누락 복구 명령(기존 md-backfill 명명 규칙을 따름).

  worker           수집 워커(상시). md-backfill worker 의 확장판 — 과거 일괄 수집 task 도 함께 처리(둘을 동시에 띄우지 않음, 잠금 1개)
  status           자동 수집 요약·워커·마지막 실행 신호(운영 DB 만, 외부·NAS 0)
  due              실행 예정 작업 조회(지금 실행 대상 + 다음 실행 예정)
  plan             자동 수집 대상 계산(실행 계획 미리보기, 쓰기 0) [--provider P,..] [--series S,..]
  tick             자동 수집 실행 신호 1회(대기열 등록만) [--provider] [--series] [--dry-run]
  run              tick + 워커 1회(대기 작업이 빌 때까지) — 수동 즉시 실행
  gaps-scan        누락 구간 탐색 요청(외부 호출 0) [--links S@P,..|--all] [--start --end]
  gaps-repair      누락 구간 복구 요청(워커 요약의 열린 누락) [--links S@P,..]
  pause · resume   전체 자동 수집 중지·재개(대기 중 자동 수집 작업도 함께)
  enable · disable 지표별 자동 수집 켜기·끄기 [--links|--provider|--group|--all] (켜기는 수집 가능 지표만)
  report           관리자 보고서 [--period today|yesterday|7d|30d] [--format md|json] [--out 파일]
  readiness        오늘의 시장 이야기 준비 현황
  calendar-show    시장별 최근 거래일 판정·마감 시각(현지·한국, 서머타임)
  calendar-import  공식 거래일 자료(CSV) → NAS md_market_calendar (--market --file --source, --yes 일 때만 쓰기)
  calendar-refresh NAS 달력 최근 구간 → 운영 DB 요약(읽기 전용)
"""

from __future__ import annotations

import csv
import json
import os
import signal
import sys
import time
from datetime import date
from typing import Any

from ..backfill import cli as bfcli


def _p(x: Any) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=2, default=str))


def _links(s: str | None) -> list[dict[str, str]]:
    return [{"series_id": x.split("@")[0], "provider_id": x.split("@")[1]} for x in (s or "").split(",") if "@" in x]


def _csv(s: str | None) -> list[str] | None:
    v = [x.strip() for x in (s or "").split(",") if x.strip()]
    return v or None


def services(s: Any, db: Any) -> tuple[dict[str, Any], Any, Any]:
    from .gap_service import GapService
    from .service import AutoService

    parts = bfcli.build(s, db)
    bf = bfcli.service(s, db, parts)
    svc = AutoService(db=db, bf=bf, enabled=s.md_auto_enabled, scheduler=s.md_auto_scheduler, tick_min=s.md_auto_tick_min, log_days=s.md_auto_log_days)
    return parts, svc, GapService(svc)


def make_worker(s: Any, db: Any, parts: dict[str, Any], svc: Any, *, intensity: str | None = None, quiet: str | None = None, after_idle: Any = None, extra: Any = None) -> Any:
    from ..extract.adapters import Ctx
    from .worker import AutoWorker
    from datetime import datetime
    from zoneinfo import ZoneInfo

    xsvc, msvc = parts["xsvc"], parts["macro"]

    def ctx_factory(budget: Any) -> Any:
        ok, why = msvc.allowed()
        return Ctx(budget=budget, transport=parts["tr"], today=datetime.now(ZoneInfo("Asia/Seoul")).date(), external_ok=ok, external_reason=why,
                   key=xsvc._key, cred=xsvc._cred, macro_svc=msvc, db=db, yahoo_store=None, use_nas=False)

    class _Y:
        path = parts["yahoo_path"]

    tick = (lambda: svc.tick(trigger="worker")) if s.md_auto_scheduler == "worker" else None
    w = AutoWorker(db=db, connect_nas=parts["connect_nas"], ctx_factory=ctx_factory, hub=parts["hub"], external_allowed=msvc.allowed,
                      intensity=intensity or s.md_backfill_intensity, quiet=s.md_backfill_quiet if quiet is None else quiet, poll_s=s.md_backfill_poll_s,
                      yahoo_store=_Y(), after_task=lambda: svc.reconcile(), tick=tick, tick_every_s=s.md_auto_tick_min * 60 if tick else 0, after_idle=after_idle, extra=extra)
    w.index_code = s.live_index_code
    return w


def run(a: Any, s: Any, db: Any, *, after_idle: Any = None, extra: Any = None) -> int:
    """after_idle(parts): 상시 워커가 대기 작업을 모두 끝낸 뒤 부를 일, extra(parts, nas_call): 1분마다 볼 부가 일(시장 일정). stockapp/cli.py 가 붙임."""
    from ..backfill import store as S
    from . import state as A

    if not (S.has_tables(db) and A.has_tables(db)):
        _p({"ok": False, "error": "운영 DB 마이그레이션 007·008 미적용"})
        return 2
    parts, svc, gsvc = services(s, db)
    act = a.action
    sel: dict[str, Any] = {}
    if a.links:
        sel["links"] = _links(a.links)
    if a.provider and act in ("enable", "disable"):
        sel["provider"] = a.provider
    if a.group:
        sel["group"] = a.group
    if a.all:
        sel["scope"] = "all"
    if act == "status":
        o = svc.overview()
        _p({"summary": o["summary"], "paused": o["paused"], "worker": o["worker"], "scheduler": o["scheduler"], "last_tick": o["last_tick"],
            "tick_stale": o["tick_stale"], "status_counts": o["status_counts"], "runs": o["runs"][:5], "readiness": o["readiness"]["summary"]})
        return 0
    if act == "due":
        p = svc.preview(_csv(a.provider), _csv(a.series))
        _p({"due_now": p["items"], "upcoming": p["upcoming"]})
        return 0
    if act == "plan":
        _p(svc.preview(_csv(a.provider), _csv(a.series)))
        return 0
    if act in ("tick", "run"):
        r = svc.tick(trigger="cli", providers=_csv(a.provider), series=_csv(a.series), dry_run=a.dry_run)
        out: dict[str, Any] = {"tick": r}
        if act == "run" and not a.dry_run:
            w = make_worker(s, db, parts, svc)
            try:
                out["worker"] = w.run(once=True, max_loops=a.max_loops)
            except S.Conflict as e:
                out["worker"] = {"ok": False, "error": str(e) + " — 이미 떠 있는 워커가 처리합니다"}
        _p(out)
        return 0 if r.get("ok") else 1
    if act == "gaps-scan":
        _p(gsvc.scan({"links": sel.get("links"), "scope": "all" if a.all else None, "start": a.start, "end": a.end}, "cli"))
        return 0
    if act == "gaps-repair":
        ov = gsvc.overview()
        ks = {(x["series_id"], x["provider_id"]) for x in sel.get("links") or []}
        items = [r for r in ov["rows"] if r["state"] == "open" and (not ks or (r["series_id"], r["provider_id"]) in ks)]
        if not items:
            _p({"ok": True, "note": "열린 누락 없음(워커 요약 기준). 먼저 gaps-scan"})
            return 0
        _p(gsvc.recollect({"items": items}, "cli"))
        return 0
    if act in ("pause", "resume"):
        _p(svc.pause_all(act == "pause", a.reason or ""))
        return 0
    if act in ("enable", "disable"):
        _p(svc.set_enabled(act == "enable", by="cli", **sel))
        return 0
    if act == "report":
        if a.format == "md":
            txt = svc.report_markdown(a.period)
        else:
            txt = json.dumps(svc.report(a.period), ensure_ascii=False, indent=2, default=str)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(txt)
            _p({"ok": True, "out": a.out})
        else:
            print(txt)
        return 0
    if act == "readiness":
        _p(svc.overview()["readiness"])
        return 0
    if act == "calendar-show":
        _p(svc.calendar_view(a.days))
        return 0
    if act == "calendar-refresh":
        w = make_worker(s, db, parts, svc)
        _p(w.refresh_calendar())
        return 0
    if act == "calendar-import":
        return calendar_import(a, parts)
    if act == "worker":
        w = make_worker(s, db, parts, svc, intensity=a.intensity, quiet=a.quiet, after_idle=(lambda: after_idle(parts)) if after_idle else None,
                        extra=(lambda call: extra(parts, call)) if extra else None)

        def _stop(*_: Any) -> None:
            w.stop_event.set()
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        if parts["connect_nas"] is not None and not a.once:
            try:
                parts_svc = bfcli.service(s, db, parts)
                parts_svc.refresh_snapshot()
            except Exception as e:  # noqa: BLE001
                print(f"# 시작 시 NAS 요약 실패({type(e).__name__}) — 작업은 계속", file=sys.stderr)
        try:
            r = w.run(once=a.once, max_loops=a.max_loops)
        except S.Conflict as e:
            _p({"ok": False, "error": str(e)})
            return 3
        _p({"ok": True, **r})
        return 0
    return 2


def calendar_import(a: Any, parts: dict[str, Any]) -> int:
    """CSV 열: trade_date,is_open[,close_local][,holiday_reason]. 공식 자료(거래소 휴장일 공지 등)를 관리자가 옮긴 것만 넣는다."""
    from .. import mdnas
    from .markets import MARKET_BY_ID

    m = MARKET_BY_ID.get(a.market or "")
    if m is None:
        _p({"ok": False, "error": f"시장 id 를 고르세요: {', '.join(MARKET_BY_ID)}"})
        return 2
    if not a.file or not os.path.isfile(a.file):
        _p({"ok": False, "error": "--file CSV 가 없습니다"})
        return 2
    rows, bad = [], []
    now = int(time.time())
    with open(a.file, encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            try:
                d = date.fromisoformat(str(r["trade_date"]).strip()).isoformat()
                o = int(str(r["is_open"]).strip())
                if o not in (0, 1):
                    raise ValueError("is_open 은 0·1")
                cl = (r.get("close_local") or "").strip() or m.close_local
                ol = m.open_local
                oa, ca = mdnas.session_bounds(d, m.tz, ol, cl) if o else (None, None)
                rows.append((m.id, d, o, ol if o else None, cl if o else None, oa, ca, 1 if (o and cl != m.close_local) else 0,
                             ((r.get("holiday_reason") or "").strip()[:200] or None), m.tz, (a.source or "관리자 가져오기")[:100], "official", now))
            except (KeyError, ValueError) as e:
                bad.append({"line": i + 2, "error": str(e)[:100]})
    out = {"market": m.id, "rows": len(rows), "bad": bad[:20], "open": sum(1 for r in rows if r[2] == 1), "closed": sum(1 for r in rows if r[2] == 0),
           "early_close": sum(1 for r in rows if r[7]), "dry_run": not a.yes}
    if bad or not a.yes or not rows:
        out["note"] = "형식 오류가 있으면 쓰지 않습니다. 실제로 넣으려면 --yes" if bad or not a.yes else "넣을 행 없음"
        _p(out)
        return 1 if bad else 0
    if parts["connect_nas"] is None:
        _p({**out, "ok": False, "error": "NAS 접속 정보 미설정"})
        return 2
    nas = parts["connect_nas"]()
    try:
        cols = ["market_id", "trade_date", "is_open", "open_local", "close_local", "open_at", "close_at", "early_close", "holiday_reason", "tz", "source",
                "verify_status", "updated_at"]
        mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, "md_market_calendar", cols, ["market_id", "trade_date"], cols[2:]), rows)
        nas.commit()
    finally:
        nas.close()
    _p({**out, "ok": True})
    return 0


def add_parser(add: Any) -> None:
    acts = ["worker", "status", "due", "plan", "tick", "run", "gaps-scan", "gaps-repair", "pause", "resume", "enable", "disable", "report", "readiness",
            "calendar-show", "calendar-import", "calendar-refresh"]
    sp = add("md-auto", None, "자동 수집·누락 복구(STOCK-07): " + " · ".join(acts))
    sp.add_argument("action", choices=acts)
    sp.add_argument("--once", action="store_true")
    sp.add_argument("--max-loops", dest="max_loops", type=int)
    sp.add_argument("--intensity", choices=["normal", "low"])
    sp.add_argument("--quiet", help="쉬는 시간(한국 시각 평일 HH:MM-HH:MM)")
    sp.add_argument("--provider", help="특정 공급처만(쉼표로 여러 개)")
    sp.add_argument("--series", help="특정 지표만(쉼표로 여러 개)")
    sp.add_argument("--links", help="SERIES@PROVIDER,…")
    sp.add_argument("--group", choices=list("ABCDEFG"))
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--dry-run", dest="dry_run", action="store_true")
    sp.add_argument("--start")
    sp.add_argument("--end")
    sp.add_argument("--reason")
    sp.add_argument("--period", default="today", choices=["today", "yesterday", "7d", "30d"])
    sp.add_argument("--format", default="md", choices=["md", "json"])
    sp.add_argument("--out")
    sp.add_argument("--days", type=int, default=10)
    sp.add_argument("--market")
    sp.add_argument("--file")
    sp.add_argument("--source", help="calendar-import 출처(예: 'NYSE Holidays 2027, 확인 2026-12-21')")
    sp.add_argument("--yes", action="store_true")
