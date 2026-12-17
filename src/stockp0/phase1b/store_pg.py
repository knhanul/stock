"""1B PostgreSQL 저장소. SqliteStore와 같은 인터페이스·규칙(합성 출처만, 멱등, 충돌 기록, 체크포인트 원자성,
시점 기준 재조회, 테마 as-of)을 PostgreSQL로 구현한다.

- 연결 정보는 호출자가 넘긴다(시험은 pgtemp.TempPostgres의 격리 클러스터). 환경변수의 운영 DB를 스스로 찾지 않는다.
- 스키마(stock1a)가 없으면 schema_postgres.sql을 실행한다. 이미 있으면 형식 표식(stock1a_meta)을 확인하고,
  표식이 없으면 다른 용도의 스키마로 보고 거부한다(기존 DB를 변경하지 않음).
- 연결이 끊기면 StoreFault로 바꿔 올린다 → Ingest가 같은 이벤트 ID로 재시도하고 다음 호출에서 다시 연결한다.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Iterable, Iterator

from ..phase1a.model import ORIGIN, StoredEvent, validate_event
from ..phase1a.store import EVENT_COLS, FORMAT_VERSION, CommitAckLost, FaultPlan, OriginRejected, StoreFault, WriteResult

SCHEMA = "stock1a"
SQL_PATH = os.path.join(os.path.dirname(__file__), "..", "phase1a", "schema_postgres.sql")
META_DDL = f"CREATE TABLE IF NOT EXISTS {SCHEMA}.stock1a_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)"


def _pg():
    try:
        import psycopg
    except ImportError as e:  # pragma: no cover - 환경 의존
        raise RuntimeError("PostgreSQL 저장소에는 psycopg가 필요합니다: pip install -e '.[pg]'") from e
    return psycopg


class PostgresStore:
    dialect = "postgresql"

    def __init__(self, dsn: str, *, faults: FaultPlan | None = None, create_schema: bool = True) -> None:
        self.dsn = dsn
        self.faults = faults
        self._lock = threading.RLock()
        self.conn = None
        self.reconnects = 0
        self._connect()
        self._ensure_schema(create_schema)

    # ---------------- 연결 ----------------
    def _connect(self) -> None:
        psycopg = _pg()
        self.conn = psycopg.connect(self.dsn, autocommit=True)
        self.conn.execute(f"SET search_path TO {SCHEMA}, public")

    def _alive(self) -> None:
        if self.conn is None or self.conn.closed or self.conn.broken:
            self.reconnects += 1
            self._connect()

    def _wrap(self, fn):
        psycopg = _pg()
        with self._lock:
            try:
                self._alive()
                return fn(self.conn)
            except psycopg.OperationalError as e:
                try:
                    self.conn.close()
                except Exception:  # noqa: BLE001
                    pass
                self.conn = None
                raise StoreFault(f"PostgreSQL 연결 오류: {type(e).__name__}") from e

    def _ensure_schema(self, create: bool) -> None:
        def f(c):
            exists = c.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name=%s", (SCHEMA,)).fetchone()
            if exists:
                marked = c.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='stock1a_meta'",
                                   (SCHEMA,)).fetchone()
                if not marked:
                    raise OriginRejected(f"스키마 {SCHEMA}가 이미 있으나 이 도구가 만든 것이 아님 → 변경하지 않음")
                v = c.execute(f"SELECT v FROM {SCHEMA}.stock1a_meta WHERE k='format_version'").fetchone()
                if not v or v[0] != FORMAT_VERSION:
                    raise OriginRejected("저장 형식 버전 불일치")
                return
            if not create:
                raise OriginRejected(f"스키마 {SCHEMA} 없음(create_schema=False)")
            sql = open(SQL_PATH, encoding="utf-8").read()
            with c.transaction():
                c.execute(sql)
                c.execute(META_DDL)
                c.execute(f"INSERT INTO {SCHEMA}.stock1a_meta VALUES ('format_version', %s)", (FORMAT_VERSION,))
            c.execute(f"SET search_path TO {SCHEMA}, public")
        self._wrap(f)

    def close(self) -> None:
        with self._lock:
            if self.conn is not None:
                self.conn.close()

    # ---------------- 실행 ----------------
    def create_run(self, run_id: str, *, origin: str, provider: str, scenario: str, seed: int | None,
                   config: dict[str, Any], started_utc_ns: int) -> None:
        if origin != ORIGIN:
            raise OriginRejected(f"합성 출처만 저장: {origin!r}")
        self._wrap(lambda c: c.execute(
            "INSERT INTO runs VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NULL,'running',NULL)",
            (run_id, origin, provider, scenario, seed, FORMAT_VERSION, json.dumps(config, ensure_ascii=False, sort_keys=True), started_utc_ns)))

    def run_origin(self, run_id: str) -> str | None:
        r = self._wrap(lambda c: c.execute("SELECT origin FROM runs WHERE run_id=%s", (run_id,)).fetchone())
        return r[0] if r else None

    def start_epoch(self, run_id: str, started_utc_ns: int) -> int:
        def f(c):
            with c.transaction():
                c.execute("SELECT 1 FROM runs WHERE run_id=%s FOR UPDATE", (run_id,))
                (mx,) = c.execute("SELECT COALESCE(MAX(epoch),0) FROM run_epochs WHERE run_id=%s", (run_id,)).fetchone()
                ep = mx + 1
                c.execute("INSERT INTO run_epochs VALUES (%s,%s,%s,NULL,NULL)", (run_id, ep, started_utc_ns))
                if ep > 1:
                    c.execute("UPDATE runs SET status='running' WHERE run_id=%s", (run_id,))
            return ep
        return self._wrap(f)

    def end_epoch(self, run_id: str, epoch: int, ended_utc_ns: int, reason: str) -> None:
        self._wrap(lambda c: c.execute("UPDATE run_epochs SET ended_utc_ns=%s, end_reason=%s WHERE run_id=%s AND epoch=%s",
                                       (ended_utc_ns, reason, run_id, epoch)))

    def finish_run(self, run_id: str, status: str, reason: str | None, ended_utc_ns: int) -> None:
        self._wrap(lambda c: c.execute("UPDATE runs SET status=%s, status_reason=%s, ended_utc_ns=%s WHERE run_id=%s",
                                       (status, reason, ended_utc_ns, run_id)))

    def _dicts(self, sql: str, args: tuple) -> list[dict[str, Any]]:
        def f(c):
            cur = c.execute(sql, args)
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        return self._wrap(f)

    def run_row(self, run_id: str) -> dict[str, Any]:
        rows = self._dicts("SELECT * FROM runs WHERE run_id=%s", (run_id,))
        if not rows:
            return {}
        r = rows[0]
        if not isinstance(r.get("config_json"), str):
            r["config_json"] = json.dumps(r["config_json"], ensure_ascii=False, sort_keys=True)
        return r

    # ---------------- 이벤트 ----------------
    def write_batch(self, run_id: str, events: list[StoredEvent], rounds: Iterable[dict[str, Any]] = (),
                    *, committed_utc_ns: int) -> WriteResult:
        if not events:
            return WriteResult(0, 0, 0)
        if self.run_origin(run_id) != ORIGIN:
            raise OriginRejected("실행 출처가 합성이 아님 또는 미등록 실행")
        for ev in events:
            validate_event(ev, run_id)
        fp = self.faults
        if fp:
            fp.calls += 1
            if fp.slow_s:
                time.sleep(fp.slow_s)
        rounds = list(rounds)
        placeholders = ",".join(["%s"] * len(EVENT_COLS))

        def f(c):
            ins = dup = conf = 0
            with c.transaction():
                for rd in rounds:
                    c.execute("""INSERT INTO subscription_rounds VALUES (%(run_id)s,%(round_id)s,%(symbol)s,%(round_no)s,%(kind)s,
                                 %(discovered_utc_ns)s,%(ack_utc_ns)s,%(removed_utc_ns)s,%(status)s,%(reason)s)
                                 ON CONFLICT (run_id, round_id) DO UPDATE SET
                                   ack_utc_ns=COALESCE(EXCLUDED.ack_utc_ns, subscription_rounds.ack_utc_ns),
                                   removed_utc_ns=COALESCE(EXCLUDED.removed_utc_ns, subscription_rounds.removed_utc_ns),
                                   status=EXCLUDED.status, reason=COALESCE(EXCLUDED.reason, subscription_rounds.reason)""", rd)
                rows = []
                for ev in events:
                    r = ev.row(run_id)
                    rows.append([r[k] for k in EVENT_COLS])
                cur = c.cursor()
                cur.executemany(f"INSERT INTO events ({','.join(EVENT_COLS)}) VALUES ({placeholders}) "
                                "ON CONFLICT (run_id, event_id) DO NOTHING RETURNING event_id", rows, returning=True)
                inserted: set[str] = set()
                while True:
                    for (eid,) in cur.fetchall():
                        inserted.add(eid)
                    if not cur.nextset():
                        break
                ins = len(inserted)
                rest = [ev for ev in events if ev.event_id not in inserted]
                if rest:
                    hashes = dict(c.execute("SELECT event_id, content_hash FROM events WHERE run_id=%s AND event_id = ANY(%s)",
                                            (run_id, [e.event_id for e in rest])).fetchall())
                    seen_in_batch: set[str] = set()
                    for ev in rest:
                        h = hashes.get(ev.event_id)
                        if h == ev.content_hash:
                            dup += 1
                        else:
                            conf += 1
                            c.execute("INSERT INTO event_conflicts VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                                      (run_id, ev.event_id, h, ev.content_hash, committed_utc_ns))
                        seen_in_batch.add(ev.event_id)
                last = max(events, key=lambda e: (e.epoch, e.local_seq))
                adv = "(EXCLUDED.epoch > checkpoints.epoch OR (EXCLUDED.epoch = checkpoints.epoch AND EXCLUDED.last_local_seq > checkpoints.last_local_seq))"
                c.execute(f"""INSERT INTO checkpoints VALUES (%s,%s,%s,%s,1,%s,%s)
                             ON CONFLICT (run_id) DO UPDATE SET
                               epoch = CASE WHEN {adv} THEN EXCLUDED.epoch ELSE checkpoints.epoch END,
                               last_event_id = CASE WHEN {adv} THEN EXCLUDED.last_event_id ELSE checkpoints.last_event_id END,
                               last_local_seq = CASE WHEN {adv} THEN EXCLUDED.last_local_seq ELSE checkpoints.last_local_seq END,
                               batches_committed = checkpoints.batches_committed + 1,
                               events_committed = checkpoints.events_committed + EXCLUDED.events_committed,
                               committed_utc_ns = EXCLUDED.committed_utc_ns""",
                          (run_id, last.epoch, last.local_seq, last.event_id, ins, committed_utc_ns))
                if fp and (fp.calls in fp.fail_before_commit_on or (fp.fail_always_from is not None and fp.calls >= fp.fail_always_from)):
                    raise StoreFault(f"주입: 쓰기 도중 실패, 커밋 전(호출 {fp.calls})")
            return WriteResult(ins, dup, conf)

        res = self._wrap(f)
        if fp and fp.calls in fp.lose_ack_on:
            raise CommitAckLost(f"주입: 커밋 후 응답 유실(호출 {fp.calls})")
        return res

    def checkpoint(self, run_id: str) -> dict[str, Any] | None:
        rows = self._dicts("SELECT * FROM checkpoints WHERE run_id=%s", (run_id,))
        return rows[0] if rows else None

    def upsert_rounds(self, rounds: Iterable[dict[str, Any]]) -> None:
        rounds = list(rounds)

        def f(c):
            with c.transaction():
                for rd in rounds:
                    c.execute("""INSERT INTO subscription_rounds VALUES (%(run_id)s,%(round_id)s,%(symbol)s,%(round_no)s,%(kind)s,
                                 %(discovered_utc_ns)s,%(ack_utc_ns)s,%(removed_utc_ns)s,%(status)s,%(reason)s)
                                 ON CONFLICT (run_id, round_id) DO UPDATE SET kind=EXCLUDED.kind,
                                 discovered_utc_ns=EXCLUDED.discovered_utc_ns, ack_utc_ns=EXCLUDED.ack_utc_ns,
                                 removed_utc_ns=EXCLUDED.removed_utc_ns, status=EXCLUDED.status, reason=EXCLUDED.reason""", rd)
        self._wrap(f)

    def iter_events(self, run_id: str, *, as_of_utc_ns: int | None = None, symbol: str | None = None) -> Iterator[dict[str, Any]]:
        q = f"SELECT {','.join(EVENT_COLS)} FROM events WHERE run_id=%s"
        args: list[Any] = [run_id]
        if as_of_utc_ns is not None:
            q += " AND first_available_utc_ns <= %s"
            args.append(as_of_utc_ns)
        if symbol is not None:
            q += " AND symbol = %s"
            args.append(symbol)
        q += " ORDER BY first_available_utc_ns, epoch, local_seq"
        rows = self._wrap(lambda c: c.execute(q, args).fetchall())
        for r in rows:
            d = dict(zip(EVENT_COLS, r))
            td = d.get("trading_date")
            if td is not None and not isinstance(td, str):
                d["trading_date"] = td.isoformat()  # DATE → SQLite와 같은 'YYYY-MM-DD' 문자열
            yield d

    def count(self, table: str, run_id: str) -> int:
        assert table.isidentifier()
        return self._wrap(lambda c: c.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id=%s", (run_id,)).fetchone()[0])

    def rows(self, table: str, run_id: str, order: str = "") -> list[dict[str, Any]]:
        assert table.isidentifier()
        return self._dicts(f"SELECT * FROM {table} WHERE run_id=%s {('ORDER BY ' + order) if order else ''}", (run_id,))

    # ---------------- 공백 ----------------
    def add_gap(self, run_id: str, kind: str, **kw: Any) -> int:
        cols = ["symbol", "start_utc_ns", "end_utc_ns", "reconnected_utc_ns", "resubscribed_utc_ns", "first_valid_utc_ns",
                "first_lost_event_id", "last_lost_event_id", "lost_event_count", "market_events_missed", "recovered", "note"]
        vals = [kw.get(k) for k in cols]
        vals[cols.index("recovered")] = bool(kw.get("recovered"))

        def f(c):
            with c.transaction():
                c.execute("SELECT 1 FROM runs WHERE run_id=%s FOR UPDATE", (run_id,))
                (n,) = c.execute("SELECT COALESCE(MAX(gap_id),0)+1 FROM gaps WHERE run_id=%s", (run_id,)).fetchone()
                c.execute(f"INSERT INTO gaps (run_id, gap_id, kind, {','.join(cols)}) VALUES (%s,%s,%s,{','.join(['%s'] * len(cols))})",
                          [run_id, n, kind, *vals])
            return n
        return self._wrap(f)

    # ---------------- 순위·테마 ----------------
    def add_ranking_snapshot(self, run_id: str, *, exchange: str, market: str, observed_utc_ns: int, first_available_utc_ns: int,
                             pages: int, complete: bool, rows: list[tuple[int, str, int | None, float | None]]) -> int:
        def f(c):
            with c.transaction():
                c.execute("SELECT 1 FROM runs WHERE run_id=%s FOR UPDATE", (run_id,))
                (n,) = c.execute("SELECT COALESCE(MAX(snapshot_id),0)+1 FROM ranking_snapshots WHERE run_id=%s", (run_id,)).fetchone()
                c.execute("INSERT INTO ranking_snapshots VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NULL)",
                          (run_id, n, exchange, market, observed_utc_ns, first_available_utc_ns, pages, bool(complete)))
                if rows:
                    c.cursor().executemany("INSERT INTO ranking_rows VALUES (%s,%s,%s,%s,%s,%s)", [(run_id, n, *r) for r in rows])
            return n
        return self._wrap(f)

    def add_theme_version(self, run_id: str, theme_id: str, *, members: list[str], composition_hash: str, observed_utc_ns: int,
                          first_available_utc_ns: int, provider_member_count: int | None, query_complete: bool,
                          provider_basis_date: str | None = None) -> tuple[int, bool]:
        def f(c):
            with c.transaction():
                c.execute("SELECT 1 FROM runs WHERE run_id=%s FOR UPDATE", (run_id,))
                last = c.execute("SELECT version_no, composition_hash FROM theme_versions WHERE run_id=%s AND theme_id=%s "
                                 "ORDER BY version_no DESC LIMIT 1", (run_id, theme_id)).fetchone()
                if last and last[1] == composition_hash:
                    return last[0], False
                n = (last[0] if last else 0) + 1
                c.execute("INSERT INTO theme_versions VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                          (run_id, theme_id, n, composition_hash, observed_utc_ns, first_available_utc_ns,
                           provider_basis_date, provider_member_count, bool(query_complete)))
                ms = sorted(set(members))
                if ms:
                    c.cursor().executemany("INSERT INTO theme_members VALUES (%s,%s,%s,%s)", [(run_id, theme_id, n, s) for s in ms])
            return n, True
        return self._wrap(f)

    def theme_as_of(self, run_id: str, theme_id: str, as_of_utc_ns: int) -> dict[str, Any]:
        vers = self._wrap(lambda c: c.execute(
            "SELECT version_no, query_complete, first_available_utc_ns, provider_basis_date FROM theme_versions "
            "WHERE run_id=%s AND theme_id=%s AND first_available_utc_ns <= %s ORDER BY version_no",
            (run_id, theme_id, as_of_utc_ns)).fetchall())
        if not vers:
            return {"status": "이력 없음", "members": None, "note": "기준 시각 이전 구성 기록 없음(현재 구성으로 채우지 않음)"}

        def members(v: int) -> set[str]:
            return {r[0] for r in self._wrap(lambda c: c.execute(
                "SELECT symbol FROM theme_members WHERE run_id=%s AND theme_id=%s AND version_no=%s", (run_id, theme_id, v)).fetchall())}

        latest = vers[-1]
        cur = members(latest[0])
        out: dict[str, Any] = {"version_no": latest[0], "query_complete": bool(latest[1]), "provider_basis_date": latest[3],
                               "members": sorted(cur), "unconfirmed_members": []}
        if not latest[1]:
            prev = next((v for v in reversed(vers[:-1]) if v[1]), None)
            if prev:
                out["unconfirmed_members"] = sorted(members(prev[0]) - cur)
            out["status"] = "부분 조회"
        else:
            out["status"] = "완전 조회"
        return out

    def duplicate_ids(self, run_id: str) -> int:
        return self._wrap(lambda c: c.execute("SELECT COUNT(*) - COUNT(DISTINCT event_id) FROM events WHERE run_id=%s",
                                              (run_id,)).fetchone()[0])

    # ---------------- 시험용 ----------------
    def backend_pid(self) -> int:
        return self._wrap(lambda c: c.execute("SELECT pg_backend_pid()").fetchone()[0])
