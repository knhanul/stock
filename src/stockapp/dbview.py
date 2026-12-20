"""운영·설정 > DB 보기: 이 앱의 SQLite 파일 테이블 구조와 저장 내용을 읽기 전용으로 보여 준다.

- 읽기 전용: `file:...?mode=ro` + `PRAGMA query_only`. 임의 SQL 입력은 받지 않는다(테이블·컬럼은 실제 목록과 대조한 이름만 쓴다).
- 수집기·백필을 막지 않게: 한 번에 한 조회, 조회마다 시간 제한(기본 3초, 넘으면 중단), 한 쪽 최대 200행, 건너뛰기 최대 10,000행.
  큰 파일(64MB 이상)은 전체 COUNT(*)를 하지 않는다(rowid 표는 max(rowid)로 어림, WITHOUT ROWID 표는 세지 않음).
- 비밀값 가림: 공급처 키 저장 칸(provider_credentials.value)과 이름이 비밀값처럼 보이는 컬럼(token·secret·password·key 등)은 값을 가린다.
  그 밖의 문자열도 등록된 비밀값(공급처 키·토큰)이 섞이면 REDACTOR 로 가린다.
- 범위: 데이터 폴더의 *.db 와 설정에 지정된 토스·시세·백필 파일. NAS MySQL 은 다루지 않는다.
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
    def __init__(self, settings: Settings, main_db_path: str, *, time_limit_s: float = TIME_LIMIT_S):
        self.settings = settings
        self.main_db_path = main_db_path
        self.time_limit_s = time_limit_s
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
                        "size": size, "big": size >= BIG_FILE})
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
        path, big = self._path(sid)
        limit = max(1, min(int(limit), MAX_LIMIT))
        offset = int(offset)
        if offset < 0 or offset > MAX_OFFSET:
            raise BadRequest(f"건너뛰기는 0~{MAX_OFFSET:,}행까지입니다. 더 뒤는 필터로 범위를 좁히세요.")
        filters = filters or []
        if len(filters) > 3:
            raise BadRequest("필터는 3개까지입니다")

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
    if any(x in t for x in ("REAL", "FLOA", "DOUB", "NUM")):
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
