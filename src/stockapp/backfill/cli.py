"""`stockapp md-backfill` (STOCK-06). 수집 워커와 운영자 명령.

  worker         수집 워커(상시). 대기 작업을 하나씩(동시 1개) 수신 → 검증 → NAS 적재 → 검증 → 기록. --once 는 대기 작업이 빌 때까지 한 번
  status         작업·워커·하루 호출 수(운영 DB 만, 외부·NAS 0)
  plan           계획 미리보기(외부·NAS 0)
  enqueue        대기 작업 만들기(--yes 일 때만). 실제 수신은 워커
  control        작업 일시정지·이어받기·중지·실패 재시도
  snapshot       NAS 보유 요약 새로고침(NAS 읽기 전용)
  convert-preview  보유 분봉(토스·키움 지수) → 일별 집계 미리보기(읽기 전용) [--mode new|full] [--start --end] [--links IDX.KR.KOSPI@toss,…]
  convert        같은 조건으로 변환 대기 작업 만들기(--yes 일 때만). NAS 쓰기는 worker. 장기 저장이 막힌 공급처는 이유를 알리고 만들지 않음
  yahoo-preview  yahoo.db → NAS 이관 미리보기(yahoo.db·NAS 읽기 전용, 야후 요청 없음)
  yahoo-verify   이관 검증(건수·기간·중복·NULL·날짜별 값)
"""

from __future__ import annotations

import json
import os
import signal
import sys
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def _p(x: Any) -> None:
    print(json.dumps(x, ensure_ascii=False, indent=2, default=str))


def build(s: Any, db: Any) -> dict[str, Any]:
    """웹과 같은 구성(공급처 키·허용 목록 전송 계층·이용조건). 외부 호출은 하지 않는다(만들기만)."""
    from stockp0.http import UrllibTransport

    from .. import macro, mdnas, provider_hub
    from ..archive import NasStore, connect_mysql, nas_config
    from ..extract import allowlist as AL
    from ..extract.service import ExtractService
    from ..provider_keys import ProviderKeyStore
    from ..yahoo import DB_FILE, YahooStore

    keys = ProviderKeyStore(db, os.environ)
    tr = AL.GuardedTransport(UrllibTransport())
    msvc = macro.MacroService(s, kiwoom_stored=macro.stored_kospi_daily(db), keys=keys, environ=os.environ, transport=tr)
    hub = provider_hub.ProviderHub(db, keys, msvc, env=os.environ, yahoo_status=lambda: [], collector=lambda: {}, collector_raw=lambda: None,
                                   toss_status=lambda: None, transport=tr)
    cfg = nas_config()

    def connect():
        return connect_mysql(cfg, connect_timeout=s.md_nas_connect_timeout_s, read_timeout=int(s.md_nas_query_timeout_s) + 120)

    md = mdnas.MdNasService(enabled=s.md_nas_enabled, configured=cfg.configured, db=db, query_limit_s=max(30.0, s.md_nas_query_timeout_s),
                            connect=connect if cfg.configured else None, gate=mdnas.NasGate(cooldown_s=s.md_nas_cooldown_s))
    xsvc = ExtractService(db=db, hub=hub, macro_svc=msvc, keys=keys, md_svc=md, transport=tr, external_allowed=msvc.allowed, mode=s.mode,
                          yahoo_store=YahooStore(os.path.join(s.data_dir, DB_FILE)))      # 보유 확인용(파일이 있을 때만 열린다)
    return {"keys": keys, "tr": tr, "macro": msvc, "hub": hub, "xsvc": xsvc, "md": md, "nas_cfg": cfg,
            "connect_nas": (lambda: NasStore(mdnas.with_retry(connect, retries=s.md_nas_retries), "mysql")) if cfg.configured and s.md_nas_enabled else None,
            "yahoo_path": os.path.join(s.data_dir, DB_FILE)}


def make_worker(s: Any, db: Any, parts: dict[str, Any], *, intensity: str | None = None, quiet: str | None = None) -> Any:
    from ..extract.adapters import Ctx
    from .engine import Worker

    xsvc, msvc = parts["xsvc"], parts["macro"]

    def ctx_factory(budget: Any) -> Any:
        ok, why = msvc.allowed()
        return Ctx(budget=budget, transport=parts["tr"], today=datetime.now(KST).date(), external_ok=ok, external_reason=why, key=xsvc._key,
                   cred=xsvc._cred, macro_svc=msvc, db=db, yahoo_store=None, use_nas=False)

    class _Y:   # 야후 이관은 파일 경로만 쓴다(YahooStore 를 열지 않음 — 열면 파일을 만들기 때문)
        path = parts["yahoo_path"]

    w = Worker(db=db, connect_nas=parts["connect_nas"], ctx_factory=ctx_factory, hub=parts["hub"], external_allowed=msvc.allowed,
                  intensity=intensity or s.md_backfill_intensity, quiet=s.md_backfill_quiet if quiet is None else quiet, poll_s=s.md_backfill_poll_s,
                  yahoo_store=_Y())
    w.index_code = s.live_index_code
    return w


def service(s: Any, db: Any, parts: dict[str, Any]) -> Any:
    from .service import BackfillService

    return BackfillService(db=db, xsvc=parts["xsvc"], hub=parts["hub"], md_svc=parts["md"], yahoo_path=parts["yahoo_path"], enabled=s.md_backfill_enabled,
                           settings={"intensity": s.md_backfill_intensity, "quiet": s.md_backfill_quiet, "index_code": s.live_index_code})


def run(a: Any, s: Any, db: Any) -> int:
    from . import store as S

    if not S.has_tables(db):
        _p({"ok": False, "error": "운영 DB 마이그레이션 007 미적용"})
        return 2
    parts = build(s, db)
    svc = service(s, db, parts)
    if a.action == "status":
        _p({"worker": S.worker_state(db), "jobs": S.jobs(db, a.limit), "calls_today": S.load_meta(db, S.META_CALLS),
            "nas_snapshot_at": (S.load_meta(db, S.META_NAS) or {}).get("at")})
        return 0
    if a.action == "targets":
        rows = svc.targets()
        _p([{k: r[k] for k in ("series_id", "provider_id", "priority", "kind", "ready", "collectable", "blocked", "nas_rows", "state")} for r in rows])
        return 0
    if a.action in ("plan", "enqueue"):
        req = {"scope": a.scope, "period": a.period, "mode": a.mode, "start": a.start, "end": a.end,
               "links": [{"series_id": x.split("@")[0], "provider_id": x.split("@")[1]} for x in (a.links or "").split(",") if "@" in x]}
        if a.action == "plan" or not a.yes:
            p = svc.plan(req)
            p["items"] = [{k: i.get(k) for k in ("series_id", "provider_id", "kind", "target_from", "target_to", "mode", "estimate")} for i in p["items"]]
            if a.action == "enqueue":
                p["dry_run"] = True
                p["note2"] = "작업을 만들려면 --yes"
            _p(p)
            return 0
        _p(svc.enqueue(req, "cli"))
        return 0
    if a.action == "control":
        _p(svc.control(a.job, a.op))
        return 0
    if a.action == "snapshot":
        _p(svc.refresh_snapshot())
        return 0
    if a.action in ("convert-preview", "convert"):
        req = {"mode": "full" if a.mode == "full" else "new", "start": a.start, "end": a.end, "links": [x for x in (a.links or "").split(",") if x]}
        if a.action == "convert" and a.yes:
            _p(svc.convert_enqueue(req, "cli"))
            return 0
        from ..mdnas import NasUnavailable

        try:
            _p({**({"dry_run": True, "note2": "작업을 만들려면 --yes"} if a.action == "convert" else {}), **svc.convert_preview(req)})
        except NasUnavailable as e:
            _p({"ok": False, "error_kind": e.kind, "error": str(e)})
            return 1
        return 0
    if a.action == "yahoo-preview":
        _p(svc.yahoo_preview(with_nas=not a.no_nas))
        return 0
    if a.action == "yahoo-verify":
        r = svc.yahoo_verify()
        _p(r)
        return 0 if r["ok"] else 1
    if a.action == "worker":
        w = make_worker(s, db, parts, intensity=a.intensity, quiet=a.quiet)
        ok, why = parts["macro"].allowed()
        if not ok:
            print(f"# 외부 수집 차단: {why} — 야후 이관만 처리, 외부 수집 task 는 오류(blocked)로 표시", file=sys.stderr)

        def _stop(*_: Any) -> None:
            w.stop_event.set()
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        if parts["connect_nas"] is not None and not a.once:
            try:
                svc.refresh_snapshot()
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


def add_parser(add: Any) -> None:
    from . import plan as P

    sp = add("md-backfill", None, "과거 데이터 수집·NAS 적재(STOCK-06): worker · status · targets · plan · enqueue(--yes) · control · snapshot · "
                                  "convert-preview · convert(--yes) · yahoo-preview · yahoo-verify")
    sp.add_argument("action", choices=["worker", "status", "targets", "plan", "enqueue", "control", "snapshot", "convert-preview", "convert", "yahoo-preview", "yahoo-verify"])
    sp.add_argument("--once", action="store_true", help="worker: 대기 작업이 빌 때까지 한 번 돌고 끝")
    sp.add_argument("--max-loops", dest="max_loops", type=int)
    sp.add_argument("--intensity", choices=["normal", "low"])
    sp.add_argument("--quiet", help="쉬는 시간(한국 시각 평일 HH:MM-HH:MM). 빈 값 '' 이면 없음")
    sp.add_argument("--scope", default="selected", choices=["selected", "collectable", "missing", "gaps", "failed"])
    sp.add_argument("--period", default="all", choices=list(P.PERIODS))
    sp.add_argument("--mode", default="full", choices=[*P.MODES, "new"], help="convert: new=마지막 저장일 뒤만(기본 full)")
    sp.add_argument("--start")
    sp.add_argument("--end")
    sp.add_argument("--links", help="SERIES@PROVIDER,… (예 IDX.US.SPX@kis,RATE.US.UST10Y@fred)")
    sp.add_argument("--yes", action="store_true", help="enqueue 를 실제로 실행")
    sp.add_argument("--job")
    sp.add_argument("--op", choices=["pause", "resume", "stop", "retry"])
    sp.add_argument("--no-nas", dest="no_nas", action="store_true")
    sp.add_argument("--limit", type=int, default=20)


_ = date
