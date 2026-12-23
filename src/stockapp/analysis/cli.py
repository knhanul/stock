"""`stockapp md-analysis` — 분석 특징값(NAS md_feature_daily) 계산. 외부 공급처 호출 없음.

  plan    원본이 바뀐 지표와 다시 계산할 대상(쓰기 없음)
  build   계산·적재. --yes 가 없으면 plan 과 같다 [--series ID,..] [--full] [--loop-min N: N 분마다 반복]
  state   기준시점 시장 요약을 화면 없이 출력 [--phase pre|intraday|post] [--date] [--time]
"""

from __future__ import annotations

import json
import time
from typing import Any

from .. import mdnas
from ..archive import NasStore, connect_mysql, nas_config
from . import config, store


def _p(x: Any) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=2, default=str))


def add_parser(add: Any) -> None:
    sp = add("md-analysis", None, "시장 분석 특징값 계산·NAS 적재와 요약 출력(STOCK-10)")
    sp.add_argument("action", choices=["plan", "build", "state"])
    sp.add_argument("--yes", action="store_true", help="build 를 실제로 실행(NAS 쓰기)")
    sp.add_argument("--full", action="store_true", help="바뀌지 않은 지표도 전체 다시 계산")
    sp.add_argument("--series", help="지표 ID 목록(쉼표)")
    sp.add_argument("--loop-min", dest="loop_min", type=int, default=0, help="이 간격(분)으로 반복 실행")
    sp.add_argument("--phase", choices=["pre", "intraday", "post"])
    sp.add_argument("--date")
    sp.add_argument("--time")


def run(a: Any, s: Any, db: Any) -> int:
    nc = nas_config()
    if not (nc.configured and s.md_nas_enabled):
        _p({"ok": False, "error": "NAS 미설정(NAS_STOCK_DB_*) 또는 기능 꺼짐"})
        return 2
    cfg = config.load(s.md_analysis_config or None)

    def connect() -> Any:
        return connect_mysql(nc, connect_timeout=s.md_nas_connect_timeout_s, read_timeout=int(s.md_nas_query_timeout_s) + 120)
    if a.action == "state":
        from ..backfill.cli import build as build_parts
        from ..marketstory.factory import legacy_source
        from .service import AnalysisService, NotReady

        md = mdnas.MdNasService(enabled=True, configured=True, connect=connect, db=db, query_limit_s=max(30.0, s.md_nas_query_timeout_s))
        try:
            parts = build_parts(s, db)
            _p(AnalysisService(db=db, md=md, cfg=cfg, now=time.time, legacy=legacy_source(s, db, parts["hub"], parts["yahoo_path"])).run_state({"phase": a.phase, "date": a.date, "time": a.time}))
        except NotReady as e:
            _p({"ok": False, "code": e.code, "error": str(e)})
            return 2
        return 0
    ids = [x.strip() for x in (a.series or "").split(",") if x.strip()] or None
    if ids and (bad := set(ids) - set(store.analysis_series())):
        raise ValueError(f"분석 대상이 아닌 지표: {sorted(bad)}")
    while True:
        rc = 0
        try:
            nas = NasStore(mdnas.with_retry(connect, retries=s.md_nas_retries), "mysql")
            try:
                _p(store.build(nas, margin_min=int(cfg["market_margin_min"]), receipt_h=float(cfg["receipt_window_h"]), series=ids, dry_run=a.action == "plan" or not a.yes, full=a.full,
                               say=lambda m: print(m, flush=True)))
            except BaseException:
                nas.rollback()
                raise
            finally:
                nas.close()
        except Exception as e:  # noqa: BLE001
            if mdnas.classify(e) == "unknown":
                raise
            _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, nc.host)})
            rc = 1
        if a.loop_min <= 0 or not a.yes:
            return rc
        time.sleep(max(1, a.loop_min) * 60)
