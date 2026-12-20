"""운영·설정 > DB 보기: 이 앱의 SQLite 파일 테이블 구조와 저장 내용을 읽기 전용으로 보여 준다.

- 읽기 전용: `file:...?mode=ro` + `PRAGMA query_only`. 임의 SQL 입력은 받지 않는다(테이블·컬럼은 실제 목록과 대조한 이름만 쓴다).
- 수집기·백필을 막지 않게: 한 번에 한 조회, 조회마다 시간 제한(기본 3초, 넘으면 중단), 한 쪽 최대 200행, 건너뛰기 최대 10,000행.
  큰 파일(64MB 이상)은 전체 COUNT(*)를 하지 않는다(rowid 표는 max(rowid)로 어림, WITHOUT ROWID 표는 세지 않음).
- 비밀값 가림: 공급처 키 저장 칸(provider_credentials.value)과 이름이 비밀값처럼 보이는 컬럼(token·secret·password·key 등)은 값을 가린다.
  그 밖의 문자열도 등록된 비밀값(공급처 키·토큰)이 섞이면 REDACTOR 로 가린다.
- 범위: 데이터 폴더의 *.db 와 설정에 지정된 토스·시세·백필 파일, 그리고 NAS MySQL(보관·이관 DB, 접속 정보는 기존 NAS_STOCK_DB_* 재사용).
- NAS MySQL(5.6, 메모리 작음, toss_bars_1m 은 월 파티션 수억 줄): SELECT 만(세션 READ ONLY + START TRANSACTION READ ONLY),
  행 수는 information_schema 어림값만(COUNT 없음), 조회마다 5초 제한(5.6 은 문장 시간 제한이 없어 두 번째 연결로 KILL QUERY),
  큰 표(약 100만 줄 이상)는 인덱스 순서를 따르는 컬럼으로만 정렬('=' 조건 뒤 다음 컬럼까지), 필터는 ⚡ 컬럼 조건이 하나 이상,
  파티션 표는 기본키 첫 컬럼(date) 조건이 함께 있어야 하고(파티션 가지치기), 건너뛰기는 1,000행까지. 표 정보는 10분간 기억(information_schema 가 느림).
  접속은 버튼을 누를 때만(목록 화면을 열 때는 접속하지 않음). 백필 적재·16:00 이관과 겹쳐도 짧은 읽기만 한다.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from typing import Any

from .settings import Settings

MAX_LIMIT = 200
MAX_OFFSET = 10_000
TIME_LIMIT_S = 3.0
NAS_TIME_LIMIT_S = 5.0
NAS_BIG_ROWS = 1_000_000
NAS_BIG_MAX_OFFSET = 1_000
NAS_ID = "nas"
NAS_SCHEMA_TTL_S = 600
INDEX_OPS = ("=", ">", ">=", "<", "<=", "prefix")
BIG_FILE = 64 * 1024 * 1024
CELL_MAX = 1000
OPS = ("=", "!=", ">", ">=", "<", "<=", "contains", "prefix", "is_null", "not_null")

LABELS = {
    "stockapp": "앱 DB(화면·전략·종목·테마·운영 기록)",
    "quotes": "실시간 시세·추세(quotes)",
    "toss": "토스 분봉(toss)",
    "toss_deep": "3년 백필 작업 파일(toss_deep)",
    "yahoo": "야후 파이낸스 원자재 일별 시세(yahoo)",
}
MASK = "••••(가림)"
SECRET_COL = re.compile(r"(secret|token|passw|pwd|api_?key|app_?key|private|credential|cookie|session_?(id|token|key)|cipher|salt|nonce|authorization)", re.I)
MASK_ALWAYS = {("provider_credentials", "value")}


class Busy(Exception):
    pass


class BadRequest(Exception):
    pass


class TooSlow(Exception):
    pass


def _redact(s: str) -> str:
    try:
        from stockp0.secrets import REDACTOR
        return REDACTOR.text(s)
    except Exception:  # noqa: BLE001 — 가림 도구가 없으면 원문(비밀 컬럼은 이미 이름으로 가림)
        return s


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class DbViewer:
    def __init__(self, settings: Settings, main_db_path: str, *, time_limit_s: float = TIME_LIMIT_S,
                 nas_configured: bool = False, nas_connect=None, nas_time_limit_s: float = NAS_TIME_LIMIT_S):
        self.settings = settings
        self.main_db_path = main_db_path
        self.time_limit_s = time_limit_s
        self.nas_configured = nas_configured
        self.nas_connect = nas_connect          # () -> DB-API 연결(PyMySQL). 시험에서는 가짜 연결
        self.nas_time_limit_s = nas_time_limit_s
        self._nas_cache: tuple[float, dict[str, dict[str, Any]]] | None = None   # (읽은 시각, 표 정보) — information_schema 는 NAS 에서 느림
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 파일 목록
    def sources(self) -> list[dict[str, Any]]:
        s = self.settings
        found: dict[str, str] = {}

        def add(sid: str, path: str) -> None:
            if path and os.path.isfile(path) and os.path.realpath(path) not in {os.path.realpath(p) for p in found.values()}:
                found[sid] = path

        add("stockapp", self.main_db_path)
        add("quotes", s.toss_quotes_path or os.path.join(s.data_dir, "quotes.db"))
        add("toss", s.toss_db_path or os.path.join(s.data_dir, "toss.db"))
        add("toss_deep", getattr(s, "toss_deep_path", "") or os.path.join(s.data_dir, "toss_deep.db"))
        try:
            for fn in sorted(os.listdir(s.data_dir)):
                if fn.endswith(".db"):
                    sid = re.sub(r"[^A-Za-z0-9_]", "_", fn[:-3])
                    if sid not in found:
                        add(sid, os.path.join(s.data_dir, fn))
        except OSError:
            pass
        out = []
        for sid, path in found.items():
            size = os.path.getsize(path)
            out.append({"id": sid, "label": LABELS.get(sid, f"{os.path.basename(path)}(데이터 폴더)"), "file": os.path.basename(path),
                        "size": size, "big": size >= BIG_FILE, "kind": "sqlite"})
        if self.nas_connect is not None:
            out.append({"id": NAS_ID, "label": "보관·이관 DB(MySQL 5.6) — 누를 때 접속" if self.nas_configured else "접속 정보 미설정(NAS_STOCK_DB_*)",
                        "file": "NAS MySQL", "size": None, "big": True, "kind": "mysql", "configured": self.nas_configured})
        return out

    def _path(self, sid: str) -> tuple[str, bool]:
        for x in self.sources():
            if x["id"] == sid:
                s = self.settings
                paths = {"stockapp": self.main_db_path, "quotes": s.toss_quotes_path or os.path.join(s.data_dir, "quotes.db"),
                         "toss": s.toss_db_path or os.path.join(s.data_dir, "toss.db"),
                         "toss_deep": getattr(s, "toss_deep_path", "") or os.path.join(s.data_dir, "toss_deep.db")}
                return paths.get(sid) or os.path.join(s.data_dir, x["file"]), x["big"]
        raise BadRequest("없는 DB")

    # ------------------------------------------------------------ 연결(읽기 전용 + 시간 제한)
    def _open(self, path: str) -> tuple[sqlite3.Connection, list[float]]:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0, check_same_thread=False)
        con.execute("PRAGMA query_only = 1")
        con.execute("PRAGMA busy_timeout = 2000")
        deadline = [time.monotonic() + self.time_limit_s]
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline[0] else 0, 20_000)
        return con, deadline

    def _run(self, fn):
        if not self._lock.acquire(blocking=False):
            raise Busy("다른 DB 조회가 진행 중입니다. 잠시 뒤 다시 시도하세요.")
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if "interrupt" in str(e).lower():
                raise TooSlow(f"시간 제한({self.time_limit_s:g}초)을 넘어 중단했습니다. 인덱스가 있는 컬럼(⚡ 표시)으로 거르거나 정렬하세요.") from None
            raise BadRequest(_redact(f"조회 실패: {e}")) from None
        finally:
            self._lock.release()

    @staticmethod
    def _schema(con: sqlite3.Connection) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name, typ, sql in con.execute("SELECT name, type, sql FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            cols = [{"name": r[1], "type": r[2] or "", "pk": int(r[5] or 0), "notnull": bool(r[3])} for r in con.execute(f"PRAGMA table_info({_q(name)})")]
            without_rowid = bool(sql and re.search(r"WITHOUT\s+ROWID\s*;?\s*$", sql.strip(), re.I))
            lead: set[str] = set()
            pk = sorted((c for c in cols if c["pk"]), key=lambda c: c["pk"])
            if pk:
                lead.add(pk[0]["name"])
            indexes = []
            if typ == "table":
                for ix in con.execute(f"PRAGMA index_list({_q(name)})"):
                    icols = [r[2] for r in con.execute(f"PRAGMA index_info({_q(ix[1])})")]
                    if icols and icols[0]:
                        lead.add(icols[0])
                    indexes.append({"name": ix[1], "unique": bool(ix[2]), "columns": icols})
            out[name] = {"name": name, "kind": "view" if typ == "view" else "table", "columns": cols, "without_rowid": without_rowid,
                         "rowid": typ == "table" and not without_rowid, "indexed": sorted(lead), "indexes": indexes}
        return out

    # ------------------------------------------------------------ 테이블 목록
    def tables(self, sid: str) -> dict[str, Any]:
        if sid == NAS_ID and self.nas_connect is not None:
            return self._run(self._nas_tables)
        path, big = self._path(sid)

        def go():
            con, deadline = self._open(path)
            try:
                sch = self._schema(con)
                rows = []
                for t in sch.values():
                    deadline[0] = time.monotonic() + 1.0  # 표마다 1초까지만 센다
                    n, how = None, "세지 않음"
                    try:
                        if not big:
                            n, how = con.execute(f"SELECT COUNT(*) FROM {_q(t['name'])}").fetchone()[0], "정확"
                        elif t["rowid"]:
                            n, how = con.execute(f"SELECT max(rowid) FROM {_q(t['name'])}").fetchone()[0] or 0, "어림(max rowid)"
                    except sqlite3.OperationalError:
                        n, how = None, "세기 시간 초과"
                    rows.append({**t, "rows": n, "rows_how": how,
                                 "masked": [c["name"] for c in t["columns"] if self._masked(t["name"], c["name"])]})
                return {"db": sid, "big": big, "tables": rows}
            finally:
                con.close()

        return self._run(go)

    @staticmethod
    def _masked(table: str, col: str) -> bool:
        return (table, col) in MASK_ALWAYS or bool(SECRET_COL.search(col))

    # ------------------------------------------------------------ 행 보기
    def rows(self, sid: str, table: str, *, limit: int = 50, offset: int = 0, order: str | None = None, desc: bool = True,
             filters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        limit = max(1, min(int(limit), MAX_LIMIT))
        offset = int(offset)
        if offset < 0 or offset > MAX_OFFSET:
            raise BadRequest(f"건너뛰기는 0~{MAX_OFFSET:,}행까지입니다. 더 뒤는 필터로 범위를 좁히세요.")
        filters = filters or []
        if len(filters) > 3:
            raise BadRequest("필터는 3개까지입니다")
        if sid == NAS_ID and self.nas_connect is not None:
            return self._run(lambda: self._nas_rows(table, limit, offset, order, desc, filters))
        path, big = self._path(sid)

        def go():
            con, _ = self._open(path)
            try:
                sch = self._schema(con)
                t = sch.get(table)
                if not t:
                    raise BadRequest("없는 테이블")
                names = [c["name"] for c in t["columns"]]
                where, args = [], []
                for f in filters:
                    col, op = str(f.get("col") or ""), str(f.get("op") or "=")
                    if col not in names:
                        raise BadRequest(f"없는 컬럼: {col}")
                    if op not in OPS:
                        raise BadRequest(f"지원하지 않는 비교: {op}")
                    if self._masked(table, col) and op not in ("is_null", "not_null"):
                        raise BadRequest(f"가린 컬럼({col})은 값으로 거를 수 없습니다")
                    qc = _q(col)
                    if op == "is_null":
                        where.append(f"{qc} IS NULL")
                    elif op == "not_null":
                        where.append(f"{qc} IS NOT NULL")
                    elif op == "contains":
                        where.append(f"instr(CAST({qc} AS TEXT), ?) > 0"); args.append(str(f.get("value", "")))
                    elif op == "prefix":
                        v = str(f.get("value", ""))
                        where.append(f"substr(CAST({qc} AS TEXT), 1, ?) = ?"); args += [len(v), v]
                    else:
                        where.append(f"{qc} {op} ?"); args.append(_coerce(f.get("value"), next(c["type"] for c in t["columns"] if c["name"] == col)))
                od = order
                if od and od not in names and od != "rowid":
                    raise BadRequest(f"없는 컬럼: {od}")
                if not od:
                    if t["rowid"]:
                        od = "rowid"
                    else:
                        pk = sorted((c for c in t["columns"] if c["pk"]), key=lambda c: c["pk"])
                        od = pk[0]["name"] if pk else None
                sql = f"SELECT {', '.join(_q(n) for n in names)} FROM {_q(table)}"
                if where:
                    sql += " WHERE " + " AND ".join(where)
                if od:
                    dd = "DESC" if desc else "ASC"
                    pkc = [c["name"] for c in sorted((c for c in t["columns"] if c["pk"]), key=lambda c: c["pk"])]
                    keys = pkc if (not order and not t["rowid"] and pkc) else [od]   # 기본 정렬은 기본키 전체(쪽 넘김 순서 고정)
                    sql += " ORDER BY " + ", ".join(f"{'rowid' if k == 'rowid' else _q(k)} {dd}" for k in keys)
                sql += " LIMIT ? OFFSET ?"
                t0 = time.monotonic()
                cur = con.execute(sql, [*args, limit + 1, offset])
                got = cur.fetchall()
                more = len(got) > limit
                got = got[:limit]
                masked = [self._masked(table, n) for n in names]
                out_rows = [[_cell(v, m) for v, m in zip(r, masked)] for r in got]
                return {"db": sid, "table": table, "columns": t["columns"], "indexed": t["indexed"], "masked": [n for n, m in zip(names, masked) if m],
                        "rows": out_rows, "offset": offset, "limit": limit, "more": more, "order": od, "desc": desc,
                        "elapsed_ms": int((time.monotonic() - t0) * 1000), "big": big}
            finally:
                con.close()

        return self._run(go)


def _coerce(v: Any, typ: str) -> Any:
    if v is None:
        return None
    s = str(v)
    t = (typ or "").upper()
    if "INT" in t:
        try:
            return int(s)
        except ValueError:
            return s
    if any(x in t for x in ("REAL", "FLOA", "DOUB", "NUM", "DEC")):
        try:
            return float(s)
        except ValueError:
            return s
    return s


def _cell(v: Any, masked: bool) -> Any:
    if v is None:
        return None
    if masked:
        return MASK
    if isinstance(v, bytes):
        return f"<BLOB {len(v):,}바이트>"
    if isinstance(v, str):
        v = _redact(v)
        if len(v) > CELL_MAX:
            return v[:CELL_MAX] + f"… (전체 {len(v):,}자)"
    return v


# ====================================================================== NAS MySQL
_NAS_META_T = ("SELECT TABLE_NAME, TABLE_TYPE, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, CREATE_OPTIONS FROM information_schema.TABLES "
               "WHERE TABLE_SCHEMA = DATABASE()")
_NAS_META_C = ("SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()")
_NAS_META_I = ("SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE()")


def _bq(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def nas_schema(trows, crows, irows) -> dict[str, dict[str, Any]]:
    """information_schema 결과(TABLES·COLUMNS·STATISTICS 행)를 표 정보로. 순수 함수(시험용)."""
    out: dict[str, dict[str, Any]] = {}
    for name, ttype, nrows, dlen, ilen, opts in trows:
        out[name] = {"name": name, "kind": "view" if str(ttype).upper() == "VIEW" else "table", "columns": [], "without_rowid": False, "rowid": False,
                     "indexed": [], "indexes": [], "rows": None if nrows is None else int(nrows), "rows_how": "어림(information_schema)",
                     "size": int(dlen or 0) + int(ilen or 0), "partitioned": "partitioned" in str(opts or "").lower(),
                     "big": int(nrows or 0) >= NAS_BIG_ROWS}
    for tn, cn, ctype, nullable in crows:
        if tn in out:
            out[tn]["columns"].append({"name": cn, "type": str(ctype), "pk": 0, "notnull": str(nullable).upper() == "NO"})
    ix: dict[tuple[str, str], dict[str, Any]] = {}
    for tn, iname, non_unique, seq, cn in sorted(irows, key=lambda r: (r[0], r[1], int(r[3]))):
        if tn not in out:
            continue
        d = ix.setdefault((tn, iname), {"name": iname, "unique": not int(non_unique), "columns": []})
        d["columns"].append(cn)
    for (tn, iname), d in ix.items():
        t = out[tn]
        t["indexes"].append(d)
        if d["columns"] and d["columns"][0] not in t["indexed"]:
            t["indexed"].append(d["columns"][0])
        if iname == "PRIMARY":
            for k, cn in enumerate(d["columns"], 1):
                for c in t["columns"]:
                    if c["name"] == cn:
                        c["pk"] = k
    return out


def sortable(t: dict[str, Any], filters: list[dict[str, Any]]) -> list[str]:
    """큰 표에서 인덱스 순서대로 읽을 수 있는 정렬 컬럼: 각 인덱스(기본키 포함)의 '=' 조건 앞부분 + 그다음 컬럼."""
    eq = {str(f.get("col")) for f in filters if str(f.get("op") or "=") == "="}
    out: list[str] = []
    for ix in t["indexes"]:
        for c in ix["columns"]:
            if c not in out:
                out.append(c)
            if c not in eq:
                break
    return out


def nas_rows_sql(t: dict[str, Any], *, limit: int, offset: int, order: str | None, desc: bool, filters: list[dict[str, Any]]) -> tuple[str, list[Any], str | None]:
    """NAS 행 조회 SQL(SELECT 만). 큰 표는 인덱스로 끝나는 조회만 허용. 순수 함수(시험용)."""
    names = [c["name"] for c in t["columns"]]
    big = t["big"]
    if big and offset > NAS_BIG_MAX_OFFSET:
        raise BadRequest(f"큰 표(약 {t['rows'] or 0:,}행)는 앞에서 {NAS_BIG_MAX_OFFSET:,}행까지만 넘길 수 있습니다. ⚡ 컬럼 조건으로 범위를 좁히세요.")
    where, args = [], []
    for f in filters:
        col, op = str(f.get("col") or ""), str(f.get("op") or "=")
        if col not in names:
            raise BadRequest(f"없는 컬럼: {col}")
        if op not in OPS:
            raise BadRequest(f"지원하지 않는 비교: {op}")
        if DbViewer._masked(t["name"], col) and op not in ("is_null", "not_null"):
            raise BadRequest(f"가린 컬럼({col})은 값으로 거를 수 없습니다")
        qc = _bq(col)
        v = f.get("value")
        if op == "is_null":
            where.append(f"{qc} IS NULL")
        elif op == "not_null":
            where.append(f"{qc} IS NOT NULL")
        elif op == "contains":
            where.append(f"INSTR({qc}, %s) > 0"); args.append(str(v if v is not None else ""))
        elif op == "prefix":
            sv = str(v if v is not None else "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append(f"{qc} LIKE %s"); args.append(sv + "%")
        else:
            where.append(f"{qc} {op} %s"); args.append(_coerce(v, next(c["type"] for c in t["columns"] if c["name"] == col)))
    pk0 = next((c["name"] for c in t["columns"] if c["pk"] == 1), None)
    if big and t.get("partitioned") and filters and pk0 and not any(str(f.get("col")) == pk0 and str(f.get("op") or "=") in INDEX_OPS for f in filters):
        raise BadRequest(f"파티션으로 나뉜 큰 표는 {pk0} 조건(=·비교·시작)을 함께 넣어야 거를 수 있습니다(예: {pk0} ≥ 최근 날짜). "
                         f"그래야 필요한 파티션만 읽습니다.")
    if big and filters and not any(str(f.get("col")) in t["indexed"] and str(f.get("op") or "=") in INDEX_OPS for f in filters):
        raise BadRequest(f"큰 표(약 {t['rows'] or 0:,}행)는 ⚡ 인덱스 컬럼({', '.join(t['indexed'])}) 조건(=·비교·시작)이 하나 이상 있어야 거를 수 있습니다.")
    if order and order not in names:
        raise BadRequest(f"없는 컬럼: {order}")
    if big and order and order not in sortable(t, filters):
        raise BadRequest(f"큰 표(약 {t['rows'] or 0:,}행)는 ⚡ 인덱스 순서를 따르는 컬럼({', '.join(sortable(t, filters))})으로만 정렬할 수 있습니다.")
    dd = "DESC" if desc else "ASC"
    pk = [c["name"] for c in sorted((c for c in t["columns"] if c["pk"]), key=lambda c: c["pk"])]
    keys = [order] if order else pk
    sql = f"SELECT {', '.join(_bq(n) for n in names)} FROM {_bq(t['name'])}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if keys:
        sql += " ORDER BY " + ", ".join(f"{_bq(k)} {dd}" for k in keys)
    sql += f" LIMIT {int(limit) + 1} OFFSET {int(offset)}"
    return sql, args, (keys[0] if keys else None)


def _nas_value(v: Any) -> Any:
    import datetime as _dt
    from decimal import Decimal

    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() and abs(v) < 2**53 else float(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)):
        return v.isoformat() if hasattr(v, "isoformat") else str(v)
    return v


def _nas_exec(viewer: "DbViewer", queries: list[tuple[str, list[Any]]]) -> list[list[tuple]]:
    """읽기 전용 트랜잭션 안에서 SELECT 들을 실행. 제한 시간을 넘으면 두 번째 연결로 KILL QUERY(MySQL 5.6 은 문장 시간 제한이 없음)."""
    for sql, _ in queries:
        assert sql.lstrip().upper().startswith("SELECT"), "NAS 는 SELECT 만"
    try:
        con = viewer.nas_connect()
    except Exception as e:  # noqa: BLE001
        raise BadRequest(_redact(str(e))[:300]) from None
    killed = threading.Event()
    try:
        cur = con.cursor()
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("START TRANSACTION READ ONLY")
        cur.execute("SELECT CONNECTION_ID()")
        cid = int(cur.fetchone()[0])

        def kill() -> None:
            killed.set()
            try:
                k = viewer.nas_connect()
                try:
                    k.cursor().execute(f"KILL QUERY {cid}")
                finally:
                    k.close()
            except Exception:  # noqa: BLE001 — 실패해도 read_timeout 으로 연결이 끊긴다
                pass

        timer = threading.Timer(viewer.nas_time_limit_s, kill)
        timer.daemon = True
        timer.start()
        out = []
        try:
            for sql, args in queries:
                cur.execute(sql, args or None)
                out.append(list(cur.fetchall()))
        except Exception as e:  # noqa: BLE001
            if killed.is_set():
                raise TooSlow(f"시간 제한({viewer.nas_time_limit_s:g}초)을 넘어 NAS 조회를 중단했습니다. ⚡ 인덱스 컬럼 조건으로 범위를 좁히세요.") from None
            raise BadRequest(_redact(f"NAS 조회 실패: {type(e).__name__}: {e}")[:300]) from None
        finally:
            timer.cancel()
        try:
            con.rollback()
        except Exception:  # noqa: BLE001
            pass
        return out
    finally:
        try:
            con.close()
        except Exception:  # noqa: BLE001
            pass


def _nas_tables(self: "DbViewer") -> dict[str, Any]:
    if not self.nas_configured:
        raise BadRequest("NAS 접속 정보가 설정되지 않았습니다(NAS_STOCK_DB_HOST·USER·NAME)")
    trows, crows, irows = _nas_exec(self, [(_NAS_META_T + " ORDER BY TABLE_NAME", []), (_NAS_META_C + " ORDER BY TABLE_NAME, ORDINAL_POSITION", []),
                                           (_NAS_META_I, [])])
    sch = nas_schema(trows, crows, irows)
    self._nas_cache = (time.monotonic(), sch)
    tables = [{**t, "masked": [c["name"] for c in t["columns"] if DbViewer._masked(t["name"], c["name"])]} for t in sch.values()]
    return {"db": NAS_ID, "big": True, "kind": "mysql", "size": sum(t["size"] for t in tables), "tables": tables}


def _nas_rows(self: "DbViewer", table: str, limit: int, offset: int, order: str | None, desc: bool, filters: list[dict[str, Any]]) -> dict[str, Any]:
    if not self.nas_configured:
        raise BadRequest("NAS 접속 정보가 설정되지 않았습니다(NAS_STOCK_DB_HOST·USER·NAME)")
    cache = self._nas_cache
    if cache and time.monotonic() - cache[0] < NAS_SCHEMA_TTL_S and table in cache[1]:
        t = cache[1][table]
    else:
        meta = _nas_exec(self, [(_NAS_META_T + " AND TABLE_NAME = %s", [table]), (_NAS_META_C + " AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", [table]),
                                (_NAS_META_I + " AND TABLE_NAME = %s", [table])])
        t = nas_schema(*meta).get(table)
    if not t:
        raise BadRequest("없는 테이블")
    sql, args, od = nas_rows_sql(t, limit=limit, offset=offset, order=order, desc=desc, filters=filters)
    t0 = time.monotonic()
    got = _nas_exec(self, [(sql, args)])[0]
    elapsed = int((time.monotonic() - t0) * 1000)
    more = len(got) > limit
    names = [c["name"] for c in t["columns"]]
    masked = [DbViewer._masked(table, n) for n in names]
    rows = [[_cell(_nas_value(v), m) for v, m in zip(r, masked)] for r in got[:limit]]
    return {"db": NAS_ID, "table": table, "columns": t["columns"], "indexed": t["indexed"], "masked": [n for n, m in zip(names, masked) if m],
            "rows": rows, "offset": offset, "limit": limit, "more": more, "order": od, "desc": desc, "elapsed_ms": elapsed, "big": t["big"],
            "rows_estimate": t["rows"], "max_offset": NAS_BIG_MAX_OFFSET if t["big"] else MAX_OFFSET,
            "sortable": sortable(t, filters) if t["big"] else names}


DbViewer._nas_tables = _nas_tables  # type: ignore[attr-defined]
DbViewer._nas_rows = _nas_rows  # type: ignore[attr-defined]
