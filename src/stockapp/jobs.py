"""n8n 이 정해진 시각에 부르는 배치 작업. 처리 로직은 모두 여기(앱 코드)에 있고 n8n 은 호출·실패 알림만 한다.

  sync-master  (평일 08:40) 거래일·휴장일 확인, 종목·테마 마스터와 전일종가 갱신
  reconcile    (평일 15:40) 당일 분봉 누락 보정(REST 재조회) + 품질 대조
  archive-nas  (평일 16:00) 미이관 거래일 NAS UPSERT + 건수 대조 + OVH 보관 기간 초과 분봉 정리
  backup       (매일 03:00) DB 백업 + 오래된 백업 정리(backup_keep 개 유지)

모든 작업은 job_runs 표에 시작·끝·결과를 남기고, 같은 작업이 이미 실행 중이면 겹쳐 실행하지 않는다.
반환값의 ok=false 는 CLI 종료코드 1, 내부 API HTTP 500 으로 바뀌어 n8n 이 실패 알림을 보낼 수 있다.
"""

from __future__ import annotations

import glob
import json
import os
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping

from stockp0.market_calendar import load_holidays
from stockp0.secrets import REDACTOR

from . import ops
from .db import Database, open_db
from .repo import Repo
from .timeutil import KST, MINUTES, day_open_ts

JOBS = ("sync-master", "reconcile", "archive-nas", "backup")
STALE_RUNNING_S = 3 * 3600


def _holidays() -> set[str] | None:
    return load_holidays(os.environ.get("STOCKAPP_HOLIDAYS_FILE")) or load_holidays()


def kst_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=KST).date().isoformat()


def is_trading_day(date: str, holidays: set[str] | None) -> tuple[bool, str]:
    d = datetime.strptime(date, "%Y-%m-%d")
    if d.weekday() >= 5:
        return False, "주말"
    if holidays is not None and date in holidays:
        return False, "휴장일(휴장일 파일)"
    return True, "평일" + ("" if holidays is not None else "(휴장일 파일 미설정: 공휴일 미확인)")


def prev_trading_day(db: Database, date: str, holidays: set[str] | None) -> str:
    v = db.scalar("SELECT MAX(date) FROM trading_days WHERE date < ?", (date,))
    if v:
        return v
    d = datetime.strptime(date, "%Y-%m-%d")
    for _ in range(15):
        d -= timedelta(days=1)
        s = d.date().isoformat()
        if is_trading_day(s, holidays)[0]:
            return s
    return (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).date().isoformat()


# ====================================================================== 개별 작업
def sync_master(settings, db: Database, source, *, now: float | None = None, holidays: set[str] | None = None) -> dict[str, Any]:
    from .live.store import HotStore

    now = now or time.time()
    holidays = holidays if holidays is not None else _holidays()
    today = kst_date(now)
    trading, why = is_trading_day(today, holidays)
    if not trading:
        return {"ok": True, "date": today, "trading_day": False, "reason": why}
    st = HotStore(db)
    prev = prev_trading_day(db, today, holidays)
    if not db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (prev,)):
        st.ensure_trading_day(prev, None, "sync-master 가 직전 거래일로 추정해 등록")
    st.ensure_trading_day(today, prev, None if holidays is not None else "휴장일 파일 없이 평일로 판단")
    out: dict[str, Any] = {"ok": True, "date": today, "trading_day": True, "reason": why, "prev_date": prev, "errors": []}
    try:
        rows, complete = source.master()
        with db.tx():
            out["symbols"] = st.ensure_symbols(rows, today)
            out["prev_close"] = st.write_prev_close(today, [(r["symbol"], r.get("prev_close")) for r in rows])
            out["delisted"] = st.mark_delisted({r["symbol"] for r in rows}, today) if complete and len(rows) >= 1000 else 0
        out["master_complete"] = complete
    except Exception as e:  # noqa: BLE001
        out["ok"] = False
        out["errors"].append("종목 마스터: " + REDACTOR.text(f"{type(e).__name__}: {e}")[:300])
    try:
        groups, members = source.themes(settings.live_theme_limit)
        with db.tx():
            st.ensure_placeholder_symbols({s for ms, _ in members.values() for s in ms}, today)
            out["themes"] = st.sync_themes(groups, members, today, int(now))
        out["themes"]["queried_members"] = len(members)
    except Exception as e:  # noqa: BLE001
        out["ok"] = False
        out["errors"].append("테마: " + REDACTOR.text(f"{type(e).__name__}: {e}")[:300])
    return out


def reconcile(settings, db: Database, source, *, now: float | None = None, date: str | None = None) -> dict[str, Any]:
    """당일 분봉을 REST 로 다시 받아 빠진 분을 채우고, WebSocket 집계 봉이 체결을 놓친(거래량 부족) 분은 REST 봉으로 바꾼다."""
    from .live.store import HotStore

    now = now or time.time()
    date = date or kst_date(now)
    if not db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (date,)):
        return {"ok": True, "date": date, "skipped": "거래일 아님(trading_days 없음)"}
    cut = min(MINUTES, int((now - day_open_ts(date)) // 60))
    st = HotStore(db)
    syms = [r[0] for r in db.rows("SELECT DISTINCT symbol FROM bars_1m WHERE date=?", (date,))]
    syms += [s for (s,) in db.rows("SELECT DISTINCT symbol FROM watchlist WHERE active=1") if s not in syms]
    filled = replaced = same = errors = 0
    examples: list[dict] = []
    for s in syms:
        have = {r[0]: r[1] for r in db.rows("SELECT m, volume FROM bars_1m WHERE date=? AND symbol=?", (date, s))}
        try:
            rows, src = source.symbol_bars(s, date)
        except Exception as e:  # noqa: BLE001
            errors += 1
            if len(examples) < 5:
                examples.append({"symbol": s, "error": REDACTOR.text(type(e).__name__)})
            continue
        rows = [r for r in rows if r[0] < cut]
        new = [r for r in rows if r[0] not in have]
        worse = [r for r in rows if r[0] in have and have[r[0]] < r[5]]
        same += sum(1 for r in rows if r[0] in have and have[r[0]] >= r[5])
        with db.tx():
            filled += st.write_bars(s, date, new, src=src, avail=int(now), overwrite=False)
            replaced += st.write_bars(s, date, worse, src=src + ":reconcile", avail=int(now), overwrite=True)
    idx = 0
    try:
        idx = st.write_index(date, [(m, v) for m, v in source.index_bars(date) if m < cut], avail=int(now), overwrite=True)
    except Exception as e:  # noqa: BLE001
        errors += 1
        examples.append({"index": REDACTOR.text(type(e).__name__)})
    repo = Repo(db, origin=settings.mode, live_ttl_s=0)
    q = ops.quality(repo, date=date)
    return {"ok": errors == 0 and q["ok"], "date": date, "symbols": len(syms), "filled_minutes": filled, "replaced_minutes": replaced,
            "unchanged_minutes": same, "index_rows": idx, "errors": errors, "error_examples": examples, "quality": q,
            "source_stats": dict(source.stats)}


def archive_nas(settings, db: Database, *, now: float | None = None, nas_factory: Callable[[], Any] | None = None,
                environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    from .archive import NasStore, archive_to_nas, connect_mysql, nas_config

    now = now or time.time()
    today = kst_date(now)
    include_today = now >= day_open_ts(today) + MINUTES * 60 + 300  # 15:35 이후에만 당일 포함
    if nas_factory is None:
        cfg = nas_config(environ)
        if not cfg.configured:
            return {"ok": False, "error": "NAS 접속 정보 미설정", "env": cfg.describe()}
        nas = NasStore(connect_mysql(cfg), "mysql")
    else:
        nas = nas_factory()
    try:
        r = archive_to_nas(db, nas, today=today, retention_days=settings.hot_retention_days, include_today=include_today,
                           batch_rows=settings.archive_batch_rows)
    finally:
        nas.close()
    r["include_today"] = include_today
    return r


def backup(settings, db: Database, *, keep: int | None = None, out_dir: str | None = None) -> dict[str, Any]:
    keep = keep or settings.backup_keep
    if db.backend != "sqlite":
        return {"ok": False, "error": "PostgreSQL 은 pg_dump 로 별도 백업(docs/live/runbook.md). 앱 백업은 SQLite 만 지원"}
    out_dir = out_dir or os.path.join(settings.data_dir, "backups")
    r = ops.backup(db.path, out_dir)
    r["pruned"] = prune_backups(out_dir, keep)
    r["kept"] = keep
    r["ok"] = True
    return r


def prune_backups(out_dir: str, keep: int) -> list[str]:
    files = sorted(glob.glob(os.path.join(out_dir, "stockapp-*.db")), key=lambda p: (os.path.getmtime(p), p))
    gone = []
    for p in files[:-keep] if len(files) > keep else []:
        for f in (p, p + ".manifest.json"):
            if os.path.exists(f):
                os.remove(f)
        gone.append(os.path.basename(p))
    return gone


# ====================================================================== 실행 틀
class JobBusy(Exception):
    pass


def run_job(name: str, settings, *, triggered_by: str = "cli", db: Database | None = None, source=None,
            now: float | None = None, **kw: Any) -> dict[str, Any]:
    if name not in JOBS:
        raise KeyError(name)
    if name in ("sync-master", "reconcile", "archive-nas") and not settings.is_live:
        return {"ok": False, "job": name, "error": "실시세 작업은 STOCKAPP_MODE=live 에서만 실행"}
    own = db is None
    db = db or open_db(settings)
    try:
        db.migrate()
        if settings.is_live:
            Repo(db, origin="live").init_live()
        t = int(time.time())
        with db.tx():
            running = db.scalar("SELECT COUNT(*) FROM job_runs WHERE job=? AND status='running' AND started_at > ?", (name, t - STALE_RUNNING_S))
            if running:
                raise JobBusy(f"{name} 이미 실행 중")
            db.execute("INSERT INTO job_runs (job, triggered_by, started_at, status) VALUES (?,?,?,?)", (name, triggered_by, t, "running"))
            run_id = db.scalar("SELECT MAX(run_id) FROM job_runs WHERE job=? AND started_at=?", (name, t))
        try:
            if name == "backup":
                res = backup(settings, db, **kw)
            elif name == "archive-nas":
                res = archive_nas(settings, db, now=now, **kw)
            else:
                if source is None:
                    from .live.source import LiveSource

                    source = LiveSource.from_env(settings)
                fn = sync_master if name == "sync-master" else reconcile
                res = fn(settings, db, source, now=now, **kw)
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "error": REDACTOR.text(f"{type(e).__name__}: {e}")[:500]}
        res = {"job": name, "run_id": run_id, **res}
        status = "ok" if res.get("ok") else "failed"
        db.execute("UPDATE job_runs SET finished_at=?, status=?, detail=? WHERE run_id=?",
                   (int(time.time()), status, json.dumps(res, ensure_ascii=False, default=str)[:20000], run_id))
        db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(time.time()), f"job:{name}", status))
        return res
    finally:
        if own:
            db.close()


def recent_runs(db: Database, limit: int = 20) -> list[dict[str, Any]]:
    return db.query("SELECT run_id, job, triggered_by, started_at, finished_at, status FROM job_runs ORDER BY run_id DESC LIMIT ?", (limit,))
