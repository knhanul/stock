"""NAS MySQL 통합 금융데이터(md_*) 공통 접근 모듈(STOCK-04).

기존 이관 모듈(archive.py)의 접속 설정(NAS_STOCK_DB_*)·연결 함수·NasStore·SQL 분할·5.6 정적 검사를 그대로 재사용한다.
신규 금융데이터 모듈을 위해 NAS 접속 정보를 다시 입력받지 않는다.

원칙
- 웹 서버는 NAS 에 쓰지 않는다(STOCK-04). 웹은 관리자 버튼으로 읽기 전용 상태 확인만 한다(읽기 전용 트랜잭션 + 시간 제한 KILL QUERY).
- 스키마 적용·기준정보 등록은 운영자가 CLI(`stockapp nas-md …`)로 명시적으로만 한다. 기본은 실행 예정 내용만 보여 주는 계획 모드.
- 신규 마이그레이션 폴더 migrations/nas_md 는 기존 이관 작업이 자동 적용하는 migrations/mysql 과 분리(기존 백필·이관에 영향 없음).
  적용 기록은 기존 schema_migrations 표에 'nas_md/<파일>' 이름으로 남긴다(기존 이름과 겹치지 않음).
- 한 행씩 네트워크 왕복하지 않는다: 범위 한 번 읽기 → 비교 → executemany(PyMySQL 이 여러 행 INSERT 로 묶음).
- 값이 바뀌면 이전 값을 md_value_revision 에 남기고 덮어쓴다. 같은 값은 쓰지 않는다(중복 0). NULL 은 0 으로 바꾸지 않는다.
- NAS 실패가 웹 응답을 늦추지 않도록: 연결 제한시간, 조회 제한시간(5.6 은 문장 시간 제한이 없어 두 번째 연결로 KILL QUERY),
  재시도 횟수 제한, 연속 실패 뒤 쉬는 시간(NasGate). 마지막 성공·실패는 OVH 운영 DB meta 에 남긴다(NAS 가 꺼져도 화면에 보임).
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from stockp0.secrets import REDACTOR

from . import mdcatalog
from .archive import NasStore, check_mysql56, mysql_to_sqlite, split_sql
from .extract import verify_state as _VS

MD_MIG_DIR = os.path.join(os.path.dirname(__file__), "migrations", "nas_md")
MIG_PREFIX = "nas_md/"
MD_TABLES = ("md_provider", "md_series", "md_series_source", "md_market_calendar", "md_daily", "md_observation", "md_economic",
             "md_value_revision", "md_collection", "md_gap", "md_storage_catalog", "md_retention", "md_feature_daily", "md_feature_state",
             "md_event", "md_event_source", "md_event_date", "md_event_market", "md_ai_result", "md_story", "md_schedule_revision")
# 기존 nuni_stock 표(저장소 migrations/mysql 001~003 + schema_migrations). 신규 작업은 이 표를 만들거나 지우지 않는다.
EXISTING_TABLES = ("symbols", "themes", "theme_membership", "trading_days", "bars_1m", "index_1m", "prev_close", "feed_gaps", "archive_log",
                   "toss_bars_1m", "toss_bars_5m", "trade_side_1m", "trend_market", "trend_theme", "archive_table_log",
                   "toss_bars_1d", "toss_index_1m", "trend_market_hist", "trend_theme_hist", "schema_migrations")
DAILY_VALS = ("o", "h", "l", "c", "volume")
SCHEMA_VERSION_LATEST = 4


# ====================================================================== 오류 분류·재시도·쉬는 시간
class NasUnavailable(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


ERROR_KIND_KO = {"not_configured": "NAS 미설정", "disabled": "기능 꺼짐", "auth": "인증 실패", "connect": "연결 실패", "timeout": "시간 초과",
                 "disconnected": "연결 끊김", "cooldown": "잠시 쉬는 중(연속 실패)", "sql": "SQL 오류", "schema": "스키마 미적용", "unknown": "알 수 없음"}


def classify(e: BaseException) -> str:
    """예외 → 오류 종류(화면·기록용). 메시지 원문은 따로 가림 처리해 쓴다."""
    if isinstance(e, NasUnavailable):
        return e.kind
    code = None
    try:
        code = int(e.args[0]) if e.args and isinstance(e.args[0], int) else None
    except Exception:  # noqa: BLE001
        code = None
    name = type(e).__name__
    text = str(e)
    if code in (1045, 1044, 1142) or "Access denied" in text:
        return "auth"
    if code in (1317, 3024) or "interrupted" in text.lower() or isinstance(e, TimeoutError) or "timed out" in text.lower():
        return "timeout"
    if code in (2006, 2013, 2055) or "Broken pipe" in text or "Lost connection" in text:
        return "disconnected"
    if code in (2003, 2005) or isinstance(e, ConnectionError) or "NAS MySQL 접속 실패" in text or "미설정" in text:
        return "not_configured" if "미설정" in text else "connect"
    if code in (1146, 1054):
        return "schema"
    if name in ("ProgrammingError", "OperationalError", "IntegrityError", "DataError", "InternalError") or "sqlite3" in type(e).__module__:
        return "sql"
    return "unknown"


def safe_error(e: BaseException, host: str | None = None) -> str:
    s = REDACTOR.text(f"{type(e).__name__}: {e}")
    if host:
        s = s.replace(host, "<NAS_HOST>")
    return s[:300]


class NasGate:
    """연속 실패 뒤 cooldown_s 동안 NAS 호출을 바로 거절(웹·작업이 매번 연결 제한시간만큼 기다리지 않게). 성공하면 풀림."""

    def __init__(self, cooldown_s: float = 300, fail_threshold: int = 2, clock: Callable[[], float] = time.time) -> None:
        self.cooldown_s, self.fail_threshold, self.clock = cooldown_s, fail_threshold, clock
        self.fails = 0
        self.open_until = 0.0
        self.last_kind: str | None = None
        self._lock = threading.Lock()

    def check(self) -> None:
        with self._lock:
            if self.open_until and self.clock() < self.open_until:
                raise NasUnavailable("cooldown", f"NAS 연속 실패({self.last_kind})로 {int(self.open_until - self.clock())}초 동안 다시 시도하지 않음")

    def ok(self) -> None:
        with self._lock:
            self.fails, self.open_until, self.last_kind = 0, 0.0, None

    def fail(self, kind: str) -> None:
        with self._lock:
            self.fails += 1
            self.last_kind = kind
            if self.fails >= self.fail_threshold and kind in ("connect", "timeout", "disconnected", "auth"):
                self.open_until = self.clock() + self.cooldown_s

    def state(self) -> dict[str, Any]:
        now = self.clock()
        return {"fails": self.fails, "cooling": bool(self.open_until and now < self.open_until),
                "retry_after_s": max(0, int(self.open_until - now)) if self.open_until else 0, "last_kind": self.last_kind}


def with_retry(fn: Callable[[], Any], *, retries: int = 1, wait_s: float = 1.0, sleep: Callable[[float], None] = time.sleep) -> Any:
    """연결 실패·끊김만 retries 번까지 다시(멱등 작업에만 쓴다). 인증·SQL 오류는 바로 올림."""
    n = 0
    while True:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            if classify(e) not in ("connect", "disconnected") or n >= retries:
                raise
            n += 1
            sleep(wait_s * n)


# ====================================================================== 시간 제한 조회(MySQL 5.6: 두 번째 연결로 KILL QUERY)
def timed_query(nas: NasStore, sql: str, params: Iterable[Any] = (), *, limit_s: float = 10.0,
                killer: Callable[[], Any] | None = None) -> list[tuple]:
    """limit_s 를 넘으면 killer() 로 새 연결을 열어 KILL QUERY. sqlite 모의 NAS 는 그냥 실행."""
    if nas.dialect != "mysql" or killer is None:
        return nas.query(sql, params)
    cid = nas.query("SELECT CONNECTION_ID()")[0][0]
    fired = threading.Event()

    def kill() -> None:
        fired.set()
        try:
            k = killer()
            try:
                k.cursor().execute(f"KILL QUERY {int(cid)}")
            finally:
                k.close()
        except Exception:  # noqa: BLE001
            pass

    t = threading.Timer(limit_s, kill)
    t.start()
    try:
        rows = nas.query(sql, params)
        if fired.is_set():  # 중단된 문장이 오류 없이 끝나는 경우(예: SLEEP)도 결과를 믿지 않는다
            raise NasUnavailable("timeout", f"조회 제한시간({limit_s:g}초) 초과로 중단")
        return rows
    except NasUnavailable:
        raise
    except Exception as e:
        if fired.is_set():
            raise NasUnavailable("timeout", f"조회 제한시간({limit_s:g}초) 초과로 중단") from e
        raise
    finally:
        t.cancel()


# ====================================================================== 표 목록·스키마 상태
def list_tables(nas: NasStore) -> dict[str, dict[str, Any]]:
    """이름 → {rows(추정), data_bytes, index_bytes, engine, collation}. MySQL 은 information_schema(COUNT 없음)."""
    if nas.dialect == "mysql":
        rows = nas.query("SELECT TABLE_NAME, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, ENGINE, TABLE_COLLATION, CREATE_OPTIONS "
                         "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
        return {str(r[0]): {"rows": None if r[1] is None else int(r[1]), "data_bytes": None if r[2] is None else int(r[2]),
                            "index_bytes": None if r[3] is None else int(r[3]), "engine": r[4], "collation": r[5],
                            "partitioned": "partitioned" in str(r[6] or "")} for r in rows}
    rows = nas.query("SELECT name FROM sqlite_master WHERE type='table'")
    return {str(r[0]): {"rows": None, "data_bytes": None, "index_bytes": None, "engine": "sqlite", "collation": None, "partitioned": False} for r in rows}


def md_migration_files() -> list[str]:
    return sorted(glob.glob(os.path.join(MD_MIG_DIR, "*.sql")))


def _applied(nas: NasStore, tables: dict[str, Any]) -> list[str]:
    if "schema_migrations" not in tables:
        return []
    return sorted(r[0][len(MIG_PREFIX):] for r in nas.query("SELECT name FROM schema_migrations WHERE name LIKE %s", (MIG_PREFIX + "%",)))


def schema_version(applied: list[str]) -> int:
    nums = [int(n.split("_", 1)[0]) for n in applied if n[:3].isdigit()]
    return max(nums) if nums else 0


def plan(nas: NasStore) -> dict[str, Any]:
    """적용 전 상태 확인 + 실행 예정 SQL(쓰기 없음)."""
    tables = list_tables(nas)
    applied = _applied(nas, tables)
    pending = []
    for f in md_migration_files():
        name = os.path.basename(f)
        if name in applied:
            continue
        sql = open(f, encoding="utf-8").read()
        stmts = split_sql(sql)
        creates = [s.split("(", 1)[0].replace("CREATE TABLE IF NOT EXISTS", "").strip() for s in stmts if s.upper().startswith("CREATE TABLE")]
        pending.append({"name": name, "statements": len(stmts), "creates": creates,
                        "already_exist": [t for t in creates if t in tables], "mysql56_problems": check_mysql56(sql), "sql": sql})
    existing = {t: (t in tables) for t in EXISTING_TABLES}
    unknown = sorted(t for t in tables if t not in EXISTING_TABLES and t not in MD_TABLES)
    return {"dialect": nas.dialect, "applied": applied, "schema_version": schema_version(applied), "latest_version": SCHEMA_VERSION_LATEST,
            "pending": pending, "md_tables_present": [t for t in MD_TABLES if t in tables],
            "existing_tables_present": sum(existing.values()), "existing_tables_missing": [t for t, v in existing.items() if not v],
            "other_tables": unknown,
            "note": "추가만(CREATE TABLE IF NOT EXISTS). 기존 표를 바꾸거나 지우는 문장 없음. DDL 은 자동 커밋이라 실패 시 다시 실행"}


def apply(nas: NasStore, *, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """대기 중 md 마이그레이션 적용. 문장마다 실행, 파일이 다 되면 schema_migrations 에 기록(중간 실패 → 다시 실행하면 남은 표만)."""
    say = progress or (lambda _m: None)
    before = plan(nas)
    bad = [(p["name"], p["mysql56_problems"]) for p in before["pending"] if p["mysql56_problems"]]
    if bad:
        raise ValueError(f"MySQL 5.6 호환 검사 실패: {bad}")
    nas.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name VARCHAR(191) NOT NULL, applied_at BIGINT NOT NULL, PRIMARY KEY (name))"
                + (" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if nas.dialect == "mysql" else ""))
    done = []
    for p in before["pending"]:
        for stmt in split_sql(p["sql"]):
            low = stmt.lstrip().upper()
            if not (low.startswith("CREATE TABLE IF NOT EXISTS MD_") or low.startswith("CREATE INDEX")):
                raise ValueError(f"md 마이그레이션에는 md_ 표 추가 문장만 허용: {stmt[:60]}")
            nas.execute(stmt if nas.dialect == "mysql" else mysql_to_sqlite(stmt))
            say(f"{p['name']}: {stmt.split('(', 1)[0].strip()}")
        nas.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (%s, %s)", (MIG_PREFIX + p["name"], int(time.time())))
        nas.commit()
        done.append(p["name"])
    after = plan(nas)
    return {"applied_now": done, "before": _brief(before), "after": _brief(after)}


def _brief(p: dict[str, Any]) -> dict[str, Any]:
    return {k: p[k] for k in ("schema_version", "applied", "md_tables_present", "existing_tables_present", "existing_tables_missing")} | \
        {"pending": [x["name"] for x in p["pending"]]}


EXPECTED_PK = {
    "md_provider": ["provider_id"], "md_series": ["series_id"], "md_series_source": ["series_id", "provider_id", "valid_from"],
    "md_market_calendar": ["market_id", "trade_date"], "md_daily": ["series_id", "provider_id", "trade_date", "adjust"],
    "md_observation": ["series_id", "provider_id", "obs_date"], "md_economic": ["series_id", "provider_id", "period_start", "realtime_start"],
    "md_value_revision": ["target", "series_id", "provider_id", "ref_date", "sub_key", "revision"], "md_collection": ["run_id"],
    "md_gap": ["series_id", "provider_id", "gap_from", "gap_kind"], "md_storage_catalog": ["dataset_key", "store_kind", "location"],
    "md_retention": ["dataset_key", "policy_kind"],
    "md_feature_daily": ["series_id", "provider_id", "calc_ver", "obs_date"], "md_feature_state": ["series_id", "provider_id", "calc_ver"],
    "md_event": ["event_id"], "md_event_source": ["event_id", "url_hash"], "md_event_date": ["event_id", "ref_date", "relation"],
    "md_event_market": ["event_id", "market"], "md_ai_result": ["result_id"], "md_story": ["story_id"],
    "md_schedule_revision": ["sid", "revision"],
}


def verify(nas: NasStore) -> dict[str, Any]:
    """적용 후 검증: 표 존재·엔진·문자셋·기본키, 기존 표 보존, 기준정보가 코드 정의와 같은지(차이 보고만)."""
    tables = list_tables(nas)
    out: dict[str, Any] = {"tables": [], "problems": []}
    pks: dict[str, list[str]] = {}
    if nas.dialect == "mysql":
        for t, c in nas.query("SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() "
                              "AND INDEX_NAME='PRIMARY' ORDER BY TABLE_NAME, SEQ_IN_INDEX"):
            pks.setdefault(str(t), []).append(str(c))
    else:
        for t in MD_TABLES:
            if t in tables:
                info = nas.query(f"PRAGMA table_info({t})")
                pks[t] = [str(r[1]) for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    for t in MD_TABLES:
        info = tables.get(t)
        row = {"table": t, "exists": info is not None}
        if info:
            row.update(engine=info["engine"], collation=info["collation"], pk=pks.get(t))
            if nas.dialect == "mysql" and (info["engine"] != "InnoDB" or not str(info["collation"] or "").startswith("utf8mb4")):
                out["problems"].append(f"{t}: 엔진·문자셋 {info['engine']}/{info['collation']}")
            if pks.get(t) != EXPECTED_PK[t]:
                out["problems"].append(f"{t}: 기본키 {pks.get(t)} ≠ {EXPECTED_PK[t]}")
        else:
            out["problems"].append(f"{t}: 없음")
        out["tables"].append(row)
    out["existing_missing"] = [t for t in EXISTING_TABLES if t not in tables]
    out["schema_version"] = schema_version(_applied(nas, tables))
    if all(r["exists"] for r in out["tables"]):
        out["reference_drift"] = seed(nas, dry_run=True)["summary"]
    out["ok"] = not out["problems"]
    return out


# ====================================================================== 기준정보 등록(멱등)
SEED_SPEC: dict[str, tuple[list[str], list[str]]] = {
    # 표 → (키, 비교·갱신할 열). created_at 은 처음 넣을 때만, 측정값(행 수·기간)은 seed 가 덮어쓰지 않는다.
    "md_provider": (["provider_id"], ["name_ko", "kind", "description", "active", "terms_ref"]),
    "md_series": (["series_id"], ["name_ko", "name_en", "description", "category", "country", "market", "currency", "unit", "unit_multiplier",
                                  "frequency", "tz", "calendar_id", "price_type", "instrument", "store_kind", "negative_allowed", "active",
                                  "purpose", "priority", "recollectable", "note"]),
    "md_series_source": (["series_id", "provider_id", "valid_from"], ["valid_to", "provider_code", "table_code", "item_code", "api_id", "priority",
                                                                      "source_unit", "granularity", "supply_status", "verify_status", "registry_ref", "basis"]),
    "md_storage_catalog": (["dataset_key", "store_kind", "location"], ["category", "description", "is_origin", "is_temp", "is_cache",
                                                                       "recollectable", "used_by", "purpose", "note"]),
    "md_retention": (["dataset_key", "policy_kind"], ["category", "local_rule", "nas_rule", "temp_max_bytes", "cache_range", "needs_nas_transfer",
                                                      "needs_verify", "recollectable", "auto_delete", "apply_state", "basis"]),
}
# 사용자가 화면·CLI 로 바꿀 수 있는 값은 seed 가 덮어쓰지 않는다(자동 삭제는 0 으로 시작, 켜는 것은 STOCK-08)
SEED_KEEP_EXISTING = {"md_retention": {"auto_delete", "apply_state"}}
# 실제 운영 검증 결과(STOCK-05 추출 검증 → `stockapp extract push-nas`)는 이 접두로 시작한다. seed 가 기준정보 초기값으로 덮어쓰지 않는다.
VERIFIED_PREFIX = "검증:"
SEED_KEEP_VERIFIED = {"md_series_source": {"verify_status"}}


def column_limits() -> dict[str, dict[str, int]]:
    """md 마이그레이션 SQL 에서 표별 VARCHAR 길이(글자 수). NAS 가 엄격 모드가 아니면 긴 값이 조용히 잘리므로 쓰기 전에 앱이 검사한다."""
    import re

    out: dict[str, dict[str, int]] = {}
    for f in md_migration_files():
        for stmt in split_sql(open(f, encoding="utf-8").read()):
            m = re.match(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*)\)", stmt, flags=re.S)
            if m:
                out[m.group(1)] = {c: int(n) for c, n in re.findall(r"^\s*(\w+)\s+VARCHAR\((\d+)\)", m.group(2), flags=re.M)}
    return out


def check_lengths(table: str, rows: Iterable[dict[str, Any]], limits: dict[str, dict[str, int]] | None = None) -> None:
    lim = (limits or column_limits()).get(table, {})
    for r in rows:
        for c, n in lim.items():
            v = r.get(c)
            if isinstance(v, str) and len(v) > n:
                raise ValueError(f"{table}.{c} 길이 {len(v)} > {n}: {v[:40]}…")


def strict_session(nas: NasStore) -> None:
    """이 연결(세션)만 엄격 모드로: 잘림·잘못된 날짜를 오류로. 서버 설정은 바꾸지 않는다."""
    if nas.dialect == "mysql":
        nas.execute("SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")


def reference_rows(now: int) -> dict[str, list[dict[str, Any]]]:
    return {"md_provider": mdcatalog.provider_rows(now), "md_series": mdcatalog.series_rows(now),
            "md_series_source": [{**r, "updated_at": now} for r in mdcatalog.series_sources()],
            "md_storage_catalog": mdcatalog.storage_rows(now), "md_retention": mdcatalog.retention_rows(now)}


def _norm(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float, str)):
        return v
    if type(v).__name__ == "Decimal":
        return float(v)
    return v


def upsert_sql(dialect: str, table: str, cols: list[str], keys: list[str], update: list[str]) -> str:
    q = (lambda c: f"`{c}`") if dialect == "mysql" else (lambda c: c)
    ph = ", ".join(["%s"] * len(cols))
    if not update:
        if dialect == "mysql":
            return f"INSERT IGNORE INTO {table} ({', '.join(q(c) for c in cols)}) VALUES ({ph})"
        return f"INSERT OR IGNORE INTO {table} ({', '.join(cols)}) VALUES ({ph})"
    if dialect == "mysql":
        return (f"INSERT INTO {table} ({', '.join(q(c) for c in cols)}) VALUES ({ph}) ON DUPLICATE KEY UPDATE "
                + ", ".join(f"{q(c)}=VALUES({q(c)})" for c in update))
    return (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({ph}) ON CONFLICT ({', '.join(keys)}) DO UPDATE SET "
            + ", ".join(f"{c}=excluded.{c}" for c in update))


# 운영 NAS max_allowed_packet = 1 MiB(2026-12-21 실측). 서버 설정은 바꾸지 않고 앱이 묶음을 나눈다(STOCK-05).
DEFAULT_MAX_PACKET = 1024 * 1024
PACKET_MARGIN = 64 * 1024        # 프로토콜 머리·ON DUPLICATE 절·여유


class PacketTooLarge(ValueError):
    """한 행만으로도 전송 한도를 넘는다(나눠 보낼 수 없음)."""


def _lit_bytes(v: Any) -> int:
    """SQL 문에 들어갈 값 하나의 바이트 수(어림, 큰 쪽으로). 문자열은 UTF-8 + 이스케이프 + 따옴표."""
    if v is None:
        return 4
    if isinstance(v, bool):
        return 1
    if isinstance(v, (int, float)):
        return 24
    t = v if isinstance(v, str) else str(v)
    b = len(t.encode("utf-8"))
    esc = sum(t.count(c) for c in ("'", "\\", "\n", "\r", "\x00", '"', "\x1a"))
    return b + esc + 2


def row_bytes(row: tuple) -> int:
    return sum(_lit_bytes(v) + 2 for v in row) + 4


def packet_budget(nas: Any, sql: str, max_packet: int | None = None) -> int:
    mp = int(max_packet or getattr(nas, "max_packet", None) or DEFAULT_MAX_PACKET)
    return mp - PACKET_MARGIN - len(sql.encode("utf-8"))


def batches(rows: list[tuple], *, max_rows: int, max_bytes: int) -> list[list[tuple]]:
    """행 수·바이트 두 한도로 나눈다. 한 행이 max_bytes 를 넘으면 PacketTooLarge."""
    out: list[list[tuple]] = []
    cur: list[tuple] = []
    size = 0
    for i, r in enumerate(rows):
        n = row_bytes(r)
        if n > max_bytes:
            raise PacketTooLarge(f"{i + 1}번째 행 하나가 {n:,}바이트로 전송 한도({max_bytes:,}바이트)를 넘습니다 — 값 길이를 확인하세요")
        if cur and (len(cur) >= max_rows or size + n > max_bytes):
            out.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        out.append(cur)
    return out


def executemany(nas: NasStore, sql: str, rows: list[tuple], batch: int = 500, *, max_packet: int | None = None) -> int:
    """묶음 쓰기: 최대 batch 행 + 전송 바이트 한도(max_allowed_packet - 여유)로 나눠 보낸다."""
    n = 0
    budget = packet_budget(nas, sql, max_packet)
    groups = batches(rows, max_rows=batch, max_bytes=budget)
    cur = nas.conn.cursor()
    if hasattr(cur, "max_stmt_length"):
        cur.max_stmt_length = max(1024, budget)   # PyMySQL 이 다시 묶을 때도 같은 한도
    try:
        for g in groups:
            cur.executemany(nas._q(sql), g)
            n += len(g)
    finally:
        cur.close()
    return n


def seed(nas: NasStore, *, dry_run: bool = True, now: int | None = None, calendar: bool = True) -> dict[str, Any]:
    """코드 기준정보 → md_* (없으면 넣고, 바뀐 열만 갱신, 같으면 그대로). dry_run 이면 개수만 센다(쓰기 없음). 반복 실행해도 중복 없음."""
    now = int(now or time.time())
    want = reference_rows(now)
    lim = column_limits()
    for table, rows in want.items():
        check_lengths(table, rows, lim)
    if not dry_run:
        strict_session(nas)
    res: dict[str, Any] = {"dry_run": dry_run, "tables": {}}
    for table, rows in want.items():
        keys, cmp_cols = SEED_SPEC[table]
        keep = SEED_KEEP_EXISTING.get(table, set())
        have = {tuple(_norm(v) for v in r[:len(keys)]): [_norm(v) for v in r[len(keys):]]
                for r in nas.query(f"SELECT {', '.join(keys + cmp_cols)} FROM {table}")}
        ins, upd, same = [], [], 0
        for r in rows:
            k = tuple(_norm(r[c]) for c in keys)
            if k not in have:
                ins.append(r)
                continue
            cur = dict(zip(cmp_cols, have[k]))
            kv = {c for c in SEED_KEEP_VERIFIED.get(table, set()) if str(cur.get(c) or "").startswith(VERIFIED_PREFIX)}
            diff = [c for c in cmp_cols if c not in keep and c not in kv and _norm(r[c]) != cur[c]]
            if kv:
                r = {**r, **{c: cur[c] for c in kv}}
            if diff:
                upd.append((r, diff))
            else:
                same += 1
        res["tables"][table] = {"insert": len(ins), "update": len(upd), "same": same,
                                "changed_cols": sorted({c for _, d in upd for c in d})}
        if dry_run:
            continue
        cols = list(rows[0].keys()) if rows else []
        if ins:
            executemany(nas, upsert_sql(nas.dialect, table, cols, keys, []), [tuple(r[c] for c in cols) for r in ins])
        if upd:
            ucols = [c for c in cmp_cols if c not in keep] + (["updated_at"] if "updated_at" in cols else []) + \
                    (["changed_at"] if "changed_at" in cols else [])
            executemany(nas, upsert_sql(nas.dialect, table, cols, keys, ucols), [tuple(r[c] for c in cols) for r, _ in upd])
        nas.commit()
    if calendar:
        res["tables"]["md_market_calendar"] = seed_krx_calendar(nas, dry_run=dry_run, now=now)
    res["summary"] = {t: {k: v[k] for k in ("insert", "update", "same")} for t, v in res["tables"].items()}
    return res


def local_times(trade_date: str, tz: str, open_at: int | None, close_at: int | None) -> tuple[str | None, str | None]:
    z = ZoneInfo(tz)
    f = (lambda ts: datetime.fromtimestamp(int(ts), z).strftime("%H:%M") if ts else None)
    return f(open_at), f(close_at)


def session_bounds(trade_date: str, tz: str, open_local: str, close_local: str) -> tuple[int, int]:
    """현지 날짜·현지 개장/마감 시각 → UTC epoch(서머타임은 시간대 규칙표로, 고정 시차를 쓰지 않음)."""
    z = ZoneInfo(tz)
    d = date.fromisoformat(trade_date)
    oh, om = map(int, open_local.split(":"))
    ch, cm = map(int, close_local.split(":"))
    o = datetime(d.year, d.month, d.day, oh, om, tzinfo=z)
    c = datetime(d.year, d.month, d.day, ch, cm, tzinfo=z)
    if c <= o:  # 선물처럼 전날 저녁에 열리는 시장: 개장은 전날
        o -= timedelta(days=1)
    return int(o.timestamp()), int(c.timestamp())


def seed_krx_calendar(nas: NasStore, *, dry_run: bool = True, now: int | None = None, before: str | None = None) -> dict[str, Any]:
    """기존 NAS trading_days(실제 거래 기록) → md_market_calendar KRX 개장일. 휴장일 행은 만들지 않는다(공식 확인 전 = 미확인).
    before 를 주면 그 날짜 전까지만(그날 아침에 미리 등록된 행은 아직 실거래 기록이 아님)."""
    now = int(now or time.time())
    tables = list_tables(nas)
    if "trading_days" not in tables:
        return {"insert": 0, "update": 0, "same": 0, "note": "trading_days 없음"}
    m = mdcatalog.MARKET_BY_ID["KRX"]
    have = {str(_norm(r[0])) for r in nas.query("SELECT trade_date FROM md_market_calendar WHERE market_id=%s", ("KRX",))}
    src = nas.query("SELECT date, open_ts, close_ts, note FROM trading_days")
    rows = []
    for d, o, c, note in src:
        ds = str(_norm(d))
        if ds in have or (before is not None and ds >= before):
            continue
        ol, cl = local_times(ds, m.tz, o, c)
        rows.append(("KRX", ds, 1, ol or m.open_local, cl or m.close_local, int(o) if o else None, int(c) if c else None, 0,
                     (str(note)[:200] if note else None), m.tz, "nuni_stock.trading_days", "실거래 기록", now))
    if rows and not dry_run:
        cols = ["market_id", "trade_date", "is_open", "open_local", "close_local", "open_at", "close_at", "early_close", "holiday_reason", "tz",
                "source", "verify_status", "updated_at"]
        executemany(nas, upsert_sql(nas.dialect, "md_market_calendar", cols, ["market_id", "trade_date"], []), rows)
        nas.commit()
    return {"insert": len(rows), "update": 0, "same": len(have), "changed_cols": []}


# ====================================================================== 값 쓰기(일별·관측·경제통계) — 이전 값 보존
def row_hash(values: Iterable[Any]) -> str:
    return hashlib.sha1(json.dumps([None if v is None else round(float(v), 10) if isinstance(v, (int, float)) else str(v) for v in values],
                                   ensure_ascii=False).encode()).hexdigest()[:40]


@dataclass
class WriteResult:
    new: int = 0
    same: int = 0
    changed: int = 0
    flagged: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"new": self.new, "same": self.same, "changed": self.changed, "flagged": self.flagged}


def _series_flags(nas: NasStore, ids: set[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    ph = ", ".join(["%s"] * len(ids))
    return {r[0]: {"negative_allowed": bool(r[1]), "store_kind": r[2]}
            for r in nas.query(f"SELECT series_id, negative_allowed, store_kind FROM md_series WHERE series_id IN ({ph})", tuple(sorted(ids)))}


def _revision_rows(target: str, sid: str, pid: str, ref_date: str, sub: str, rev: int, old: dict[str, Any], old_hash: str, now: int,
                   run_id: str | None) -> tuple:
    return (target, sid, pid, ref_date, sub, rev, json.dumps(old, ensure_ascii=False, default=str), old_hash, now, run_id)


_REV_COLS = ["target", "series_id", "provider_id", "ref_date", "sub_key", "revision", "old_values", "old_hash", "changed_at", "run_id"]


def upsert_daily(nas: NasStore, rows: list[dict[str, Any]], *, run_id: str | None = None, now: int | None = None) -> WriteResult:
    """md_daily 묶음 쓰기. rows: series_id, provider_id, trade_date, [adjust='none'], o,h,l,c,volume(NULL 허용), [source_basis, quality,
    is_final, avail_at, fetched_at]. 음수 가격은 허용 지표만 정상, 아니면 quality='suspect' 로 표시(값은 그대로)."""
    now = int(now or time.time())
    res = WriteResult()
    if not rows:
        return res
    strict_session(nas)
    flags = _series_flags(nas, {r["series_id"] for r in rows})
    unknown = {r["series_id"] for r in rows} - set(flags)
    if unknown:
        raise ValueError(f"md_series 에 없는 지표: {sorted(unknown)}")
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["series_id"], r["provider_id"], r.get("adjust") or "none"), []).append(r)
    cols = ["series_id", "provider_id", "trade_date", "adjust", *DAILY_VALS, "source_basis", "quality", "is_final", "avail_at", "fetched_at",
            "updated_at", "revision", "row_hash", "run_id"]
    out, revs = [], []
    for (sid, pid, adj), items in groups.items():
        ds = sorted(str(r["trade_date"])[:10] for r in items)
        have = {str(_norm(x[0])): x for x in nas.query(
            "SELECT trade_date, o, h, l, c, volume, quality, is_final, revision, row_hash FROM md_daily "
            "WHERE series_id=%s AND provider_id=%s AND adjust=%s AND trade_date BETWEEN %s AND %s", (sid, pid, adj, ds[0], ds[-1]))}
        for r in items:
            d = str(r["trade_date"])[:10]
            vals = [None if r.get(k) is None else float(r[k]) for k in DAILY_VALS]
            q = r.get("quality") or "ok"
            if any(v is not None and v < 0 for v in vals[:4]) and not flags[sid]["negative_allowed"]:
                q = "suspect"
                res.flagged += 1
            fin = int(r.get("is_final", 1))
            h = row_hash([*vals, fin])
            old = have.get(d)
            rev = 0
            if old is not None:
                if old[9] == h and old[6] == q:
                    res.same += 1
                    continue
                rev = int(old[8]) + 1
                revs.append(_revision_rows("daily", sid, pid, d, adj, rev, dict(zip(["o", "h", "l", "c", "volume", "quality", "is_final"], old[1:8])),
                                           old[9], now, run_id))
                res.changed += 1
            else:
                res.new += 1
            out.append((sid, pid, d, adj, *vals, r.get("source_basis"), q, fin, r.get("avail_at"), int(r.get("fetched_at") or now), now, rev, h, run_id))
    if revs:
        executemany(nas, upsert_sql(nas.dialect, "md_value_revision", _REV_COLS, _REV_COLS[:6], []), revs)
    if out:
        executemany(nas, upsert_sql(nas.dialect, "md_daily", cols, cols[:4], [c for c in cols[4:]]), out)
    nas.commit()
    return res


def upsert_observation(nas: NasStore, rows: list[dict[str, Any]], *, run_id: str | None = None, now: int | None = None) -> WriteResult:
    """md_observation 묶음 쓰기. rows: series_id, provider_id, obs_date, value(NULL 허용 = 결측), [unit, quality, avail_at, fetched_at]."""
    now = int(now or time.time())
    res = WriteResult()
    if not rows:
        return res
    strict_session(nas)
    unknown = {r["series_id"] for r in rows} - set(_series_flags(nas, {r["series_id"] for r in rows}))
    if unknown:
        raise ValueError(f"md_series 에 없는 지표: {sorted(unknown)}")
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["series_id"], r["provider_id"]), []).append(r)
    cols = ["series_id", "provider_id", "obs_date", "value", "unit", "quality", "avail_at", "fetched_at", "updated_at", "revision", "row_hash", "run_id"]
    out, revs = [], []
    for (sid, pid), items in groups.items():
        ds = sorted(str(r["obs_date"])[:10] for r in items)
        have = {str(_norm(x[0])): x for x in nas.query(
            "SELECT obs_date, value, quality, revision, row_hash FROM md_observation WHERE series_id=%s AND provider_id=%s "
            "AND obs_date BETWEEN %s AND %s", (sid, pid, ds[0], ds[-1]))}
        for r in items:
            d = str(r["obs_date"])[:10]
            v = None if r.get("value") is None else float(r["value"])
            q = r.get("quality") or ("missing" if v is None else "ok")
            h = row_hash([v])
            old = have.get(d)
            rev = 0
            if old is not None:
                if old[4] == h and old[2] == q:
                    res.same += 1
                    continue
                rev = int(old[3]) + 1
                revs.append(_revision_rows("obs", sid, pid, d, "-", rev, {"value": old[1], "quality": old[2]}, old[4], now, run_id))
                res.changed += 1
            else:
                res.new += 1
            out.append((sid, pid, d, v, r.get("unit"), q, r.get("avail_at"), int(r.get("fetched_at") or now), now, rev, h, run_id))
    if revs:
        executemany(nas, upsert_sql(nas.dialect, "md_value_revision", _REV_COLS, _REV_COLS[:6], []), revs)
    if out:
        executemany(nas, upsert_sql(nas.dialect, "md_observation", cols, cols[:3], cols[3:]), out)
    nas.commit()
    return res


ECO_COLS = ["series_id", "provider_id", "period_start", "realtime_start", "realtime_end", "period_end", "period_label", "value", "is_first_release",
            "vintage_seq", "vintage_id", "release_date", "release_at", "release_time_basis", "seasonal_adj", "avail_at", "source_vintage",
            "fetched_at", "updated_at", "revision", "row_hash", "run_id"]


class UnknownReleaseDate(ValueError):
    """발표일을 모르는 경제통계 스냅샷을 과거 시점 값처럼 넣으려 할 때(STOCK-05A 4절)."""


def snapshot_guard(r: dict[str, Any], now: int) -> None:
    """발표판이 아닌 스냅샷(source_vintage='snapshot')인데 발표일·발표 시각·제공 시각이 모두 없으면, realtime_start(이 값이 알려진 날)를
    수신일보다 앞당길 수 없다. 그렇게 넣으면 과거 시점 분석(economic_as_of)이 그때 몰랐던 값을 쓰게 된다.
    → ECOS 월간 통계처럼 발표일을 모르는 자료는 realtime_start = 수신일로 적재해 과거 시점 분석에서 자동 제외된다."""
    if (r.get("source_vintage") or "snapshot") != "snapshot" or r.get("release_date") or r.get("release_at") or r.get("avail_at"):
        return
    fetched = int(r.get("fetched_at") or now)
    got = datetime.fromtimestamp(fetched, ZoneInfo("UTC")).date().isoformat()
    rs = str(r.get("realtime_start") or "")[:10]
    if rs and rs < (date.fromisoformat(got) - timedelta(days=1)).isoformat():
        raise UnknownReleaseDate(f"{r.get('series_id')} {str(r.get('period_start'))[:10]}: 발표일 미상 스냅샷의 realtime_start({rs})를 수신일({got})보다 "
                                 "앞당길 수 없음 — 발표일을 알면 release_date 를, 모르면 realtime_start=수신일로 넣으세요")


def upsert_economic(nas: NasStore, rows: list[dict[str, Any]], *, run_id: str | None = None, now: int | None = None) -> WriteResult:
    """경제통계 발표판 쓰기. 같은 기준기간의 발표판마다 한 행(realtime_start 로 구분) — 수정 발표가 와도 이전 발표판 행을 지우지 않는다.
    같은 발표판 행의 값이 다시 받은 값과 다르면(공급처 정정) 이전 값을 md_value_revision 에 남긴다.
    vintage_seq·is_first_release·앞 발표판 realtime_end 는 기준기간별로 다시 계산한다(파이썬, 윈도우 함수 없이)."""
    now = int(now or time.time())
    res = WriteResult()
    if not rows:
        return res
    strict_session(nas)
    unknown = {r["series_id"] for r in rows} - set(_series_flags(nas, {r["series_id"] for r in rows}))
    if unknown:
        raise ValueError(f"md_series 에 없는 지표: {sorted(unknown)}")
    for r in rows:
        snapshot_guard(r, now)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["series_id"], r["provider_id"]), []).append(r)
    out, revs = [], []
    for (sid, pid), items in groups.items():
        periods = sorted({str(r["period_start"])[:10] for r in items})
        ph = ", ".join(["%s"] * len(periods))
        have_rows = nas.query(f"SELECT {', '.join(ECO_COLS)} FROM md_economic WHERE series_id=%s AND provider_id=%s AND period_start IN ({ph})",
                              (sid, pid, *periods))
        cur: dict[tuple[str, str], dict[str, Any]] = {}
        for x in have_rows:
            d = {k: _norm(v) for k, v in zip(ECO_COLS, x)}
            cur[(str(d["period_start"]), str(d["realtime_start"]))] = d
        before = {k: dict(v) for k, v in cur.items()}
        for r in items:
            k = (str(r["period_start"])[:10], str(r["realtime_start"])[:10])
            v = None if r.get("value") is None else float(r["value"])
            h = row_hash([v])
            base = cur.get(k)
            nd = {**(base or {}), "series_id": sid, "provider_id": pid, "period_start": k[0], "realtime_start": k[1],
                  "period_end": r.get("period_end"), "period_label": r.get("period_label"), "value": v, "vintage_id": r.get("vintage_id"),
                  "release_date": r.get("release_date"), "release_at": r.get("release_at"),
                  "release_time_basis": r.get("release_time_basis") or ("official" if r.get("release_at") else ("date_only" if r.get("release_date") else "unknown")),
                  "seasonal_adj": r.get("seasonal_adj"), "avail_at": r.get("avail_at"), "source_vintage": r.get("source_vintage") or "snapshot",
                  "fetched_at": int(r.get("fetched_at") or now), "row_hash": h, "run_id": run_id,
                  "realtime_end": None if str(r.get("realtime_end") or "")[:4] in ("", "9999") else str(r["realtime_end"])[:10]}
            if base is not None and base["row_hash"] != h:
                nd["revision"] = int(base["revision"]) + 1
                revs.append(_revision_rows("eco", sid, pid, k[0], k[1], nd["revision"], {"value": base["value"], "vintage_id": base.get("vintage_id")},
                                           base["row_hash"], now, run_id))
                res.changed += 1
            elif base is None:
                nd["revision"] = 0
                res.new += 1
            cur[k] = nd
        # 기준기간별 발표 순서·적용 종료일 다시 계산
        by_p: dict[str, list[tuple[str, str]]] = {}
        for k in cur:
            by_p.setdefault(k[0], []).append(k)
        for p, ks in by_p.items():
            ks.sort(key=lambda k: k[1])
            for i, k in enumerate(ks):
                d = cur[k]
                d["vintage_seq"], d["is_first_release"] = i + 1, int(i == 0)
                if i + 1 < len(ks):
                    d["realtime_end"] = ks[i + 1][1]
        incoming = {(str(r["period_start"])[:10], str(r["realtime_start"])[:10]) for r in items}
        chk = ["value", "vintage_seq", "is_first_release", "realtime_end", "row_hash", "release_date", "release_at", "avail_at", "vintage_id"]
        for k, d in cur.items():
            old = before.get(k)
            if old is not None and all(_norm(old.get(c)) == _norm(d.get(c)) for c in chk):
                if k in incoming:
                    res.same += 1
                continue
            d["updated_at"] = now
            d.setdefault("revision", 0)
            out.append(tuple(d.get(c) for c in ECO_COLS))
    if revs:
        executemany(nas, upsert_sql(nas.dialect, "md_value_revision", _REV_COLS, _REV_COLS[:6], []), revs)
    if out:
        executemany(nas, upsert_sql(nas.dialect, "md_economic", ECO_COLS, ECO_COLS[:4], ECO_COLS[4:]), out)
    nas.commit()
    return res


# ====================================================================== 읽기(범위 제한·시점 기준)
MAX_RANGE_DAYS = 366 * 30


def _check_range(start: str, end: str, max_days: int) -> None:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b < a:
        raise ValueError("기간 끝이 시작보다 앞")
    if (b - a).days > max_days:
        raise ValueError(f"조회 기간이 너무 김(최대 {max_days}일)")


def daily_range(nas: NasStore, series_id: str, start: str, end: str, *, provider_id: str | None = None, adjust: str = "none",
                as_of: int | None = None, max_days: int = MAX_RANGE_DAYS) -> list[dict[str, Any]]:
    """기간 일별 시세(필요한 열만, PK 범위 조회). as_of(epoch) 를 주면 avail_at ≤ as_of 인 행만(avail_at 없는 행은 제외하고 표시)."""
    _check_range(start, end, max_days)
    sql = ("SELECT series_id, provider_id, trade_date, o, h, l, c, volume, quality, is_final, avail_at, fetched_at, revision FROM md_daily "
           "WHERE series_id=%s AND adjust=%s AND trade_date BETWEEN %s AND %s")
    p: list[Any] = [series_id, adjust, start, end]
    if provider_id:
        sql += " AND provider_id=%s"
        p.append(provider_id)
    if as_of is not None:
        sql += " AND avail_at IS NOT NULL AND avail_at <= %s"
        p.append(int(as_of))
    sql += " ORDER BY trade_date, provider_id"
    keys = ["series_id", "provider_id", "trade_date", "o", "h", "l", "c", "volume", "quality", "is_final", "avail_at", "fetched_at", "revision"]
    return [{k: _norm(v) if k == "trade_date" else v for k, v in zip(keys, r)} for r in nas.query(sql, tuple(p))]


def economic_as_of(nas: NasStore, series_id: str, as_of: int, *, provider_id: str | None = None, start: str | None = None,
                   end: str | None = None) -> dict[str, Any]:
    """as_of 시점에 알 수 있던 경제통계(기준기간별 그때의 최신 발표판). 미래 발표 수정값을 쓰지 않는다.
    알 수 있던 시각 = avail_at, 없으면 release_at, 없으면 realtime_start 다음 날 0시(UTC, 보수적). 모두 없으면 제외하고 개수를 알린다."""
    sql = f"SELECT {', '.join(ECO_COLS)} FROM md_economic WHERE series_id=%s"
    p: list[Any] = [series_id]
    if provider_id:
        sql += " AND provider_id=%s"
        p.append(provider_id)
    if start:
        sql += " AND period_start >= %s"
        p.append(start)
    if end:
        sql += " AND period_start <= %s"
        p.append(end)
    best: dict[tuple[str, str], dict[str, Any]] = {}
    excluded = 0
    for x in nas.query(sql, tuple(p)):
        d = {k: _norm(v) for k, v in zip(ECO_COLS, x)}
        known = d.get("avail_at") or d.get("release_at")
        if not known:
            rs = d.get("realtime_start")
            known = int(datetime.fromisoformat(f"{rs}T00:00:00+00:00").timestamp()) + 86400 if rs else None
        if known is None:
            excluded += 1
            continue
        if int(known) > as_of:
            continue
        k = (d["provider_id"], d["period_start"])
        if k not in best or str(d["realtime_start"]) > str(best[k]["realtime_start"]):
            best[k] = d
    rows = sorted(best.values(), key=lambda d: (d["period_start"], d["provider_id"]))
    return {"as_of": as_of, "rows": rows, "excluded_unknown_time": excluded,
            "note": "그 시점 이전에 발표된 발표판 중 가장 최근 것(발표 시각 미상은 발표일 다음 날로 보수 처리)"}


# ====================================================================== 수집 작업 기록·이어받기
def start_or_resume(nas: NasStore, *, job_kind: str, provider_id: str, series_id: str, target_from: str | None, target_to: str | None,
                    now: int | None = None) -> dict[str, Any]:
    """같은 작업 키(종류·공급처·지표·대상 기간)의 미완료 실행이 있으면 이어받고(cursor_pos 부터), 없으면 새로 만든다."""
    now = int(now or time.time())
    r = nas.query("SELECT run_id, cursor_pos, state, n_ok, n_fail, n_dup, n_changed FROM md_collection WHERE provider_id=%s AND series_id=%s "
                  "AND job_kind=%s AND state IN ('running','failed','paused') AND target_from <=> %s AND target_to <=> %s "
                  "ORDER BY started_at DESC LIMIT 1" if nas.dialect == "mysql" else
                  "SELECT run_id, cursor_pos, state, n_ok, n_fail, n_dup, n_changed FROM md_collection WHERE provider_id=%s AND series_id=%s "
                  "AND job_kind=%s AND state IN ('running','failed','paused') AND target_from IS %s AND target_to IS %s "
                  "ORDER BY started_at DESC LIMIT 1", (provider_id, series_id, job_kind, target_from, target_to))
    if r:
        run_id, cursor_pos, state, *counts = r[0]
        nas.execute("UPDATE md_collection SET state='running', updated_at=%s WHERE run_id=%s", (now, run_id))
        nas.commit()
        return {"run_id": run_id, "resumed": True, "cursor_pos": cursor_pos, "previous_state": state,
                "counts": dict(zip(["n_ok", "n_fail", "n_dup", "n_changed"], counts))}
    run_id = uuid.uuid4().hex
    nas.execute("INSERT INTO md_collection (run_id, job_kind, provider_id, series_id, target_from, target_to, started_at, state, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, 'running', %s)", (run_id, job_kind, provider_id, series_id, target_from, target_to, now, now))
    nas.commit()
    return {"run_id": run_id, "resumed": False, "cursor_pos": None}


def checkpoint(nas: NasStore, run_id: str, cursor_pos: str, counts: dict[str, int], *, now: int | None = None) -> None:
    """한 구간 저장이 커밋된 뒤에만 부른다(마지막 완료 위치 = 다음 실행 시작점)."""
    now = int(now or time.time())
    nas.execute("UPDATE md_collection SET cursor_pos=%s, n_ok=n_ok+%s, n_fail=n_fail+%s, n_dup=n_dup+%s, n_changed=n_changed+%s, updated_at=%s "
                "WHERE run_id=%s", (cursor_pos, counts.get("new", 0), counts.get("fail", 0), counts.get("same", 0), counts.get("changed", 0), now, run_id))
    nas.commit()


def finish(nas: NasStore, run_id: str, state: str, *, error: str | None = None, now: int | None = None) -> None:
    now = int(now or time.time())
    nas.execute("UPDATE md_collection SET state=%s, finished_at=%s, error_summary=%s, updated_at=%s WHERE run_id=%s",
                (state, now if state in ("done", "failed") else None, (REDACTOR.text(error)[:500] if error else None), now, run_id))
    nas.commit()


# ====================================================================== 누락 판정(휴장일·발표 주기와 구분)
def expected_periods(frequency: str, start: str, end: str, calendar: dict[str, int | None] | None) -> dict[str, list[str]]:
    """기대 관측 시점. D = 달력의 개장일(is_open=1)만, 달력에 없거나 NULL 인 평일은 unknown 으로 따로(누락으로 세지 않음).
    M·Q = 기준기간 시작일(일별로 누락 처리하지 않음). W = 주 시작(월요일)."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if frequency == "D":
        exp, unk = [], []
        d = a
        while d <= b:
            s = d.isoformat()
            st = (calendar or {}).get(s, None) if calendar is not None else None
            if st == 1:
                exp.append(s)
            elif st is None and d.weekday() < 5:
                unk.append(s)
            d += timedelta(days=1)
        return {"expected": exp, "unknown": unk}
    if frequency in ("M", "Q"):
        step = 1 if frequency == "M" else 3
        m0 = (a.month - 1) // step * step + 1
        y, m = a.year, m0
        out = []
        while date(y, m, 1) <= b:
            if date(y, m, 1) >= date(a.year, m0, 1):
                out.append(date(y, m, 1).isoformat())
            m += step
            if m > 12:
                y, m = y + 1, m - 12
        return {"expected": out, "unknown": []}
    if frequency == "W":
        d = a - timedelta(days=a.weekday())
        out = []
        while d <= b:
            out.append(d.isoformat())
            d += timedelta(days=7)
        return {"expected": out, "unknown": []}
    raise ValueError(f"알 수 없는 주기 {frequency}")


def find_gaps(frequency: str, start: str, end: str, have: Iterable[str], calendar: dict[str, int | None] | None) -> dict[str, Any]:
    """기대 시점 중 없는 것을 연속 구간으로 묶는다. 달력 미확인 날은 calendar_unknown 으로 따로(휴장일을 누락으로 보지 않음)."""
    e = expected_periods(frequency, start, end, calendar)
    hv = {str(x)[:10] for x in have}
    if frequency in ("M", "Q", "W"):
        hv = {_period_start(frequency, x) for x in hv}
    miss = [d for d in e["expected"] if d not in hv]
    unk = [d for d in e["unknown"] if d not in hv]
    return {"missing": _runs(miss, e["expected"]), "calendar_unknown": _runs(unk, e["unknown"]), "expected": len(e["expected"]),
            "have": len([d for d in e["expected"] if d in hv])}


def _period_start(freq: str, d: str) -> str:
    x = date.fromisoformat(d[:10])
    if freq == "M":
        return x.replace(day=1).isoformat()
    if freq == "Q":
        return x.replace(month=(x.month - 1) // 3 * 3 + 1, day=1).isoformat()
    return (x - timedelta(days=x.weekday())).isoformat()


def _runs(items: list[str], order: list[str]) -> list[tuple[str, str]]:
    pos = {d: i for i, d in enumerate(order)}
    out: list[list[str]] = []
    for d in items:
        if out and pos[d] == pos[out[-1][1]] + 1:
            out[-1][1] = d
        else:
            out.append([d, d])
    return [(a, b) for a, b in out]


def record_gaps(nas: NasStore, series_id: str, provider_id: str, gaps: dict[str, Any], *, recollectable: str = "yes", now: int | None = None) -> int:
    now = int(now or time.time())
    rows = [(series_id, provider_id, a, kind, b, now, recollectable, 0, None, "open", None, now)
            for kind in ("missing", "calendar_unknown") for a, b in gaps.get(kind, [])]
    if rows:
        cols = ["series_id", "provider_id", "gap_from", "gap_kind", "gap_to", "detected_at", "recollectable", "attempts", "last_attempt_at", "state",
                "reason", "updated_at"]
        executemany(nas, upsert_sql(nas.dialect, "md_gap", cols, cols[:4], ["gap_to", "updated_at"]), rows)
        nas.commit()
    return len(rows)


# ====================================================================== 상태 확인(읽기 전용) — 웹 관리자 버튼·CLI status
def status(nas: NasStore, *, killer: Callable[[], Any] | None = None, limit_s: float = 10.0, holdings: bool = True) -> dict[str, Any]:
    """버전·문자셋·SQL 모드·스키마 버전·기존/신규 표 현황(information_schema 추정치, COUNT 없음)·이관 기록·md 보유 현황."""
    t0 = time.monotonic()
    out: dict[str, Any] = {"dialect": nas.dialect}
    if nas.dialect == "mysql":
        nas.execute("START TRANSACTION READ ONLY")
        v = timed_query(nas, "SELECT VERSION(), @@character_set_server, @@collation_server, @@sql_mode, @@innodb_buffer_pool_size, "
                             "@@character_set_database, @@max_allowed_packet", limit_s=limit_s, killer=killer)[0]
        out.update(version=str(v[0])[:40], charset_server=v[1], collation_server=v[2], sql_mode=v[3], buffer_pool_bytes=int(v[4] or 0),
                   charset_database=v[5], max_allowed_packet=int(v[6] or 0))
        out["utf8mb4_supported"] = bool(timed_query(nas, "SELECT COUNT(*) FROM information_schema.CHARACTER_SETS WHERE CHARACTER_SET_NAME='utf8mb4'",
                                                    limit_s=limit_s, killer=killer)[0][0])
    else:
        out.update(version="sqlite(시험용 모의 NAS)", utf8mb4_supported=True)
    tables = list_tables(nas)
    applied = _applied(nas, tables)
    out["schema_version"] = schema_version(applied)
    out["schema_latest"] = SCHEMA_VERSION_LATEST
    out["md_applied"] = applied
    out["tables_existing"] = [{"table": t, "exists": t in tables, **({k: tables[t][k] for k in ("rows", "data_bytes", "index_bytes", "partitioned")}
                                                                    if t in tables else {})} for t in EXISTING_TABLES]
    out["tables_md"] = [{"table": t, "exists": t in tables, **({k: tables[t][k] for k in ("rows", "data_bytes", "index_bytes")} if t in tables else {})}
                        for t in MD_TABLES]
    out["tables_other"] = sorted(t for t in tables if t not in EXISTING_TABLES and t not in MD_TABLES)
    out["rows_basis"] = "information_schema 추정치(InnoDB, 실제와 다를 수 있음)" if nas.dialect == "mysql" else "미계산"
    if "archive_log" in tables:
        r = timed_query(nas, "SELECT MAX(date), MAX(finished_at) FROM archive_log", limit_s=limit_s, killer=killer)[0]
        out["archive_last_date"], out["archive_last_finished_at"] = (str(_norm(r[0])) if r[0] else None), r[1]
        # 키움 분봉: 대조까지 끝난 날(과거 재생·실험이 고를 수 있는 날)
        out["archive_days"] = [str(_norm(x[0])) for x in timed_query(
            nas, "SELECT date FROM archive_log WHERE status='verified' OR hot_purged_at IS NOT NULL ORDER BY date", limit_s=limit_s, killer=killer)]
    if "archive_table_log" in tables:
        out["archive_tables"] = [{"tbl": r[0], "last_date": str(_norm(r[1])) if r[1] else None, "last_finished_at": r[2], "days": int(r[3]),
                                  "verified": int(r[4] or 0), "purged": int(r[5] or 0)}
                                 for r in timed_query(nas, "SELECT tbl, MAX(date), MAX(finished_at), COUNT(*), SUM(status='verified'), "
                                                           "SUM(hot_purged_at IS NOT NULL) FROM archive_table_log GROUP BY tbl", limit_s=limit_s, killer=killer)]
        out["archive_recent_toss"] = [{"date": str(_norm(r[0])), "status": r[1], "purged": r[2] is not None, "rows": int(r[3] or 0),
                                        "finished_at": r[4], "message": str(r[5] or "")[:200]} for r in timed_query(
            nas, "SELECT date, status, hot_purged_at, rows_n, finished_at, message FROM archive_table_log WHERE tbl='toss_bars_1m' ORDER BY date DESC LIMIT 60",
            limit_s=limit_s, killer=killer)]
    if holdings and all(t in tables for t in ("md_daily", "md_observation", "md_economic")):
        out["holdings"] = md_holdings(nas, killer=killer, limit_s=limit_s)
    if "md_series" in tables:
        out["series_registered"] = int(nas.query("SELECT COUNT(*) FROM md_series")[0][0])
        out["sources_registered"] = int(nas.query("SELECT COUNT(*) FROM md_series_source")[0][0])
    if nas.dialect == "mysql":
        nas.execute("COMMIT")
    out["ms"] = int((time.monotonic() - t0) * 1000)
    return out


def md_holdings(nas: NasStore, *, killer: Callable[[], Any] | None = None, limit_s: float = 10.0) -> list[dict[str, Any]]:
    """md_daily·md_observation·md_economic 의 지표·공급처별 건수·기간(실제 COUNT — md 표는 작음, 시간 제한 적용)."""
    out = []
    for table, dcol in (("md_daily", "trade_date"), ("md_observation", "obs_date"), ("md_economic", "period_start")):
        for sid, pid, n, a, b in timed_query(nas, f"SELECT series_id, provider_id, COUNT(*), MIN({dcol}), MAX({dcol}) FROM {table} "
                                                  "GROUP BY series_id, provider_id", limit_s=limit_s, killer=killer):
            out.append({"table": table, "series_id": sid, "provider_id": pid, "rows": int(n), "first": str(_norm(a)) if a else None,
                        "last": str(_norm(b)) if b else None, "count_method": "exact"})
    return out


# ====================================================================== OVH 로컬 상태(NAS 가 꺼져도 마지막 결과를 보여 주기 위해)
LOCAL_KEY_LAST = "md.nas.last_check"
LOCAL_KEY_OK = "md.nas.last_ok"


class LocalState:
    """기존 운영 DB meta(k,v) 표에 마지막 확인·성공 결과만 JSON 으로(새 표·새 파일 없음)."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def _get(self, k: str) -> dict[str, Any] | None:
        try:
            v = self.db.scalar("SELECT v FROM meta WHERE k=?", (k,))
            return json.loads(v) if v else None
        except Exception:  # noqa: BLE001
            return None

    def _set(self, k: str, v: dict[str, Any]) -> None:
        self.db.upsert("meta", ["k", "v"], ["k"], [(k, json.dumps(v, ensure_ascii=False, default=str))])

    def save(self, result: dict[str, Any]) -> None:
        self._set(LOCAL_KEY_LAST, result)
        if result.get("ok"):
            self._set(LOCAL_KEY_OK, result)

    def last(self) -> dict[str, Any] | None:
        return self._get(LOCAL_KEY_LAST)

    def last_ok(self) -> dict[str, Any] | None:
        return self._get(LOCAL_KEY_OK)


class MdNasService:
    """웹이 쓰는 얇은 계층: 설정 확인 → 쉬는 시간 확인 → 연결(제한시간) → 읽기 전용 상태 → 로컬 기록."""

    def __init__(self, *, enabled: bool, configured: bool, connect: Callable[[], Any] | None, db: Any, query_limit_s: float = 10.0,
                 gate: NasGate | None = None, wall: Callable[[], float] = time.time, dialect: str = "mysql") -> None:
        self.enabled, self.configured, self.connect, self.db = enabled, configured, connect, db
        self.dialect = dialect
        self.query_limit_s = query_limit_s
        self.gate = gate or NasGate()
        self.local = LocalState(db)
        self.wall = wall
        self._busy = threading.Lock()

    def check(self) -> dict[str, Any]:
        at = int(self.wall())
        base = {"checked_at": at}
        if not self.enabled:
            r = {**base, "ok": False, "error_kind": "disabled", "error": "STOCKAPP_MD_NAS_ENABLED=0 (신규 NAS 금융데이터 기능 꺼짐)"}
            return r
        if not self.configured or self.connect is None:
            r = {**base, "ok": False, "error_kind": "not_configured", "error": "NAS 접속 정보 미설정(NAS_STOCK_DB_*)"}
            self.local.save(r)
            return r
        self.gate.check()   # 쉬는 시간이면 바로 거절(마지막 실패 기록은 덮어쓰지 않음)
        if not self._busy.acquire(blocking=False):
            raise NasUnavailable("busy", "다른 NAS 확인이 진행 중입니다. 잠시 뒤 다시 시도하세요.")
        t0 = time.monotonic()
        try:
            con = self.connect()
            nas = NasStore(con, "mysql")
            try:
                st = status(nas, killer=self.connect, limit_s=self.query_limit_s)
            finally:
                nas.close()
            self.gate.ok()
            r = {**base, "ok": True, **st, "ms": int((time.monotonic() - t0) * 1000)}
        except Exception as e:  # noqa: BLE001
            kind = classify(e)
            self.gate.fail(kind)
            r = {**base, "ok": False, "error_kind": kind, "error_kind_ko": ERROR_KIND_KO.get(kind, kind), "error": safe_error(e),
                 "ms": int((time.monotonic() - t0) * 1000)}
        finally:
            self._busy.release()
        self.local.save(r)
        return r

    def read(self, fn: Callable[[NasStore, float, Callable[[], Any] | None], Any]) -> Any:
        """관리자 실행 작업이 NAS 를 읽을 때(STOCK-05 추출 검증의 NAS 보유 자료·거래일 달력). 쓰기 없음·제한시간·쉬는 시간 적용.
        실패는 NasUnavailable(kind) — 외부 공급처 실패와 따로 표시한다."""
        if not self.enabled:
            raise NasUnavailable("disabled", "신규 NAS 금융데이터 기능 꺼짐")
        if not self.configured or self.connect is None:
            raise NasUnavailable("not_configured", "NAS 접속 정보 미설정")
        self.gate.check()
        try:
            con = self.connect()
        except Exception as e:  # noqa: BLE001
            kind = classify(e)
            self.gate.fail(kind)
            raise NasUnavailable(kind, safe_error(e)) from None
        nas = NasStore(con, self.dialect)
        try:
            out = fn(nas, self.query_limit_s, self.connect if self.dialect == "mysql" else None)
            self.gate.ok()
            return out
        except NasUnavailable as e:
            self.gate.fail(e.kind)
            raise
        except Exception as e:  # noqa: BLE001
            kind = classify(e)
            self.gate.fail(kind)
            raise NasUnavailable(kind, safe_error(e)) from None
        finally:
            nas.close()

    def saved(self) -> dict[str, Any]:
        return {"last": self.local.last(), "last_ok": self.local.last_ok(), "gate": self.gate.state(), "enabled": self.enabled,
                "configured": self.configured}


# ====================================================================== STOCK-05 추출 검증 결과 → NAS(CLI 로만, 웹은 쓰지 않음)
EXTRACT_JOB_KIND = "extract_check"


def push_extract_checks(nas: NasStore, rows: list[dict[str, Any]], *, now: int | None = None) -> dict[str, Any]:
    """운영 DB extract_check 메타데이터 → NAS md_collection(job_kind='extract_check') + md_series_source.verify_status.
    새 표를 만들지 않는다(기존 md_ 12개 표 재사용). 시세 원본 값은 보내지 않는다. 같은 검증 id 는 같은 run_id 라 다시 보내도 중복 없음.
    verify_status 는 VERIFIED_PREFIX 로 시작해 seed 가 덮어쓰지 않는다. 표준 ID 가 없는 후보(~…)는 md_collection 에만 남긴다."""
    now = int(now or time.time())
    strict_session(nas)
    lim = column_limits()
    coll_cols = ["run_id", "job_kind", "provider_id", "series_id", "target_from", "target_to", "started_at", "finished_at", "n_ok", "n_fail", "n_dup",
                 "n_changed", "cursor_pos", "error_summary", "state", "updated_at"]
    coll = []
    for r in rows:
        q = r.get("quality") or {}
        summ = f"{r.get('status_label') or r['status']}"
        if r.get("error_type"):
            summ += f" · {r['error_type']}"
        if q.get("summary"):
            summ += f" · 품질 {q['summary']}"
        if r.get("unit_state"):
            summ += f" · 단위 {r['unit_state']}"
        rng = r.get("range") or {}
        if rng.get("oldest_seen") or rng.get("db_first"):
            summ += f" · 표본 가장 오래된 날 {rng.get('oldest_seen') or '—'} · 공식 시작 {rng.get('official_start') or '미확인'} · DB 최초 {rng.get('db_first') or '—'}"
        coll.append({"run_id": f"xc-{r['id']}"[:40], "job_kind": EXTRACT_JOB_KIND, "provider_id": r["provider_id"][:32], "series_id": r["series_id"][:64],
                     "target_from": r.get("got_from") or None, "target_to": r.get("got_to") or None, "started_at": int(r["checked_at"]),
                     "finished_at": int(r["checked_at"]) + int((r.get("duration_ms") or 0) // 1000), "n_ok": int(r.get("n_rows") or 0),
                     "n_fail": 0 if r["status"] in ("ok", "stored_ok") else 1, "n_dup": int(((q.get("counts") or {}).get("주의") or 0)), "n_changed": 0,
                     "cursor_pos": (r.get("mode") or "")[:64], "error_summary": REDACTOR.text(summ)[:500], "state": _VS.collection_state(r["status"]),
                     "updated_at": now})
    check_lengths("md_collection", coll, lim)
    executemany(nas, upsert_sql(nas.dialect, "md_collection", coll_cols, ["run_id"], coll_cols[1:]), [tuple(c[k] for k in coll_cols) for c in coll])
    # verify_status(STOCK-05A): 가장 최근 한 건으로 덮어쓰지 않는다. NAS 에 쌓인 검증 이력 전체(방금 보낸 것 포함)를 공급처 연결별로 접어
    # '마지막 성공'과 '최근 시도'를 함께 적는다 — 인증정보 미등록·미구현 같은 '호출 안 함' 결과가 이전 실제 수신 성공을 덮지 못한다.
    nas.commit()
    plan = verify_rebuild_plan(nas)
    n = _apply_verify(nas, plan, now)
    nas.commit()
    return {"collection_rows": len(coll), "verify_rows": n, "series_sources": len(plan["rows"]),
            "verify_changed": [{k: x[k] for k in ("series_id", "provider_id", "old", "new")} for x in plan["rows"] if x["changed"]][:100]}


COLLECTION_READ_LIMIT = 20000


def _collection_history(nas: NasStore) -> list[dict[str, Any]]:
    """NAS md_collection 의 추출 검증 이력(메타데이터만, 상한 있음). 원본 검증 이력 — 지우지 않는다."""
    cols = ["run_id", "provider_id", "series_id", "target_from", "target_to", "started_at", "n_ok", "cursor_pos", "error_summary", "state"]
    rows = nas.query(f"SELECT {', '.join(cols)} FROM md_collection WHERE job_kind=%s ORDER BY started_at LIMIT {COLLECTION_READ_LIMIT}",
                     (EXTRACT_JOB_KIND,))
    return [dict(zip(cols, r)) for r in rows]


def verify_rebuild_plan(nas: NasStore) -> dict[str, Any]:
    """원본 검증 이력(md_collection job_kind='extract_check')으로 md_series_source.verify_status 를 다시 계산(쓰기 없음).
    후보 ID(~ECOS:표/항목:주기 등)는 지금 등록된 표준 ID 로 이어 붙인다. 이력이 없는 연결은 손대지 않는다(seed 값 유지)."""
    from .extract.sources import canonical

    hist = _collection_history(nas)
    by: dict[tuple[str, str], list[dict[str, Any]]] = {}
    unread = 0
    state_fix = []
    for h in hist:
        rec = _VS.record_from_collection(h)
        if rec is None:
            unread += 1
            continue
        sid = canonical(str(h["series_id"]), str(h["provider_id"]))
        by.setdefault((sid, str(h["provider_id"])), []).append(rec)
        want = _VS.collection_state(rec["status"])
        if str(h.get("state") or "") != want:
            state_fix.append((want, h["run_id"]))
    cur: dict[tuple[str, str], list[str]] = {}
    for sid, pid, vs in nas.query("SELECT series_id, provider_id, verify_status FROM md_series_source"):
        cur.setdefault((str(sid), str(pid)), []).append(str(vs or ""))
    rows = []
    for k, recs in sorted(by.items()):
        if k not in cur:
            continue    # 표준 ID 로 등록되지 않은 후보 — md_collection 에만 남김(seed 로 지표 등록 후 다시 실행)
        f = _VS.fold(recs)
        old = cur[k]
        rows.append({"series_id": k[0], "provider_id": k[1], "old": old[0] if len(set(old)) == 1 else " | ".join(sorted(set(old))), "new": f["nas_text"],
                     "state": f["state"], "label": f["label"], "last_success_kst": f["last_success_kst"], "last_attempt_kst": f["last_attempt_kst"],
                     "last_attempt": f["last_attempt_label"], "attempts": f["attempts"], "changed": any(o != f["nas_text"] for o in old)})
    orphan = sorted({f"{k[0]}|{k[1]}" for k in by if k not in cur})
    return {"history_rows": len(hist), "unreadable": unread, "rows": rows, "changes": sum(1 for r in rows if r["changed"]),
            "collection_state_fix": state_fix, "not_registered": orphan,
            "note": "이력 행은 지우지 않음. verify_status 는 '검증:' 접두라 seed 가 덮어쓰지 않음"}


def _apply_verify(nas: NasStore, plan: dict[str, Any], now: int) -> int:
    ups = [(r["new"], now, r["series_id"], r["provider_id"]) for r in plan["rows"] if r["changed"]]
    check_lengths("md_series_source", [{"verify_status": u[0]} for u in ups])
    n = executemany(nas, "UPDATE md_series_source SET verify_status=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s", ups) if ups else 0
    fix = plan.get("collection_state_fix") or []
    if fix:
        executemany(nas, "UPDATE md_collection SET state=%s WHERE run_id=%s AND job_kind='extract_check'", fix)
    return n


def rebuild_verify(nas: NasStore, *, execute: bool = False, now: int | None = None) -> dict[str, Any]:
    """잘못 기록된 verify_status 보정(STOCK-05A 3-1). 기본은 계획만(dry-run). execute=True 일 때만 UPDATE(삭제 없음)."""
    now = int(now or time.time())
    plan = verify_rebuild_plan(nas)
    out = {"dry_run": not execute, **{k: plan[k] for k in ("history_rows", "unreadable", "changes", "not_registered", "note")},
           "collection_state_fix": len(plan["collection_state_fix"]), "rows": plan["rows"]}
    if not execute:
        return out
    strict_session(nas)
    out["updated"] = _apply_verify(nas, plan, now)
    nas.commit()
    return out
