"""데이터 관리 > 시스템 관리 > 시스템 진단(STOCK-03A). 관리자 전용·조회 전용.

원칙
- 읽기만 한다. DB는 읽기 전용 연결(SQLite `mode=ro` + `query_only`, PostgreSQL 은 카탈로그·통계 조회)로 열고, 없는 파일을 만들지 않는다.
- 외부 공급처(토스·키움·한투·ECOS·공공데이터포털·FRED·야후)를 호출하지 않는다. 공급처 상태는 저장된 마지막 확인 결과만 읽는다.
- NAS MySQL 접속은 관리자가 '연결 확인' 버튼을 눌렀을 때만, 서버 환경변수(NAS_STOCK_DB_*)에 설정된 곳에만 한다(임의 주소·포트 없음).
- 임의 명령 실행·임의 파일 탐색·Docker 소켓 접근이 없다. 조회하는 DB 파일은 설정에 정해진 파일(아래 KNOWN_FILES)뿐이다.
- 비밀값·회원 ID·DB 접속 문자열·서버 내부 경로·환경변수 값을 싣지 않는다. 내려받기는 허용 목록(EXPORT_SPEC)에 있는 필드만 내보낸다.
- 큰 표는 전체 COUNT(*) 를 하지 않는다. 실제 조회값(exact)과 추정치(estimate)·미계산(skipped)을 구분한다.
- 컨테이너 안에서 본 자원과 호스트 자원을 구분한다. 호스트 전체 자원은 deploy/diag/host-precheck.sh(운영자가 직접 실행)로 확인한다.
"""

from __future__ import annotations

import glob
import json
import os
import platform
import re
import shutil
import sqlite3
import sys
import threading
import time
from typing import Any, Callable

from . import __version__
from .timeutil import kst

# 상태 표기(화면 문구와 같음)
OK, WARN, UNKNOWN, NOT_IMPL, NOT_SET, FAIL, NA = "정상", "주의", "미확인", "미구현", "미설정", "실패", "해당 없음"

BIG_FILE = 64 * 1024 * 1024          # 이보다 큰 SQLite 파일은 전체 COUNT 를 하지 않는다
COUNT_BUDGET_S = 0.5                 # 표 하나 정확 계산 시간 한도(넘으면 추정으로)
FILE_BUDGET_S = 4.0                  # 파일 하나 전체 조사 시간 한도
PG_EXACT_MAX = 200_000               # PostgreSQL 통계 추정 행 수가 이보다 적을 때만 정확 COUNT
HUB_TABLES = ("provider_credentials", "provider_state", "provider_check_log", "provider_terms")
MIG_005 = "005_provider_hub.sql"

# 조회 허용 SQLite 파일(논리 이름 → 설정에서 경로를 얻는 방법, 설명, 날짜 범위를 볼 표·열)
# 날짜 열은 색인 첫 열이거나 작은 표만(큰 표 전체 훑기 방지)
KNOWN_FILES: tuple[tuple[str, str, tuple[tuple[str, str, str], ...]], ...] = (
    ("stockapp", "기존 운영 DB(화면·전략·종목·실시세 Hot DB·운영 기록)",
     (("bars_1m", "date", "키움 1분봉 거래일"), ("index_1m", "date", "지수 1분봉 거래일"), ("trading_days", "date", "거래일 달력"))),
    ("toss", "토스 분봉 DB(분석 전용, 토스 워커가 씀)", (("toss_bars_1m", "date", "토스 1분봉 거래일"), ("toss_bars_5m", "date", "토스 5분봉 거래일"))),
    ("quotes", "전 종목 현재가·추세 DB(토스 워커가 씀)", (("quotes", "date", "현재가 기준일"),)),
    ("toss_deep", "토스 3년 백필 작업 파일", (("deep_chunks", "d_from", "백필 구간 시작일"),)),
    ("yahoo", "야후 파이낸스 원자재 일별 시세(읽기 전용 보존)", (("yahoo_daily", "trade_date", "원자재 기준일"),)),
)
# 마지막 갱신 시각을 볼 수 있는 표·열(정수 초)
UPDATED_COLS: dict[str, tuple[tuple[str, str], ...]] = {
    "stockapp": (("ops_log", "created_at"), ("job_runs", "started_at")),
    "toss": (("toss_state", "updated_at"),),
    "quotes": (("quotes", "updated_at"),),
    "toss_deep": (("deep_state", "updated_at"),),
    "yahoo": (("yahoo_daily", "fetched_at"),),
}


class Busy(Exception):
    pass


def file_paths(settings: Any, main_db_path: str | None) -> dict[str, str | None]:
    """설정으로 정해지는 파일만(디렉터리 탐색 없음)."""
    d = settings.data_dir
    return {
        "stockapp": main_db_path,
        "toss": settings.toss_db_path or os.path.join(d, "toss.db"),
        "quotes": settings.toss_quotes_path or os.path.join(d, "quotes.db"),
        "toss_deep": settings.toss_deep_path or os.path.join(d, "toss_deep.db"),
        "yahoo": os.path.join(d, "yahoo.db"),
    }


# ====================================================================== 작은 도구
def _read(p: str) -> str | None:
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def _int(s: str | None) -> int | None:
    try:
        return int(str(s).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def _kst(ts: Any) -> str | None:
    try:
        return kst(int(ts)) if ts else None
    except (TypeError, ValueError):
        return None


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _file_bytes(path: str) -> int:
    n = 0
    for p in (path, path + "-wal"):
        try:
            n += os.path.getsize(p)
        except OSError:
            pass
    return n


def _ro(path: str, budget_s: float) -> tuple[sqlite3.Connection, list[float]]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1.0, check_same_thread=False)
    con.execute("PRAGMA query_only = 1")
    con.execute("PRAGMA busy_timeout = 1000")
    deadline = [time.monotonic() + budget_s]
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline[0] else 0, 10_000)
    return con, deadline


def _range_txt(r: dict[str, Any]) -> str:
    """자료 기간 한 줄. 확인 못한 쪽은 '—~—' 대신 이유를 적는다(STOCK-05)."""
    if r.get("first") or r.get("last"):
        return f"{r.get('what')} {r.get('first') or '확인 불가'}~{r.get('last') or '확인 불가'}" + (f" ({r.get('note')})" if r.get("state") == UNKNOWN else "")
    return f"{r.get('what')} {r.get('state') or '확인 불가'}" + (f"({r.get('note')})" if r.get("note") else "")


def _bounded(con: sqlite3.Connection, deadline: list[float], sql: str, params: tuple = (), budget_s: float = COUNT_BUDGET_S) -> Any:
    """시간 한도 안에서 한 줄 조회. 한도를 넘으면 TimeoutError."""
    old = deadline[0]
    deadline[0] = min(old, time.monotonic() + budget_s)
    try:
        return con.execute(sql, params).fetchone()
    except sqlite3.OperationalError as e:
        if "interrupt" in str(e).lower():
            raise TimeoutError from None
        raise
    finally:
        deadline[0] = old


# ====================================================================== 3.2 자원(컨테이너 기준)
def in_container() -> bool:
    if os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"):
        return True
    cg = _read("/proc/1/cgroup") or ""
    return any(k in cg for k in ("docker", "containerd", "kubepods", "libpod"))


def _cgroup_cpu_usage_us() -> int | None:
    v2 = _read("/sys/fs/cgroup/cpu.stat")
    if v2:
        for ln in v2.splitlines():
            if ln.startswith("usage_usec"):
                return _int(ln.split()[1])
    v1 = _read("/sys/fs/cgroup/cpuacct/cpuacct.usage") or _read("/sys/fs/cgroup/cpu,cpuacct/cpuacct.usage")
    n = _int(v1)
    return None if n is None else n // 1000


def resources(data_dir: str, sample_s: float = 0.25) -> dict[str, Any]:
    """컨테이너(이 프로세스가 속한 cgroup) 안에서 보이는 자원. 호스트 전체 값으로 표시하지 않는다."""
    cont = in_container()
    out: dict[str, Any] = {"scope": "container" if cont else "process_host",
                           "scope_label": "웹 컨테이너 안에서 본 값(호스트 전체 아님)" if cont else "웹 프로세스가 도는 서버에서 본 값(컨테이너 아님으로 판정)",
                           "host_note": "OVHCloud 호스트 전체 CPU·메모리·디스크와 다른 컨테이너 자원은 deploy/diag/host-precheck.sh 를 운영자가 서버에서 실행해 확인합니다(웹은 Docker 소켓에 접근하지 않음)."}
    # CPU
    quota = _read("/sys/fs/cgroup/cpu.max")
    limit_cpus: float | None = None
    if quota and not quota.startswith("max"):
        q, p = (quota.split() + ["100000"])[:2]
        if _int(q) and _int(p):
            limit_cpus = round(int(q) / int(p), 2)
    else:
        q1, p1 = _int(_read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")), _int(_read("/sys/fs/cgroup/cpu/cpu.cfs_period_us"))
        if q1 and q1 > 0 and p1:
            limit_cpus = round(q1 / p1, 2)
    u0, t0 = _cgroup_cpu_usage_us(), time.monotonic()
    pct: float | None = None
    src = "cgroup"
    if u0 is not None and sample_s > 0:
        time.sleep(sample_s)
        u1, t1 = _cgroup_cpu_usage_us(), time.monotonic()
        if u1 is not None and t1 > t0:
            pct = round((u1 - u0) / ((t1 - t0) * 1e6) * 100, 1)
    elif u0 is None:
        c0, w0 = time.process_time(), time.monotonic()
        if sample_s > 0:
            time.sleep(sample_s)
            pct = round((time.process_time() - c0) / max(time.monotonic() - w0, 1e-6) * 100, 1)
        src = "process"
    out["cpu"] = {"visible_cpus": os.cpu_count(), "limit_cpus": limit_cpus,
                  "limit_label": f"{limit_cpus}개" if limit_cpus else "제한 없음(호스트 CPU 공유)",
                  "usage_pct_of_one_cpu": pct, "usage_source": {"cgroup": "컨테이너 cgroup 사용 시간", "process": "웹 프로세스만"}[src],
                  "sample_s": sample_s,
                  "note": "사용률은 CPU 1개를 100%로 본 값(짧은 표본). 보이는 CPU 수는 컨테이너에서도 호스트 값일 수 있음"}
    # 메모리
    mmax = _read("/sys/fs/cgroup/memory.max")
    mcur = _int(_read("/sys/fs/cgroup/memory.current"))
    if mmax is None:
        lim1 = _int(_read("/sys/fs/cgroup/memory/memory.limit_in_bytes"))
        mmax = None if lim1 is None else ("max" if lim1 >= 1 << 60 else str(lim1))
        mcur = mcur if mcur is not None else _int(_read("/sys/fs/cgroup/memory/memory.usage_in_bytes"))
    limit_b = None if not mmax or mmax == "max" else _int(mmax)
    rss = None
    st = _read("/proc/self/status") or ""
    for ln in st.splitlines():
        if ln.startswith("VmRSS:"):
            rss = (_int(ln.split()[1]) or 0) * 1024
    out["memory"] = {"limit_bytes": limit_b, "limit_label": "제한 없음(호스트 메모리 공유, 호스트 크기는 이 화면에서 확정하지 않음)" if limit_b is None else None,
                     "cgroup_used_bytes": mcur, "process_rss_bytes": rss,
                     "note": "cgroup 사용량은 웹 컨테이너 전체(페이지 캐시 포함). 수집기·토스 워커는 다른 컨테이너라 포함되지 않음"}
    # 파일시스템(데이터 폴더가 있는 곳)
    try:
        du = shutil.disk_usage(data_dir)
        out["disk"] = {"total_bytes": du.total, "used_bytes": du.used, "free_bytes": du.free,
                       "used_pct": round(du.used / du.total * 100, 1) if du.total else None,
                       "scope_label": "데이터 폴더가 있는 파일시스템(도커 볼륨이면 그 볼륨이 놓인 호스트 디스크 값)",
                       "note": "다른 파일시스템(예: 도커 이미지 저장 위치가 다른 디스크)은 포함되지 않을 수 있음"}
    except OSError as e:
        out["disk"] = {"state": UNKNOWN, "note": f"데이터 폴더 용량 확인 실패({type(e).__name__})"}
    return out


# ====================================================================== 3.3 운영 DB
def _sqlite_table_rows(con: sqlite3.Connection, deadline: list[float], name: str, big: bool, stat1: dict[str, int]) -> dict[str, Any]:
    if not big:
        try:
            n = _bounded(con, deadline, f"SELECT COUNT(*) FROM {_qi(name)}")[0]
            return {"rows": int(n), "rows_kind": "exact"}
        except TimeoutError:
            pass
    if name in stat1:
        return {"rows": stat1[name], "rows_kind": "estimate", "rows_note": "sqlite_stat1 통계(ANALYZE 시점)"}
    try:
        r = _bounded(con, deadline, f"SELECT MAX(rowid) - MIN(rowid) + 1 FROM {_qi(name)}", budget_s=0.3)
        if r and r[0] is not None:
            return {"rows": int(r[0]), "rows_kind": "estimate", "rows_note": "rowid 범위로 어림(삭제된 행 포함 가능)"}
        if r:
            return {"rows": 0, "rows_kind": "estimate", "rows_note": "rowid 없음(빈 표로 보임)"}
    except (TimeoutError, sqlite3.OperationalError):
        pass
    return {"rows": None, "rows_kind": "skipped", "rows_note": "큰 표라 전체 계산 생략(WITHOUT ROWID 등)"}


def inspect_sqlite(path: str | None, name: str, label: str, date_specs: tuple, updated: tuple, *, deep: bool) -> dict[str, Any]:
    """설정된 SQLite 파일 하나. 파일이 없으면 만들지 않고 '없음'으로."""
    out: dict[str, Any] = {"name": name, "label": label, "kind": "sqlite"}
    if not path or not os.path.isfile(path):
        out.update(exists=False, state=NOT_SET if name != "stockapp" else UNKNOWN, note="파일 없음(이 서버에서 아직 만들어지지 않았거나 다른 볼륨)")
        return out
    size = _file_bytes(path)
    big = size >= BIG_FILE
    out.update(exists=True, bytes=size, big=big, file=os.path.basename(path), modified_kst=_kst(os.path.getmtime(path)))
    try:
        con, deadline = _ro(path, FILE_BUDGET_S)
    except sqlite3.Error as e:
        out.update(state=FAIL, note=f"읽기 전용 열기 실패({type(e).__name__})")
        return out
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        stat1: dict[str, int] = {}
        try:
            for tbl, _idx, stat in con.execute("SELECT tbl, idx, stat FROM sqlite_stat1"):
                n = _int(stat)
                if n is not None:
                    stat1[tbl] = max(stat1.get(tbl, 0), n)
        except sqlite3.Error:
            pass
        tables = []
        for t in names:
            row: dict[str, Any] = {"table": t}
            if deep:
                if time.monotonic() > deadline[0]:
                    row.update(rows=None, rows_kind="skipped", rows_note="파일 조사 시간 한도")
                else:
                    row.update(_sqlite_table_rows(con, deadline, t, big, stat1))
            tables.append(row)
        out["tables"] = tables
        out["table_count"] = len(names)
        ranges = []
        for tbl, col, what in date_specs:
            if tbl not in names:
                ranges.append({"what": what, "table": tbl, "state": NA, "note": "표 없음"})
                continue
            # STOCK-05: MIN 과 MAX 를 한 문장에 함께 쓰면 SQLite 의 최소·최대 최적화가 꺼져 큰 표(토스 2GB)를 전부 읽다가
            # 시간 한도에 걸린다(운영 진단 '—~—'). 각각 따로 물어 색인 끝만 읽게 한다.
            got: dict[str, Any] = {}
            for k, fn in (("first", "MIN"), ("last", "MAX")):
                try:
                    got[k] = _bounded(con, deadline, f"SELECT {fn}({_qi(col)}) FROM {_qi(tbl)}", budget_s=1.0)[0]
                except (TimeoutError, sqlite3.Error):
                    got[k] = None
                    got[k + "_unknown"] = True
            if got.get("first_unknown") or got.get("last_unknown"):
                miss = "·".join(x for x, f in (("처음", got.get("first_unknown")), ("마지막", got.get("last_unknown"))) if f)
                ranges.append({"what": what, "table": tbl, "first": got["first"], "last": got["last"], "state": UNKNOWN,
                               "note": f"{miss} 날짜를 시간 한도(1초) 안에 확인 못함(표가 크거나 색인 없음)"})
            else:
                ranges.append({"what": what, "table": tbl, "first": got["first"], "last": got["last"], "state": OK if got["first"] else "자료 없음",
                               **({} if got["first"] else {"note": "표에 행이 없음"})})
        out["date_ranges"] = ranges
        last = None
        for tbl, col in updated:
            if tbl in names:
                try:
                    v = _bounded(con, deadline, f"SELECT MAX({_qi(col)}) FROM {_qi(tbl)}", budget_s=1.0)[0]
                    if v is not None and (last is None or int(v) > last):
                        last = int(v)
                except (TimeoutError, sqlite3.Error, ValueError, TypeError):
                    pass
        out["last_write_kst"] = _kst(last)
        out["last_write_basis"] = "표에 남은 마지막 기록 시각" if last else "기록 시각 없음(파일 수정 시각 참고)"
        out["state"] = OK
    except sqlite3.Error as e:
        out.update(state=FAIL, note=f"조회 실패({type(e).__name__})")
    finally:
        con.close()
    return out


def operational_db(db: Any, pg_dsn_set: bool) -> dict[str, Any]:
    """현재 연결된 운영 DB(웹이 쓰는 stockapp DB). 마이그레이션·공급처 표 존재 확인 포함. 인증정보 값은 읽지 않는다."""
    out: dict[str, Any] = {"backend": db.backend, "backend_label": {"sqlite": "SQLite", "postgres": "PostgreSQL"}.get(db.backend, db.backend)}
    if db.backend == "sqlite":
        out["version"] = sqlite3.sqlite_version
        info = inspect_sqlite(db.path, "stockapp", "기존 운영 DB", KNOWN_FILES[0][2], UPDATED_COLS["stockapp"], deep=True)
        out["connected"] = bool(info.get("exists")) and info.get("state") == OK
        out["bytes"] = info.get("bytes")
        out["bytes_kind"] = "exact(파일+WAL)"
        out["tables"] = info.get("tables", [])
        out["date_ranges"] = info.get("date_ranges", [])
        out["last_write_kst"] = info.get("last_write_kst")
        names = {t["table"] for t in out["tables"]}
        try:
            con, _ = _ro(db.path, 1.0)
            try:
                migs = [r[0] for r in con.execute("SELECT name FROM schema_migrations ORDER BY name")] if "schema_migrations" in names else []
            finally:
                con.close()
        except sqlite3.Error:
            migs = []
        try:
            out["journal_mode"] = db.scalar("PRAGMA journal_mode")
        except Exception:  # noqa: BLE001
            out["journal_mode"] = None
    else:
        out["connected"] = False
        try:
            out["version"] = db.scalar("SHOW server_version")
            out["connected"] = True
            out["bytes"] = int(db.scalar("SELECT pg_database_size(current_database())") or 0)
            out["bytes_kind"] = "exact(pg_database_size)"
            rows = db.query("SELECT c.relname AS t, c.reltuples::BIGINT AS est, pg_total_relation_size(c.oid) AS b FROM pg_class c "
                            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r','p') AND n.nspname = current_schema() ORDER BY c.relname")
            tables = []
            for r in rows:
                est = int(r["est"]) if r["est"] is not None else -1
                row = {"table": r["t"], "bytes": int(r["b"] or 0)}
                if 0 <= est < PG_EXACT_MAX:
                    row.update(rows=int(db.scalar(f"SELECT COUNT(*) FROM {_qi(r['t'])}")), rows_kind="exact")
                elif est >= 0:
                    row.update(rows=est, rows_kind="estimate", rows_note="pg_class.reltuples(통계)")
                else:
                    row.update(rows=None, rows_kind="skipped", rows_note="통계 없음(ANALYZE 전)")
                tables.append(row)
            out["tables"] = tables
            names = {t["table"] for t in tables}
            migs = [r[0] for r in db.rows("SELECT name FROM schema_migrations ORDER BY name")] if "schema_migrations" in names else []
            ranges = []
            for tbl, col, what in KNOWN_FILES[0][2]:
                if tbl in names:
                    r = db.one(f"SELECT MIN({col}) AS a, MAX({col}) AS b FROM {tbl}")
                    ranges.append({"what": what, "table": tbl, "first": r["a"], "last": r["b"], "state": OK if r["a"] else "자료 없음"})
            out["date_ranges"] = ranges
        except Exception as e:  # noqa: BLE001
            out.update(state=FAIL, note=f"PostgreSQL 조회 실패({type(e).__name__})")
            out.setdefault("tables", [])
            names, migs = set(), []
    present = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "migrations", db.backend, "*.sql")))
    shipped = [os.path.basename(p) for p in present]
    out["migrations"] = {"applied": migs, "latest_applied": migs[-1] if migs else None, "shipped": shipped,
                         "pending": [m for m in shipped if m not in migs],
                         "mig_005_applied": MIG_005 in migs,
                         "note": "웹·수집기가 시작할 때 아직 적용하지 않은 마이그레이션을 자동 적용합니다(Repo.init_live → Database.migrate)."}
    out["hub_tables"] = [{"table": t, "exists": t in names} for t in HUB_TABLES]
    out["credentials_note"] = "provider_credentials 의 값은 읽지 않습니다(존재 여부와 행 수만)."
    return out


# ====================================================================== 3.5 야후
def yahoo_baseline(path: str) -> dict[str, Any]:
    """기존 yahoo.db 원자재 9종 현황(STOCK-06 이전 전 기준값). 읽기 전용, 야후 호출 없음, 파일이 없으면 만들지 않음."""
    from .yahoo import COMMODITIES

    out: dict[str, Any] = {"file_exists": os.path.isfile(path), "external_call": False,
                           "policy": "야후 원본은 개인 내부 조회·분석용. 외부 공개·외부 AI 전송 금지(D-029). 이 내려받기 자료는 건수·날짜·단위만 담고 시세 값은 담지 않음"}
    if not out["file_exists"]:
        out.update(state=NOT_SET, note="yahoo.db 없음(야후 원자재를 한 번도 저장하지 않았거나 다른 볼륨). 새로 만들지 않습니다.",
                   items=[{"symbol": s, "name": n, "unit": u, "state": NOT_SET} for s, n, _g, u in COMMODITIES])
        return out
    out["bytes"] = _file_bytes(path)
    try:
        con, deadline = _ro(path, FILE_BUDGET_S)
    except sqlite3.Error as e:
        out.update(state=FAIL, note=f"읽기 전용 열기 실패({type(e).__name__})", items=[])
        return out
    items = []
    try:
        has = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "yahoo_daily" not in has:
            out.update(state=NA, note="yahoo_daily 표 없음", items=[])
            return out
        agg = {r[0]: r for r in con.execute(
            "SELECT symbol, COUNT(*), MIN(trade_date), MAX(trade_date), MAX(fetched_at), "
            "SUM(open IS NULL), SUM(high IS NULL), SUM(low IS NULL), SUM(close IS NULL), SUM(volume IS NULL), "
            "COUNT(DISTINCT currency), MIN(currency), COUNT(DISTINCT unit), MIN(unit) FROM yahoo_daily GROUP BY symbol")}
        dup = {r[0]: r[1] for r in con.execute(
            "SELECT symbol, COUNT(*) FROM (SELECT symbol, trade_date FROM yahoo_daily GROUP BY symbol, trade_date HAVING COUNT(*) > 1) GROUP BY symbol")}
        sync = {}
        if "yahoo_sync" in has:
            sync = {r[0]: r for r in con.execute("SELECT symbol, last_synced_at, last_status FROM yahoo_sync")}
        for sym, name, group, unit in COMMODITIES:
            a = agg.get(sym)
            s = sync.get(sym)
            if not a:
                items.append({"symbol": sym, "name": name, "group": group, "unit": unit, "rows": 0, "state": "자료 없음",
                              "last_status": s[2] if s else None})
                continue
            nulls = {"open": a[5], "high": a[6], "low": a[7], "close": a[8], "volume": a[9]}
            items.append({"symbol": sym, "name": name, "group": group, "rows": a[1], "first_date": a[2], "last_date": a[3],
                          "unit": a[13] if a[12] == 1 else unit, "unit_mixed": a[12] > 1,
                          "currency": a[11] if a[10] == 1 else (None if a[10] == 0 else "여러 통화"),
                          "nulls": nulls, "null_total": int(sum(v or 0 for v in nulls.values())),
                          "duplicates": int(dup.get(sym, 0)), "duplicate_basis": "기본키(symbol, trade_date) 기준 중복 날짜 수",
                          "last_saved_kst": _kst(a[4]), "last_synced_kst": _kst(s[1]) if s else None,
                          "last_status": s[2] if s else None, "state": OK})
        out["items"] = items
        out["total_rows"] = sum(int(i.get("rows") or 0) for i in items)
        out["state"] = OK
    except sqlite3.Error as e:
        out.update(state=FAIL, note=f"조회 실패({type(e).__name__})", items=items)
    finally:
        con.close()
    return out


# ====================================================================== 3.6 수집기
def _age(now: int, ts: Any) -> int | None:
    try:
        return now - int(ts) if ts else None
    except (TypeError, ValueError):
        return None


def workers(*, live: bool, now: int, collector: dict[str, Any], collector_raw: dict[str, Any] | None, toss: dict[str, Any] | None,
            kiwoom_last_bar: int | None, toss_last: dict[str, Any] | None, quotes_last: int | None,
            jobs: list[dict[str, Any]], internal_token_set: bool, stale_after_s: int) -> dict[str, Any]:
    """기존 기록(meta.collector_status·toss_meta.toss_status·job_runs)만 읽는다. 기록이 없으면 '미확인'(정상으로 보지 않음)."""
    rows = []
    if not live:
        note = "합성 모드: 실시세 수집기·토스 워커 없음"
        rows.append({"id": "kiwoom", "name": "키움 수집기(story-stock-collector)", "state": NA, "note": note})
        rows.append({"id": "toss", "name": "토스 워커(story-stock-toss)", "state": NA, "note": note})
    else:
        # 키움
        if not collector_raw:
            rows.append({"id": "kiwoom", "name": "키움 수집기(story-stock-collector)", "state": UNKNOWN, "run_state": None,
                         "note": "수집기 기록 없음(stockapp collect 를 실행한 적 없거나 다른 DB 볼륨)"})
        else:
            hb_age = collector.get("heartbeat_age_s")
            lb_age = _age(now, kiwoom_last_bar)
            alive = collector.get("alive")
            errs = collector_raw.get("recent_errors") or []
            rows.append({"id": "kiwoom", "name": "키움 수집기(story-stock-collector)", "run_state": collector_raw.get("state"),
                         "state": OK if alive else WARN, "heartbeat_kst": _kst(collector_raw.get("updated_at")), "heartbeat_age_s": hb_age,
                         "last_data_kst": _kst(kiwoom_last_bar), "last_data_age_s": lb_age,
                         "delayed": None if lb_age is None or collector_raw.get("state") in ("idle", "stopped") else lb_age > stale_after_s,
                         "recent_error": _err_text(errs[-1]) if errs else None, "error_count": len(errs),
                         "note": "하트비트가 오래되면 '주의'. 장 마감·휴장 중에는 마지막 수신이 오래된 것이 정상일 수 있음"})
        # 토스
        if not toss:
            rows.append({"id": "toss", "name": "토스 워커(story-stock-toss)", "state": UNKNOWN, "run_state": None,
                         "note": "토스 워커 기록 없음(toss.db 가 없거나 이 웹 컨테이너와 같은 볼륨이 아님)"})
        else:
            hb_age = _age(now, toss.get("updated_at"))
            st = toss.get("state")
            ok = hb_age is not None and hb_age <= 900 and st != "stopped"
            last = toss_last or {}
            rows.append({"id": "toss", "name": "토스 워커(story-stock-toss)", "run_state": st, "state": OK if ok else WARN,
                         "heartbeat_kst": _kst(toss.get("updated_at")), "heartbeat_age_s": hb_age,
                         "last_data_kst": last.get("last_date"), "last_data_basis": "toss.db 마지막 1분봉 거래일",
                         "quotes_updated_kst": _kst(quotes_last), "quotes_age_s": _age(now, quotes_last),
                         "recent_error": _err_text((toss.get("recent_errors") or [None])[-1] or toss.get("last_error")) if (toss.get("recent_errors") or toss.get("last_error")) else None,
                         "error_count": len(toss.get("recent_errors") or []),
                         "note": "하트비트 15분 이내면 동작 중으로 봄. 토스 토큰 발급은 이 워커만 함"})
    # n8n 내부 작업
    by_job: dict[str, dict[str, Any]] = {}
    for j in jobs:
        by_job.setdefault(j["job"], j)
    from .jobs import JOBS

    job_rows = []
    for name in JOBS:
        j = by_job.get(name)
        job_rows.append({"job": name, "last_status": j["status"] if j else None, "last_started_kst": _kst(j["started_at"]) if j else None,
                         "last_finished_kst": _kst(j.get("finished_at")) if j else None, "triggered_by": j["triggered_by"] if j else None,
                         "state": (OK if j["status"] == "ok" else WARN) if j else UNKNOWN})
    n8n = {"internal_api": "켜짐(토큰 설정됨)" if internal_token_set else "꺼짐(STOCKAPP_INTERNAL_TOKEN 미설정)",
           "state": UNKNOWN if internal_token_set else NOT_SET,
           "note": "웹은 n8n 에 접속하지 않습니다. n8n 이 부른 내부 작업 기록(job_runs, triggered_by=api)으로만 짐작합니다.",
           "jobs": job_rows}
    if any(j.get("triggered_by") == "api" for j in jobs):
        n8n["state"] = "기록 있음"
    return {"workers": rows, "n8n": n8n, "scheduler": {"state": NA, "note": "앱 안에 별도 스케줄러 없음. 배치 일정은 n8n(같은 작업의 일정 주체는 하나), 수집기·토스 워커는 스스로 시간표를 돔"}}


def _err_text(e: Any) -> str:
    from stockp0.secrets import REDACTOR

    if isinstance(e, dict):
        e = e.get("error") or e.get("message") or json.dumps(e, ensure_ascii=False)
    s = REDACTOR.text(str(e))
    s = re.sub(r"(/[\w.@-]+){2,}", "(경로 생략)", s)
    return s[:200]


# ====================================================================== 3.7·3.8 PostgreSQL·NAS 준비
def postgres_readiness(backend: str, pg_dsn_set: bool) -> dict[str, Any]:
    try:
        import psycopg  # noqa: F401

        drv = True
        ver = getattr(psycopg, "__version__", None)
    except Exception:  # noqa: BLE001
        drv, ver = False, None
    mig_dir = os.path.join(os.path.dirname(__file__), "migrations")
    pg = sorted(os.path.basename(p) for p in glob.glob(os.path.join(mig_dir, "postgres", "*.sql")))
    sq = sorted(os.path.basename(p) for p in glob.glob(os.path.join(mig_dir, "sqlite", "*.sql")))
    return {
        "current_backend": backend, "uses_postgres_now": backend == "postgres",
        "driver_installed": drv, "psycopg_version": ver,
        "driver_note": None if drv else "psycopg 미설치(운영 이미지 .[ops] 묶음에 포함되지 않음). STOCK-04 에서 이미지에 추가할지 결정",
        "pg_settings_present": pg_dsn_set, "pg_settings_note": "STOCKAPP_PG_DSN 설정 여부만(값은 표시하지 않음)",
        "migrations_postgres": pg, "migrations_sqlite": sq, "migrations_parity": pg == sq,
        "new_financial_db": {"state": "보류", "note": "신규 PostgreSQL 구축 보류(사용자 결정 D-054, STOCK-04). 신규 금융데이터 장기 원본은 NAS MySQL nuni_stock(md_* 표). "
                                                      "기존 선택적 PostgreSQL 운영 DB 기능(STOCKAPP_DB_BACKEND=postgres)은 그대로"},
        "to_check": ["기존 선택 기능으로 PostgreSQL 운영 DB 를 쓸 때만 psycopg 필요(현재 운영은 SQLite)"],
    }


def _saved_nas_check(saved: dict[str, Any] | None) -> dict[str, Any] | None:
    """NAS 금융데이터 화면(md_svc)이 DB 에 남긴 마지막 확인을 진단 형식으로(STOCK-05). 웹 재시작·CLI 진단에서도 남아 있다."""
    last = (saved or {}).get("last") or None
    if not last:
        return None
    ok = (saved or {}).get("last_ok") or {}
    return {"ok": bool(last.get("ok")), "checked_kst": kst(int(last["checked_at"])) if last.get("checked_at") else None,
            "version": (last if last.get("ok") else ok).get("version"), "ms": last.get("ms"),
            "error_type": None if last.get("ok") else (last.get("error_kind_ko") or last.get("error_kind")),
            "schema_version": ok.get("schema_version"), "source": "저장공간 관리 화면의 NAS 확인 기록(DB 저장)"}


def nas_readiness(configured: bool, last_check: dict[str, Any] | None, archive_job: dict[str, Any] | None,
                  saved: dict[str, Any] | None = None) -> dict[str, Any]:
    """STOCK-05: 이 진단에서 누른 확인(메모리) → 없으면 DB 에 저장된 NAS 확인 기록. 둘 다 없으면 '확인 전'(실패와 구분)."""
    if last_check is not None:
        last_check = {**last_check, "source": last_check.get("source") or "시스템 진단 '연결 확인' 버튼(이번 웹 프로세스)"}
    else:
        last_check = _saved_nas_check(saved)
    try:
        import pymysql  # noqa: F401

        drv = True
    except Exception:  # noqa: BLE001
        drv = False
    return {
        "configured": configured, "state": (OK if (last_check or {}).get("ok") else (FAIL if last_check else "확인 전")) if configured else NOT_SET,
        "state_note": None if last_check or not configured else "아직 NAS 연결 확인 기록이 없습니다(실패 아님). 저장공간 관리 또는 이 화면의 '연결 확인'을 누르세요",
        "driver_installed": drv,
        "last_check": last_check,
        "last_archive_job": archive_job,
        "disk_free": {"state": UNKNOWN, "note": "MySQL 연결로는 NAS 디스크 여유를 알 수 없습니다. NAS 관리 화면(DSM 등)에서 직접 확인"},
        "note": "연결 확인은 '연결 확인' 버튼을 누를 때만, 서버 설정(NAS_STOCK_DB_*)에 있는 NAS 한 곳에만 합니다. 주소·계정은 표시하지 않음",
    }


def nas_check(connect: Callable[[], Any], wall: Callable[[], float] = time.time) -> dict[str, Any]:
    """설정된 NAS MySQL 에 짧게 접속해 SELECT VERSION() 만. 오류 문구는 가림 처리."""
    t0 = time.monotonic()
    at = int(wall())
    try:
        con = connect()
        try:
            cur = con.cursor()
            cur.execute("SELECT VERSION()")
            ver = cur.fetchone()[0]
        finally:
            con.close()
        return {"ok": True, "checked_kst": kst(at), "version": str(ver)[:40], "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "checked_kst": kst(at), "error_type": type(e).__name__, "error": _err_text(e), "ms": int((time.monotonic() - t0) * 1000)}


# ====================================================================== 5. 엄격 모드 영향
STRICT_GROUPS: tuple[tuple[str, str, str], ...] = (
    ("/api/settings", "일반 설정 보기", "관리자만"),
    ("/api/ops/status", "운영 상태·진단", "관리자만"),
    ("/api/ops/quality", "품질 대조", "관리자만"),
    ("/api/ops/backup", "백업 버튼", "관리자만"),
    ("/api/ops/providers", "기존 운영·설정 > 데이터 공급처", "관리자만(엄격 모드와 관계없이 이미 관리자만)"),
    ("/api/ops/db", "DB 보기", "관리자만(관리자 설정이 있으면 이미 관리자만)"),
    ("/api/ops/macro", "매크로 데이터 조회·CSV", "관리자만(외부 조회 포함)"),
    ("/api/ops/yahoo", "야후 원자재 조회·저장", "관리자만(외부 조회 포함)"),
)
UNAFFECTED: tuple[tuple[str, str], ...] = (
    ("투자 분석 화면(/api/market·/api/symbols·/api/themes 등)", "영향 없음(엄격 모드 대상 경로 아님)"),
    ("시장 이야기·기법 연구소·시뮬레이션·다시보기", "영향 없음"),
    ("로그인·내 정보(/api/auth/*)", "영향 없음"),
    ("헬스 체크(/api/health)", "영향 없음(도커 healthcheck 계속 동작)"),
    ("내부 작업 API(/api/internal/jobs/*, n8n)", "영향 없음(내부 토큰으로 따로 판정)"),
    ("키움 수집기·토스 워커", "영향 없음(웹 API 를 부르지 않는 별도 프로세스)"),
    ("데이터 관리(/api/data/*)", "엄격 모드와 관계없이 늘 관리자만"),
)


def strict_impact(route_paths: list[str], strict: bool, admin_configured: bool, viewer_is_admin: bool) -> dict[str, Any]:
    from .admin import STRICT_PREFIXES

    affected = sorted({p for p in route_paths if p.startswith(STRICT_PREFIXES)})
    groups = []
    for pre, what, after in STRICT_GROUPS:
        paths = [p for p in affected if p == pre or p.startswith(pre + "/") or p.startswith(pre + "{")]
        groups.append({"feature": what, "prefix": pre, "routes": len(paths), "when_strict": after, "default": "로그인 회원" if pre not in ("/api/ops/providers", "/api/ops/db") else "관리자(설정 시)"})
    ready = admin_configured and viewer_is_admin
    return {
        "strict_on": strict, "admin_configured": admin_configured, "viewer_is_admin": viewer_is_admin,
        "safe_to_enable": ready,
        "safe_note": ("관리자 설정이 있고 지금 접속한 계정이 관리자로 확인되어, 엄격 모드를 켜도 본인은 기존 운영·설정을 계속 쓸 수 있습니다."
                      if ready else "관리자 설정이 없거나 지금 계정이 관리자로 확인되지 않았습니다. 이 상태로 엄격 모드를 켜면 기존 운영·설정이 모두 막힙니다."),
        "affected_route_count": len(affected), "groups": groups,
        "unaffected": [{"feature": a, "effect": b} for a, b in UNAFFECTED],
        "env": "STOCKAPP_OPS_ADMIN_STRICT=1(웹 컨테이너 재시작 필요, 끄면 즉시 원복)",
    }


# ====================================================================== 빌드 정보
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


def build_info(static_dir: str, env: dict[str, Any]) -> dict[str, Any]:
    asset = None
    idx = _read(os.path.join(static_dir, "index.html")) or ""
    m = re.search(r"assets/index-([A-Za-z0-9_-]+)\.js", idx)
    if m:
        asset = m.group(1)
    commit = str(env.get("STOCKAPP_BUILD_COMMIT", "") or "").strip().lower()
    btime = str(env.get("STOCKAPP_BUILD_TIME", "") or "").strip()
    return {"app_version": __version__, "web_build": asset, "web_build_basis": "화면 번들 파일 이름의 해시(빌드마다 바뀜)" if asset else "화면 빌드 없음",
            "commit": commit[:12] if COMMIT_RE.match(commit) else None,
            "commit_note": None if COMMIT_RE.match(commit) else "배포 커밋 미확인(이미지 빌드 때 STOCKAPP_BUILD_COMMIT 를 넘기면 표시)",
            "build_time": btime[:32] if re.fullmatch(r"[0-9T:+\-Z. ]{8,32}", btime or "") else None}


def _proc1_start(now: int) -> int | None:
    """컨테이너 1번 프로세스(보통 웹 서버) 시작 시각. /proc 로만 읽고 실패하면 None."""
    try:
        st = (_read("/proc/1/stat") or "").rsplit(")", 1)[1].split()
        ticks = int(st[19])
        up = float((_read("/proc/uptime") or "0").split()[0])
        hz = os.sysconf("SC_CLK_TCK")
        return int(now - (up - ticks / hz))
    except Exception:  # noqa: BLE001
        return None


def process_info(role: str, started: int, now: int) -> dict[str, Any]:
    """STOCK-05: 가동 시간이 '무엇의' 가동 시간인지 분명히. CLI 진단은 방금 시작한 CLI 프로세스라 0초에 가깝다(운영 진단 혼동)."""
    if role == "cli":
        p1 = _proc1_start(now) if in_container() else None
        return {"process": "CLI 진단(stockapp diag, 방금 실행한 프로세스)", "process_role": "cli", "started_kst": kst(started), "uptime_s": now - started,
                "uptime_basis": "CLI 프로세스 자체 가동 시간이라 웹 서버 가동 시간이 아님",
                "web_started_kst": kst(p1) if p1 else None, "web_uptime_s": (now - p1) if p1 else None,
                "web_uptime_basis": "같은 컨테이너 1번 프로세스(/proc/1) 시작 시각 기준" if p1 else "웹 서버 가동 시간은 화면(데이터 관리 > 시스템 진단)에서 확인"}
    out = {"process": "웹(stockapp serve)", "process_role": "web", "started_kst": kst(started), "uptime_s": now - started,
           "uptime_basis": "이 웹 프로세스가 시작된 뒤 지난 시간", "web_started_kst": kst(started), "web_uptime_s": now - started, "web_uptime_basis": "이 웹 프로세스"}
    # 'python -c create_app()' 처럼 웹이 아닌 프로세스에서 만든 진단: 컨테이너 1번 프로세스가 훨씬 오래 떠 있으면 그 값을 따로 적는다
    p1 = _proc1_start(now) if in_container() and os.getpid() != 1 else None
    if p1 and started - p1 > 120:
        out.update(process="웹이 아닌 프로세스일 수 있음(1번 프로세스와 시작 시각 다름)",
                   uptime_basis="이 진단을 만든 프로세스의 가동 시간(웹 서버가 아닐 수 있음)",
                   web_started_kst=kst(p1), web_uptime_s=now - p1, web_uptime_basis="같은 컨테이너 1번 프로세스(/proc/1) 시작 시각 기준")
    return out


# ====================================================================== 조립
class SystemDiagnostics:
    def __init__(self, *, settings: Any, db: Any, policy: Any, started: int, static_dir: str, env: dict[str, Any],
                 collector: Callable[[], dict[str, Any]], collector_raw: Callable[[], dict[str, Any] | None],
                 toss_status: Callable[[], dict[str, Any] | None], provider_rows: Callable[[], list[dict[str, Any]]],
                 provider_summary: Callable[[list[dict[str, Any]]], dict[str, Any]], keys_ready: Callable[[], bool],
                 nas_configured: bool, nas_connect: Callable[[], Any] | None, route_paths: Callable[[], list[str]],
                 auth_enabled: Callable[[], bool], wall: Callable[[], float] = time.time, cpu_sample_s: float = 0.25,
                 storage_summary: Callable[[], dict[str, Any]] | None = None, nas_saved: Callable[[], dict[str, Any]] | None = None,
                 process_role: str = "web") -> None:
        self.s, self.db, self.policy, self.started, self.static_dir, self.env = settings, db, policy, started, static_dir, env
        self.collector, self.collector_raw, self.toss_status = collector, collector_raw, toss_status
        self.provider_rows, self.provider_summary, self.keys_ready = provider_rows, provider_summary, keys_ready
        self.nas_configured, self.nas_connect, self.route_paths, self.auth_enabled = nas_configured, nas_connect, route_paths, auth_enabled
        self.wall, self.cpu_sample_s = wall, cpu_sample_s
        self.storage_summary = storage_summary
        self.nas_saved, self.process_role = nas_saved, process_role
        self.last_nas: dict[str, Any] | None = None
        self._lock = threading.Lock()

    # ---- NAS 확인(관리자 명시 요청)
    def check_nas(self) -> dict[str, Any]:
        if not self.nas_configured or self.nas_connect is None:
            r = {"ok": False, "checked_kst": kst(int(self.wall())), "error_type": "NotConfigured", "error": "NAS 접속 정보 미설정(NAS_STOCK_DB_*)"}
        else:
            if not self._lock.acquire(blocking=False):
                raise Busy("다른 진단이 진행 중입니다. 잠시 뒤 다시 시도하세요.")
            try:
                r = nas_check(self.nas_connect, self.wall)
            finally:
                self._lock.release()
        self.last_nas = r
        return r

    def _nas_saved(self) -> dict[str, Any] | None:
        if self.nas_saved is None:
            return None
        try:
            return self.nas_saved()
        except Exception:  # noqa: BLE001 - 저장 기록을 못 읽어도 진단은 계속
            return None

    # ---- 전체 진단
    def report(self, *, viewer_reason: str) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            raise Busy("다른 진단이 진행 중입니다. 잠시 뒤 다시 시도하세요.")
        try:
            return self._report(viewer_reason)
        finally:
            self._lock.release()

    def _report(self, viewer_reason: str) -> dict[str, Any]:
        s = self.s
        t0 = time.monotonic()
        now = int(self.wall())
        live = s.mode == "live"
        paths = file_paths(s, self.db.path if self.db.backend == "sqlite" else None)
        pol = self.policy
        is_admin = viewer_reason in ("ok", "no_auth_synthetic", "cli")
        app_info = {
            **build_info(self.static_dir, self.env),
            "python": platform.python_version(), "python_impl": platform.python_implementation(),
            "mode": s.mode, "mode_label": "실시세" if live else "합성(시험)",
            "server_now_kst": kst(now), "server_tz": time.strftime("%Z") or None, **process_info(self.process_role, self.started, now),
            "auth_enabled": self.auth_enabled(), "admin_configured": pol.configured,
            "admin_check": viewer_reason, "admin_check_label": {"ok": "관리자 확인됨", "no_auth_synthetic": "로그인 없는 시험 서버(합성)", "cli": "서버 안 CLI(서버 접근 권한자)"}.get(viewer_reason, viewer_reason),
            "admin_strict": pol.strict, "data_area": pol.area_on, "secrets_key_ready": self.keys_ready(),
        }
        res = resources(s.data_dir, self.cpu_sample_s)
        dbi = operational_db(self.db, bool(s.pg_dsn))
        files = []
        for name, label, specs in KNOWN_FILES:
            if name == "stockapp" and self.db.backend == "sqlite":
                files.append({"name": name, "label": label, "kind": "sqlite", "exists": True, "same_as_operational": True,
                              "bytes": dbi.get("bytes"), "table_count": len(dbi.get("tables") or []), "date_ranges": dbi.get("date_ranges"),
                              "last_write_kst": dbi.get("last_write_kst"), "state": OK if dbi.get("connected") else FAIL})
                continue
            files.append(inspect_sqlite(paths.get(name), name, label, specs, UPDATED_COLS.get(name, ()), deep=True))
        yahoo = yahoo_baseline(paths["yahoo"])
        # 수집기
        toss_last = None
        tf = next((f for f in files if f["name"] == "toss"), None)
        if tf and tf.get("date_ranges"):
            toss_last = {"last_date": tf["date_ranges"][0].get("last")}
        qf = next((f for f in files if f["name"] == "quotes"), None)
        quotes_last = None
        if qf and qf.get("exists"):
            try:
                con, dl = _ro(paths["quotes"], 1.0)
                try:
                    quotes_last = _bounded(con, dl, "SELECT MAX(updated_at) FROM quotes", budget_s=0.5)[0]
                finally:
                    con.close()
            except (sqlite3.Error, TimeoutError):
                quotes_last = None
        kb = None
        if live:
            try:
                from .live.store import HotStore

                kb = HotStore(self.db).last_bar_ts()
            except Exception:  # noqa: BLE001
                kb = None
        try:
            jobs = self.db.query("SELECT job, triggered_by, started_at, finished_at, status FROM job_runs ORDER BY run_id DESC LIMIT 50")
        except Exception:  # noqa: BLE001
            jobs = []
        wk = workers(live=live, now=now, collector=self.collector(), collector_raw=self.collector_raw(), toss=self.toss_status(),
                     kiwoom_last_bar=kb, toss_last=toss_last, quotes_last=quotes_last, jobs=jobs,
                     internal_token_set=bool(self.env.get("STOCKAPP_INTERNAL_TOKEN")), stale_after_s=s.stale_after_s)
        prov_rows = self.provider_rows()
        prov = {"external_call": False, "basis": "저장된 마지막 연결 확인 결과(진단은 공급처에 연결하지 않음)",
                "summary": {k: v for k, v in self.provider_summary(prov_rows).items() if k != "rules"},
                "rows": [{"id": r.get("id"), "name": r.get("name"), "cred_state": r.get("cred_state"), "auth": r.get("auth"), "data": r.get("data"),
                          "verdict": r.get("verdict_label"), "checked_kst": r.get("checked_kst"), "error_type": r.get("error_type")} for r in prov_rows]}
        archive_job = next(({"status": j["status"], "started_kst": _kst(j["started_at"])} for j in jobs if j["job"] == "archive-nas"), None)
        report = {
            "generated_kst": kst(now), "generated_at": now, "basis": "실제 현재 시각(서버 시각). 시장 다시보기·시각 고정과 관계없음",
            "read_only": True, "external_calls": [],
            "app": app_info, "resources": res, "database": dbi, "sqlite_files": files, "yahoo": yahoo,
            "collectors": wk, "providers": prov,
            "postgres": postgres_readiness(self.db.backend, bool(s.pg_dsn)),
            "nas": nas_readiness(self.nas_configured, self.last_nas, archive_job, saved=self._nas_saved()),
            "strict": strict_impact(self.route_paths(), pol.strict, pol.configured, is_admin),
        }
        if self.storage_summary is not None:
            try:
                report["storage"] = self.storage_summary()
            except Exception as e:  # noqa: BLE001 — 저장공간 요약 실패가 진단 전체를 막지 않게
                report["storage"] = {"error": _err_text(e)}
        report["todo"] = todo(report)
        report["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
        return report


def todo(r: dict[str, Any]) -> list[dict[str, str]]:
    """확인 필요 항목(사실에서 계산). 운영에서 확인하지 못한 것은 '미확인'으로 남긴다."""
    out: list[dict[str, str]] = []

    def add(item: str, why: str, how: str) -> None:
        out.append({"item": item, "why": why, "how": how})

    a = r["app"]
    if not a["admin_configured"]:
        add("관리자 설정", "STOCKAPP_OPS_ADMIN_SUBS 미설정", "웹 .env 에 관리자 회원 ID 를 넣고 웹 재시작")
    if not a["secrets_key_ready"]:
        add("화면 키 암호화", "STOCKAPP_SECRETS_KEY 없음 또는 형식 오류", "기존 키를 그대로 .env 에 유지(바꾸면 저장된 화면 키를 못 읽음)")
    if not a["commit"]:
        add("배포 커밋", "이미지에 커밋 정보 없음", "빌드 때 STOCKAPP_BUILD_COMMIT 전달(선택) 또는 배포 기록에 커밋 기록")
    if not a["admin_strict"]:
        add("관리자 엄격 모드", "꺼짐(기존 운영·설정은 로그인 회원 누구나)", "관리자 본인 확인 후 STOCKAPP_OPS_ADMIN_STRICT=1(사용자 결정)")
    add("호스트 자원", "웹 컨테이너에서는 호스트 전체 CPU·메모리·디스크·다른 컨테이너를 볼 수 없음", "deploy/diag/host-precheck.sh 실행")
    m = r["database"].get("migrations") or {}
    if m.get("pending"):
        add("마이그레이션", "적용 전: " + ", ".join(m["pending"]), "웹 재시작 시 자동 적용(적용 전 백업)")
    if not all(t["exists"] for t in r["database"].get("hub_tables", [])):
        add("공급처 표", "provider_* 표 일부 없음", "005 적용 확인")
    for w in r["collectors"]["workers"]:
        if w["state"] in (UNKNOWN, WARN):
            add(w["name"], w.get("note") or w["state"], "PROVIDER-VERIFY.md 절차로 확인")
    if r["nas"]["state"] in (UNKNOWN, FAIL):
        add("NAS MySQL", "연결 미확인" if r["nas"]["state"] == UNKNOWN else "연결 실패", "진단 화면 'NAS 연결 확인' 버튼(관리자)")
    if r["yahoo"].get("state") != OK:
        add("yahoo.db", r["yahoo"].get("note") or "확인 필요", "운영 볼륨에 yahoo.db 가 있는지 확인(STOCK-06 이전 기준값)")
    if r["postgres"]["uses_postgres_now"] and not r["postgres"]["driver_installed"]:
        add("PostgreSQL 드라이버", "운영 DB 가 PostgreSQL 인데 psycopg 미설치", "이미지에 pg 묶음 포함(사용자 승인)")
    md = r.get("storage") or {}
    if md and md.get("enabled") and md.get("nas_configured"):
        if md.get("schema_version") is None:
            add("NAS 금융데이터 스키마", "아직 확인 안 함", "데이터 관리 > 저장공간 관리 > NAS 연결 상태 '지금 확인'")
        elif md.get("schema_version", 0) < md.get("schema_latest", 1):
            add("NAS 금융데이터 스키마", f"md_* 표 적용 전(버전 {md.get('schema_version')} / {md.get('schema_latest')})",
                "operations/NAS-MIGRATION.md 절차(stockapp nas-md plan → apply --yes → seed --yes → verify)")
    if md and (md.get("disk_level") or {}).get("level") not in (None, 0):
        add("디스크 사용률", f"{(md.get('disk_level') or {}).get('label')} ({(md.get('disk_level') or {}).get('used_pct')}%)", "저장공간 관리 화면의 정리 후보·권장 조치 확인")
    if r["providers"]["summary"].get("unknown"):
        add("공급처 연결", f"미확인 {r['providers']['summary']['unknown']}곳", "배포 후 PROVIDER-VERIFY.md 순서로 1회씩 연결 확인")
    return out


# ====================================================================== 4. 내려받기(허용 목록)
# 값: True = 스칼라 그대로, dict = 하위 허용 목록, [dict] = 목록의 각 원소에 같은 허용 목록, "list" = 스칼라 목록
_ROWS = {"table": True, "rows": True, "rows_kind": True, "rows_note": True, "bytes": True}
_RANGE = {"what": True, "table": True, "first": True, "last": True, "state": True, "note": True}
EXPORT_SPEC: dict[str, Any] = {
    "generated_kst": True, "basis": True, "read_only": True,
    "app": {"app_version": True, "web_build": True, "commit": True, "commit_note": True, "build_time": True, "python": True, "mode": True, "mode_label": True,
            "server_now_kst": True, "started_kst": True, "uptime_s": True, "process": True, "process_role": True, "uptime_basis": True,
            "web_started_kst": True, "web_uptime_s": True, "web_uptime_basis": True, "auth_enabled": True, "admin_configured": True,
            "admin_check": True, "admin_check_label": True, "admin_strict": True, "data_area": True, "secrets_key_ready": True},
    "resources": {"scope": True, "scope_label": True, "host_note": True,
                  "cpu": {"visible_cpus": True, "limit_cpus": True, "limit_label": True, "usage_pct_of_one_cpu": True, "usage_source": True, "note": True},
                  "memory": {"limit_bytes": True, "limit_label": True, "cgroup_used_bytes": True, "process_rss_bytes": True, "note": True},
                  "disk": {"total_bytes": True, "used_bytes": True, "free_bytes": True, "used_pct": True, "scope_label": True, "note": True, "state": True}},
    "database": {"backend": True, "backend_label": True, "version": True, "connected": True, "bytes": True, "bytes_kind": True, "journal_mode": True,
                 "state": True, "note": True, "last_write_kst": True, "tables": [_ROWS], "date_ranges": [_RANGE],
                 "migrations": {"applied": "list", "latest_applied": True, "pending": "list", "mig_005_applied": True, "note": True},
                 "hub_tables": [{"table": True, "exists": True}], "credentials_note": True},
    "sqlite_files": [{"name": True, "label": True, "exists": True, "same_as_operational": True, "bytes": True, "big": True, "table_count": True,
                      "modified_kst": True, "last_write_kst": True, "state": True, "note": True, "tables": [_ROWS], "date_ranges": [_RANGE]}],
    "yahoo": {"file_exists": True, "state": True, "note": True, "policy": True, "total_rows": True, "external_call": True,
              "items": [{"symbol": True, "name": True, "group": True, "rows": True, "first_date": True, "last_date": True, "unit": True,
                         "unit_mixed": True, "currency": True, "null_total": True, "nulls": {"open": True, "high": True, "low": True, "close": True, "volume": True},
                         "duplicates": True, "last_saved_kst": True, "last_synced_kst": True, "last_status": True, "state": True}]},
    "collectors": {"workers": [{"id": True, "name": True, "run_state": True, "state": True, "heartbeat_kst": True, "heartbeat_age_s": True,
                                "last_data_kst": True, "last_data_age_s": True, "delayed": True, "quotes_updated_kst": True, "error_count": True,
                                "recent_error": True, "note": True}],
                   "n8n": {"internal_api": True, "state": True, "note": True,
                           "jobs": [{"job": True, "last_status": True, "last_started_kst": True, "last_finished_kst": True, "triggered_by": True, "state": True}]},
                   "scheduler": {"state": True, "note": True}},
    "providers": {"external_call": True, "basis": True,
                  "summary": {"total": True, "registered": True, "needs_setup": True, "recent_ok": True, "recent_fail": True, "unknown": True},
                  "rows": [{"id": True, "name": True, "cred_state": True, "auth": True, "data": True, "verdict": True, "checked_kst": True, "error_type": True}]},
    "postgres": {"current_backend": True, "uses_postgres_now": True, "driver_installed": True, "psycopg_version": True, "pg_settings_present": True,
                 "migrations_postgres": "list", "migrations_parity": True, "new_financial_db": {"state": True, "note": True}, "to_check": "list"},
    "nas": {"configured": True, "state": True, "state_note": True, "driver_installed": True,
            "last_check": {"ok": True, "checked_kst": True, "version": True, "ms": True, "error_type": True, "schema_version": True, "source": True},
            "last_archive_job": {"status": True, "started_kst": True}, "disk_free": {"state": True, "note": True}},
    "strict": {"strict_on": True, "admin_configured": True, "viewer_is_admin": True, "safe_to_enable": True, "safe_note": True,
               "affected_route_count": True, "env": True,
               "groups": [{"feature": True, "prefix": True, "routes": True, "when_strict": True, "default": True}],
               "unaffected": [{"feature": True, "effect": True}]},
    "storage": {"enabled": True, "nas_configured": True, "schema_version": True, "schema_latest": True, "nas_last_check_kst": True, "nas_last_ok_kst": True,
                "nas_last_error_kind": True, "nas_version": True, "nas_charset_server": True, "md_tables_present": True, "existing_tables_present": True,
                "disk_level": {"level": True, "label": True, "used_pct": True, "action": True}, "stock_total_bytes": True, "stock_share_pct": True,
                "sqlite_reusable_bytes": True, "wal_bytes": True, "toss_held_days": True, "toss_keep_days": True, "auto_delete": True,
                "files": [{"name": True, "main_bytes": True, "wal_bytes": True, "shm_bytes": True, "reusable_bytes": True}], "error": True},
    "todo": [{"item": True, "why": True, "how": True}],
}
_SCALAR = (str, int, float, bool, type(None))


def _pick(v: Any, spec: Any) -> Any:
    from stockp0.secrets import REDACTOR

    if spec is True:
        if not isinstance(v, _SCALAR):
            return None
        return REDACTOR.text(v) if isinstance(v, str) else v
    if spec == "list":
        return [REDACTOR.text(x) if isinstance(x, str) else x for x in (v or []) if isinstance(x, _SCALAR)]
    if isinstance(spec, list):
        return [_pick(x, spec[0]) for x in (v or []) if isinstance(x, dict)]
    if isinstance(spec, dict):
        if not isinstance(v, dict):
            return None
        return {k: _pick(v[k], sub) for k, sub in spec.items() if k in v}
    return None


def export_json(report: dict[str, Any]) -> dict[str, Any]:
    out = _pick(report, EXPORT_SPEC)
    out["export_note"] = ("허용 목록(sysdiag.EXPORT_SPEC)에 있는 필드만 내보냅니다. API 키·시크릿·토큰·비밀번호·회원 ID·DB 접속 문자열·"
                          "서버 내부 경로·환경변수 값·야후 시세 값은 담지 않습니다.")
    return out


def _b(n: Any) -> str:
    if n is None:
        return "—"
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return str(n)


def _v(x: Any) -> str:
    if x is None or x == "":
        return "—"
    if x is True:
        return "예"
    if x is False:
        return "아니오"
    return str(x).replace("|", "/").replace("\n", " ")


def _tbl(head: list[str], rows: list[list[Any]]) -> list[str]:
    if not rows:
        return ["(없음)", ""]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(_v(c) for c in r) + " |" for r in rows]
    return out + [""]


def export_markdown(e: dict[str, Any]) -> str:
    """export_json 결과(이미 허용 목록을 거친 자료)만으로 만든다."""
    a, rs, d = e.get("app", {}), e.get("resources", {}), e.get("database", {})
    L = ["# 이야기가 있는 스톡 시스템 진단", "", f"- 진단 기준시각: {e.get('generated_kst')} ({e.get('basis')})",
         "- 조회 전용 진단. 외부 공급처 호출 없음. " + (e.get("export_note") or ""), ""]
    L += ["## 1. 애플리케이션", ""] + _tbl(["항목", "값"], [
        ["앱 버전", a.get("app_version")], ["화면 빌드", a.get("web_build")], ["배포 커밋", a.get("commit") or a.get("commit_note")],
        ["Python", a.get("python")], ["운영 모드", a.get("mode_label")], ["서버 시각", a.get("server_now_kst")],
        ["진단 프로세스", a.get("process")], ["시작 시각", a.get("started_kst")], ["가동 시간(초)", f"{_v(a.get('uptime_s'))} ({_v(a.get('uptime_basis'))})"],
        ["웹 서버 가동 시간(초)", f"{_v(a.get('web_uptime_s'))} ({_v(a.get('web_uptime_basis'))})"], ["로그인 사용", a.get("auth_enabled")],
        ["관리자 설정", a.get("admin_configured")], ["관리자 확인 결과", a.get("admin_check_label") or a.get("admin_check")], ["관리자 엄격 모드", a.get("admin_strict")],
        ["데이터 관리 영역", a.get("data_area")], ["화면 키 암호화 준비", a.get("secrets_key_ready")]])
    cpu, mem, disk = rs.get("cpu", {}), rs.get("memory", {}), rs.get("disk", {})
    L += ["## 2. 서버 자원", "", f"- 범위: {rs.get('scope_label')}", f"- {rs.get('host_note')}", ""] + _tbl(["항목", "값"], [
        ["보이는 CPU 수", cpu.get("visible_cpus")], ["CPU 제한", cpu.get("limit_label")], ["CPU 사용률(1코어=100%)", cpu.get("usage_pct_of_one_cpu")],
        ["메모리 제한", _b(mem.get("limit_bytes")) if mem.get("limit_bytes") else mem.get("limit_label")],
        ["메모리 사용(cgroup)", _b(mem.get("cgroup_used_bytes"))], ["웹 프로세스 RSS", _b(mem.get("process_rss_bytes"))],
        ["데이터 파일시스템 전체", _b(disk.get("total_bytes"))], ["사용", _b(disk.get("used_bytes"))], ["남음", _b(disk.get("free_bytes"))],
        ["사용률(%)", disk.get("used_pct")], ["디스크 범위", disk.get("scope_label")]])
    m = d.get("migrations", {})
    L += ["## 3. 운영 DB", ""] + _tbl(["항목", "값"], [
        ["종류", d.get("backend_label")], ["버전", d.get("version")], ["연결", d.get("connected")], ["용량", f"{_b(d.get('bytes'))} ({d.get('bytes_kind')})"],
        ["적용 마이그레이션", ", ".join(m.get("applied") or [])], ["005_provider_hub 적용", m.get("mig_005_applied")],
        ["적용 전 마이그레이션", ", ".join(m.get("pending") or []) or "없음"], ["마지막 기록", d.get("last_write_kst")]])
    L += ["### 공급처 표 존재", ""] + _tbl(["표", "존재"], [[t["table"], t["exists"]] for t in d.get("hub_tables", [])])
    L += ["### 표별 행 수", "", "rows_kind: exact=실제 조회, estimate=추정, skipped=계산 생략", ""]
    L += _tbl(["표", "행 수", "구분", "용량", "비고"], [[t.get("table"), t.get("rows"), t.get("rows_kind"), _b(t.get("bytes")) if t.get("bytes") else "—", t.get("rows_note")] for t in d.get("tables", [])])
    L += ["### 주요 데이터 기간", ""] + _tbl(["자료", "표", "처음", "마지막", "상태"], [[r.get("what"), r.get("table"), r.get("first"), r.get("last"), r.get("state")] for r in d.get("date_ranges", [])])
    L += ["## 4. 기존 SQLite 파일", ""] + _tbl(["DB", "설명", "있음", "용량", "표 수", "파일 수정", "마지막 기록", "상태"], [
        [f.get("name"), f.get("label"), f.get("exists"), _b(f.get("bytes")), f.get("table_count"), f.get("modified_kst"), f.get("last_write_kst"), f.get("state")]
        for f in e.get("sqlite_files", [])])
    for f in e.get("sqlite_files", []):
        if f.get("date_ranges"):
            L += [f"- {f.get('name')}: " + "; ".join(_range_txt(r) for r in f["date_ranges"])]
    L += [""]
    y = e.get("yahoo", {})
    L += ["## 5. 야후 원자재(yahoo.db, 읽기 전용 기준값)", "", f"- 파일: {'있음' if y.get('file_exists') else '없음'} · 상태: {y.get('state')} · 전체 {_v(y.get('total_rows'))}건",
          f"- {y.get('policy')}", ""]
    L += _tbl(["코드", "이름", "건수", "처음", "마지막", "단위", "통화", "NULL", "중복", "마지막 저장"], [
        [i.get("symbol"), i.get("name"), i.get("rows"), i.get("first_date"), i.get("last_date"), i.get("unit"), i.get("currency"),
         i.get("null_total"), i.get("duplicates"), i.get("last_saved_kst")] for i in y.get("items", [])])
    c = e.get("collectors", {})
    L += ["## 6. 수집기·워커", ""] + _tbl(["이름", "실행 상태", "판정", "하트비트", "마지막 수신", "지연", "최근 오류"], [
        [w.get("name"), w.get("run_state"), w.get("state"), w.get("heartbeat_kst"), w.get("last_data_kst"), w.get("delayed"), w.get("recent_error")]
        for w in c.get("workers", [])])
    n8 = c.get("n8n", {})
    L += [f"- n8n 내부 작업 API: {n8.get('internal_api')} ({n8.get('state')}). {n8.get('note')}", ""]
    L += _tbl(["작업", "마지막 결과", "시작", "끝", "호출"], [[j.get("job"), j.get("last_status"), j.get("last_started_kst"), j.get("last_finished_kst"), j.get("triggered_by")] for j in n8.get("jobs", [])])
    p = e.get("providers", {})
    L += ["## 7. 공급처 상태", "", f"- {p.get('basis')}", ""] + _tbl(["공급처", "인증정보", "인증", "수신", "판정", "마지막 확인"], [
        [r.get("name"), r.get("cred_state"), r.get("auth"), r.get("data"), r.get("verdict"), r.get("checked_kst")] for r in p.get("rows", [])])
    pg = e.get("postgres", {})
    L += ["## 8. PostgreSQL 도입 준비", ""] + _tbl(["항목", "값"], [
        ["현재 운영 DB", pg.get("current_backend")], ["PostgreSQL 사용 중", pg.get("uses_postgres_now")], ["드라이버(psycopg)", pg.get("driver_installed")],
        ["psycopg 버전", pg.get("psycopg_version")], ["PostgreSQL 설정 있음", pg.get("pg_settings_present")],
        ["PostgreSQL 마이그레이션", ", ".join(pg.get("migrations_postgres") or [])], ["SQLite 와 파일 목록 일치", pg.get("migrations_parity")],
        ["신규 금융데이터 DB", (pg.get("new_financial_db") or {}).get("note")]])
    L += ["확인할 것:", ""] + [f"- {x}" for x in pg.get("to_check", [])] + [""]
    n = e.get("nas", {})
    lc = n.get("last_check") or {}
    L += ["## 9. NAS 준비", ""] + _tbl(["항목", "값"], [
        ["접속 설정", n.get("configured")], ["상태", n.get("state") + (f" — {n.get('state_note')}" if n.get("state_note") else "")],
        ["확인 기록 출처", lc.get("source")], ["드라이버(PyMySQL)", n.get("driver_installed")],
        ["마지막 연결 확인", lc.get("checked_kst")], ["결과", ("성공" if lc.get("ok") else f"실패 {lc.get('error_type')}") if lc else "확인 안 함"],
        ["MySQL 버전", lc.get("version")], ["최근 이관 작업", (n.get("last_archive_job") or {}).get("status")],
        ["NAS 디스크 여유", (n.get("disk_free") or {}).get("note")]])
    s = e.get("strict", {})
    L += ["## 10. 관리자 엄격 모드", "", f"- 현재: {'켜짐' if s.get('strict_on') else '꺼짐'} · 켜기 안전: {_v(s.get('safe_to_enable'))}", f"- {s.get('safe_note')}", ""]
    L += _tbl(["기능", "경로", "API 수", "기본", "엄격 모드"], [[g.get("feature"), g.get("prefix"), g.get("routes"), g.get("default"), g.get("when_strict")] for g in s.get("groups", [])])
    L += _tbl(["영향 없는 기능", "설명"], [[u.get("feature"), u.get("effect")] for u in s.get("unaffected", [])])
    sg = e.get("storage") or {}
    if sg:
        dl = sg.get("disk_level") or {}
        L += ["## 11. 저장공간·NAS 금융데이터(STOCK-04)", ""] + _tbl(["항목", "값"], [
            ["NAS 금융데이터 기능", sg.get("enabled")], ["NAS 접속 설정", sg.get("nas_configured")],
            ["md 스키마 버전", (f"{_v(sg.get('schema_version'))} / {_v(sg.get('schema_latest'))}" if sg.get("schema_version") is not None
                              else ("확인 전(NAS 확인 기록 없음)" if not sg.get("nas_last_check_kst") else f"확인 못함(마지막 확인 실패 {_v(sg.get('nas_last_error_kind'))})")
                              + f" / 최신 {_v(sg.get('schema_latest'))}")], ["md 표 수", sg.get("md_tables_present")],
            ["기존 표 수", sg.get("existing_tables_present")], ["NAS 마지막 확인", sg.get("nas_last_check_kst")], ["NAS 마지막 성공", sg.get("nas_last_ok_kst")],
            ["NAS 최근 오류", sg.get("nas_last_error_kind")], ["NAS MySQL 버전", sg.get("nas_version")], ["NAS 서버 문자셋", sg.get("nas_charset_server")],
            ["디스크 단계", f"{_v(dl.get('label'))} ({_v(dl.get('used_pct'))}%)"], ["스톡 SQLite 합계", _b(sg.get("stock_total_bytes"))],
            ["SQLite 내부 재사용 가능", _b(sg.get("sqlite_reusable_bytes"))], ["WAL 합계", _b(sg.get("wal_bytes"))],
            ["토스 1분봉 로컬 보유 거래일", f"{_v(sg.get('toss_held_days'))} (설정 {_v(sg.get('toss_keep_days'))})"], ["신규 자동 삭제", sg.get("auto_delete")]])
        L += _tbl(["파일", "본 파일", "WAL", "SHM", "내부 재사용"], [[f.get("name"), _b(f.get("main_bytes")), _b(f.get("wal_bytes")), _b(f.get("shm_bytes")),
                                                               _b(f.get("reusable_bytes"))] for f in sg.get("files") or []])
    L += ["## 12. 확인 필요 항목", ""] + _tbl(["항목", "이유", "방법"], [[t.get("item"), t.get("why"), t.get("how")] for t in e.get("todo", [])])
    return "\n".join(L) + "\n"
