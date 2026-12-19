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

JOBS = ("sync-master", "reconcile", "archive-nas", "backup", "backfill")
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


def prev_trading_day_cal(date: str, holidays: set[str] | None) -> str:
    d = datetime.strptime(date, "%Y-%m-%d")
    for _ in range(30):
        d -= timedelta(days=1)
        s = d.date().isoformat()
        if is_trading_day(s, holidays)[0]:
            return s
    return (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).date().isoformat()


def recent_trading_days(date_to: str, days: int, holidays: set[str] | None) -> list[str]:
    out: list[str] = []
    d = datetime.strptime(date_to, "%Y-%m-%d")
    for _ in range(max(days * 4, 30)):
        s = d.date().isoformat()
        if is_trading_day(s, holidays)[0]:
            out.append(s)
            if len(out) >= days:
                break
        d -= timedelta(days=1)
    return sorted(out)


def trading_days_between(date_from: str, date_to: str, holidays: set[str] | None) -> list[str]:
    d0 = datetime.strptime(date_from, "%Y-%m-%d")
    d1 = datetime.strptime(date_to, "%Y-%m-%d")
    out: list[str] = []
    cur = d0
    while cur <= d1:
        s = cur.date().isoformat()
        if is_trading_day(s, holidays)[0]:
            out.append(s)
        cur += timedelta(days=1)
    return out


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
                environ: Mapping[str, str] | None = None, max_seconds: float | None = None, pause_s: float = 0.0) -> dict[str, Any]:
    from .archive import NasStore, archive_extra, archive_to_nas, connect_mysql, nas_config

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
    extra_sources: dict[str, Any] = {}
    try:
        r = archive_to_nas(db, nas, today=today, retention_days=settings.hot_retention_days, include_today=include_today,
                           batch_rows=settings.archive_batch_rows)
        if settings.archive_extra:
            extra_sources = extra_sources_for(settings, db)
            r["extra"] = archive_extra(extra_sources, nas, today=today, include_today=include_today,
                                       trading_days=trading_calendar(db, extra_sources),
                                       keep_days={"toss_keep_1m_days": settings.toss_keep_1m_days, "hot_retention_days": settings.hot_retention_days},
                                       batch_rows=settings.archive_extra_batch_rows, purge=settings.archive_extra_purge,
                                       max_seconds=max_seconds if max_seconds is not None else settings.archive_extra_max_s, pause_s=pause_s)
            r["ok"] = bool(r.get("ok")) and bool(r["extra"].get("ok"))
    finally:
        nas.close()
        for src in extra_sources.values():
            src.close()
    r["include_today"] = include_today
    return r


def extra_sources_for(settings, db: Database) -> dict[str, Any]:
    from .archive import HotSource, SqliteSource
    from .live.quotes import quotes_db_path
    from .live.tossfeed import toss_db_path

    return {"hot": HotSource(db), "toss": SqliteSource(toss_db_path(settings)), "quotes": SqliteSource(quotes_db_path(settings))}


def trading_calendar(db: Database, sources: Mapping[str, Any]) -> list[str]:
    """보관 기간 계산용 거래일: trading_days 표 ∪ 분봉이 실제로 있는 날(키움·토스)."""
    days = {str(r[0]) for r in db.rows("SELECT date FROM trading_days")} | {str(r[0]) for r in db.rows("SELECT DISTINCT date FROM bars_1m")}
    toss = sources.get("toss")
    if toss is not None and toss.exists() and toss.has_table("toss_bars_1m"):
        days |= {str(r[0]) for r in toss.rows("SELECT DISTINCT date FROM toss_bars_1m")}
    return sorted(days)


def backfill(
    settings,
    db: Database,
    source,
    *,
    now: float | None = None,
    holidays: set[str] | None = None,
    days: int = 3,
    date_from: str | None = None,
    date_to: str | None = None,
    top_n: int | None = None,
    symbols: list[str] | None = None,
    with_index: bool = True,
    max_pages: int = 10,
) -> dict[str, Any]:
    """키움(주력)·한투(당일 보조) REST 연속조회로 최근 거래일 과거 분봉·지수·전일종가를 적재한다."""
    from .live.store import HotStore

    t0 = time.perf_counter()
    now = now or time.time()
    holidays = holidays if holidays is not None else _holidays()
    today = kst_date(now)
    now_dt = datetime.fromtimestamp(now, tz=KST)
    if not date_to:
        if is_trading_day(today, holidays)[0] and (now_dt.hour, now_dt.minute) >= (9, 5):
            date_to = today
        else:
            date_to = prev_trading_day_cal(today, holidays)
    if date_from:
        target_days = trading_days_between(date_from, date_to, holidays)
    else:
        target_days = recent_trading_days(date_to, max(1, int(days)), holidays)
    if not target_days:
        return {"ok": False, "error": f"대상 거래일 없음(from={date_from}, to={date_to})"}

    anchor_day = prev_trading_day_cal(target_days[0], holidays)
    fetch_days = set(target_days) | {anchor_day}
    st = HotStore(db)

    # 1) 대상 종목 선정
    sym_list: list[str] = []
    seen: set[str] = set()
    def _add(s: str) -> None:
        s = s.strip()
        if s and s not in seen:
            seen.add(s)
            sym_list.append(s)

    if symbols:
        for s in symbols:
            _add(s)
    else:
        n = int(top_n) if top_n is not None else int(settings.live_universe_top_n)
        try:
            for r in source.ranking(n):
                _add(str(r.get("symbol", "")))
        except Exception:  # noqa: BLE001
            pass
        if len(sym_list) < n:
            for (s,) in db.rows(
                "SELECT DISTINCT tm.symbol FROM theme_membership tm JOIN symbols s ON s.symbol=tm.symbol "
                "WHERE tm.valid_to IS NULL AND s.delisted_date IS NULL AND s.kind='stock' ORDER BY tm.symbol LIMIT ?",
                (n,),
            ):
                _add(s)
                if len(sym_list) >= n:
                    break
        if len(sym_list) < n:
            for (s,) in db.rows(
                "SELECT symbol FROM symbols WHERE delisted_date IS NULL AND kind='stock' ORDER BY symbol LIMIT ?",
                (n,),
            ):
                _add(s)
                if len(sym_list) >= n:
                    break
        for (s,) in db.rows("SELECT DISTINCT symbol FROM watchlist WHERE active=1"):
            _add(s)

    if not sym_list:
        return {"ok": False, "dates": target_days, "error": "백필할 종목이 없습니다(--symbols 지정 또는 sync-master 먼저 실행)"}

    # 2) 거래일·종목 기준 정보 준비
    with db.tx():
        prev_d: str | None = anchor_day
        for d in target_days:
            st.ensure_trading_day(d, prev_d, "backfill")
            prev_d = d
        st.ensure_placeholder_symbols(sym_list, target_days[0])

    end_dt = target_days[-1].replace("-", "")
    per_day: dict[str, dict[str, int]] = {
        d: {"bars": 0, "symbols": 0, "index_rows": 0, "prev_close": 0} for d in target_days
    }
    errors = 0
    error_samples: list[dict[str, str]] = []

    # 3) 지수 분봉
    index_rows_total = 0
    if with_index:
        try:
            idx_by_day = source.index_bars_multi(set(target_days), base_dt=end_dt, max_pages=max_pages)
            with db.tx():
                for d in target_days:
                    rows = idx_by_day.get(d) or []
                    if rows:
                        n_idx = st.write_index(d, rows, avail=0, overwrite=True)
                        per_day[d]["index_rows"] = n_idx
                        index_rows_total += n_idx
        except Exception as e:  # noqa: BLE001
            errors += 1
            error_samples.append({"symbol": "INDEX", "error": REDACTOR.text(f"{type(e).__name__}: {e}")[:200]})

    # 4) 종목 분봉
    last_close: dict[tuple[str, str], int] = {}
    first_open: dict[tuple[str, str], int] = {}
    bars_total = 0
    syms_with_bars: set[str] = set()
    day_syms: dict[str, set[str]] = {d: set() for d in target_days}

    for s in sym_list:
        try:
            by_day, src_by_day = source.symbol_bars_multi(s, fetch_days, base_dt=end_dt, max_pages=max_pages)
        except Exception as e:  # noqa: BLE001
            errors += 1
            if len(error_samples) < 10:
                error_samples.append({"symbol": s, "error": REDACTOR.text(f"{type(e).__name__}: {e}")[:200]})
            continue
        if by_day.get(anchor_day):
            last_close[(s, anchor_day)] = by_day[anchor_day][-1][4]
        with db.tx():
            for d in target_days:
                rows = by_day.get(d) or []
                if not rows:
                    continue
                src = src_by_day.get(d, "kiwoom_rest:backfill")
                n_bars = st.write_bars(s, d, rows, src=src, avail=0, overwrite=True)
                bars_total += n_bars
                per_day[d]["bars"] += n_bars
                per_day[d]["symbols"] += 1
                syms_with_bars.add(s)
                day_syms[d].add(s)
                first_open[(s, d)] = rows[0][1]
                last_close[(s, d)] = rows[-1][4]

    # 5) 전일종가(prev_close)·상장일·테마 소속 확장
    prev_close_total = 0
    with db.tx():
        for i, d in enumerate(target_days):
            if day_syms[d]:
                st.clamp_listed_date(day_syms[d], d)
            prev_d = anchor_day if i == 0 else target_days[i - 1]
            existing_pc = {r[0]: r[1] for r in db.rows("SELECT symbol, close FROM prev_close WHERE date=?", (d,))}
            pc_rows: list[tuple[str, int]] = []
            for s in sorted(day_syms[d]):
                pc = last_close.get((s, prev_d)) or existing_pc.get(s) or first_open.get((s, d))
                if pc:
                    pc_rows.append((s, int(pc)))
            if pc_rows:
                n_pc = st.write_prev_close(d, pc_rows)
                per_day[d]["prev_close"] = n_pc
                prev_close_total += n_pc
        theme_extended = st.extend_theme_membership_back(target_days[0])

    return {
        "ok": bars_total > 0 or (with_index and index_rows_total > 0),
        "dates": target_days,
        "anchor_date": anchor_day,
        "symbols_requested": len(sym_list),
        "symbols_with_bars": len(syms_with_bars),
        "bars_written": bars_total,
        "index_rows": index_rows_total,
        "prev_close_written": prev_close_total,
        "theme_membership_extended": theme_extended,
        "per_day": per_day,
        "errors": errors,
        "error_samples": error_samples,
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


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
    if name in ("sync-master", "reconcile", "archive-nas", "backfill") and not settings.is_live:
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
                    from .provider_keys import effective_environ

                    # 화면 등록 키(있으면) → 환경변수. 작업 시작 때 한 번 읽어 작업 도중 키가 바뀌어도 이번 실행은 같은 키로 끝낸다
                    source = LiveSource.from_env(settings, effective_environ(db))
                fn = {"sync-master": sync_master, "reconcile": reconcile, "backfill": backfill}[name]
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
