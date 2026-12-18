"""저장소 어댑터. SQLite(기본, 합성 데모)와 PostgreSQL(격리 DB 시험·선택)이 같은 SQL·인터페이스를 쓴다.

- 매개변수 표기는 '?'로 쓰고 PostgreSQL에서는 '%s'로 바꾼다.
- 마이그레이션은 migrations/<방언>/NNN_*.sql 을 순서대로 한 번씩 적용하고 schema_migrations에 기록한다.
- 출처 잠금: meta.origin 이 실행 모드(STOCKAPP_MODE=synthetic|live)와 다르면 열지 않는다(Repo.assert_origin).
- 마이그레이션 첫 줄에 '-- @foreign_keys_off' 가 있으면(SQLite 표 재생성) 외래키 검사를 끄고 적용한 뒤 foreign_key_check 로 확인한다.
"""

from __future__ import annotations

import contextlib
import glob
import os
import sqlite3
import threading
import time
from typing import Any, Iterable, Iterator

MIG_DIR = os.path.join(os.path.dirname(__file__), "migrations")


class Database:
    def __init__(self, backend: str = "sqlite", *, path: str | None = None, dsn: str | None = None) -> None:
        self.backend = backend
        self.path = path
        self._lock = threading.RLock()
        self._tx_depth = 0
        if backend == "sqlite":
            if not path:
                raise ValueError("sqlite 경로 필요")
            d = os.path.dirname(os.path.abspath(path))
            os.makedirs(d, exist_ok=True)
            # 수집 워커(별도 프로세스)와 화면 서버가 같은 파일을 쓰므로 잠금 대기 시간을 둔다(WAL: 읽기는 막히지 않음)
            self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30.0)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
        elif backend == "postgres":
            import psycopg

            if not dsn:
                raise ValueError("PostgreSQL DSN 필요(격리된 시험 DB)")
            self.conn = psycopg.connect(dsn, autocommit=True)
        else:
            raise ValueError(backend)

    @classmethod
    def sqlite_reader(cls, path: str, timeout_s: float = 1.0) -> "Database":
        """같은 SQLite 파일의 별도 읽기 전용 연결(공유 연결·잠금과 독립). 헬스 체크처럼 막히면 안 되는 가벼운 조회용."""
        db = cls.__new__(cls)
        db.backend, db.path, db._lock, db._tx_depth = "sqlite", path, threading.RLock(), 0
        db.conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False, isolation_level=None, timeout=timeout_s)
        return db

    # ---- 기본 ----
    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            cur = self.conn.execute(self._sql(sql), tuple(params))
            return cur.rowcount

    def executemany(self, sql: str, rows: list[Iterable[Any]]) -> None:
        if not rows:
            return
        with self._lock:
            if self.backend == "sqlite":
                self.conn.executemany(sql, rows)
            else:
                self.conn.cursor().executemany(self._sql(sql), [tuple(r) for r in rows])

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(self._sql(sql), tuple(params))
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def rows(self, sql: str, params: Iterable[Any] = ()) -> list[tuple]:
        with self._lock:
            return [tuple(r) for r in self.conn.execute(self._sql(sql), tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        r = self.query(sql, params)
        return r[0] if r else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        r = self.rows(sql, params)
        return r[0][0] if r else None

    def insert_id(self, sql: str, params: Iterable[Any], id_col: str) -> int:
        with self._lock:
            cur = self.conn.execute(self._sql(sql + f" RETURNING {id_col}"), tuple(params))
            return int(cur.fetchone()[0])

    @contextlib.contextmanager
    def tx(self) -> Iterator[None]:
        with self._lock:
            if self._tx_depth:
                self._tx_depth += 1
                try:
                    yield
                finally:
                    self._tx_depth -= 1
                return
            self._tx_depth = 1
            try:
                if self.backend == "sqlite":
                    self.conn.execute("BEGIN IMMEDIATE")
                    try:
                        yield
                        self.conn.execute("COMMIT")
                    except BaseException:
                        self.conn.execute("ROLLBACK")
                        raise
                else:
                    with self.conn.transaction():
                        yield
            finally:
                self._tx_depth = 0

    # ---- 마이그레이션 ----
    def migrate(self) -> list[str]:
        applied = []
        self.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at BIGINT NOT NULL)")
        done = {r[0] for r in self.rows("SELECT name FROM schema_migrations")}
        for f in sorted(glob.glob(os.path.join(MIG_DIR, self.backend, "*.sql"))):
            name = os.path.basename(f)
            if name in done:
                continue
            sql = open(f, encoding="utf-8").read()
            fk_off = self.backend == "sqlite" and sql.lstrip().startswith("-- @foreign_keys_off")
            if fk_off:
                self.conn.execute("PRAGMA foreign_keys=OFF")  # 트랜잭션 밖에서만 바꿀 수 있다
            try:
                self._apply_migration(name, sql)
            finally:
                if fk_off:
                    self.conn.execute("PRAGMA foreign_keys=ON")
            applied.append(name)
        return applied

    def _apply_migration(self, name: str, sql: str) -> None:
        with self.tx():
            if self.backend == "sqlite":
                clean = "\n".join(ln for ln in sql.splitlines() if not ln.strip().startswith("--"))
                for stmt in clean.split(";"):
                    if stmt.strip():
                        self.conn.execute(stmt)
                bad = self.conn.execute("PRAGMA foreign_key_check").fetchall()
                if bad:
                    raise RuntimeError(f"마이그레이션 {name}: 외래키 위반 {len(bad)}건")
            else:
                self.conn.execute(sql)
            self.execute("INSERT INTO schema_migrations VALUES (?, ?)", (name, int(time.time())))

    def upsert(self, table: str, cols: list[str], keys: list[str], rows: list[Iterable[Any]], *, update: list[str] | None = None) -> None:
        """멱등 저장(SQLite·PostgreSQL 공통 ON CONFLICT). update=None 이면 키가 아닌 열을 모두 갱신, []이면 기존 행 유지."""
        if not rows:
            return
        upd = [c for c in cols if c not in keys] if update is None else update
        tail = ("DO UPDATE SET " + ", ".join(f"{c}=excluded.{c}" for c in upd)) if upd else "DO NOTHING"
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) ON CONFLICT ({', '.join(keys)}) {tail}"
        self.executemany(sql, rows)

    def table_counts(self) -> dict[str, int]:
        if self.backend == "sqlite":
            names = [r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        else:
            names = [r[0] for r in self.rows("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY table_name")]
        return {n: int(self.scalar(f"SELECT COUNT(*) FROM {n}")) for n in names}

    def close(self) -> None:
        with self._lock:
            self.conn.close()


def open_db(settings) -> Database:
    if settings.db_backend == "postgres":
        return Database("postgres", dsn=settings.pg_dsn)
    return Database("sqlite", path=os.path.join(settings.data_dir, "stockapp.db"))
