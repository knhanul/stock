"""1A 저장소. 오프라인 검증은 표준 sqlite3 임시 파일, 목표 DB는 PostgreSQL(schema_postgres.sql).

두 방언이 같은 테이블·키·제약을 쓰고, 검증 규칙(출처·멱등·충돌·시점 기준 재조회)은 이 모듈의
애플리케이션 코드가 담당한다. PostgreSQL 실행은 미검증이다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any, Iterable, Iterator

from .model import ORIGIN, StoredEvent, validate_event

FORMAT_VERSION = "stock1a.v1"
ALLOWED_DIR_MARK = os.path.join("phase1a", "synthetic")


class OriginRejected(ValueError):
    """합성이 아닌 출처, 출처 미상, 혼합 입력. 쓰기 전에 거부한다."""


class StoreFault(RuntimeError):
    """시험용 주입 장애."""


class CommitAckLost(RuntimeError):
    """커밋은 끝났지만 호출자에게 응답이 가지 않은 상황(시험용)."""


_SQLITE_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, origin TEXT NOT NULL CHECK (origin = 'synthetic'), provider TEXT NOT NULL,
    scenario TEXT NOT NULL, seed INTEGER, format_version TEXT NOT NULL, config_json TEXT NOT NULL,
    started_utc_ns INTEGER NOT NULL, ended_utc_ns INTEGER,
    status TEXT NOT NULL CHECK (status IN ('running','completed','incomplete','failed')), status_reason TEXT);
CREATE TABLE IF NOT EXISTS run_epochs (
    run_id TEXT NOT NULL REFERENCES runs(run_id), epoch INTEGER NOT NULL CHECK (epoch >= 1),
    started_utc_ns INTEGER NOT NULL, ended_utc_ns INTEGER, end_reason TEXT, PRIMARY KEY (run_id, epoch));
CREATE TABLE IF NOT EXISTS subscription_rounds (
    run_id TEXT NOT NULL REFERENCES runs(run_id), round_id TEXT NOT NULL, symbol TEXT NOT NULL,
    round_no INTEGER NOT NULL CHECK (round_no >= 1), kind TEXT NOT NULL CHECK (kind IN ('new','existing','reentry')),
    discovered_utc_ns INTEGER NOT NULL, ack_utc_ns INTEGER, removed_utc_ns INTEGER, status TEXT NOT NULL, reason TEXT,
    PRIMARY KEY (run_id, round_id), UNIQUE (run_id, symbol, round_no));
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL REFERENCES runs(run_id), event_id TEXT NOT NULL, epoch INTEGER NOT NULL,
    local_seq INTEGER NOT NULL CHECK (local_seq >= 1), origin TEXT NOT NULL CHECK (origin = 'synthetic'),
    provider TEXT NOT NULL, exchange TEXT NOT NULL, market TEXT NOT NULL, session TEXT, trading_date TEXT NOT NULL,
    symbol TEXT NOT NULL, event_type TEXT NOT NULL CHECK (event_type IN ('trade','quote')),
    source_time_raw TEXT, source_time_precision TEXT NOT NULL, source_utc_ns INTEGER,
    recv_utc_ns INTEGER NOT NULL, first_available_utc_ns INTEGER NOT NULL, price INTEGER, qty INTEGER,
    provider_seq TEXT, round_id TEXT, flags TEXT NOT NULL DEFAULT '', payload_version TEXT NOT NULL,
    content_hash TEXT NOT NULL CHECK (length(content_hash) = 64),
    PRIMARY KEY (run_id, event_id), UNIQUE (run_id, epoch, local_seq),
    FOREIGN KEY (run_id, epoch) REFERENCES run_epochs(run_id, epoch),
    FOREIGN KEY (run_id, round_id) REFERENCES subscription_rounds(run_id, round_id));
CREATE INDEX IF NOT EXISTS events_asof_idx ON events (run_id, first_available_utc_ns, epoch, local_seq);
CREATE INDEX IF NOT EXISTS events_symbol_idx ON events (run_id, symbol, event_type, first_available_utc_ns);
CREATE TABLE IF NOT EXISTS event_conflicts (
    run_id TEXT NOT NULL REFERENCES runs(run_id), event_id TEXT NOT NULL, existing_hash TEXT NOT NULL,
    incoming_hash TEXT NOT NULL, detected_utc_ns INTEGER NOT NULL, PRIMARY KEY (run_id, event_id, incoming_hash));
CREATE TABLE IF NOT EXISTS gaps (
    run_id TEXT NOT NULL REFERENCES runs(run_id), gap_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('connection','unsubscribed','storage','queue_overflow','shutdown','abnormal_end')),
    symbol TEXT, start_utc_ns INTEGER, end_utc_ns INTEGER, reconnected_utc_ns INTEGER, resubscribed_utc_ns INTEGER,
    first_valid_utc_ns INTEGER, first_lost_event_id TEXT, last_lost_event_id TEXT, lost_event_count INTEGER,
    market_events_missed INTEGER, recovered INTEGER NOT NULL DEFAULT 0, note TEXT, PRIMARY KEY (run_id, gap_id));
CREATE TABLE IF NOT EXISTS ranking_snapshots (
    run_id TEXT NOT NULL REFERENCES runs(run_id), snapshot_id INTEGER NOT NULL, exchange TEXT NOT NULL,
    market TEXT NOT NULL, observed_utc_ns INTEGER NOT NULL, first_available_utc_ns INTEGER NOT NULL,
    pages INTEGER NOT NULL, complete INTEGER NOT NULL, source_basis_utc_ns INTEGER, PRIMARY KEY (run_id, snapshot_id));
CREATE TABLE IF NOT EXISTS ranking_rows (
    run_id TEXT NOT NULL, snapshot_id INTEGER NOT NULL, rank INTEGER NOT NULL, symbol TEXT NOT NULL,
    trade_value INTEGER, change_rate REAL, PRIMARY KEY (run_id, snapshot_id, rank),
    FOREIGN KEY (run_id, snapshot_id) REFERENCES ranking_snapshots(run_id, snapshot_id));
CREATE TABLE IF NOT EXISTS theme_versions (
    run_id TEXT NOT NULL REFERENCES runs(run_id), theme_id TEXT NOT NULL, version_no INTEGER NOT NULL,
    composition_hash TEXT NOT NULL, observed_utc_ns INTEGER NOT NULL, first_available_utc_ns INTEGER NOT NULL,
    provider_basis_date TEXT, provider_member_count INTEGER, query_complete INTEGER NOT NULL,
    PRIMARY KEY (run_id, theme_id, version_no));
CREATE INDEX IF NOT EXISTS theme_versions_asof_idx ON theme_versions (run_id, theme_id, first_available_utc_ns);
CREATE TABLE IF NOT EXISTS theme_members (
    run_id TEXT NOT NULL, theme_id TEXT NOT NULL, version_no INTEGER NOT NULL, symbol TEXT NOT NULL,
    PRIMARY KEY (run_id, theme_id, version_no, symbol),
    FOREIGN KEY (run_id, theme_id, version_no) REFERENCES theme_versions(run_id, theme_id, version_no));
CREATE TABLE IF NOT EXISTS checkpoints (
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id), epoch INTEGER NOT NULL, last_local_seq INTEGER NOT NULL,
    last_event_id TEXT NOT NULL, batches_committed INTEGER NOT NULL, events_committed INTEGER NOT NULL,
    committed_utc_ns INTEGER NOT NULL);
"""

EVENT_COLS = ("run_id", "event_id", "epoch", "local_seq", "origin", "provider", "exchange", "market", "session",
              "trading_date", "symbol", "event_type", "source_time_raw", "source_time_precision", "source_utc_ns",
              "recv_utc_ns", "first_available_utc_ns", "price", "qty", "provider_seq", "round_id", "flags",
              "payload_version", "content_hash")


def check_db_path(path: str) -> str:
    """1A 저장 경로는 .../phase1a/synthetic/ 아래로만 허용한다."""
    ap = os.path.abspath(path)
    if ALLOWED_DIR_MARK not in os.path.dirname(ap):
        raise OriginRejected(f"1A 저장 경로는 '{ALLOWED_DIR_MARK}' 아래여야 함")
    return ap


@dataclass
class WriteResult:
    inserted: int
    duplicates: int
    conflicts: int


class FaultPlan:
    """시험용 장애 주입: n번째 쓰기 호출에서 커밋 전 실패 / 커밋 후 응답 유실 / 느린 쓰기."""

    def __init__(self, *, fail_before_commit_on: set[int] | None = None, lose_ack_on: set[int] | None = None,
                 slow_s: float = 0.0, fail_always_from: int | None = None) -> None:
        self.fail_before_commit_on = fail_before_commit_on or set()
        self.lose_ack_on = lose_ack_on or set()
        self.slow_s = slow_s
        self.fail_always_from = fail_always_from
        self.calls = 0


class SqliteStore:
    dialect = "sqlite"

    def __init__(self, path: str, *, faults: FaultPlan | None = None) -> None:
        self.path = check_db_path(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.executescript(_SQLITE_SCHEMA)
        self.faults = faults

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ---------------- 실행 ----------------
    def create_run(self, run_id: str, *, origin: str, provider: str, scenario: str, seed: int | None,
                   config: dict[str, Any], started_utc_ns: int) -> None:
        if origin != ORIGIN:
            raise OriginRejected(f"1A는 합성 출처만 저장: {origin!r}")
        with self._lock:
            self.conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,NULL,'running',NULL)",
                              (run_id, origin, provider, scenario, seed, FORMAT_VERSION,
                               json.dumps(config, ensure_ascii=False, sort_keys=True), started_utc_ns))

    def run_origin(self, run_id: str) -> str | None:
        r = self.conn.execute("SELECT origin FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return r[0] if r else None

    def start_epoch(self, run_id: str, started_utc_ns: int) -> int:
        with self._lock:
            (mx,) = self.conn.execute("SELECT COALESCE(MAX(epoch),0) FROM run_epochs WHERE run_id=?", (run_id,)).fetchone()
            ep = mx + 1
            self.conn.execute("INSERT INTO run_epochs VALUES (?,?,?,NULL,NULL)", (run_id, ep, started_utc_ns))
            if ep > 1:
                self.conn.execute("UPDATE runs SET status='running' WHERE run_id=?", (run_id,))
            return ep

    def end_epoch(self, run_id: str, epoch: int, ended_utc_ns: int, reason: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE run_epochs SET ended_utc_ns=?, end_reason=? WHERE run_id=? AND epoch=?",
                              (ended_utc_ns, reason, run_id, epoch))

    def finish_run(self, run_id: str, status: str, reason: str | None, ended_utc_ns: int) -> None:
        with self._lock:
            self.conn.execute("UPDATE runs SET status=?, status_reason=?, ended_utc_ns=? WHERE run_id=?",
                              (status, reason, ended_utc_ns, run_id))

    def run_row(self, run_id: str) -> dict[str, Any]:
        cur = self.conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,))
        cols = [d[0] for d in cur.description]
        r = cur.fetchone()
        return dict(zip(cols, r)) if r else {}

    # ---------------- 이벤트 ----------------
    def write_batch(self, run_id: str, events: list[StoredEvent], rounds: Iterable[dict[str, Any]] = (),
                    *, committed_utc_ns: int) -> WriteResult:
        """이벤트 묶음 + 관련 회차 + 마지막 저장 위치를 한 트랜잭션으로 확정한다."""
        if not events:
            return WriteResult(0, 0, 0)
        origin = self.run_origin(run_id)
        if origin != ORIGIN:
            raise OriginRejected("실행 출처가 합성이 아님 또는 미등록 실행")
        for ev in events:  # 하나라도 잘못되면 묶음 전체를 쓰기 전에 거부(혼합 입력 차단)
            validate_event(ev, run_id)
        f = self.faults
        if f:
            f.calls += 1
            if f.slow_s:
                import time

                time.sleep(f.slow_s)
        ins = dup = conf = 0
        with self._lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            try:
                for rd in rounds:
                    c.execute("""INSERT INTO subscription_rounds VALUES (:run_id,:round_id,:symbol,:round_no,:kind,
                                 :discovered_utc_ns,:ack_utc_ns,:removed_utc_ns,:status,:reason)
                                 ON CONFLICT(run_id, round_id) DO UPDATE SET ack_utc_ns=COALESCE(excluded.ack_utc_ns, ack_utc_ns),
                                 removed_utc_ns=COALESCE(excluded.removed_utc_ns, removed_utc_ns), status=excluded.status,
                                 reason=COALESCE(excluded.reason, reason)""", rd)
                for ev in events:
                    row = ev.row(run_id)
                    cur = c.execute(f"INSERT OR IGNORE INTO events ({','.join(EVENT_COLS)}) VALUES ({','.join('?' * len(EVENT_COLS))})",
                                    [row[k] for k in EVENT_COLS])
                    if cur.rowcount == 1:
                        ins += 1
                        continue
                    (h,) = c.execute("SELECT content_hash FROM events WHERE run_id=? AND event_id=?", (run_id, ev.event_id)).fetchone()
                    if h == ev.content_hash:
                        dup += 1  # 재시도: 같은 ID·같은 내용 → 한 건만 반영
                    else:
                        conf += 1
                        c.execute("INSERT OR IGNORE INTO event_conflicts VALUES (?,?,?,?,?)",
                                  (run_id, ev.event_id, h, ev.content_hash, committed_utc_ns))
                last = max(events, key=lambda e: (e.epoch, e.local_seq))
                c.execute("""INSERT INTO checkpoints VALUES (?,?,?,?,1,?,?)
                             ON CONFLICT(run_id) DO UPDATE SET
                               epoch = CASE WHEN excluded.epoch > epoch OR (excluded.epoch = epoch AND excluded.last_local_seq > last_local_seq)
                                            THEN excluded.epoch ELSE epoch END,
                               last_event_id = CASE WHEN excluded.epoch > epoch OR (excluded.epoch = epoch AND excluded.last_local_seq > last_local_seq)
                                            THEN excluded.last_event_id ELSE last_event_id END,
                               last_local_seq = CASE WHEN excluded.epoch > epoch OR (excluded.epoch = epoch AND excluded.last_local_seq > last_local_seq)
                                            THEN excluded.last_local_seq ELSE last_local_seq END,
                               batches_committed = batches_committed + 1,
                               events_committed = events_committed + excluded.events_committed,
                               committed_utc_ns = excluded.committed_utc_ns""",
                          (run_id, last.epoch, last.local_seq, last.event_id, ins, committed_utc_ns))
                if f and (f.calls in f.fail_before_commit_on or (f.fail_always_from is not None and f.calls >= f.fail_always_from)):
                    raise StoreFault(f"주입: 쓰기 도중 실패, 커밋 전(호출 {f.calls})")
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        if f and f.calls in f.lose_ack_on:
            raise CommitAckLost(f"주입: 커밋 후 응답 유실(호출 {f.calls})")
        return WriteResult(ins, dup, conf)

    def checkpoint(self, run_id: str) -> dict[str, Any] | None:
        cur = self.conn.execute("SELECT * FROM checkpoints WHERE run_id=?", (run_id,))
        cols = [d[0] for d in cur.description]
        r = cur.fetchone()
        return dict(zip(cols, r)) if r else None

    def upsert_rounds(self, rounds: Iterable[dict[str, Any]]) -> None:
        with self._lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            for rd in rounds:
                c.execute("""INSERT INTO subscription_rounds VALUES (:run_id,:round_id,:symbol,:round_no,:kind,
                             :discovered_utc_ns,:ack_utc_ns,:removed_utc_ns,:status,:reason)
                             ON CONFLICT(run_id, round_id) DO UPDATE SET kind=excluded.kind,
                             discovered_utc_ns=excluded.discovered_utc_ns, ack_utc_ns=excluded.ack_utc_ns,
                             removed_utc_ns=excluded.removed_utc_ns, status=excluded.status, reason=excluded.reason""", rd)
            c.execute("COMMIT")

    def iter_events(self, run_id: str, *, as_of_utc_ns: int | None = None, symbol: str | None = None) -> Iterator[dict[str, Any]]:
        """시점 기준 재조회: first_available ≤ 기준 시각만, 동률은 epoch·로컬 순번으로 정렬."""
        q = f"SELECT {','.join(EVENT_COLS)} FROM events WHERE run_id=?"
        args: list[Any] = [run_id]
        if as_of_utc_ns is not None:
            q += " AND first_available_utc_ns <= ?"
            args.append(as_of_utc_ns)
        if symbol is not None:
            q += " AND symbol = ?"
            args.append(symbol)
        q += " ORDER BY first_available_utc_ns, epoch, local_seq"
        for r in self.conn.execute(q, args):
            yield dict(zip(EVENT_COLS, r))

    def count(self, table: str, run_id: str) -> int:
        assert table.isidentifier()
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id=?", (run_id,)).fetchone()[0]

    def rows(self, table: str, run_id: str, order: str = "") -> list[dict[str, Any]]:
        assert table.isidentifier()
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE run_id=? {('ORDER BY ' + order) if order else ''}", (run_id,))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---------------- 공백 ----------------
    def add_gap(self, run_id: str, kind: str, **kw: Any) -> int:
        with self._lock:
            (n,) = self.conn.execute("SELECT COALESCE(MAX(gap_id),0)+1 FROM gaps WHERE run_id=?", (run_id,)).fetchone()
            cols = ["symbol", "start_utc_ns", "end_utc_ns", "reconnected_utc_ns", "resubscribed_utc_ns", "first_valid_utc_ns",
                    "first_lost_event_id", "last_lost_event_id", "lost_event_count", "market_events_missed", "recovered", "note"]
            vals = [kw.get(k) for k in cols]
            vals[cols.index("recovered")] = 1 if kw.get("recovered") else 0
            self.conn.execute(f"INSERT INTO gaps (run_id, gap_id, kind, {','.join(cols)}) VALUES (?,?,?,{','.join('?' * len(cols))})",
                              [run_id, n, kind, *vals])
            return n

    # ---------------- 순위·테마 ----------------
    def add_ranking_snapshot(self, run_id: str, *, exchange: str, market: str, observed_utc_ns: int, first_available_utc_ns: int,
                             pages: int, complete: bool, rows: list[tuple[int, str, int | None, float | None]]) -> int:
        with self._lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            (n,) = c.execute("SELECT COALESCE(MAX(snapshot_id),0)+1 FROM ranking_snapshots WHERE run_id=?", (run_id,)).fetchone()
            c.execute("INSERT INTO ranking_snapshots VALUES (?,?,?,?,?,?,?,?,NULL)",
                      (run_id, n, exchange, market, observed_utc_ns, first_available_utc_ns, pages, int(complete)))
            c.executemany("INSERT INTO ranking_rows VALUES (?,?,?,?,?,?)", [(run_id, n, *r) for r in rows])
            c.execute("COMMIT")
            return n

    def add_theme_version(self, run_id: str, theme_id: str, *, members: list[str], composition_hash: str, observed_utc_ns: int,
                          first_available_utc_ns: int, provider_member_count: int | None, query_complete: bool,
                          provider_basis_date: str | None = None) -> tuple[int, bool]:
        """구성 내용이 직전 버전과 같으면 새 버전을 만들지 않는다. (버전 번호, 새로 만들었는지)"""
        with self._lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            last = c.execute("SELECT version_no, composition_hash FROM theme_versions WHERE run_id=? AND theme_id=? "
                             "ORDER BY version_no DESC LIMIT 1", (run_id, theme_id)).fetchone()
            if last and last[1] == composition_hash:
                c.execute("COMMIT")
                return last[0], False
            n = (last[0] if last else 0) + 1
            c.execute("INSERT INTO theme_versions VALUES (?,?,?,?,?,?,?,?,?)",
                      (run_id, theme_id, n, composition_hash, observed_utc_ns, first_available_utc_ns,
                       provider_basis_date, provider_member_count, int(query_complete)))
            c.executemany("INSERT INTO theme_members VALUES (?,?,?,?)", [(run_id, theme_id, n, s) for s in sorted(set(members))])
            c.execute("COMMIT")
            return n, True

    def theme_as_of(self, run_id: str, theme_id: str, as_of_utc_ns: int) -> dict[str, Any]:
        """기준 시각에 알 수 있었던 구성. 부분 조회 버전은 빠진 종목을 탈퇴로 보지 않는다. 이력 이전은 채우지 않는다."""
        vers = self.conn.execute("SELECT version_no, query_complete, first_available_utc_ns, provider_basis_date FROM theme_versions "
                                 "WHERE run_id=? AND theme_id=? AND first_available_utc_ns <= ? ORDER BY version_no",
                                 (run_id, theme_id, as_of_utc_ns)).fetchall()
        if not vers:
            return {"status": "이력 없음", "members": None, "note": "기준 시각 이전 구성 기록 없음(현재 구성으로 채우지 않음)"}

        def members(v: int) -> set[str]:
            return {r[0] for r in self.conn.execute("SELECT symbol FROM theme_members WHERE run_id=? AND theme_id=? AND version_no=?",
                                                    (run_id, theme_id, v))}

        latest = vers[-1]
        cur = members(latest[0])
        out: dict[str, Any] = {"version_no": latest[0], "query_complete": bool(latest[1]), "provider_basis_date": latest[3],
                               "members": sorted(cur), "unconfirmed_members": []}
        if not latest[1]:
            prev_complete = next((v for v in reversed(vers[:-1]) if v[1]), None)
            if prev_complete:
                out["unconfirmed_members"] = sorted(members(prev_complete[0]) - cur)  # 탈퇴 아님: 이번 조회에서 확인 못 함
            out["status"] = "부분 조회"
        else:
            out["status"] = "완전 조회"
        return out
