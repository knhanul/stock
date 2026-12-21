"""자동 수집 상태 표(운영 DB ac_*, 마이그레이션 008)와 meta 요약. 시세 값은 두지 않는다."""

from __future__ import annotations

import json
import time
from typing import Any

from ..backfill import store as S
from . import rules as R

META_PAUSED = "ac.paused"           # 전체 일시정지 {"paused": bool, "at": ts, "reason": str}
META_CALENDAR = "ac.calendar"       # 워커가 NAS md_market_calendar 에서 최근 구간만 옮긴 요약
META_GAPS = "ac.gaps"               # 워커가 남긴 누락 요약(연결별 최근 누락 목록·상태별 건수)
META_TICK = "ac.tick.last"          # 마지막 공통 실행 신호
TICK_LOCK = "md-auto-tick"
TICK_STALE_S = 300


def has_tables(db: Any) -> bool:
    try:
        db.scalar("SELECT COUNT(*) FROM ac_link WHERE 1=0")
        return True
    except Exception:  # noqa: BLE001
        return False


def overrides(db: Any) -> dict[tuple[str, str], dict[str, Any]]:
    out = {}
    for r in db.query("SELECT series_id, provider_id, override_json FROM ac_schedule"):
        try:
            out[(r["series_id"], r["provider_id"])] = json.loads(r["override_json"] or "{}")
        except ValueError:
            out[(r["series_id"], r["provider_id"])] = {}
    return out


def config(db: Any, sid: str, pid: str, ov: dict[tuple[str, str], dict[str, Any]] | None = None) -> dict[str, Any]:
    o = (ov if ov is not None else overrides(db)).get((sid, pid))
    c = R.merge(R.defaults(sid, pid), o)
    c["customized"] = sorted(k for k in (o or {}) if k in R.EDITABLE)
    return c


def set_override(db: Any, sid: str, pid: str, change: dict[str, Any], by: str | None, now: int | None = None) -> dict[str, Any]:
    now = int(now or time.time())
    ch = R.validate(change)
    cur = overrides(db).get((sid, pid)) or {}
    base = R.defaults(sid, pid)
    new = {**cur, **ch}
    new = {k: v for k, v in new.items() if base.get(k) != v}     # 기본값과 같은 항목은 저장하지 않음
    if new:
        db.upsert("ac_schedule", ["series_id", "provider_id", "override_json", "updated_at", "updated_by"], ["series_id", "provider_id"],
                  [(sid, pid, json.dumps(new, ensure_ascii=False), now, "admin" if by else None)])
    else:
        db.execute("DELETE FROM ac_schedule WHERE series_id=? AND provider_id=?", (sid, pid))
    return new


def restore_default(db: Any, sid: str, pid: str) -> int:
    return db.execute("DELETE FROM ac_schedule WHERE series_id=? AND provider_id=?", (sid, pid))


def links(db: Any) -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["series_id"], r["provider_id"]): r for r in db.query("SELECT * FROM ac_link")}


def link(db: Any, sid: str, pid: str) -> dict[str, Any]:
    return db.one("SELECT * FROM ac_link WHERE series_id=? AND provider_id=?", (sid, pid)) or {"series_id": sid, "provider_id": pid, "consec_fail": 0}


def save_link(db: Any, sid: str, pid: str, **kv: Any) -> None:
    kv["updated_at"] = int(kv.get("updated_at") or time.time())
    cur = db.one("SELECT series_id FROM ac_link WHERE series_id=? AND provider_id=?", (sid, pid))
    if cur:
        cols = list(kv)
        db.execute(f"UPDATE ac_link SET {', '.join(c + '=?' for c in cols)} WHERE series_id=? AND provider_id=?", (*[kv[c] for c in cols], sid, pid))
    else:
        cols = ["series_id", "provider_id", *kv]
        db.execute(f"INSERT INTO ac_link ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", (sid, pid, *kv.values()))


def paused(db: Any) -> dict[str, Any]:
    return S.load_meta(db, META_PAUSED) or {"paused": False}


def set_paused(db: Any, flag: bool, reason: str = "", now: int | None = None) -> dict[str, Any]:
    v = {"paused": bool(flag), "at": int(now or time.time()), "reason": reason[:200]}
    S.save_meta(db, META_PAUSED, v)
    return v


def calendar_cache(db: Any) -> dict[str, Any]:
    return (S.load_meta(db, META_CALENDAR) or {}).get("markets") or {}


def gaps_cache(db: Any) -> dict[str, Any]:
    return S.load_meta(db, META_GAPS) or {"links": {}}


def add_run(db: Any, at: int, trigger: str) -> int:
    db.execute("INSERT INTO ac_run (at, trigger_by) VALUES (?,?)", (at, trigger[:40]))
    return int(db.scalar("SELECT MAX(id) FROM ac_run WHERE at=?", (at,)) or 0)


def finish_run(db: Any, rid: int, *, due: int, enqueued: int, skipped: int, note: dict[str, Any], now: int | None = None) -> None:
    db.execute("UPDATE ac_run SET finished_at=?, due=?, enqueued=?, skipped=?, note=? WHERE id=?",
               (int(now or time.time()), due, enqueued, skipped, json.dumps(note, ensure_ascii=False, default=str)[:2000], rid))


def prune_runs(db: Any, keep_days: int, now: int | None = None) -> int:
    """ac_run(이 단계가 만든 실행 기록 표)만 보관 일수 뒤 정리. 시세·기존 표는 건드리지 않는다."""
    cut = int(now or time.time()) - max(7, int(keep_days)) * 86400
    return db.execute("DELETE FROM ac_run WHERE at < ?", (cut,))


def runs(db: Any, limit: int = 20) -> list[dict[str, Any]]:
    out = db.query("SELECT * FROM ac_run ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 200)),))
    for r in out:
        try:
            r["note"] = json.loads(r["note"]) if r.get("note") else None
        except ValueError:
            pass
    return out


def gap_notes(db: Any, pending_only: bool = False) -> list[dict[str, Any]]:
    q = "SELECT * FROM ac_gap_note"
    if pending_only:
        q += " WHERE applied_at IS NULL"
    return db.query(q + " ORDER BY id")


def add_gap_note(db: Any, sid: str, pid: str, gap_from: str, gap_kind: str, action: str, reason: str | None, now: int | None = None) -> None:
    if action not in ("ignore", "unignore", "reset"):
        raise ValueError("action 은 ignore·unignore·reset")
    if action == "ignore" and not (reason or "").strip():
        raise ValueError("무시 사유를 적어 주세요")
    db.execute("INSERT INTO ac_gap_note (series_id, provider_id, gap_from, gap_kind, action, reason, created_at) VALUES (?,?,?,?,?,?,?)",
               (sid, pid, gap_from[:10], gap_kind[:24], action, (reason or "")[:300] or None, int(now or time.time())))


def ignored(db: Any) -> set[tuple[str, str, str, str]]:
    """가장 최근 요청이 ignore 인 누락(웹 표시·계획에서 제외)."""
    last: dict[tuple[str, str, str, str], str] = {}
    for r in gap_notes(db):
        if r["action"] == "reset":
            continue
        last[(r["series_id"], r["provider_id"], r["gap_from"], r["gap_kind"])] = r["action"]
    return {k for k, v in last.items() if v == "ignore"}


def cred_rev(db: Any, pid: str) -> int | None:
    """인증정보 개정 번호(화면 등록·삭제 때 증가) — 바뀌면 '인증 만료' 보류를 풀어 다시 시도한다."""
    try:
        v = db.scalar("SELECT revision FROM provider_state WHERE provider=?", (pid,))
        return None if v is None else int(v)
    except Exception:  # noqa: BLE001
        return None
