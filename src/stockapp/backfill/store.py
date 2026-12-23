"""과거 데이터 수집 작업 상태(OVH 운영 DB bf_* 표, 마이그레이션 007). 작은 메타데이터만 — 시세 값은 두지 않는다.

작업(job) 1건 = 관리자 요청 1번. 작업 안의 task 1건 = 공급처 연결(표준 지표 × 공급처) 1개의 수집.
task.cursor_from = 'NAS 저장·검증까지 끝난 가장 이른 날'(최근 → 과거로 진행). 웹·워커가 다시 시작해도 여기서 이어받는다.
같은 연결에 진행 중(대기·진행·일시정지·NAS 대기) task 가 있으면 새 task 를 만들지 않는다(중복 작업 방지).
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from typing import Any

JOB_STATES = {"queued": "대기", "running": "진행 중", "paused": "일시정지", "stopped": "중지", "done": "완료", "partial": "부분 완료", "failed": "오류"}
TASK_STATES = {"queued": "수집 대기", "running": "수집 진행 중", "paused": "일시정지", "waiting_nas": "NAS 연결 대기(재연결 후 이어받기)",
               "stopped": "중지", "done": "수집 완료", "partial": "부분 완료", "failed": "오류", "skipped": "건너뜀(이용 제한·지원 안 함)"}
ACTIVE = ("queued", "running", "paused", "waiting_nas")
FINAL = ("stopped", "done", "partial", "failed", "skipped")
LOCK_NAME = "md-backfill-worker"
LOCK_STALE_S = 180


class Conflict(Exception):
    """같은 연결에 진행 중 작업이 있음·다른 워커가 실행 중."""


def has_tables(db: Any) -> bool:
    try:
        db.scalar("SELECT COUNT(*) FROM bf_task WHERE id < 0")
        return True
    except Exception:  # noqa: BLE001
        return False


def active_links(db: Any) -> dict[tuple[str, str], dict[str, Any]]:
    ph = ",".join("?" * len(ACTIVE))
    return {(r["series_id"], r["provider_id"]): r for r in db.query(f"SELECT id, job_id, series_id, provider_id, state FROM bf_task WHERE state IN ({ph})",
                                                                     ACTIVE)}


def create_job(db: Any, *, kind: str, mode: str, label: str, params: dict[str, Any], tasks: list[dict[str, Any]], by: str | None,
               now: int | None = None) -> dict[str, Any]:
    """작업과 task 를 한 트랜잭션으로 만든다. 같은 연결의 진행 중 task 가 있으면 그 연결은 빼고 알린다(중복 방지)."""
    now = int(now or time.time())
    jid = time.strftime("bf%y%m%d-%H%M%S", time.localtime(now)) + "-" + uuid.uuid4().hex[:6]
    skipped = []
    made = 0
    with db.tx():
        act = active_links(db)
        db.execute("INSERT INTO bf_job (id, kind, mode, label, params_json, state, created_at, created_by, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                   (jid, kind, mode, label[:200], json.dumps(params, ensure_ascii=False)[:20000], "queued", now, "admin" if by else None, now))
        for t in tasks:
            k = (t["series_id"], t["provider_id"])
            if k in act:
                skipped.append({"series_id": k[0], "provider_id": k[1], "reason": f"진행 중 작업 {act[k]['job_id']} 있음(중복 실행 방지)"})
                continue
            db.execute("INSERT INTO bf_task (job_id, series_id, provider_id, code, store_kind, frequency, mode, target_from, target_to, priority, state, "
                       "segments_est, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (jid, t["series_id"], t["provider_id"], t.get("code"), t["store_kind"], t["frequency"], mode, t["target_from"], t["target_to"],
                        int(t.get("priority") or 3), "queued", int((t.get("estimate") or {}).get("segments") or 0), now, now))
            act[k] = {"job_id": jid}
            made += 1
        if not made:
            db.execute("UPDATE bf_job SET state='stopped', finished_at=?, note=? WHERE id=?", (now, "만들 task 없음(모두 중복·대상 아님)", jid))
    return {"job_id": jid, "tasks": made, "skipped": skipped}


def job(db: Any, jid: str) -> dict[str, Any] | None:
    return db.one("SELECT * FROM bf_job WHERE id=?", (jid,))


def jobs(db: Any, limit: int = 30) -> list[dict[str, Any]]:
    out = []
    for j in db.query("SELECT * FROM bf_job ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit), 200)),)):
        c = {r["state"]: int(r["n"]) for r in db.query("SELECT state, COUNT(*) AS n FROM bf_task WHERE job_id=? GROUP BY state", (j["id"],))}
        j["task_counts"] = c
        j["state_label"] = JOB_STATES.get(j["state"], j["state"])
        out.append(j)
    return out


def tasks(db: Any, *, job_id: str | None = None, series_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    q, a = "SELECT * FROM bf_task", []
    w = []
    if job_id:
        w.append("job_id=?")
        a.append(job_id)
    if series_id:
        w.append("series_id=?")
        a.append(series_id)
    if w:
        q += " WHERE " + " AND ".join(w)
    rows = db.query(q + " ORDER BY id DESC LIMIT ?", (*a, max(1, min(int(limit), 2000))))
    for r in rows:
        r["state_label"] = TASK_STATES.get(r["state"], r["state"])
    return rows


def latest_by_link(db: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """연결별 가장 최근 task(화면 목록의 상태·진행률·최근 수집일)."""
    rows = db.query("SELECT t.* FROM bf_task t JOIN (SELECT series_id, provider_id, MAX(id) AS m FROM bf_task GROUP BY series_id, provider_id) x ON t.id=x.m")
    out = {}
    for r in rows:
        r["state_label"] = TASK_STATES.get(r["state"], r["state"])
        out[(r["series_id"], r["provider_id"])] = r
    return out


def last_ok_by_link(db: Any) -> dict[tuple[str, str], int]:
    return {(r["series_id"], r["provider_id"]): int(r["m"]) for r in db.query(
        "SELECT series_id, provider_id, MAX(last_ok_at) AS m FROM bf_task WHERE last_ok_at IS NOT NULL GROUP BY series_id, provider_id")}


def events(db: Any, task_id: int, limit: int = 200) -> list[dict[str, Any]]:
    return db.query("SELECT * FROM bf_event WHERE task_id=? ORDER BY id DESC LIMIT ?", (int(task_id), max(1, min(int(limit), 1000))))


def link_events(db: Any, series_id: str, provider_id: str, limit: int = 100, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    q = ("SELECT e.* FROM bf_event e JOIN bf_task t ON e.task_id=t.id WHERE t.series_id=? AND t.provider_id=?")
    a: list[Any] = [series_id, provider_id]
    if kinds:
        q += f" AND e.kind IN ({','.join('?' * len(kinds))})"
        a += list(kinds)
    return db.query(q + " ORDER BY e.id DESC LIMIT ?", (*a, max(1, min(int(limit), 500))))


def add_event(db: Any, task: dict[str, Any], kind: str, *, seg: tuple[str, str] | None = None, n: int | None = None, detail: Any = None,
              now: int | None = None) -> None:
    d = detail if isinstance(detail, str) or detail is None else json.dumps(detail, ensure_ascii=False, default=str)
    db.execute("INSERT INTO bf_event (task_id, job_id, at, kind, seg_from, seg_to, n, detail) VALUES (?,?,?,?,?,?,?,?)",
               (int(task["id"]), task["job_id"], int(now or time.time()), kind, seg[0] if seg else None, seg[1] if seg else None, n,
                (d or "")[:2000] or None))


def update_task(db: Any, tid: int, **kv: Any) -> None:
    kv["updated_at"] = int(kv.get("updated_at") or time.time())
    cols = list(kv)
    db.execute(f"UPDATE bf_task SET {', '.join(c + '=?' for c in cols)} WHERE id=?", (*[kv[c] for c in cols], int(tid)))


def bump_task(db: Any, tid: int, **inc: int) -> None:
    cols = list(inc)
    db.execute(f"UPDATE bf_task SET {', '.join(f'{c}={c}+?' for c in cols)}, updated_at=? WHERE id=?", (*[int(inc[c]) for c in cols], int(time.time()), int(tid)))


def get_task(db: Any, tid: int) -> dict[str, Any] | None:
    return db.one("SELECT * FROM bf_task WHERE id=?", (int(tid),))


def set_job_state(db: Any, jid: str, state: str, *, note: str | None = None) -> None:
    now = int(time.time())
    db.execute("UPDATE bf_job SET state=?, updated_at=?, finished_at=?, note=COALESCE(?, note) WHERE id=?",
               (state, now, now if state in ("stopped", "done", "partial", "failed") else None, note, jid))


def refresh_job(db: Any, jid: str) -> str:
    """task 상태로 작업 상태를 다시 계산(일시정지·중지는 관리자가 정한 값 유지)."""
    j = job(db, jid)
    if not j:
        return "missing"
    if j["state"] in ("paused", "stopped"):
        return j["state"]
    c = {r["state"]: int(r["n"]) for r in db.query("SELECT state, COUNT(*) AS n FROM bf_task WHERE job_id=? GROUP BY state", (jid,))}
    if any(c.get(s) for s in ("queued", "running", "waiting_nas", "paused")):
        st = "running" if c.get("running") or c.get("waiting_nas") or any(c.get(s) for s in ("done", "partial", "failed")) else "queued"
    elif c.get("failed"):
        st = "failed" if not (c.get("done") or c.get("partial")) else "partial"
    elif c.get("partial") or c.get("skipped") or c.get("stopped"):
        st = "partial" if (c.get("done") or c.get("partial")) else "stopped"
    else:
        st = "done"
    if st != j["state"]:
        set_job_state(db, jid, st)
    return st


# ------------------------------------------------------------------ 관리자 제어(일시정지·이어받기·중지·실패 재시도)
def pause(db: Any, jid: str) -> int:
    with db.tx():
        db.execute("UPDATE bf_job SET state='paused', updated_at=? WHERE id=? AND state IN ('queued','running')", (int(time.time()), jid))
        return db.execute("UPDATE bf_task SET state='paused', updated_at=? WHERE job_id=? AND state IN ('queued','waiting_nas')", (int(time.time()), jid))


def resume(db: Any, jid: str) -> int:
    with db.tx():
        db.execute("UPDATE bf_job SET state='queued', updated_at=? WHERE id=? AND state='paused'", (int(time.time()), jid))
        return db.execute("UPDATE bf_task SET state='queued', updated_at=? WHERE job_id=? AND state='paused'", (int(time.time()), jid))


def stop(db: Any, jid: str) -> int:
    """중지: 남은 task 를 중지로(진행 중 task 는 워커가 현재 구간을 마친 뒤 멈춘다). 저장된 구간은 그대로."""
    now = int(time.time())
    with db.tx():
        db.execute("UPDATE bf_job SET state='stopped', updated_at=?, finished_at=? WHERE id=? AND state NOT IN ('done','failed','partial')", (now, now, jid))
        return db.execute("UPDATE bf_task SET state='stopped', updated_at=?, finished_at=? WHERE job_id=? AND state IN ('queued','paused','waiting_nas')",
                          (now, now, jid))


def retry_failed(db: Any, jid: str | None = None) -> int:
    """오류·NAS 대기 task 를 다시 대기로(이어받기 위치 유지). 같은 연결에 다른 진행 중 task 가 있으면 건드리지 않는다."""
    now = int(time.time())
    q = "SELECT id, job_id, series_id, provider_id FROM bf_task WHERE state IN ('failed','partial')"
    a: list[Any] = []
    if jid:
        q += " AND job_id=?"
        a.append(jid)
    n = 0
    with db.tx():
        act = active_links(db)
        for r in db.query(q, a):
            if (r["series_id"], r["provider_id"]) in act:
                continue
            db.execute("UPDATE bf_task SET state='queued', error_kind=NULL, updated_at=?, finished_at=NULL WHERE id=?", (now, r["id"]))
            db.execute("UPDATE bf_job SET state='queued', updated_at=?, finished_at=NULL WHERE id=? AND state IN ('failed','partial','done')", (now, r["job_id"]))
            act[(r["series_id"], r["provider_id"])] = r
            n += 1
    return n


# ------------------------------------------------------------------ 워커 잠금(하나만 실행)
def acquire_lock(db: Any, owner: str | None = None, *, now: int | None = None, stale_s: int = LOCK_STALE_S) -> str:
    now = int(now or time.time())
    owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    with db.tx():
        r = db.one("SELECT owner, heartbeat_at FROM bf_lock WHERE name=?", (LOCK_NAME,))
        if r and r["owner"] != owner and now - int(r["heartbeat_at"]) < stale_s:
            raise Conflict(f"다른 수집 워커가 실행 중입니다(마지막 신호 {now - int(r['heartbeat_at'])}초 전). 동시 실행 수는 1개입니다")
        if r:
            db.execute("UPDATE bf_lock SET owner=?, pid=?, host=?, started_at=?, heartbeat_at=? WHERE name=?",
                       (owner, os.getpid(), socket.gethostname(), now, now, LOCK_NAME))
        else:
            db.execute("INSERT INTO bf_lock (name, owner, pid, host, started_at, heartbeat_at) VALUES (?,?,?,?,?,?)",
                       (LOCK_NAME, owner, os.getpid(), socket.gethostname(), now, now))
    return owner


def heartbeat(db: Any, owner: str, info: dict[str, Any] | None = None) -> bool:
    n = db.execute("UPDATE bf_lock SET heartbeat_at=?, info=? WHERE name=? AND owner=?",
                   (int(time.time()), json.dumps(info or {}, ensure_ascii=False, default=str)[:2000], LOCK_NAME, owner))
    return n > 0


def release_lock(db: Any, owner: str) -> None:
    db.execute("DELETE FROM bf_lock WHERE name=? AND owner=?", (LOCK_NAME, owner))


def worker_state(db: Any, *, now: int | None = None) -> dict[str, Any]:
    now = int(now or time.time())
    r = db.one("SELECT owner, pid, host, started_at, heartbeat_at, info FROM bf_lock WHERE name=?", (LOCK_NAME,))
    if not r:
        return {"alive": False, "label": "수집 워커 꺼짐(실행 중 아님)"}
    age = now - int(r["heartbeat_at"])
    try:
        info = json.loads(r["info"]) if r.get("info") else {}
    except ValueError:
        info = {}
    alive = age < LOCK_STALE_S
    return {"alive": alive, "label": ("수집 워커 실행 중" if alive else f"수집 워커 신호 끊김({age}초 전)"), "heartbeat_age_s": age,
            "started_at": r["started_at"], "info": info}


def recover_running(db: Any) -> int:
    """워커 시작 때: 이전 워커가 '진행 중'으로 남긴 task 를 대기로(cursor 그대로 → 이어받기)."""
    return db.execute("UPDATE bf_task SET state='queued', updated_at=? WHERE state='running'", (int(time.time()),))


# ------------------------------------------------------------------ 워커가 남기는 NAS 보유 현황 요약(화면은 NAS 에 연결하지 않고 이것만 읽음)
META_NAS = "bf.nas.snapshot"
META_CALLS = "bf.calls.day"


def save_meta(db: Any, k: str, v: dict[str, Any]) -> None:
    db.upsert("meta", ["k", "v"], ["k"], [(k, json.dumps(v, ensure_ascii=False, default=str))])


def load_meta(db: Any, k: str) -> dict[str, Any] | None:
    try:
        v = db.scalar("SELECT v FROM meta WHERE k=?", (k,))
        return json.loads(v) if v else None
    except Exception:  # noqa: BLE001
        return None
