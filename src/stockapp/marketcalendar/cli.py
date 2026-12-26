"""stockapp market-calendar: 시장 일정·만기일 비교 자료를 손으로 돌릴 때(평소에는 md-auto 워커가 같은 일을 한다)."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta
from typing import Any

from ..autocollect.markets import KST
from . import days, jobs, manual, stats, store


def _p(o: Any) -> None:
    print(json.dumps(o, ensure_ascii=False, indent=1, default=str))


def add_parser(add: Any) -> None:
    p = add("market-calendar", None, "시장 일정 확인·만기일 비교 자료(EVENT-01~05)")
    p.add_argument("action", choices=["status", "list", "collect", "preview", "stats", "compare", "import", "push", "pull"])
    p.add_argument("--yes", action="store_true", help="collect·stats·import·push·pull 을 실제로 쓰기")
    p.add_argument("--file", help="import: 확인한 일정 CSV")
    p.add_argument("--type", default="expiry_joint")
    p.add_argument("--index", default="KOSPI")
    p.add_argument("--years", type=int, default=5)
    p.add_argument("--day")


def run(a: Any, s: Any, db: Any) -> int:
    from ..backfill.cli import build
    from ..marketstory import cal as story_cal
    from ..marketstory import factory

    now = int(time.time())
    act = a.action
    if act == "status":
        _p({**jobs.status(db), "coverage": days.coverage(db)["coverage"]})
        return 0
    if act == "list":
        t = datetime.fromtimestamp(now, KST).date()
        svc = factory.calendar_service(s, db, None, time.time)
        _p([{k: x[k] for k in ("date", "time_kst", "title", "confidence_ko", "sid")} for x in svc.items(t, t + timedelta(days=61))] if svc else [])
        return 0
    if act == "compare":
        _p(stats.compare(db, story_cal.load(db), type_=a.type, code=a.index, years=a.years, as_of=now, day=a.day or datetime.fromtimestamp(now, KST).date().isoformat()))
        return 0
    if act == "import":
        text = (open(a.file, encoding="utf-8-sig") if a.file else sys.stdin).read()
        _p(manual.load(db, text, now, apply=a.yes))
        return 0
    parts = build(s, db)
    if act in ("push", "pull"):
        if parts["connect_nas"] is None:
            _p({"ok": False, "error": "NAS 미설정"})
            return 2
        nas = parts["connect_nas"]()
        r = store.pull(db, nas, dry_run=not a.yes) if act == "pull" else store.push(db, nas) if a.yes else {"dry_run": True, "waiting": int(db.scalar("SELECT COUNT(*) FROM mc_schedule WHERE synced_hash IS NULL OR synced_hash<>row_hash"))}
        _p(r)
        return 0
    if act in ("collect", "stats") and not a.yes:
        _p({"dry_run": True, "note": "실제로 받으려면 --yes. 무엇이 바뀔지만 보려면 preview"})
        return 0
    conn: list[Any] = []

    def read(fn: Any) -> Any:
        if not conn:
            conn.append(parts["connect_nas"]())
        return fn(conn[0])
    j = factory.calendar_jobs(s, db, parts, read if parts["connect_nas"] else None)
    _p(j.stats(now) if act == "stats" else j.collect(now, dry_run=act == "preview"))
    return 0


