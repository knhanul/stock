"""`stockapp market-story` — 시장 사건·이야기의 NAS 보관. 외부 AI·공급처 호출 없음.

  status  옮기지 않은 행 수(쓰기 없음)
  sync    운영 DB → NAS(--yes 일 때만 쓰기)
  pull    NAS → 운영 DB 로 없는 행만 되살리기(--yes 일 때만 쓰기)
  build   이야기 만들기(NAS 읽기, 운영 DB 에 저장, --yes 필요). --date·--phase 로 과거 시점을 고른다
  auto    지금 구분의 이야기를 자료가 바뀐 때만 만들기(--yes 필요). 평소에는 수집 워커가 한다
"""

from __future__ import annotations

import json
from typing import Any

from .. import mdnas
from ..archive import NasStore, connect_mysql, nas_config
from . import sync


def _p(x: Any) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=2, default=str))


def add_parser(add: Any) -> Any:
    sp = add("market-story", None, "시장 사건·이야기(STOCK-12·13): status · build --yes · sync --yes · pull --yes")
    sp.add_argument("action", choices=["status", "sync", "pull", "build", "auto"])
    sp.add_argument("--yes", action="store_true", help="실제로 쓰기")
    sp.add_argument("--date", help="build: YYYY-MM-DD(기본 오늘)")
    sp.add_argument("--phase", choices=["pre", "intraday", "post"], help="build: 장전·장중·장후(기본 지금)")
    return sp


def nas_connect(s: Any) -> Any:
    nc = nas_config()
    if not (nc.configured and s.md_nas_enabled):
        return None
    return lambda: connect_mysql(nc, connect_timeout=s.md_nas_connect_timeout_s, read_timeout=int(s.md_nas_query_timeout_s) + 120)


def _build(a: Any, s: Any, db: Any) -> int:
    from ..analysis.service import NotReady
    from ..backfill.cli import build as build_parts
    from ..marketstory import factory

    if not a.yes:
        _p({"dry_run": True, "note": "이야기를 만들려면 --yes(NAS 는 읽기만, 외부 AI 호출 없음)"})
        return 0
    svc = factory.make(s, db, build_parts(s, db))
    try:
        r = svc.auto() if a.action == "auto" else {"ok": True, **svc.generate({"date": a.date, "phase": a.phase}, by="cli")}
    except NotReady as e:
        r = {"ok": False, "code": e.code, "error": str(e)}
    _p(r)
    return 0 if r["ok"] else 1


def run(a: Any, s: Any, db: Any) -> int:
    if a.action == "status" or (a.action == "sync" and not a.yes):
        _p({"dry_run": True, "pending": sync.pending(db)})
        return 0
    if a.action in ("build", "auto"):
        return _build(a, s, db)
    con = nas_connect(s)
    if con is None:
        _p({"ok": False, "error": "NAS 미설정(NAS_STOCK_DB_*) 또는 기능 꺼짐"})
        return 2
    try:
        nas = NasStore(mdnas.with_retry(con, retries=s.md_nas_retries), "mysql")
        try:
            r = sync.push(db, nas) if a.action == "sync" else sync.pull(db, nas, dry_run=not a.yes)
        finally:
            nas.close()
    except Exception as e:  # noqa: BLE001
        if (kind := mdnas.classify(e)) == "unknown":
            raise
        _p({"ok": False, "error_kind": kind, "error": mdnas.safe_error(e, nas_config().host)})
        return 1
    _p(r)
    return 0 if r.get("ok", True) else 1
