"""12차: 운영 안정화(로컬). 시작·종료·상태 확인, 장애 복구, 합성 DB 백업과 새 임시 위치 복원, 데이터 품질 대조, 장시간 합성 부하.

운영망·NAS·외부 서버는 건드리지 않는다. 실제 장중 안정성은 미검증으로 남긴다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any

from .repo import Ctx, Repo
from .timeutil import KST, MINUTES, day_open_ts


def rss_mb() -> float | None:
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("VmRSS:"):
                    return round(int(ln.split()[1]) / 1024, 1)
    except OSError:
        pass
    try:
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except ImportError:
        return None


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------ 프로세스
def pid_path(data_dir: str) -> str:
    return os.path.join(data_dir, "server.pid")


def write_pid(data_dir: str, port: int) -> None:
    os.makedirs(data_dir, exist_ok=True)
    with open(pid_path(data_dir), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "port": port, "started": int(time.time())}, f)


def read_pid(data_dir: str) -> dict[str, Any] | None:
    p = pid_path(data_dir)
    if not os.path.exists(p):
        return None
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return {"pid": None, "corrupt": True}


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def server_alive(info: dict[str, Any] | None) -> bool:
    """pid 파일의 서버가 지금 살아 있는 '다른' 서버 프로세스인지. 컨테이너를 다시 만들면 새 컨테이너의 pid 1 이
    예전 pid 파일의 pid(1)와 같아지므로 자기 자신은 제외하고, /proc 가 있으면 명령줄이 'stockapp ... serve' 인지도 본다(재사용된 pid 무시)."""
    pid = (info or {}).get("pid")
    if not pid or pid == os.getpid() or not pid_alive(pid):
        return False
    cmd = f"/proc/{pid}/cmdline"
    if os.path.exists(cmd):
        try:
            args = open(cmd, "rb").read().split(b"\0")
        except OSError:
            return True
        return any(b"stockapp" in x for x in args) and b"serve" in args
    return True


def clear_stale_pid(data_dir: str) -> dict[str, Any]:
    info = read_pid(data_dir)
    if info and not pid_alive(info.get("pid")):
        os.remove(pid_path(data_dir))
        return {"cleared": True, "previous": info, "note": "이전 실행이 비정상 종료된 흔적(남은 pid 파일)을 정리"}
    return {"cleared": False}


def integrity(db_path: str) -> dict[str, Any]:
    if not os.path.exists(db_path):
        return {"ok": False, "reason": "DB 파일 없음"}
    try:
        c = sqlite3.connect(db_path)
        r = c.execute("PRAGMA integrity_check").fetchone()[0]
        c.close()
        return {"ok": r == "ok", "result": r}
    except sqlite3.DatabaseError as e:
        return {"ok": False, "reason": f"손상: {e}"}


# ------------------------------------------------------------ 백업·복원
def backup(db_path: str, out_dir: str) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(tz=KST).strftime("%Y%m%dT%H%M%S")
    dst = os.path.join(out_dir, f"stockapp-{stamp}.db")
    n = 1
    while os.path.exists(dst):
        n += 1
        dst = os.path.join(out_dir, f"stockapp-{stamp}_{n}.db")
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(dst)
    src.backup(out)
    counts = {t: out.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for (t,) in out.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}
    origin = out.execute("SELECT v FROM meta WHERE k='origin'").fetchone()
    out.close()
    src.close()
    man = {"file": os.path.basename(dst), "sha256": sha256_file(dst), "bytes": os.path.getsize(dst), "tables": counts,
           "origin": origin[0] if origin else None, "created_kst": stamp}
    with open(dst + ".manifest.json", "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    return {"backup": dst, "manifest": dst + ".manifest.json"} | man


def restore(backup_file: str, target_dir: str) -> dict[str, Any]:
    """새 임시 위치로만 복원한다(기존 DB 덮어쓰기 금지). 체크섬·표 건수·무결성·품질을 대조한다."""
    if os.path.exists(target_dir) and os.listdir(target_dir):
        return {"ok": False, "reason": "대상 폴더가 비어 있지 않음(덮어쓰지 않음)"}
    man = json.load(open(backup_file + ".manifest.json", encoding="utf-8"))
    if sha256_file(backup_file) != man["sha256"]:
        return {"ok": False, "reason": "백업 파일 체크섬 불일치"}
    os.makedirs(target_dir, exist_ok=True)
    dst = os.path.join(target_dir, "stockapp.db")
    shutil.copy2(backup_file, dst)
    integ = integrity(dst)
    c = sqlite3.connect(dst)
    counts = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}
    c.close()
    from .db import Database

    db = Database("sqlite", path=dst)
    rp = Repo(db)
    rp.origin = rp.stored_origin() or rp.origin  # 실시세 백업은 실시세 규칙으로 대조
    q = quality(rp)
    db.close()
    ok = integ["ok"] and counts == man["tables"] and q["ok"]
    return {"ok": ok, "restored_to": dst, "integrity": integ, "tables_match": counts == man["tables"], "quality_ok": q["ok"],
            "quality_failed": [x for x in q["checks"] if not x["ok"]]}


# ------------------------------------------------------------ 데이터 품질
def quality(repo: Repo, date: str | None = None) -> dict[str, Any]:
    if repo.is_live:
        return quality_live(repo, date)
    db = repo.db
    checks = []

    def add(name: str, bad: int, detail: str = "") -> None:
        checks.append({"check": name, "ok": bad == 0, "violations": bad, "detail": detail})

    add("출처가 합성", 0 if db.scalar("SELECT v FROM meta WHERE k='origin'") == "synthetic" else 1)
    add("OHLC 범위(저가 ≤ 시가·종가 ≤ 고가)", db.scalar("SELECT COUNT(*) FROM bars_1m WHERE NOT (l <= o AND l <= c AND h >= o AND h >= c AND l > 0)"))
    add("거래량 > 0", db.scalar("SELECT COUNT(*) FROM bars_1m WHERE volume <= 0"))
    add("거래대금 = 종가 × 거래량", db.scalar("SELECT COUNT(*) FROM bars_1m WHERE value != c * volume"))
    add("이용 가능 시각 ≥ 봉 종료", db.scalar("SELECT COUNT(*) FROM bars_1m WHERE avail < ts + 60"))
    add("분 인덱스 범위", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE m < 0 OR m >= {MINUTES}"))
    add("상장 전·폐지 후 봉 없음", db.scalar(
        "SELECT COUNT(*) FROM bars_1m b JOIN symbols s ON b.symbol=s.symbol WHERE b.date < s.listed_date OR (s.delisted_date IS NOT NULL AND b.date > s.delisted_date)"))
    add("테마 소속 종목 존재", db.scalar("SELECT COUNT(*) FROM theme_membership t LEFT JOIN symbols s ON t.symbol=s.symbol WHERE s.symbol IS NULL"))
    # 빠진 분봉이 모두 기록된 공백(수신 공백·거래정지)인지
    days = repo.days()
    unexplained = 0
    examples = []
    gaps = db.query("SELECT * FROM feed_gaps")
    for d in days:
        listed = set(repo.listed_on(d))
        have = {}
        for s, m in db.rows("SELECT symbol, m FROM bars_1m WHERE date=?", (d,)):
            have.setdefault(s, set()).add(m)
        for s in listed:
            miss = set(range(MINUTES)) - have.get(s, set())
            for g in gaps:
                if g["date"] == d and g["symbol"] == s:
                    miss -= set(range(g["start_m"], g["end_m"] + 1))
            if miss:
                unexplained += len(miss)
                examples.append({"date": d, "symbol": s, "missing": len(miss)})
    add("빠진 분봉은 모두 기록된 공백", unexplained, json.dumps(examples[:3], ensure_ascii=False))
    add("지수 분봉 수", sum(1 for d in days if db.scalar("SELECT COUNT(*) FROM index_1m WHERE date=?", (d,)) != MINUTES))
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "data_version": repo.data_version}


def quality_live(repo: Repo, date: str | None = None) -> dict[str, Any]:
    """실시세 품질 대조. 합성 규칙 중 실시세에 맞지 않는 것(거래대금=종가×거래량, 390분 모두 존재)은 정보로만 보여 준다.

    무체결 분과 동시호가(15:20~15:30)는 실시세에서 정상적으로 비므로 '빠진 분봉'으로 세지 않는다.
    """
    db = repo.db
    where, p = ("WHERE date=?", (date,)) if date else ("", ())
    w2 = (" AND date=?" if date else "")
    checks: list[dict[str, Any]] = []
    info: dict[str, Any] = {}

    def add(name: str, bad: int, detail: str = "") -> None:
        checks.append({"check": name, "ok": not bad, "violations": int(bad or 0), "detail": detail})

    add("출처가 실시세(live)", 0 if db.scalar("SELECT v FROM meta WHERE k='origin'") == "live" else 1)
    add("OHLC 범위(저가 ≤ 시가·종가 ≤ 고가)", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE NOT (l <= o AND l <= c AND h >= o AND h >= c AND l > 0){w2}", p))
    add("거래량 > 0", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE volume <= 0{w2}", p))
    add("거래대금 ≥ 0", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE value < 0{w2}", p))
    add("이용 가능 시각 ≥ 봉 종료", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE avail < ts + 60{w2}", p))
    add("분 인덱스 범위", db.scalar(f"SELECT COUNT(*) FROM bars_1m WHERE (m < 0 OR m >= {MINUTES}){w2}", p))
    add("분봉 종목이 종목 표에 있음", db.scalar(
        f"SELECT COUNT(*) FROM bars_1m b LEFT JOIN symbols s ON b.symbol=s.symbol WHERE s.symbol IS NULL{w2.replace('date', 'b.date')}", p))
    add("테마 소속 종목 존재", db.scalar("SELECT COUNT(*) FROM theme_membership t LEFT JOIN symbols s ON t.symbol=s.symbol WHERE s.symbol IS NULL"))
    days = [date] if date else [r[0] for r in db.rows("SELECT DISTINCT date FROM bars_1m ORDER BY date")]
    per_day = []
    for d in days:
        n_sym = db.scalar("SELECT COUNT(DISTINCT symbol) FROM bars_1m WHERE date=?", (d,)) or 0
        n_bar = db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=?", (d,)) or 0
        n_idx = db.scalar("SELECT COUNT(*) FROM index_1m WHERE date=?", (d,)) or 0
        src = {r[0] or "-": r[1] for r in db.rows("SELECT src, COUNT(*) FROM bars_1m WHERE date=? GROUP BY src", (d,))}
        gaps = db.query("SELECT symbol, start_m, end_m, kind, note FROM feed_gaps WHERE date=? ORDER BY start_m", (d,))
        est = db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=? AND value = c * volume AND src LIKE ?", (d, "%rest%")) or 0
        per_day.append({"date": d, "symbols": n_sym, "bars": n_bar, "index_minutes": n_idx, "by_source": src, "gaps": len(gaps),
                        "gap_minutes": sum(g["end_m"] - g["start_m"] + 1 for g in gaps), "value_estimated_bars": est})
    info["days"] = per_day
    info["notes"] = ["REST 분봉(ka10080·FHKST03010200)은 거래대금이 없어 종가×거래량으로 추정(value_estimated_bars)",
                     "무체결 분·동시호가(15:20~15:30)는 빈 분이 정상", "수신 공백은 feed_gaps(kind=ws_disconnect·ws_reconnect)에 기록"]
    low_idx = [x["date"] for x in per_day if x["bars"] and x["index_minutes"] < 300]
    add("지수 분봉 300분 이상(분봉이 있는 날)", len(low_idx), json.dumps(low_idx[:5]))
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "info": info, "data_version": repo.data_version, "origin": "live"}


# ------------------------------------------------------------ 장시간 합성 부하
def soak(repo: Repo, *, minutes: float, out_dir: str, rate: float = 6.0, sample_every_s: float = 5.0, burst_every_s: float = 120.0) -> dict[str, Any]:
    """실제 시간으로 합성 수집(1B 수집기)과 화면 계산(시장·관찰)을 함께 돌리며 메모리·큐·손실·지연을 기록한다."""
    import dataclasses

    from stockp0.phase1a.ingest import IngestConfig
    from stockp0.phase1a.session import run_session
    from stockp0.runner import SYNTHETIC_SCENARIOS

    from .market import MarketView

    window = minutes * 60
    samples: list[dict[str, Any]] = []
    stop = threading.Event()
    calc_ms: list[float] = []

    def ui_load() -> None:
        m = 0
        d = repo.live_date
        while not stop.is_set():
            ctx = Ctx(d, day_open_ts(d) + 60 * (m % MINUTES + 1) + 2)
            t0 = time.perf_counter()
            MarketView(repo, ctx).snapshot()
            calc_ms.append((time.perf_counter() - t0) * 1000)
            m += 1
            stop.wait(1.0)

    def sampler() -> None:
        t0 = time.time()
        while not stop.is_set():
            samples.append({"t_s": round(time.time() - t0, 1), "rss_mb": rss_mb(), "calc_n": len(calc_ms)})
            stop.wait(sample_every_s)

    base = os.path.join(out_dir, "phase1a", "synthetic")
    sc = dataclasses.replace(SYNTHETIC_SCENARIOS["baseline"], burst=(burst_every_s, 10.0, 10.0))
    th = [threading.Thread(target=ui_load, daemon=True), threading.Thread(target=sampler, daemon=True)]
    for t in th:
        t.start()
    t_start = time.time()
    try:
        r = run_session("baseline", base=base, window_s=window, rate_multiplier=rate, pace=True, scenario_obj=sc,
                        ingest_cfg=IngestConfig(stage_sample_cap=20_000))
    finally:
        stop.set()
        for t in th:
            t.join(5)
    ing = r["ingest"]
    calc_sorted = sorted(calc_ms)
    rep = {
        "origin": "synthetic", "real_minutes": round((time.time() - t_start) / 60, 2), "virtual_window_s": window,
        "ingest": {"events": r["session"]["events"], "stored": ing["counts"]["confirmed_stored"], "lost": ing["counts"]["lost_total"],
                   "max_queue_depth": ing["max_queue_depth"], "latency_total_ms": ing["stage_ms"]["total"], "verify_match": r["verify"]["match"],
                   "instrument_memory": ing["instrument_memory"]},
        "ui_calc_ms": {"n": len(calc_sorted), "median": calc_sorted[len(calc_sorted) // 2] if calc_sorted else None,
                       "p95": calc_sorted[int(len(calc_sorted) * 0.95) - 1] if len(calc_sorted) >= 20 else None,
                       "max": calc_sorted[-1] if calc_sorted else None},
        "memory_samples": samples,
        "rss_first_last_mb": [samples[0]["rss_mb"], samples[-1]["rss_mb"]] if samples else None,
        "note": "합성 부하. 실제 장중 안정성은 미검증",
    }
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, f"soak-{datetime.now(tz=KST).strftime('%Y%m%dT%H%M%S')}.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2, default=str)
    rep["report_path"] = p
    return rep
