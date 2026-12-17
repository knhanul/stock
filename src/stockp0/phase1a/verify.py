"""재독출 대조: 저장된 이벤트의 수·순서·내용 해시를 입력과 비교한다."""

from __future__ import annotations

import hashlib
from typing import Any

from .model import HASH_FIELDS, StoredEvent
from .store import SqliteStore


def _row_hash(r: dict[str, Any]) -> str:
    se = StoredEvent(**{k: r[k] for k in ("event_id", "epoch", "local_seq")}, **{k: r[k] for k in HASH_FIELDS})
    return se.compute_hash()


def verify_run(store: SqliteStore, run_id: str, *, epoch: int, expected_digest: str, expected_count: int) -> dict[str, Any]:
    """해당 epoch의 저장 이벤트를 재조회 순서(최초 이용 가능 시각, epoch, 로컬 순번)로 읽어 입력 순서 요약값과 대조."""
    d = hashlib.sha256()
    n = 0
    bad_hash = 0
    order_ok = True
    prev = None
    for r in store.iter_events(run_id):
        if r["epoch"] != epoch:
            continue
        n += 1
        if _row_hash(r) != r["content_hash"]:
            bad_hash += 1
        key = (r["epoch"], r["local_seq"])
        if prev is not None and key <= prev:
            order_ok = False
        prev = key
        d.update(f"{r['event_id']}|{r['content_hash']}\n".encode())
    got = d.hexdigest()
    if hasattr(store, "duplicate_ids"):  # (1B) PostgreSQL 등 다른 저장소
        dup = store.duplicate_ids(run_id)
    else:
        dup = store.conn.execute("SELECT COUNT(*) - COUNT(DISTINCT event_id) FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
    return {
        "epoch": epoch,
        "input_count": expected_count,
        "reread_count": n,
        "count_match": n == expected_count,
        "order_match_local_seq": order_ok,
        "content_hash_recomputed_ok": bad_hash == 0,
        "digest_match": got == expected_digest,
        "duplicate_event_ids": dup,
        "match": n == expected_count and order_ok and bad_hash == 0 and got == expected_digest and dup == 0,
        "method": "입력: 큐에 들어간 순서의 (event_id|content_hash) SHA-256. 재독출: 최초 이용 가능 시각·epoch·로컬 순번 순서로 같은 값을 계산",
    }
