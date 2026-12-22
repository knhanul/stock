"""AI 작업 대기열(운영 DB ai_task). 임대 방식: 연동 프로그램이 가져가면 1회용 토큰과 제한시간을 받고, 시간 안에 결과를 내지 않으면 다시 대기로 돌아간다.

- 같은 조건(dedupe_key)의 대기·처리 중 작업은 하나뿐이다(부분 유일 색인).
- 하루 요청 수는 '가져간 횟수'(ai_task_attempt)로 센다 → 재시도도 사용량에 든다.
- 끝난 작업의 토큰이나 만료된 임대로 온 늦은 결과는 받지 않는다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import config as C

KST = ZoneInfo("Asia/Seoul")


class Conflict(RuntimeError):
    pass


def day_start(now: int) -> int:
    d = datetime.fromtimestamp(now, KST)
    return int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Queue:
    def __init__(self, db: Any) -> None:
        self.db = db

    def get(self, tid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM ai_task WHERE task_id=?", (int(tid),))
        if r is None:
            raise KeyError(f"작업 {tid}")
        return r

    def active(self, key: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM ai_task WHERE dedupe_key=? AND state IN ('queued','running')", (key,))

    def used_today(self, now: int) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM ai_task_attempt WHERE claimed_at>=?", (day_start(now),)))

    def made_today(self, origin: str, now: int) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM ai_task WHERE origin=? AND created_at>=?", (origin, day_start(now))))

    def add(self, *, kind: str, key: str, params: dict[str, Any], message: str, origin: str, by: str | None, cfg: dict[str, Any], now: int) -> tuple[dict[str, Any], bool]:
        """(작업, 새로 만들었는지)."""
        with self.db.tx():
            old = self.active(key)
            if old is not None:
                return old, False
            tid = self.db.insert_id(
                "INSERT INTO ai_task (kind, mode, state, priority, dedupe_key, params_json, message, prompt_ver, origin, created_by, created_at, updated_at, expires_at, max_attempts) "
                "VALUES (?,?,'queued',?,?,?,?,?,?,?,?,?,?,?)",
                (kind, C.KINDS[kind]["mode"], C.KINDS[kind]["priority"] - (1 if origin != "auto" else 0), key, json.dumps(params, ensure_ascii=False), message, C.PROMPT_VER, origin, by, now, now,
                 now + cfg["expire_h"] * 3600, cfg["max_attempts"]), "task_id")
        return self.get(tid), True

    # ------------------------------------------------------------ 상태 정리
    def _fail_or_retry(self, t: dict[str, Any], kind: str, cfg: dict[str, Any], now: int, *, retry: bool = True) -> str:
        """실패 처리: 횟수가 남으면 대기로(시도마다 기다림 두 배), 아니면 실패로 끝낸다."""
        self.db.execute("UPDATE ai_task_attempt SET finished_at=?, outcome='failed', error_kind=?, latency_s=?-claimed_at WHERE task_id=? AND attempt_no=? AND finished_at IS NULL",
                        (now, kind, now, t["task_id"], t["attempts"]))
        again = retry and int(t["attempts"]) < int(t["max_attempts"])
        wait = cfg["retry_wait_min"] * 60 * 2 ** max(0, int(t["attempts"]) - 1)
        self.db.execute("UPDATE ai_task SET state=?, error_kind=?, not_before=?, lease_until=NULL, claim_hash=NULL, finished_at=?, updated_at=? WHERE task_id=? AND state='running'",
                        ("queued" if again else "failed", kind, now + wait if again else 0, None if again else now, now, t["task_id"]))
        return "queued" if again else "failed"

    def sweep(self, cfg: dict[str, Any], now: int) -> None:
        for t in self.db.query("SELECT * FROM ai_task WHERE state='running' AND lease_until<?", (now,)):
            self._fail_or_retry(t, "lease", cfg, now)
        self.db.execute("UPDATE ai_task SET state='failed', error_kind='expired', finished_at=?, updated_at=? WHERE state='queued' AND expires_at<?", (now, now, now))

    # ------------------------------------------------------------ 연동 프로그램
    def claim(self, client: str, cfg: dict[str, Any], now: int) -> tuple[dict[str, Any], str] | None:
        with self.db.tx():
            self.sweep(cfg, now)
            if cfg["paused"] or self.used_today(now) >= cfg["daily_max"]:
                return None
            if int(self.db.scalar("SELECT COUNT(*) FROM ai_task WHERE state='running'")) >= cfg["concurrency"]:
                return None
            t = self.db.one("SELECT * FROM ai_task WHERE state='queued' AND not_before<=? ORDER BY priority, created_at, task_id LIMIT 1", (now,))
            if t is None:
                return None
            token, no = secrets.token_urlsafe(24), int(t["attempts"]) + 1
            n = self.db.execute("UPDATE ai_task SET state='running', attempts=?, lease_until=?, claim_hash=?, client_id=?, updated_at=? WHERE task_id=? AND state='queued'",
                                (no, now + cfg["lease_min"] * 60, _h(token), client, now, t["task_id"]))
            if not n:
                return None
            self.db.execute("INSERT INTO ai_task_attempt (task_id, attempt_no, client_id, claimed_at) VALUES (?,?,?,?)", (t["task_id"], no, client, now))
        return self.get(t["task_id"]), token

    def owned(self, tid: int, token: str, now: int) -> dict[str, Any]:
        """토큰이 맞고 임대가 살아 있는 작업."""
        t = self.get(tid)
        if t["state"] != "running" or not t["claim_hash"] or not hmac.compare_digest(t["claim_hash"], _h(str(token))):
            raise Conflict("이 작업의 처리 권한이 없습니다(끝났거나 다른 시도가 진행 중)")
        if int(t["lease_until"]) < now:
            raise Conflict("처리 제한시간이 지난 작업입니다")
        return t

    def extend(self, tid: int, token: str, cfg: dict[str, Any], now: int) -> int:
        t = self.owned(tid, token, now)
        # 끝없이 늘리지 않는다: 한 시도는 임대 시간의 3배까지
        start = int(self.db.scalar("SELECT claimed_at FROM ai_task_attempt WHERE task_id=? AND attempt_no=?", (tid, t["attempts"])))
        until = min(now + cfg["lease_min"] * 60, start + cfg["lease_min"] * 180)
        self.db.execute("UPDATE ai_task SET lease_until=?, updated_at=? WHERE task_id=?", (until, now, tid))
        return until

    def fail(self, tid: int, token: str, kind: str, cfg: dict[str, Any], now: int) -> str:
        return self._fail_or_retry(self.owned(tid, token, now), kind if kind in C.ERROR_KO else "agent", cfg, now, retry=kind != "agent_denied")

    def finish(self, t: dict[str, Any], state: str, result_id: str, now: int) -> None:
        self.db.execute("UPDATE ai_task SET state=?, result_id=?, error_kind=NULL, finished_at=?, lease_until=NULL, updated_at=? WHERE task_id=?", (state, result_id, now, now, t["task_id"]))
        self.db.execute("UPDATE ai_task_attempt SET finished_at=?, outcome=?, latency_s=?-claimed_at WHERE task_id=? AND attempt_no=?", (now, state, now, t["task_id"], t["attempts"]))

    # ------------------------------------------------------------ 관리자
    def cancel(self, tid: int, now: int) -> None:
        if not self.db.execute("UPDATE ai_task SET state='cancelled', finished_at=?, lease_until=NULL, claim_hash=NULL, updated_at=? WHERE task_id=? AND state IN ('queued','running')",
                               (now, now, tid)):
            self.get(tid)
            raise Conflict("이미 끝난 작업입니다")

    def retry(self, tid: int, cfg: dict[str, Any], now: int) -> None:
        t = self.get(tid)
        if t["state"] not in ("failed", "cancelled"):
            raise Conflict("실패했거나 취소된 작업만 다시 시도할 수 있습니다")
        if self.active(t["dedupe_key"]) is not None:
            raise Conflict("같은 조건의 작업이 이미 대기 중입니다")
        self.db.execute("UPDATE ai_task SET state='queued', max_attempts=attempts+?, not_before=0, expires_at=?, error_kind=NULL, finished_at=NULL, updated_at=? WHERE task_id=?",
                        (cfg["max_attempts"], now + cfg["expire_h"] * 3600, now, tid))
