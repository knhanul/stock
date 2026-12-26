"""stockapp 실행 명령. stockp0·stockp1a 명령과 별개이며 그쪽 호출·출력·경로를 바꾸지 않는다.
STOCKAPP_MODE=synthetic(기본)은 합성 데모, STOCKAPP_MODE=live 는 실시세(조회 전용) 운영.

  stockapp init       합성 DB 만들기(이미 있으면 그대로)
  stockapp serve      화면+API 서버 시작(기본 127.0.0.1:8765)
  stockapp status     실행 상태·DB 무결성
  stockapp stop       serve 로 띄운 서버 종료(pid 파일)
  stockapp backup     합성 DB 백업(+체크섬 목록)
  stockapp restore    백업을 '새 빈 폴더'로 복원하고 대조
  stockapp quality    데이터 품질 대조
  stockapp soak       장시간 합성 부하(수집기+화면 계산 동시)
  stockapp compare-runs  장 초반 vs 일반 장중 stockp0 live 결과 비교(로컬 요약)
  stockapp settings   현재 설정·차단 기능·임시값 목록
  --- 실시세(live) 운영 ---
  stockapp collect      장중 상시 수집 워커(키움 WebSocket·REST, 한투 보조) → OVH DB
  stockapp sync-master  거래일·종목·테마 마스터·전일종가 갱신(장 전)
  stockapp reconcile    당일 분봉 누락 보정 + 품질 대조(장 마감 후)
  stockapp archive-nas  미이관 거래일 NAS MySQL UPSERT + 대조 + OVH 보관 기간 초과분 정리
  stockapp nas-migrate  NAS MySQL 스키마만 적용(접속 확인용, 기존 이관 표만)
  stockapp storage      저장공간 용량 기록·SQLite 상태·유지보수 VACUUM(STOCK-08, --yes 일 때만 실행)
  stockapp nas-md       NAS 통합 금융데이터(md_*) status·plan·apply·seed·verify (STOCK-04, 쓰기는 --yes 일 때만)
  stockapp diag         시스템 진단 MD/JSON(STOCK-05, 조회 전용)
  stockapp extract      데이터 추출 검증 결과 status·push-nas(STOCK-05, NAS 쓰기는 --yes)
  stockapp md-backfill  과거 데이터 수집·NAS 적재 워커와 계획·대기열·야후 이관 검증(STOCK-06)
  stockapp md-auto      자동 수집·누락 복구 워커와 실행 신호·계획·누락 탐색·달력·보고서(STOCK-07)
  stockapp market-calendar 시장 일정·만기일 비교 자료 상태와 수동 실행(EVENT-01~05)
  stockapp market-story 시장 사건·이야기 NAS 보관(sync --yes)과 상태(STOCK-12·13)
  stockapp md-analysis  시장 분석 특징값 계산·NAS 적재(build --yes)와 기준시점 요약(STOCK-10)
  stockapp check-bar-label  분봉 시각 표기(봉 끝/시작) 확인(첫 실측일)
  stockapp jobs         최근 배치 실행 이력
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from typing import Any

from . import __version__, compare, ops
from .db import Database, open_db
from .repo import Repo
from .settings import load


def _p(o) -> None:
    print(json.dumps(o, ensure_ascii=False, indent=2, default=str))


def _settings(a):
    return load(a.settings, data_dir=getattr(a, "data_dir", None), port=getattr(a, "port", None), host=getattr(a, "host", None))


def _repo(s, db):
    return Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed, origin=s.mode)


def cmd_init(a) -> int:
    s = _settings(a)
    db = open_db(s)
    if s.is_live:
        _p(_repo(s, db).init_live() | {"db": db.path or "postgres"})
        return 0
    r = Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed)
    _p(r.init_synthetic(force=a.force) | {"db": db.path or "postgres", "origin": "synthetic"})
    return 0


def cmd_serve(a) -> int:
    import uvicorn

    from .api import create_app

    s = _settings(a)
    stale = ops.clear_stale_pid(s.data_dir)
    if stale["cleared"]:
        print(f"[알림] {stale['note']}: {stale['previous']}")
    cur = ops.read_pid(s.data_dir)
    if cur and ops.server_alive(cur):
        print(f"[중단] 이미 실행 중(pid {cur['pid']}, 포트 {cur.get('port')}). 'stockapp stop' 후 다시 시작")
        return 2
    app = create_app(s)
    ops.write_pid(s.data_dir, s.port)
    app.state.alert_watch.start()
    if s.is_live:
        print(f"이야기가 있는 스톡(실시세) {__version__} → http://{s.host}:{s.port}  (OVH DB 의 실시세를 읽음. 수집은 stockapp collect)")
    else:
        print(f"이야기가 있는 스톡(합성) {__version__} → http://{s.host}:{s.port}  (합성 자료, 실제 시장 아님, 외부 통신 없음)")
    try:
        if (sched := getattr(app.state, "story_schedule", None)) is not None:
            sched.start()                 # 정해진 시각의 시장 이야기(D-176). 데몬 스레드라 서버와 함께 끝난다
        uvicorn.run(app, host=s.host, port=s.port, log_level="warning")
    finally:
        app.state.alert_watch.stop()
        info = ops.read_pid(s.data_dir)
        if info and info.get("pid") == os.getpid():
            os.remove(ops.pid_path(s.data_dir))
    return 0


def cmd_status(a) -> int:
    s = _settings(a)
    info = ops.read_pid(s.data_dir)
    dbp = os.path.join(s.data_dir, "stockapp.db")
    _p({"server": ("실행 중" if info and ops.pid_alive(info.get("pid")) else ("비정상 종료 흔적(pid 파일 남음)" if info else "정지")),
        "pid_file": info, "db": dbp, "integrity": ops.integrity(dbp) if s.db_backend == "sqlite" else "PostgreSQL: 별도 점검"})
    return 0


def cmd_stop(a) -> int:
    s = _settings(a)
    info = ops.read_pid(s.data_dir)
    if not info or not ops.pid_alive(info.get("pid")):
        print(json.dumps(ops.clear_stale_pid(s.data_dir) | {"server": "실행 중 아님"}, ensure_ascii=False))
        return 0
    os.kill(info["pid"], signal.SIGTERM if hasattr(signal, "SIGTERM") else signal.SIGINT)
    for _ in range(50):
        if not ops.pid_alive(info["pid"]):
            break
        time.sleep(0.1)
    alive = ops.pid_alive(info["pid"])
    if not alive and os.path.exists(ops.pid_path(s.data_dir)):
        os.remove(ops.pid_path(s.data_dir))
    print("종료됨" if not alive else "종료 신호를 보냈지만 아직 실행 중")
    return 0 if not alive else 1


def cmd_backup(a) -> int:
    s = _settings(a)
    if a.keep is None and not s.is_live and not os.environ.get("STOCKAPP_BACKUP_KEEP"):
        _p(ops.backup(os.path.join(s.data_dir, "stockapp.db"), a.out or os.path.join(s.data_dir, "backups")))  # 기존 동작(정리 없음)
        return 0
    from . import jobs

    r = jobs.run_job("backup", s, triggered_by="cli", keep=a.keep, out_dir=a.out)
    _p(r)
    return 0 if r.get("ok") else 1


def cmd_restore(a) -> int:
    r = ops.restore(a.backup, a.target)
    _p(r)
    return 0 if r["ok"] else 1


def cmd_quality(a) -> int:
    s = _settings(a)
    db = open_db(s)
    r = _repo(s, db)
    if not r.is_initialized():
        print("DB 없음(또는 출처가 실행 모드와 다름): 먼저 'stockapp init'")
        return 2
    q = ops.quality(r, date=getattr(a, "date", None))
    _p(q)
    return 0 if q["ok"] else 1


def cmd_soak(a) -> int:
    s = _settings(a)
    db = open_db(s)
    r = Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed)
    r.init_synthetic()
    rep = ops.soak(r, minutes=a.minutes, out_dir=os.path.join(s.data_dir, "soak"), rate=a.rate)
    _p({k: v for k, v in rep.items() if k != "memory_samples"} | {"memory_samples_n": len(rep["memory_samples"])})
    return 0 if rep["ingest"]["lost"] == 0 and rep["ingest"]["verify_match"] else 1


def cmd_compare(a) -> int:
    c = compare.compare(a.early, a.regular)
    md = compare.to_markdown(c)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "compare.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=2, default=str)
        with open(os.path.join(a.out, "compare.md"), "w", encoding="utf-8") as f:
            f.write(md)
    print(md)
    return 0


def cmd_settings(a) -> int:
    s = _settings(a)
    _p({"settings": s.to_dict(), "blocked": s.blocked_features()})
    return 0


def _job(name: str):
    def run(a) -> int:
        from . import jobs

        s = _settings(a)
        kw = {}
        if name == "reconcile" and getattr(a, "date", None):
            kw["date"] = a.date
        if name == "backfill":
            if getattr(a, "days", None) is not None:
                kw["days"] = a.days
            if getattr(a, "date_from", None):
                kw["date_from"] = a.date_from
            if getattr(a, "date_to", None):
                kw["date_to"] = a.date_to
            if getattr(a, "top_n", None) is not None:
                kw["top_n"] = a.top_n
            if getattr(a, "symbols", None):
                kw["symbols"] = [x.strip() for x in a.symbols.split(",") if x.strip()]
            if getattr(a, "with_index", None) is not None:
                kw["with_index"] = a.with_index
            if getattr(a, "max_pages", None) is not None:
                kw["max_pages"] = a.max_pages
        r = jobs.run_job(name, s, triggered_by="cli", **kw)
        _p(r)
        return 0 if r.get("ok") else 1
    return run


def cmd_collect(a) -> int:
    import logging

    from .live.collector import Collector, install_signal_stop
    from .live.source import LiveSource

    s = _settings(a)
    if not s.is_live:
        print("[중단] collect 는 STOCKAPP_MODE=live 에서만 실행")
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = open_db(s)
    _repo(s, db).init_live()
    # 공급처 키: 운영·설정 화면 등록값(암호화) 우선, 없으면 기존 환경변수. 시작할 때 한 번 읽는다(바꾸면 이 워커를 다시 시작해야 반영).
    from .provider_keys import store_or_none

    ks = store_or_none(db)
    src = LiveSource.from_env(s, ks.environ() if ks else None)
    cred = ks.revisions() if ks else {}
    if ks:
        for pid in ("kiwoom", "kis"):
            r = ks.resolve(pid)
            for w in r.warnings:
                logging.getLogger("stockapp.live").warning("공급처 키(%s): %s", pid, w)
    st = src.status()
    if not st.kiwoom_configured:
        print("[중단] 키움 인증정보 미설정(KIWOOM_APP_KEY·KIWOOM_SECRET_KEY)")
        return 2
    srcs = {k: {"screen": "화면 등록", "env": "환경변수", "none": "미설정"}[v["source"]] for k, v in cred.items()}
    print(f"수집 시작: 키움({st.kiwoom_env}, {srcs.get('kiwoom', '환경변수')}) 주력, "
          f"한투 보조={'사용' if st.kis_configured else '미설정'}({srcs.get('kis', '환경변수')}), 구독 상위 {s.live_universe_top_n}종목")
    r = Collector(s, db, src, stop=install_signal_stop(), cred_info=cred).run(once=a.once)
    _p(r)
    return 0


def cmd_nas_migrate(a) -> int:
    from .archive import NasStore, connect_mysql, nas_config

    cfg = nas_config()
    if not cfg.configured:
        _p({"ok": False, "error": "NAS 접속 정보 미설정", "env": cfg.describe()})
        return 2
    nas = NasStore(connect_mysql(cfg))
    try:
        ver = nas.query("SELECT VERSION()")[0][0]
        _p({"ok": True, "server_version": ver, "applied": nas.migrate()})
    finally:
        nas.close()
    return 0


def cmd_storage(a) -> int:
    """저장공간 관리(STOCK-08): 용량 기록과 SQLite 유지보수. 삭제 실행은 여기 두지 않는다(관리자 화면에서만)."""
    from .mdnas import LocalState
    from .storagemgr.service import StorageManager

    s = _settings(a)
    db = open_db(s)
    try:
        ls = LocalState(db)
        m = StorageManager(db=db, settings=s, md_saved=lambda: {"last": ls.last(), "last_ok": ls.last_ok()}, nas_open=None)
        if a.action == "measure":
            r = {"ok": True, "saved": m.measure()}
        elif a.action == "files":
            r = {"ok": True, "files": m.sqlite_files()}
        elif not a.file:
            r = {"ok": False, "error": "--file toss|toss_deep|quotes 가 필요합니다"}
        elif not a.yes:
            r = {"ok": True, "dry_run": True, **m.vacuum_check(a.file), "next": "수집기를 멈춘 뒤 --yes 로 실행"}
        else:
            r = m.vacuum(a.file)
        _p(r)
        return 0 if r["ok"] else 2
    finally:
        db.close()


def cmd_nas_md(a) -> int:
    """NAS 통합 금융데이터(md_*) 관리. 쓰기(apply·seed)는 --yes 가 있을 때만, 없으면 실행 예정 내용만 보여 준다."""
    from . import mdnas
    from .archive import NasStore, connect_mysql, nas_config

    s = _settings(a)
    if not s.md_nas_enabled:
        _p({"ok": False, "error": "STOCKAPP_MD_NAS_ENABLED=0(기능 꺼짐)"})
        return 2
    cfg = nas_config()
    if not cfg.configured:
        _p({"ok": False, "error": "NAS 접속 정보 미설정(NAS_STOCK_DB_*)", "env": cfg.describe()})
        return 2

    def conn():
        return connect_mysql(cfg, connect_timeout=s.md_nas_connect_timeout_s, read_timeout=int(s.md_nas_query_timeout_s) + 600)

    try:
        nas = NasStore(mdnas.with_retry(conn, retries=s.md_nas_retries))
    except Exception as e:  # noqa: BLE001
        _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, cfg.host)})
        return 3
    try:
        if a.action == "status":
            r = mdnas.status(nas, killer=conn, limit_s=s.md_nas_query_timeout_s)
        elif a.action == "plan":
            r = mdnas.plan(nas)
            if not a.show_sql:
                for x in r["pending"]:
                    x["sql"] = f"({len(x['sql'])}자, --show-sql 로 전체 보기)"
        elif a.action == "apply":
            if not a.yes:
                r = {"dry_run": True, "plan": mdnas._brief(mdnas.plan(nas)), "note": "적용하려면 --yes"}
            else:
                r = mdnas.apply(nas, progress=lambda m: print(m, flush=True))
        elif a.action == "seed":
            r = mdnas.seed(nas, dry_run=not a.yes)
            if not a.yes:
                r["note"] = "실행 예정 개수만(쓰기 없음). 적용하려면 --yes"
        else:
            r = mdnas.verify(nas)
        _p({"ok": bool(r.get("ok", True)), "action": a.action, "result": r})
        return 0 if r.get("ok", True) else 1
    except Exception as e:  # noqa: BLE001
        _p({"ok": False, "action": a.action, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, cfg.host)})
        return 3
    finally:
        nas.close()


def _nas_or_none(read_timeout: int = 600):
    from .archive import NasStore, connect_mysql, nas_config

    cfg = nas_config()
    if not cfg.configured:
        _p({"ok": False, "error": "NAS 접속 정보 미설정", "env": cfg.describe()})
        return None
    return NasStore(connect_mysql(cfg, read_timeout=read_timeout))


def cmd_nas_partition(a) -> int:
    """NAS toss_bars_1m 을 월 단위 파티션으로(한 번만. 표 전체를 다시 쓰므로 archive-nas·3년 백필이 쉬는 때에)."""
    nas = _nas_or_none(read_timeout=4 * 3600)  # 표 전체를 다시 쓰는 ALTER(1,200만 줄에 10분 넘게)
    if nas is None:
        return 2
    try:
        nas.migrate()
        r = nas.partition_by_month("toss_bars_1m", a.first, a.last)
        r["added"] = nas.ensure_month_partitions("toss_bars_1m", a.last)
        r["partitions"] = len(nas.partitions("toss_bars_1m"))
        _p({"ok": True, **r})
    finally:
        nas.close()
    return 0


def cmd_trend_history(a) -> int:
    """과거 토스 1분봉으로 추세 기록(시장 국면·테마 순위) 재계산 → NAS trend_market_hist·trend_theme_hist."""
    from . import trendhist

    s = _settings(a)
    db = open_db(s)
    nas = _nas_or_none()
    if nas is None:
        return 2
    try:
        nas.migrate()
        if a.source == "file":
            from .live.tossfeed import toss_db_path

            path = a.path or toss_db_path(s)
            import sqlite3

            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            dates = [r[0] for r in con.execute("SELECT DISTINCT date FROM toss_bars_1m WHERE date BETWEEN ? AND ? ORDER BY date",
                                               (a.date_from, a.date_to))]
            con.close()
            r = trendhist.run_from_file(nas, db, path, dates, step=a.step, progress=print)
        else:
            cal = [str(x[0]) for x in nas.query("SELECT date FROM trading_days ORDER BY date")]
            todo = [d for d in cal if a.date_from <= d <= a.date_to]
            r = trendhist.run_from_nas(nas, db, cal, todo, a.path or trendhist.work_path_for(s), step=a.step, progress=print)
        _p({"ok": True, "days": len(r["days"])})
    finally:
        nas.close()
    return 0


def cmd_toss_deep_status(a) -> int:
    from .live.tossdeep import deep_db_path

    s = _settings(a)
    import sqlite3

    path = deep_db_path(s)
    if not os.path.exists(path):
        _p({"ok": False, "error": f"3년 백필 상태 파일 없음: {path}"})
        return 1
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    meta = {k: json.loads(v) for k, v in con.execute("SELECT k, v FROM toss_meta WHERE k LIKE 'deep_%' OR k='trend_done_through'")}
    chunks = [dict(zip(["i", "d_from", "d_to", "phase", "pages", "bars", "gave_up", "note"], r)) for r in
              con.execute("SELECT i, d_from, d_to, phase, pages, bars, gave_up, note FROM deep_chunks ORDER BY i")]
    daily = con.execute("SELECT COUNT(*), SUM(done), SUM(rows), SUM(errors>=3) FROM deep_daily").fetchone()
    con.close()
    phases: dict[str, int] = {}
    for c in chunks:
        phases[c["phase"]] = phases.get(c["phase"], 0) + 1
    _p({"meta": meta, "chunk_phases": phases, "chunks_recent": [c for c in chunks if c["phase"] != "todo"][-5:],
        "daily": {"symbols": daily[0], "done": daily[1], "rows": daily[2], "gave_up": daily[3]}})
    return 0


def cmd_check_bar_label(a) -> int:
    from .live import labelcheck
    from .live.source import LiveSource

    s = _settings(a)
    db = open_db(s)
    from .timeutil import today_kst

    from .provider_keys import effective_environ

    _p(labelcheck.check(db, LiveSource.from_env(s, effective_environ(db)), a.date or today_kst(), symbols=a.symbols))
    return 0


def _toss(s, db, stop=None):
    from .live.toss import TossClient, TossRateGate, load_toss_credentials
    from .live.tossfeed import TossFeed

    creds = load_toss_credentials()
    if not creds.configured:
        print("[중단] 토스 인증정보 미설정(TOSS_CLIENT_ID·TOSS_CLIENT_SECRET)")
        return None
    client = TossClient(creds, gate=TossRateGate(margin=s.toss_rate_margin))
    return TossFeed(s, db, client, stop=stop)


def _toss_db(a):
    s = _settings(a)
    if not s.is_live:
        print("[중단] 토스 수집은 STOCKAPP_MODE=live 에서만 실행")
        return None, None
    if s.db_backend != "sqlite":
        print("[중단] 토스 수집은 SQLite 화면 DB 에서만 지원(종목 목록을 읽기 전용으로 엶)")
        return None, None
    import os as _os

    path = _os.path.join(s.data_dir, "stockapp.db")
    if not _os.path.exists(path):
        print(f"[중단] 화면 DB 없음: {path} (story-stock 을 먼저 시작)")
        return None, None
    return s, Database.sqlite_reader(path, timeout_s=30.0)  # 화면 DB 는 읽기만(종목 목록). 쓰기는 toss.db 에만


def cmd_toss_collect(a) -> int:
    import logging

    from .live.collector import install_signal_stop

    s, db = _toss_db(a)
    if db is None:
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    feed = _toss(s, db, stop=install_signal_stop())
    if feed is None:
        return 2
    print(f"토스 수집 시작({feed.store.path}): 장중 {s.toss_fill_interval_s}초마다 전 종목 채우기, 남는 시간 과거 {s.toss_backfill_days}거래일 백필, "
          f"1분봉 {s.toss_keep_1m_days}거래일 보관(그보다 오래된 날은 NAS 이관·대조 뒤 archive-nas 가 정리"
          f"{', 5분봉 묶기 켬' if s.toss_compact_5m else ''}), 동시 {s.toss_workers}, 디스크 {s.toss_disk_max_pct}% 이상이면 백필 정지")
    if s.toss_deep_years > 0 and not a.once:
        from .live.tossdeep import DeepBackfill

        deep = DeepBackfill(feed)
        if deep.enabled():
            feed.deep = deep
            print(f"토스 {s.toss_deep_years}년 과거 자료 → NAS({deep.path}): 30일 백필이 끝난 뒤, 거래일 {s.toss_deep_quiet}·매일 "
                  f"{s.toss_deep_nas_quiet} 는 쉼, {s.toss_deep_chunk_days}거래일씩", flush=True)
        else:
            print("토스 과거 자료(NAS) 끔: NAS 접속 정보 없음", flush=True)
    if s.toss_quotes and not a.once:
        _start_quotes(s, feed)
    _p(feed.run(once=a.once))
    return 0


def _start_quotes(s, feed) -> None:
    """전 종목 현재가 스레드(quotes.db). 분봉 채우기 뒤에는 누적 거래대금·마감 종가를 갱신한다."""
    import threading

    from .live.quotes import QuoteFeed, QuoteStore, quotes_db_path, sync_index_from_toss, update_values_from_toss

    qs = QuoteStore(quotes_db_path(s))
    qf = QuoteFeed(s, feed.db, feed.client, qs, universe=feed.universe)
    qf.prev_day = feed.prev_trading_day

    eng = None
    if s.toss_trend:
        from .live.tossfeed import toss_db_path
        from .live.trend import TrendEngine, start_ref_build
        from .timeutil import MINUTES, day_open_ts, today_kst
        eng = TrendEngine(s, feed.db, toss_db_path(s), qs.path)
        qf.on_round = lambda date, at: eng.update(date, at)
        today = today_kst()
        # 장 마감 채우기(15:45) 전이면 직전 거래일까지, 그 뒤(또는 휴장일)면 오늘까지로 기준표를 만든다
        after = not feed.is_trading_day(today) or time.time() >= day_open_ts(today) + MINUTES * 60 + 15 * 60
        base = today if after else feed.prev_trading_day(today)
        if eng.ref_due(base):
            start_ref_build(eng, base)

    def sync_index(why: str) -> None:
        try:
            r = sync_index_from_toss(feed.client, qs, label=s.toss_bar_label)
            print(f"지수(KOSPI·KOSDAQ) 갱신({why}): " + ", ".join(f"{k} {v.get('change_pct', v.get('error'))}" for k, v in r.items()), flush=True)
        except Exception as e:  # noqa: BLE001  지수는 부가 정보: 실패해도 분봉·현재가는 계속
            print(f"지수 갱신 실패({why}): {type(e).__name__}", flush=True)

    def on_fill(date: str, job: str) -> None:
        final = job in ("close", "ext")
        r = update_values_from_toss(feed.store, qs, date, final=final)
        print(f"전 종목 거래대금 갱신({job}): {r}", flush=True)
        sync_index(job)
        if eng is None:
            return
        eng.reload_bars(date)
        if final:
            print(f"전 종목 추세(마감): {eng.update(date, final=True)}", flush=True)
            if job == "close" and eng.ref_due(date):
                start_ref_build(eng, date)

    feed.on_fill = on_fill
    threading.Thread(target=sync_index, args=("start",), name="index-sync", daemon=True).start()
    threading.Thread(target=qf.run, kwargs={"is_trading_day": feed.is_trading_day, "stop": feed._stop}, name="quotes", daemon=True).start()
    print(f"전 종목 현재가 시작({qs.path}): 장중 {s.toss_quote_interval_s}초마다", flush=True)


def cmd_toss_backfill(a) -> int:
    s, db = _toss_db(a)
    if db is None:
        return 2
    if a.days is not None:
        s.toss_backfill_days = a.days
    feed = _toss(s, db)
    if feed is None:
        return 2
    syms = [x.strip() for x in a.symbols.split(",") if x.strip()] if a.symbols else None
    deadline = time.time() + a.minutes * 60 if a.minutes else None
    r = feed.backfill(deadline=deadline, symbols=syms, max_pages=a.max_pages)
    _p({**r, "client": feed.client.stats, "gate": feed.client.gate.stats(), "recent_errors": feed.errors[-5:]})
    return 0 if r.get("ok") else 1


def cmd_toss_fill(a) -> int:
    from .timeutil import today_kst

    s, db = _toss_db(a)
    if db is None:
        return 2
    feed = _toss(s, db)
    if feed is None:
        return 2
    if a.symbols:
        keep = {x.strip() for x in a.symbols.split(",") if x.strip()}
        feed.universe = lambda: sorted(keep)  # type: ignore[method-assign]
    r = feed.fill(a.date or today_kst())
    _p({**r, "client": feed.client.stats, "gate": feed.client.gate.stats(), "recent_errors": feed.errors[-5:]})
    return 0 if r.get("errors", 0) == 0 else 1


def _toss_store(a):
    from .live.tossfeed import toss_db_path
    from .live.tossstore import TossStore

    s = _settings(a)
    return s, TossStore(toss_db_path(s))


def cmd_toss_status(a) -> int:
    from .live.tossfeed import STATUS_KEY

    s, st = _toss_store(a)
    v = st.get_meta(STATUS_KEY)
    state = st.query("SELECT COUNT(*) AS n, SUM(CASE WHEN cursor IS NULL AND exhausted=1 THEN 1 ELSE 0 END) AS exhausted, "
                     "MIN(reached_date) AS oldest, SUM(pages) AS pages, SUM(CASE WHEN last_error IS NOT NULL THEN 1 ELSE 0 END) AS with_error "
                     "FROM toss_state")[0]
    _p({"status": json.loads(v) if v else None, "backfill_state": state, "store": st.summary()})
    return 0


def cmd_toss_bars(a) -> int:
    """분석용: 토스 분봉 읽기(봉 끝 시각 기준). 화면 경로와 무관."""
    s, st = _toss_store(a)
    rows = st.bars(a.symbol, a.date_from, a.date_to, interval=a.interval, session=None if a.session == "all" else a.session)
    if a.csv:
        import csv
        import sys

        w = csv.writer(sys.stdout)
        keys = list(rows[0].keys()) if rows else ["date", "t", "hhmm", "o", "h", "l", "c", "volume", "value", "session"]
        w.writerow(keys)
        for r in rows:
            w.writerow([r.get(k) for k in keys])
    else:
        _p({"symbol": a.symbol, "interval": a.interval, "count": len(rows), "bars": rows})
    return 0


def cmd_toss_compact(a) -> int:
    """오래된 토스 1분봉을 5분봉으로 묶는다(상시 워커가 매일 장 마감 뒤 자동 실행. 수동 실행용)."""
    from .live.tossfeed import TossFeed

    s, st = _toss_store(a)
    if a.keep_days is not None:
        s.toss_keep_1m_days = a.keep_days

    class _NoClient:
        gate = None
        stats: dict = {}

    feed = TossFeed(s, None, _NoClient(), store=st)  # type: ignore[arg-type]
    _p(feed.compact())
    return 0


def cmd_check_toss_label(a) -> int:
    from .live import labelcheck
    from .timeutil import today_kst

    s = _settings(a)
    db = open_db(s)
    feed = _toss(s, db)
    if feed is None:
        return 2
    _p(labelcheck.check_toss(db, feed.client, a.date or today_kst(), symbols=a.symbols))
    return 0


def cmd_jobs(a) -> int:
    from . import jobs

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    _p(jobs.recent_runs(db, a.limit))
    return 0


def cmd_diag(a) -> int:
    """시스템 진단을 서버 안에서 CLI 로(STOCK-05). 웹 화면과 같은 계산·같은 허용 목록. 가동 시간은 'CLI 프로세스'로 표시하고
    같은 컨테이너의 웹(1번 프로세스) 가동 시간을 따로 적는다. 외부 공급처·NAS 에 연결하지 않는다."""
    from . import sysdiag
    from .api import create_app

    s = _settings(a)
    app = create_app(s)
    d = app.state.sysdiag
    d.process_role = "cli"
    e = sysdiag.export_json(d.report(viewer_reason="cli"))
    body = sysdiag.export_markdown(e) if a.format == "md" else json.dumps(e, ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(body)
        print(a.out)
    else:
        print(body)
    return 0


def cmd_extract(a) -> int:
    """데이터 추출 검증(STOCK-05) 결과 메타데이터: status(로컬) · push-nas(NAS md_collection·md_series_source.verify_status, --yes 일 때만 쓰기).
    시세 원본 값은 보내지 않는다. 새 NAS 표를 만들지 않는다."""
    from . import mdnas
    from .extract import service as xs

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    if a.action == "status":
        _p(xs.local_status(db))
        return 0
    if a.action == "candidates":
        return _extract_candidates(a, s, db)
    if a.action == "rebuild-verify":
        return _extract_rebuild(a, s)
    rows = xs.pending_nas(db, a.limit)
    if not a.yes:
        _p({"dry_run": True, "pending": len(rows), "note": "NAS 로 보내려면 --yes(웹은 NAS 에 쓰지 않음)",
            "sample": [{k: r[k] for k in ("id", "series_id", "provider_id", "status")} for r in rows[:10]]})
        return 0
    if not rows:
        _p({"ok": True, "pending": 0})
        return 0
    if not s.md_nas_enabled:
        _p({"ok": False, "error": "STOCKAPP_MD_NAS_ENABLED=0(기능 꺼짐)"})
        return 2
    from .archive import NasStore, connect_mysql, nas_config

    cfg = nas_config()
    if not cfg.configured:
        _p({"ok": False, "error": "NAS 접속 정보 미설정(NAS_STOCK_DB_*)"})
        return 2
    ids = [r["id"] for r in rows]
    try:
        nas = NasStore(mdnas.with_retry(lambda: connect_mysql(cfg, connect_timeout=s.md_nas_connect_timeout_s,
                                                              read_timeout=int(s.md_nas_query_timeout_s) + 60), retries=s.md_nas_retries))
    except Exception as e:  # noqa: BLE001
        err = f"{mdnas.classify(e)}: {mdnas.safe_error(e, cfg.host)}"
        xs.mark_nas(db, ids, ok=False, error=err)
        _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, cfg.host), "note": "NAS 연결 실패(공급처 API 실패와 별개)"})
        return 3
    try:
        r = mdnas.push_extract_checks(nas, rows)
        xs.mark_nas(db, ids, ok=True)
        _p({"ok": True, "sent": len(ids), "result": r})
        return 0
    except Exception as e:  # noqa: BLE001
        nas.rollback()
        xs.mark_nas(db, ids, ok=False, error=f"{mdnas.classify(e)}: {mdnas.safe_error(e, cfg.host)}")
        _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, cfg.host)})
        return 3
    finally:
        nas.close()


def _nas_open(s) -> tuple[Any, Any]:
    from . import mdnas
    from .archive import NasStore, connect_mysql, nas_config

    cfg = nas_config()
    if not s.md_nas_enabled:
        raise RuntimeError("STOCKAPP_MD_NAS_ENABLED=0(기능 꺼짐)")
    if not cfg.configured:
        raise RuntimeError("NAS 접속 정보 미설정(NAS_STOCK_DB_*)")
    nas = NasStore(mdnas.with_retry(lambda: connect_mysql(cfg, connect_timeout=s.md_nas_connect_timeout_s,
                                                          read_timeout=int(s.md_nas_query_timeout_s) + 60), retries=s.md_nas_retries))
    return nas, cfg


def _extract_rebuild(a, s) -> int:
    """NAS verify_status 보정(STOCK-05A 3-1): 원본 검증 이력(md_collection)으로 재구성. 기본 dry-run, --execute 일 때만 UPDATE(삭제 없음)."""
    from . import mdnas

    try:
        nas, cfg = _nas_open(s)
    except RuntimeError as e:
        _p({"ok": False, "error": str(e)})
        return 2
    except Exception as e:  # noqa: BLE001
        _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, None)})
        return 3
    try:
        r = mdnas.rebuild_verify(nas, execute=bool(a.execute))
        if not a.execute:
            r["note2"] = "계획만 보였습니다(쓰기 없음). 반영하려면 --execute"
        if not a.all_rows:
            r["rows"] = [x for x in r["rows"] if x["changed"]]
        _p({"ok": True, **r})
        return 0
    except Exception as e:  # noqa: BLE001
        nas.rollback()
        _p({"ok": False, "error_kind": mdnas.classify(e), "error": mdnas.safe_error(e, cfg.host)})
        return 3
    finally:
        nas.close()


def _extract_candidates(a, s, db) -> int:
    """STOCK-06 대량 적재 후보(NAS 적재 준비 상태) 내보내기 — 외부 호출·NAS 접속 없음, 운영 DB 검증 이력만 읽음."""
    from .extract import readiness as rd
    from .extract.service import ExtractService
    from .provider_hub import ProviderHub
    from .provider_keys import ProviderKeyStore
    from .sysdiag import kst

    keys = ProviderKeyStore(db)
    # 외부 호출 없이 운영 DB 의 검증 이력·이용조건만 읽는다(수집기·토스 상태는 비움).
    hub = ProviderHub(db, keys, None, env=os.environ, yahoo_status=lambda: [], collector=lambda: {},
                      collector_raw=lambda: None, toss_status=lambda: None)
    svc = ExtractService(db=db, hub=hub, macro_svc=None, keys=keys, mode=s.mode)
    c = svc.candidates()
    now = kst(int(time.time()))
    body = rd.export_md(c, now) if a.format == "md" else rd.export_json(c, now)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(body)
        print(a.out)
    else:
        print(body)
    return 0


def cmd_provider_keys(a) -> int:
    """공급처 키 관리(운영자용). 키 원문은 출력하지 않는다. gen-key 만 새 서버 측 암호화 키를 출력한다."""
    from .provider_keys import KEY_ENV, KeyBox, ProviderKeyStore

    if a.action == "gen-key":
        print(KeyBox.generate())
        print(f"# 위 값을 서버 .env 의 {KEY_ENV}= 에 넣고(웹·수집기 모두), DB 백업과 다른 곳에 따로 보관하세요.", file=sys.stderr)
        return 0
    s = _settings(a)
    db = open_db(s)
    db.migrate()
    ks = ProviderKeyStore(db)
    if a.action == "status":
        out = ks.status_all()
        for p in out["providers"]:
            p.pop("guide", None)
        _p(out)
        return 0
    if a.action == "reencrypt":
        if not ks.box.ready:
            _p({"ok": False, "error": ks.box.reason})
            return 2
        _p({"ok": True, "reencrypted": ks.reencrypt(), "note": f"이제 {KEY_ENV} 에서 옛 키를 빼고 웹·수집기를 다시 시작하세요"})
        return 0
    return 2


def cmd_md_backfill(a) -> int:
    """과거 데이터 수집·NAS 적재(STOCK-06). 웹은 대기열만 만들고, 수신·NAS 쓰기는 이 명령의 worker 만 한다."""
    from .backfill import cli as bfcli

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        return bfcli.run(a, s, db)
    except (ValueError, KeyError, PermissionError, FileNotFoundError) as e:
        _p({"ok": False, "error": str(e)})
        return 2


def cmd_md_auto(a) -> int:
    """자동 수집·누락 복구(STOCK-07). 웹·n8n 은 대기열만 만들고, 수신·NAS 쓰기는 이 명령의 worker 만 한다."""
    from .autocollect import cli as accli

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        return accli.run(a, s, db, after_idle=_after_collect(s, db) if s.md_analysis_enabled and s.md_analysis_auto else None,
                         extra=_calendar_tick(s, db) if s.md_calendar_enabled else None)
    except (ValueError, KeyError, PermissionError, FileNotFoundError) as e:
        _p({"ok": False, "error": str(e)})
        return 2


def _calendar_tick(s, db):
    """수집 워커가 1분마다 볼 시장 일정 할 일(EVENT-04). 할 일이 없으면 바로 끝난다."""
    from .marketstory import factory

    return lambda parts, nas_call: factory.calendar_jobs(s, db, parts, nas_call if parts["connect_nas"] else None).tick()


def cmd_market_calendar(a) -> int:
    from .marketcalendar import cli as mccli

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        return mccli.run(a, s, db)
    except (ValueError, KeyError, FileNotFoundError) as e:
        _p({"ok": False, "error": str(e)})
        return 2


def _after_collect(s, db):
    """수집 워커가 대기 작업을 끝낸 뒤 이어서 할 일: 특징값 증분 계산 → 시장 이야기 갱신 → 사건·이야기 NAS 보관."""
    from .aistory import sync
    from .analysis import auto

    cfg = auto.load_cfg(s)

    def then(nas, _r):
        out = {}
        if s.md_story_enabled:
            from .marketstory import factory

            try:
                out["story"] = factory.make(s, db, parts_ref[0]).auto()
            except Exception as e:  # noqa: BLE001 - 이야기 실패가 보관(sync)을 막지 않게
                out["story"] = {"ok": False, "error": type(e).__name__}
        return {**out, "sync": sync.push(db, nas)["pushed"]}

    def go(parts):
        parts_ref[:] = [parts]
        return auto.after_collect(db=db, connect_nas=parts["connect_nas"], cfg=cfg, then=then)
    parts_ref: list = []
    return go


def cmd_catalog(a) -> int:
    """데이터 사전 보유 집계(STOCK-09). NAS 는 읽기만 하고 결과는 운영 DB 요약표(dc_*)에 둔다."""
    from . import sysdiag
    from .analysis import config as ancfg
    from .backfill.cli import build
    from .datacatalog.service import CatalogService

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        ctx = build(s, db)
        svc = CatalogService(db=db, settings=s, md_svc=ctx["md"], hub=ctx["hub"], analysis_cfg=ancfg.load(s.md_analysis_config or None),
                             paths=sysdiag.file_paths(s, db.path if db.backend == "sqlite" else None))
        r = svc.refresh(full=a.full, wait=True) if a.action == "refresh" else svc.status()
        _p(r)
        return 0 if a.action == "status" or r.get("ok") else 2
    finally:
        db.close()


def cmd_market_story(a) -> int:
    """시장 사건·이야기(STOCK-12·13). NAS 쓰기는 --yes 일 때만."""
    from .aistory import cli as stcli

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        return stcli.run(a, s, db)
    except (ValueError, KeyError) as e:
        _p({"ok": False, "error": str(e)})
        return 2


def cmd_md_analysis(a) -> int:
    """시장 분석 특징값(STOCK-10). NAS 쓰기는 build --yes 에서만."""
    from .analysis import cli as ancli

    s = _settings(a)
    db = open_db(s)
    db.migrate()
    try:
        return ancli.run(a, s, db)
    except (ValueError, KeyError, FileNotFoundError) as e:
        _p({"ok": False, "error": str(e)})
        return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stockapp", description="이야기가 있는 스톡 서비스(STOCKAPP_MODE=synthetic|live)")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, fn, help_: str):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--settings", help="설정 JSON 파일(없으면 STOCKAPP_SETTINGS 또는 기본값)")
        sp.add_argument("--data-dir", help="자료 폴더(기본 runs/stockapp)")
        sp.set_defaults(fn=fn)
        return sp

    sp = add("init", cmd_init, "합성 DB 만들기")
    sp.add_argument("--force", action="store_true", help="합성 자료를 다시 생성")
    sp = add("serve", cmd_serve, "화면+API 서버 시작")
    sp.add_argument("--host")
    sp.add_argument("--port", type=int)
    add("status", cmd_status, "실행 상태")
    add("stop", cmd_stop, "서버 종료")
    sp = add("backup", cmd_backup, "DB 백업(+ --keep 또는 STOCKAPP_BACKUP_KEEP 개만 남기고 정리)")
    sp.add_argument("--out")
    sp.add_argument("--keep", type=int, help="남길 백업 개수(지정하거나 STOCKAPP_BACKUP_KEEP·실시세 모드면 정리 수행)")
    sp = sub.add_parser("restore", help="백업을 새 빈 폴더로 복원·대조")
    sp.add_argument("backup")
    sp.add_argument("target")
    sp.set_defaults(fn=cmd_restore)
    sp = add("quality", cmd_quality, "데이터 품질 대조")
    sp.add_argument("--date", help="실시세: 이 거래일만(YYYY-MM-DD)")
    sp = add("soak", cmd_soak, "장시간 합성 부하")
    sp.add_argument("--minutes", type=float, default=10.0)
    sp.add_argument("--rate", type=float, default=6.0)
    sp = sub.add_parser("compare-runs", help="장 초반 vs 일반 장중 stockp0 live 결과 비교")
    sp.add_argument("early", help="장 초반 결과 폴더 또는 result.json")
    sp.add_argument("regular", help="일반 장중 결과 폴더 또는 result.json")
    sp.add_argument("--out", help="compare.json·compare.md 저장 폴더")
    sp.set_defaults(fn=cmd_compare)
    add("settings", cmd_settings, "설정·차단 기능")
    sp = add("collect", cmd_collect, "장중 상시 수집 워커(live)")
    sp.add_argument("--once", action="store_true", help="오늘(또는 다음 거래일) 하루만 수집하고 종료")
    add("sync-master", _job("sync-master"), "거래일·종목·테마 마스터·전일종가 갱신(live)")
    sp = add("reconcile", _job("reconcile"), "당일 분봉 누락 보정 + 품질 대조(live)")
    sp.add_argument("--date", help="보정할 거래일(기본 오늘)")
    sp = add("backfill", _job("backfill"), "키움·한투 REST 과거 분봉·지수·전일종가 백필(live)")
    sp.add_argument("--days", type=int, default=3, help="백필할 최근 거래일 수(기본 3)")
    sp.add_argument("--from", dest="date_from", help="시작 거래일(YYYY-MM-DD)")
    sp.add_argument("--to", dest="date_to", help="종료 거래일(YYYY-MM-DD, 기본 최근 마감 거래일)")
    sp.add_argument("--top-n", type=int, help="거래대금 상위 종목 수(기본 live_universe_top_n)")
    sp.add_argument("--symbols", help="특정 종목코드 쉼표 구분(예: 005930,000660)")
    sp.add_argument("--with-index", dest="with_index", action="store_true", default=True, help="지수 분봉 포함(기본)")
    sp.add_argument("--no-index", dest="with_index", action="store_false", help="지수 분봉 제외")
    sp.add_argument("--max-pages", type=int, default=10, help="종목당 연속조회 최대 페이지 수(기본 10)")
    add("archive-nas", _job("archive-nas"), "NAS MySQL 이관 + 대조 + OVH 정리(live)")
    add("nas-migrate", cmd_nas_migrate, "NAS MySQL 스키마 적용")
    sp = add("storage", cmd_storage, "저장공간 관리(STOCK-08): measure(용량 기록)·files(SQLite 상태)·vacuum(유지보수, --yes 없으면 확인만)")
    sp.add_argument("action", choices=["measure", "files", "vacuum"])
    sp.add_argument("--file", choices=["toss", "toss_deep", "quotes"])
    sp.add_argument("--yes", action="store_true")
    sp = add("catalog", cmd_catalog, "데이터 사전 보유 집계(STOCK-09): status · refresh(NAS 읽기만, 결과는 운영 DB 요약표)")
    sp.add_argument("action", choices=["status", "refresh"])
    sp.add_argument("--full", action="store_true", help="바뀐 달만이 아니라 처음부터 다시 집계")
    sp = add("nas-md", cmd_nas_md, "NAS 통합 금융데이터(md_*): status·plan·apply·seed·verify (쓰기는 --yes)")
    sp.add_argument("action", choices=["status", "plan", "apply", "seed", "verify"])
    sp.add_argument("--yes", action="store_true", help="apply·seed 를 실제로 실행(없으면 실행 예정 내용만)")
    sp.add_argument("--show-sql", action="store_true", help="plan 에서 적용 예정 SQL 전체 출력")
    sp = add("diag", cmd_diag, "시스템 진단(웹 화면과 같은 내용, 조회 전용). 가동 시간은 CLI·웹을 구분해 표시")
    sp.add_argument("--format", choices=["md", "json"], default="md")
    sp.add_argument("--out", help="파일로 저장(기본 화면 출력)")
    sp = add("extract", cmd_extract, "데이터 추출 검증 결과: status · push-nas(--yes 일 때만 NAS 쓰기) · "
             "rebuild-verify(NAS verify_status 보정, --execute 일 때만 쓰기) · candidates(STOCK-06 적재 후보 JSON/MD)")
    sp.add_argument("action", choices=["status", "push-nas", "rebuild-verify", "candidates"])
    sp.add_argument("--yes", action="store_true", help="push-nas 를 실제로 실행")
    sp.add_argument("--execute", action="store_true", help="rebuild-verify 를 실제로 반영(없으면 계획만)")
    sp.add_argument("--all-rows", dest="all_rows", action="store_true", help="rebuild-verify 에서 바뀌지 않는 행도 표시")
    sp.add_argument("--format", choices=["md", "json"], default="md", help="candidates 출력 형식")
    sp.add_argument("--out", help="candidates 를 파일로 저장")
    sp.add_argument("--limit", type=int, default=500)
    from .backfill.cli import add_parser as _bf_add

    _bf_add(lambda n, _f, h: add(n, cmd_md_backfill, h))
    from .autocollect.cli import add_parser as _ac_add

    _ac_add(lambda n, _f, h: add(n, cmd_md_auto, h))
    from .analysis.cli import add_parser as _an_add

    _an_add(lambda n, _f, h: add(n, cmd_md_analysis, h))
    from .aistory.cli import add_parser as _st_add

    _st_add(lambda n, _f, h: add(n, cmd_market_story, h))
    from .marketcalendar.cli import add_parser as _mc_add

    _mc_add(lambda n, _f, h: add(n, cmd_market_calendar, h))
    sp = add("check-bar-label", cmd_check_bar_label, "분봉 시각 표기(봉 끝/시작) 확인: WebSocket 봉과 REST 봉 대조(live)")
    sp.add_argument("--date")
    sp.add_argument("--symbols", type=int, default=5)
    sp = add("toss-collect", cmd_toss_collect, "토스 분봉 상시 워커(live, toss.db 전용): 장중 전 종목 채우기 + 과거 백필 + 매일 5분봉 묶기")
    sp.add_argument("--once", action="store_true", help="백필이 끝나거나(장외) 오늘 마무리 채우기까지 하고 종료")
    sp = add("toss-backfill", cmd_toss_backfill, "토스 1분봉 과거 백필 1회 실행(live, 체크포인트 이어받기)")
    sp.add_argument("--days", type=int, help="최근 거래일 수(기본 toss_backfill_days)")
    sp.add_argument("--symbols", help="특정 종목코드 쉼표 구분(기본 전 종목)")
    sp.add_argument("--max-pages", type=int, help="종목당 페이지 상한(기본 toss_backfill_max_pages)")
    sp.add_argument("--minutes", type=float, help="이 시간(분)만 돌고 멈춤(다음에 이어받음)")
    sp = add("toss-fill", cmd_toss_fill, "토스로 오늘(또는 --date) 전 종목 분봉 채우기 1회(live, toss.db)")
    sp.add_argument("--date")
    sp.add_argument("--symbols", help="특정 종목만(시험용)")
    add("toss-status", cmd_toss_status, "토스 수집 상태·백필 진행·toss.db 날짜별 분봉 수")
    add("toss-deep-status", cmd_toss_deep_status, "토스 3년 과거 자료(NAS) 진행 상태")
    sp = add("nas-partition", cmd_nas_partition, "NAS toss_bars_1m 월 단위 파티션 전환(한 번, 오래 걸림)")
    sp.add_argument("--first", default="2022-11-01", help="첫 달(그 이전 자료도 첫 파티션에)")
    sp.add_argument("--last", default="2027-12-01", help="미리 만들 마지막 달")
    sp = add("trend-history", cmd_trend_history, "과거 토스 1분봉으로 추세 기록 재계산 → NAS trend_*_hist")
    sp.add_argument("--from", dest="date_from", required=True)
    sp.add_argument("--to", dest="date_to", required=True)
    sp.add_argument("--source", choices=["file", "nas"], default="nas", help="file: 로컬 toss.db(그 전 20거래일도 들어 있어야 함)")
    sp.add_argument("--path", help="file 이면 읽을 파일, nas 면 작업 파일")
    sp.add_argument("--step", type=int, default=1, help="계산 간격(분)")
    sp = add("toss-bars", cmd_toss_bars, "분석용: toss.db 분봉 읽기(봉 끝 시각 기준, 화면과 무관)")
    sp.add_argument("symbol")
    sp.add_argument("date_from")
    sp.add_argument("date_to", nargs="?")
    sp.add_argument("--interval", choices=["1m", "5m"], default="1m")
    sp.add_argument("--session", choices=["krx", "nxt", "all"], default="krx")
    sp.add_argument("--csv", action="store_true")
    sp = add("toss-compact", cmd_toss_compact, "오래된 토스 1분봉을 5분봉으로 묶기(워커가 매일 자동 실행)")
    sp.add_argument("--keep-days", type=int, help="1분봉으로 남길 최근 거래일 수(기본 toss_keep_1m_days)")
    sp = add("check-toss-label", cmd_check_toss_label, "토스 분봉 시각 표기(봉 끝/시작) 확인: 키움 WebSocket 봉과 대조(live, 장중)")
    sp.add_argument("--date")
    sp.add_argument("--symbols", type=int, default=5)
    sp = add("provider-keys", cmd_provider_keys, "데이터 공급처 키: status(설정 상태, 원문 없음)·gen-key(서버 측 암호화 키 만들기)·reencrypt(키 교체)")
    sp.add_argument("action", choices=["status", "gen-key", "reencrypt"])
    sp = add("jobs", cmd_jobs, "최근 배치 실행 이력")
    sp.add_argument("--limit", type=int, default=20)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
