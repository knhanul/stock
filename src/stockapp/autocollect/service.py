"""자동 수집 관리 공통 계층(STOCK-07). 웹 화면·내부 실행 신호(n8n)·CLI 가 모두 이것을 부른다.

- 화면 열기·실행 계획 미리보기·상태 확인: 외부 공급처 호출 0, NAS 접속 0(운영 DB 상태 + 워커가 남긴 NAS·달력 요약만).
- 실행(tick): 수집할 연결을 계산해 STOCK-06 대기열(bf_job kind='auto')에만 넣는다. 실제 수신·NAS 적재는 수집 워커(stockapp md-auto worker).
- 같은 연결에 진행 중 작업이 있으면(자동·수동·과거 일괄 수집 모두) 새로 만들지 않는다(bf_task 중복 방지 재사용).
- 실행 신호가 몇 번 빠졌는지와 무관하게, NAS 최종일과 '지금 받을 수 있어야 하는 날'의 차이로 따라잡는다.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .. import mdcatalog
from ..backfill import store as S
from ..backfill.policy import collect_permission
from ..backfill.service import BackfillService
from . import planner as PL
from . import readiness as RD
from . import rules as R
from . import state as A
from .markets import KST, MARKETS, Calendar, kst_hm, session_info

AUTO_KIND = "auto"
MANUAL_KIND = "auto-manual"
GAPSCAN_KIND = "gapscan"
REPAIR_EVERY_S = 20 * 3600


def kst(ts: Any) -> str | None:
    return None if not ts else datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d %H:%M")


class AutoService:
    def __init__(self, *, db: Any, bf: BackfillService, enabled: bool = True, scheduler: str = "n8n", tick_min: int = 15, log_days: int = 45,
                 wall: Callable[[], float] = time.time) -> None:
        self.db, self.bf = db, bf
        self.enabled = enabled
        self.scheduler = scheduler if scheduler in ("n8n", "worker") else "n8n"
        self.tick_min, self.log_days = max(1, int(tick_min)), int(log_days)
        self.wall = wall
        self.ready = A.has_tables(db) and S.has_tables(db)

    def _check(self) -> None:
        if not self.enabled:
            raise PermissionError("자동 수집 기능이 꺼져 있습니다(STOCKAPP_MD_AUTO_ENABLED=0)")
        if not self.ready:
            raise PermissionError("운영 DB 마이그레이션 007·008(수집 상태 표)이 아직 적용되지 않았습니다")

    # ------------------------------------------------------------ 계획(외부 0·NAS 0)
    def calendar(self) -> Calendar:
        return Calendar(A.calendar_cache(self.db))

    def plan_rows(self, now: float | None = None) -> list[dict[str, Any]]:
        now = float(now or self.wall())
        targets = self.bf.targets()
        ov = A.overrides(self.db)
        sts = A.links(self.db)
        cal = self.calendar()
        paused = bool(A.paused(self.db).get("paused"))
        calls = S.load_meta(self.db, S.META_CALLS) or {}
        today = datetime.fromtimestamp(now, KST).date().isoformat()
        used = (calls.get("calls") or {}) if calls.get("date") == today else {}
        from ..backfill import plan as BP

        out = []
        for row in targets:
            if row.get("kind") == "migrate":
                # 과거 수집 화면에서는 기존 자료 이관이지만, 매일 자동 수집은 새 자료를 받으므로 자동 수집 허용도 본다(D-172)
                perm = collect_permission(self.bf.hub, row["series_id"], row["provider_id"])
                block = [*row["blocked"], *(x for x in perm["reasons"] if x not in row["blocked"])]
                row = {**row, "kind": "collect", "blocked": block, "collectable": bool(row["collectable"]) and not block}
            k = (row["series_id"], row["provider_id"])
            cfg = A.config(self.db, *k, ov)
            cap = BP.PROFILES.get(row["provider_id"])
            cap_hit = bool(cap and used.get(row["provider_id"], 0) >= cap.daily_cap)
            p = PL.plan_link(row, cfg, sts.get(k) or {}, cal, now, paused=paused, cap_hit=cap_hit, cred_rev=A.cred_rev(self.db, row["provider_id"]))
            p.update(provider_ko=_PROV.get(row["provider_id"], row["provider_id"]), code=row.get("code"), task_id=row.get("task_id"),
                     job_id=row.get("job_id"), last_ok_kst=kst(p.get("last_ok_at")), last_attempt_kst=kst(p.get("last_attempt_at")),
                     next_retry_kst=kst(p.get("next_retry_at")), config={k2: cfg[k2] for k2 in R.EDITABLE if k2 in cfg})
            out.append(p)
        out.sort(key=lambda r: (r["group"], r["lane"], r["series_id"], r["provider_id"]))
        return out

    def overview(self) -> dict[str, Any]:
        now = self.wall()
        rows = self.plan_rows(now) if self.ready else []
        cnt: dict[str, int] = {}
        for r in rows:
            cnt[r["status"]] = cnt.get(r["status"], 0) + 1
        today = datetime.fromtimestamp(now, KST).date()
        rep = self.report_counts(today, today) if self.ready else {}
        worker = S.worker_state(self.db) if self.ready else {"alive": False}
        tick = S.load_meta(self.db, A.META_TICK) or {}
        stale_tick = bool(tick.get("at")) and now - int(tick["at"]) > 3 * self.tick_min * 60
        nexts = [r["next_run_at"] for r in rows if r.get("enabled") and r.get("next_run_at")]
        gaps = A.gaps_cache(self.db)
        nas_info = (worker.get("info") or {})
        snap = S.load_meta(self.db, S.META_NAS) or {}
        enabled_rows = [r for r in rows if r["enabled"]]
        return {
            "summary": {
                "enabled": len(enabled_rows), "links": len(rows), "collectable": sum(1 for r in rows if r["collectable"]),
                "due_today": sum(1 for r in enabled_rows if r["status"] in ("due", "no_data") or (r.get("next_run_at") and kst(r["next_run_at"]) and kst(r["next_run_at"])[:10] == today.isoformat())),
                "done_today": rep.get("tasks_ok", 0), "running": cnt.get("running", 0) + cnt.get("queued", 0), "failed": cnt.get("failed", 0) + rep.get("tasks_failed_open", 0),
                "retry_wait": cnt.get("retry_wait", 0), "waiting_provider": cnt.get("waiting_provider", 0) + cnt.get("delayed", 0),
                "gaps": int((gaps.get("counts") or {}).get("open_missing", 0)) + int((gaps.get("counts") or {}).get("suspect", 0)),
                "nas": ("NAS 연결 대기" if nas_info.get("nas_down") else ("정상(마지막 워커 확인)" if snap.get("at") else "확인 전")) if worker.get("alive")
                else "워커 꺼짐 — 마지막 확인 " + (kst(snap.get("at")) or "없음"),
                "nas_down": bool(nas_info.get("nas_down")), "next_run_kst": kst(min(nexts)) if nexts else None,
            },
            "status_counts": cnt, "status_labels": PL.STATUS, "rows": rows,
            "readiness": RD.story_readiness(rows, now_kst=kst(now)),
            "groups": [{"id": k, **v} for k, v in R.GROUPS.items()], "kinds": R.KINDS,
            "lanes": [{"lane": k, "label": v[0], "priority": v[1]} for k, v in R.LANES.items()], "lane_note": R.LANE_NOTE,
            "error_classes": {k: {"label": v[0], "retry": v[1]} for k, v in R.ERROR_CLASSES.items()},
            "paused": A.paused(self.db) if self.ready else {"paused": False}, "worker": worker,
            "scheduler": self.scheduler, "tick_min": self.tick_min, "last_tick": {**tick, "at_kst": kst(tick.get("at"))},
            "tick_stale": stale_tick, "runs": A.runs(self.db, 10) if self.ready else [], "enabled": self.enabled, "ready": self.ready,
            "now_kst": kst(now), "markets": [{"id": m.id, "name": m.name, "tz": m.tz, "close_local": m.close_local} for m in MARKETS],
            "rules": {
                "no_external_on_view": "이 화면은 외부 공급처·NAS 에 연결하지 않습니다(운영 DB 상태와 수집 워커가 남긴 요약만).",
                "terms": "공급처가 저장이나 자동 수집을 제한하는 지표는 전체 활성화로도 켜지지 않습니다. 따로 입력할 이용조건은 없습니다.",
                "catchup": "실행 신호가 빠져도 NAS 최종일과 받을 수 있어야 하는 날의 차이로 다음 실행에서 자동으로 따라잡습니다.",
            },
        }

    # ------------------------------------------------------------ 실행 신호(tick)
    def tick(self, *, trigger: str = "n8n", providers: list[str] | None = None, series: list[str] | None = None, dry_run: bool = False,
             now: float | None = None) -> dict[str, Any]:
        """공통 실행: 결과 반영 → 수집할 연결 계산 → 대기열 등록. 할 일이 없으면 바로 끝. dry_run 은 쓰기 0."""
        self._check()
        now = float(now or self.wall())
        if dry_run:
            rows = self._filter(self.plan_rows(now), providers, series)
            due = [r for r in rows if r["due"]]
            return {"ok": True, "dry_run": True, "due": len(due), "items": [_brief(r) for r in due], "repair": self._repair_candidates(rows, now),
                    "external_calls": 0, "nas_access": 0}
        try:
            owner = self._lock(now)
        except S.Conflict as e:
            return {"ok": True, "skipped": "busy", "message": str(e)}
        rid = A.add_run(self.db, int(now), trigger)
        try:
            rec = self.reconcile(now)
            rows = self._filter(self.plan_rows(now), providers, series)
            due = [r for r in rows if r["due"]]
            made = self._enqueue(due, kind=AUTO_KIND, mode="auto", label=f"자동 수집({trigger})", now=now) if due else {"tasks": 0, "skipped": []}
            rep = self._repair_candidates(rows, now)
            made_r = self._enqueue(rep, kind=AUTO_KIND, mode="repair", label="과거 누락 자동 복구", now=now, lane=4) if rep else {"tasks": 0, "skipped": []}
            note = {"reconciled": rec, "due": [f"{r['series_id']}@{r['provider_id']}" for r in due][:40],
                    "repair": [f"{r['series_id']}@{r['provider_id']}" for r in rep][:20],
                    "skipped": [f"{x['series_id']}@{x['provider_id']}: {x['reason']}" for x in (made["skipped"] + made_r["skipped"])][:20]}
            A.finish_run(self.db, rid, due=len(due) + len(rep), enqueued=made["tasks"] + made_r["tasks"], skipped=len(made["skipped"]) + len(made_r["skipped"]),
                         note=note, now=int(self.wall()))
            S.save_meta(self.db, A.META_TICK, {"at": int(now), "trigger": trigger, "due": len(due), "enqueued": made["tasks"] + made_r["tasks"]})
            A.prune_runs(self.db, self.log_days, int(now))
            return {"ok": True, "run_id": rid, "due": len(due), "enqueued": made["tasks"], "repair_enqueued": made_r["tasks"],
                    "job_id": made.get("job_id"), "repair_job_id": made_r.get("job_id"), "skipped": note["skipped"], "reconciled": rec,
                    "nothing_to_do": not due and not rep, "external_calls": 0}
        finally:
            self._unlock(owner)

    def _lock(self, now: float) -> str:
        import os
        import socket
        import uuid

        owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        with self.db.tx():
            r = self.db.one("SELECT owner, heartbeat_at FROM bf_lock WHERE name=?", (A.TICK_LOCK,))
            if r and now - int(r["heartbeat_at"]) < A.TICK_STALE_S:
                raise S.Conflict("다른 자동 수집 실행이 진행 중입니다(중복 실행 방지)")
            if r:
                self.db.execute("UPDATE bf_lock SET owner=?, pid=?, host=?, started_at=?, heartbeat_at=? WHERE name=?",
                                (owner, os.getpid(), socket.gethostname(), int(now), int(now), A.TICK_LOCK))
            else:
                self.db.execute("INSERT INTO bf_lock (name, owner, pid, host, started_at, heartbeat_at) VALUES (?,?,?,?,?,?)",
                                (A.TICK_LOCK, owner, os.getpid(), socket.gethostname(), int(now), int(now)))
        return owner

    def _unlock(self, owner: str) -> None:
        self.db.execute("DELETE FROM bf_lock WHERE name=? AND owner=?", (A.TICK_LOCK, owner))

    @staticmethod
    def _filter(rows: list[dict[str, Any]], providers: list[str] | None, series: list[str] | None) -> list[dict[str, Any]]:
        if providers:
            rows = [r for r in rows if r["provider_id"] in providers]
        if series:
            rows = [r for r in rows if r["series_id"] in series]
        return rows

    def _repair_candidates(self, rows: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        """과거 누락 자동 복구(우선순위 4): 자동 복구가 켜진 연결 중 열린 확정 누락이 있고, 최근 20시간 안에 복구를 시도하지 않은 것."""
        gaps = (A.gaps_cache(self.db).get("links") or {})
        out = []
        for r in rows:
            if not (r["enabled"] and r["config"].get("auto_repair") and r["status"] in ("up_to_date", "holiday", "waiting_provider")):
                continue
            g = gaps.get(f"{r['series_id']}|{r['provider_id']}") or {}
            opn = [x for x in (g.get("items") or []) if x.get("state") == "open" and x.get("kind") == "missing" and int(x.get("attempts") or 0) < 3]
            if not opn:
                continue
            last = self.db.scalar("SELECT MAX(created_at) FROM bf_task WHERE series_id=? AND provider_id=? AND mode='repair'",
                                  (r["series_id"], r["provider_id"]))
            if last and now - int(last) < REPAIR_EVERY_S:
                continue
            out.append({**r, "target_from": min(x["from"] for x in opn), "target_to": max(x["to"] for x in opn)})
        return out

    def _enqueue(self, items: list[dict[str, Any]], *, kind: str, mode: str, label: str, now: float, lane: int | None = None,
                 by: str | None = None) -> dict[str, Any]:
        tasks = []
        for r in items:
            s = mdcatalog.SERIES_BY_ID[r["series_id"]]
            tasks.append({"series_id": r["series_id"], "provider_id": r["provider_id"], "code": r.get("code"), "store_kind": s.store_kind,
                          "frequency": s.frequency, "target_from": r["target_from"], "target_to": r["target_to"],
                          "priority": R.LANES[lane or r["lane"]][1], "estimate": {"segments": 1}})
        res = S.create_job(self.db, kind=kind, mode=mode, label=label, params={"trigger": label, "links": len(tasks)}, tasks=tasks, by=by,
                           now=int(now))
        made = {(t["series_id"], t["provider_id"]): t for t in S.tasks(self.db, job_id=res["job_id"])}
        for (sid, pid), t in made.items():
            A.save_link(self.db, sid, pid, cur_task_id=int(t["id"]), last_attempt_at=int(now), updated_at=int(now))
        return {"job_id": res["job_id"] if made else None, "tasks": res["tasks"],
                "skipped": [{"series_id": x["series_id"], "provider_id": x["provider_id"], "reason": x["reason"]} for x in res["skipped"]]}

    # ------------------------------------------------------------ 결과 반영·재시도(11절)
    def reconcile(self, now: float | None = None) -> dict[str, int]:
        """끝난 자동 수집 task 를 연결 상태에 반영: 정상 → 연속 실패 0, 실패 → 오류 분류에 따라 재시도 예정 또는 보류."""
        now = int(now or self.wall())
        n = {"ok": 0, "failed": 0, "retry": 0, "hold": 0}
        for st in self.db.query("SELECT * FROM ac_link WHERE cur_task_id IS NOT NULL"):
            t = S.get_task(self.db, int(st["cur_task_id"]))
            sid, pid = st["series_id"], st["provider_id"]
            if t is None:
                A.save_link(self.db, sid, pid, cur_task_id=None)
                continue
            if t["state"] in S.ACTIVE:
                continue
            upd: dict[str, Any] = {"cur_task_id": None, "last_status": t["state"], "last_rows_new": t["rows_new"], "last_rows_changed": t["rows_changed"],
                                   "last_rows_same": t["rows_same"], "last_calls": t["calls"]}
            if t.get("got_to") and (not st.get("last_data_date") or t["got_to"] > st["last_data_date"]):
                upd["last_data_date"] = t["got_to"]
            if t["state"] in ("done", "partial"):
                upd.update(last_ok_at=t.get("finished_at") or now, consec_fail=0, next_retry_at=None, hold_until=None, hold_reason=None,
                           last_error_class=None, last_error=None)
                n["ok"] += 1
            elif t["state"] == "failed":
                cls = R.classify_error(t.get("error_kind"), t.get("last_error"))
                retry = R.ERROR_CLASSES[cls][1]
                fails = int(st.get("consec_fail") or 0) + 1
                cfg = A.config(self.db, sid, pid)
                delays = list(cfg.get("retry_min") or R.RETRY_MIN)
                upd.update(consec_fail=fails, last_error_class=cls, last_error=(t.get("last_error") or "")[:300])
                if retry and fails <= len(delays):
                    upd.update(next_retry_at=int(t.get("finished_at") or now) + delays[fails - 1] * 60, hold_until=None)
                    n["retry"] += 1
                elif retry:
                    upd.update(next_retry_at=None)      # 재시도 횟수를 다 썼으면 다음 정규 수집 주기에서 다시
                    n["failed"] += 1
                else:
                    upd.update(next_retry_at=None, hold_until=now + 7 * 86400, cred_rev=A.cred_rev(self.db, pid),
                               hold_reason=f"{R.ERROR_CLASSES[cls][0]} — 자동 재시도하지 않음(인증정보·공급처 제한·코드 확인 뒤 '실패 항목 다시 수집')")
                    n["hold"] += 1
            else:   # stopped·skipped(관리자 중지 등)
                upd.update(last_error_class="aborted" if t["state"] == "stopped" else None)
            A.save_link(self.db, sid, pid, **upd)
        return n

    # ------------------------------------------------------------ 관리 기능(4절)
    def _rows_by(self, *, links: list[dict[str, str]] | None = None, provider: str | None = None, group: str | None = None,
                 scope: str | None = None) -> list[dict[str, Any]]:
        rows = self.plan_rows()
        if links:
            ks = {(x["series_id"], x["provider_id"]) for x in links}
            rows = [r for r in rows if (r["series_id"], r["provider_id"]) in ks]
            if len(rows) != len(ks):
                raise ValueError("알 수 없는 연결이 있습니다")
        if provider:
            rows = [r for r in rows if r["provider_id"] == provider]
        if group:
            rows = [r for r in rows if r["group"] == group]
        if scope == "failed":
            rows = [r for r in rows if r["status"] in ("failed", "retry_wait") or r["consec_fail"]]
        if not links and not provider and not group and scope not in ("all", "failed"):
            raise ValueError("대상을 고르세요(선택 항목·공급처·데이터 분류·전체)")
        return rows

    def set_enabled(self, flag: bool, *, by: str | None, **sel: Any) -> dict[str, Any]:
        """활성화·중지. 활성화는 수집 가능(이용조건·인증·실제 수신 검증)인 연결만 — 전체 활성화로 미확인 지표를 강제로 켜지 않는다."""
        self._check()
        rows = self._rows_by(**sel)
        changed, refused = 0, []
        for r in rows:
            if flag and (r["status"] == "unsupported" or not r["collectable"]):
                refused.append({"series_id": r["series_id"], "provider_id": r["provider_id"], "reason": "; ".join(r["blocked"][:2]) or r["reason"]})
                continue
            A.set_override(self.db, r["series_id"], r["provider_id"], {"enabled": flag}, by)
            changed += 1
        return {"changed": changed, "refused": refused}

    def set_schedule(self, change: dict[str, Any], *, by: str | None, **sel: Any) -> dict[str, Any]:
        self._check()
        ch = {k: v for k, v in (change or {}).items() if k != "enabled"}
        if not ch:
            raise ValueError("바꿀 일정 항목이 없습니다")
        R.validate(ch)
        rows = self._rows_by(**sel)
        for r in rows:
            A.set_override(self.db, r["series_id"], r["provider_id"], ch, by)
        return {"changed": len(rows), "change": ch}

    def restore_defaults(self, **sel: Any) -> dict[str, Any]:
        """일정 기본값 복원(활성화 여부는 유지)."""
        self._check()
        rows = self._rows_by(**sel)
        n = 0
        for r in rows:
            en = r["enabled"]
            n += A.restore_default(self.db, r["series_id"], r["provider_id"])
            A.set_override(self.db, r["series_id"], r["provider_id"], {"enabled": en}, "admin")     # 기본값과 같으면 저장하지 않음
        return {"restored": n}

    def run_now(self, *, by: str | None, now: float | None = None, **sel: Any) -> dict[str, Any]:
        """즉시 수집(관리자): 일정과 무관하게 지금 대기열에 넣는다. 이용조건·중복 작업 검사는 그대로."""
        self._check()
        now = float(now or self.wall())
        rows = self._rows_by(**sel)
        items, refused = [], []
        for r in rows:
            if r["status"] in ("unsupported", "blocked"):
                refused.append({"series_id": r["series_id"], "provider_id": r["provider_id"], "reason": r["reason"]})
                continue
            if r["status"] in ("queued", "running", "nas_wait"):
                refused.append({"series_id": r["series_id"], "provider_id": r["provider_id"], "reason": "진행 중 작업 있음(중복 실행 방지)"})
                continue
            frm, to = self._manual_range(r, now)
            items.append({**r, "target_from": frm, "target_to": to})
        made = self._enqueue(items, kind=MANUAL_KIND, mode="auto", label="즉시 수집(관리자)", now=now, by=by) if items else {"tasks": 0, "skipped": [], "job_id": None}
        return {"job_id": made["job_id"], "tasks": made["tasks"], "refused": refused + made["skipped"]}

    def _manual_range(self, r: dict[str, Any], now: float) -> tuple[str, str]:
        if r.get("target_from"):
            return r["target_from"], r["target_to"]
        cfg = r["config"]
        to = r.get("expected_date") or datetime.fromtimestamp(now, KST).date().isoformat()
        if r["frequency"] != "D":
            to = datetime.fromtimestamp(now, KST).date().isoformat()
        last = r.get("last_date")
        if last:
            back = int(cfg.get("overlap") or 0) * (1 if r["frequency"] == "D" else 31)
            frm = (date.fromisoformat(last) - timedelta(days=back)).isoformat()
        else:
            frm = (date.fromisoformat(to) - timedelta(days=int(cfg.get("initial_days") or 31))).isoformat()
        return min(frm, to), to

    def retry_failed(self, *, by: str | None, **sel: Any) -> dict[str, Any]:
        """실패 항목 다시 수집: 재시도 예정·보류를 풀고 즉시 수집."""
        self._check()
        sel.setdefault("scope", "failed")
        rows = self._rows_by(**sel)
        for r in rows:
            A.save_link(self.db, r["series_id"], r["provider_id"], next_retry_at=None, hold_until=None, hold_reason=None)
        if not rows:
            return {"job_id": None, "tasks": 0, "refused": []}
        return self.run_now(by=by, links=[{"series_id": r["series_id"], "provider_id": r["provider_id"]} for r in rows])

    def pause_all(self, flag: bool, reason: str = "") -> dict[str, Any]:
        """전체 일시정지: 새 실행을 만들지 않고, 대기 중 자동 수집 작업을 일시정지(진행 중 구간은 마치고 멈춤). 재개는 반대."""
        self._check()
        v = A.set_paused(self.db, flag, reason or ("관리자 일시정지" if flag else "관리자 재개"))
        n = 0
        for j in self.db.query("SELECT id FROM bf_job WHERE kind IN (?,?,?) AND state IN (?,?,?)",
                               (AUTO_KIND, MANUAL_KIND, GAPSCAN_KIND, *(("queued", "running", "paused") if flag else ("paused", "paused", "paused")))):
            n += S.pause(self.db, j["id"]) if flag else S.resume(self.db, j["id"])
        return {**v, "tasks_changed": n}

    def preview(self, providers: list[str] | None = None, series: list[str] | None = None) -> dict[str, Any]:
        """실행 계획 미리보기(외부 호출 0·NAS 0·쓰기 0)."""
        self._check()
        p = self.tick(dry_run=True, providers=providers, series=series)
        rows = self._filter(self.plan_rows(), providers, series)
        upcoming = sorted([{**_brief(r), "next_run_kst": r.get("next_run_kst"), "status_label": r["status_label"]} for r in rows
                           if r["enabled"] and r.get("next_run_at") and not r["due"]], key=lambda x: x["next_run_kst"] or "")[:60]
        return {**p, "upcoming": upcoming, "est_calls": sum(_est_calls(r) for r in p["items"])}

    # ------------------------------------------------------------ 이력·보고서(15절)
    def report_counts(self, a: date, b: date) -> dict[str, Any]:
        t0 = int(datetime.combine(a, datetime.min.time(), KST).timestamp())
        t1 = int(datetime.combine(b + timedelta(days=1), datetime.min.time(), KST).timestamp())
        q = ("SELECT t.provider_id, t.state, t.mode, t.rows_new, t.rows_changed, t.rows_same, t.calls, t.started_at, t.finished_at, t.error_kind, "
             "t.last_error, t.gaps_open FROM bf_task t JOIN bf_job j ON t.job_id=j.id WHERE j.kind IN (?,?) AND t.created_at >= ? AND t.created_at < ?")
        rows = self.db.query(q, (AUTO_KIND, MANUAL_KIND, t0, t1))
        by: dict[str, dict[str, Any]] = {}
        errs: dict[str, int] = {}
        tot = {"tasks": 0, "tasks_ok": 0, "tasks_failed": 0, "tasks_failed_open": 0, "rows_new": 0, "rows_changed": 0, "rows_same": 0, "calls": 0,
               "seconds": 0, "gaps_found": 0, "gaps_repaired": 0}
        for r in rows:
            b_ = by.setdefault(r["provider_id"], {"tasks": 0, "ok": 0, "failed": 0, "rows_new": 0, "rows_changed": 0, "rows_same": 0, "calls": 0})
            b_["tasks"] += 1
            tot["tasks"] += 1
            ok = r["state"] in ("done", "partial")
            fail = r["state"] == "failed"
            b_["ok"] += ok
            b_["failed"] += fail
            tot["tasks_ok"] += ok
            tot["tasks_failed"] += fail
            for k in ("rows_new", "rows_changed", "rows_same", "calls"):
                b_[k] += int(r[k] or 0)
                tot[k] += int(r[k] or 0)
            if r.get("finished_at") and r.get("started_at"):
                tot["seconds"] += max(0, int(r["finished_at"]) - int(r["started_at"]))
            if fail:
                c = R.classify_error(r.get("error_kind"), r.get("last_error"))
                errs[c] = errs.get(c, 0) + 1
            tot["gaps_found"] += int(r.get("gaps_open") or 0)
        ev = self.db.query("SELECT e.kind, e.n FROM bf_event e JOIN bf_job j ON e.job_id=j.id WHERE j.kind IN (?,?) AND e.at >= ? AND e.at < ? "
                           "AND e.kind IN ('gap_scan','gap_repair')", (AUTO_KIND, MANUAL_KIND, t0, t1))
        for e in ev:
            if e["kind"] == "gap_repair":
                tot["gaps_repaired"] += int(e["n"] or 0)
        tot["tasks_failed_open"] = sum(1 for st in A.links(self.db).values() if int(st.get("consec_fail") or 0) > 0)
        for v in by.values():
            v["success_rate"] = round(v["ok"] * 100 / v["tasks"], 1) if v["tasks"] else None
        return {**tot, "by_provider": by, "errors": {R.ERROR_CLASSES[k][0]: v for k, v in errs.items()}}

    def report(self, period: str = "today", now: float | None = None) -> dict[str, Any]:
        now = float(now or self.wall())
        today = datetime.fromtimestamp(now, KST).date()
        rng = {"today": (today, today), "yesterday": (today - timedelta(days=1), today - timedelta(days=1)), "7d": (today - timedelta(days=6), today),
               "30d": (today - timedelta(days=29), today)}
        if period not in rng:
            raise ValueError("기간은 today·yesterday·7d·30d")
        a, b = rng[period]
        rows = self.plan_rows(now)
        return {"title": "자동 수집 관리자 보고서", "period": period, "from": a.isoformat(), "to": b.isoformat(), "generated_kst": kst(now),
                "counts": self.report_counts(a, b),
                "series_last": [{"series_id": r["series_id"], "provider_id": r["provider_id"], "name": r["name"], "last_date": r["last_date"],
                                 "expected_date": r["expected_date"], "status": r["status_label"], "consec_fail": r["consec_fail"],
                                 "last_error": r["last_error_label"]} for r in rows if r["enabled"] or r["last_date"]],
                "readiness": RD.story_readiness(rows, now_kst=kst(now)), "gaps": (A.gaps_cache(self.db).get("counts") or {}),
                "note": "민감정보(인증정보·토큰·접속 문자열·회원 ID·IP)는 포함하지 않습니다. 건수는 운영 DB 작업 기록 기준."}

    def report_markdown(self, period: str = "today") -> str:
        r = self.report(period)
        c = r["counts"]
        L = [f"# {r['title']} — {r['from']} ~ {r['to']}", "", f"- 작성: {r['generated_kst']}(한국 시각)", f"- 시장 이야기 준비: {r['readiness']['summary']}", "",
             "## 수집 결과", "", "| 항목 | 값 |", "|---|---|"]
        for k, lab in (("tasks", "작업"), ("tasks_ok", "정상"), ("tasks_failed", "실패"), ("rows_new", "신규 저장"), ("rows_changed", "수정"),
                       ("rows_same", "중복(같은 값)"), ("gaps_found", "누락 발견"), ("gaps_repaired", "누락 복구"), ("calls", "호출 횟수"), ("seconds", "처리 시간(초)")):
            L.append(f"| {lab} | {c.get(k, 0):,} |")
        L += ["", "## 공급처별 성공률", "", "| 공급처 | 작업 | 정상 | 실패 | 성공률 | 호출 |", "|---|---|---|---|---|---|"]
        for p, v in sorted(c["by_provider"].items()):
            L.append(f"| {_PROV.get(p, p)} | {v['tasks']} | {v['ok']} | {v['failed']} | {v['success_rate'] if v['success_rate'] is not None else '—'}% | {v['calls']} |")
        L += ["", "## 실패 원인", ""] + ([f"- {k}: {v}건" for k, v in c["errors"].items()] or ["- 없음"])
        L += ["", "## 지표별 최종 기준일", "", "| 지표 | 공급처 | 최종 기준일 | 기대 최신일 | 상태 | 연속 실패 |", "|---|---|---|---|---|---|"]
        for s in r["series_last"]:
            L.append(f"| {s['name']} | {_PROV.get(s['provider_id'], s['provider_id'])} | {s['last_date'] or '—'} | {s['expected_date'] or '—'} | {s['status']} | {s['consec_fail']} |")
        L += ["", "## 시장 이야기 핵심 지표", ""] + [f"- {i['label']}: {RD.READY.get(i['state'], i['state'])} — {i['reason']}" for i in r["readiness"]["items"]]
        L += ["", f"> {r['note']}"]
        return "\n".join(L) + "\n"

    # ------------------------------------------------------------ 달력(9절)
    def calendar_view(self, days: int = 10) -> dict[str, Any]:
        cal = self.calendar()
        now = self.wall()
        today = datetime.fromtimestamp(now, KST).date()
        out = []
        for m in MARKETS:
            rows = [session_info(cal, m.id, today - timedelta(days=i)) for i in range(days)]
            out.append({"market": m.id, "name": m.name, "tz": m.tz, "close_local": m.close_local, "basis": m.basis, "holiday_source": m.holiday_source,
                        "official_days": sum(1 for x in (A.calendar_cache(self.db).get(m.id) or {}).values() if x.get("o") is not None), "recent": rows})
        return {"markets": out, "at_kst": kst((S.load_meta(self.db, A.META_CALENDAR) or {}).get("at")),
                "rule": "휴장일은 코드에 적지 않습니다. 공식 자료를 관리자 CLI(calendar-import)로 NAS 달력에 넣고, 워커가 최근 구간 요약을 남깁니다. 달력 행이 없는 평일은 '확인 불가'."}


_PROV = {"kis": "한국투자증권", "kiwoom": "키움", "toss": "토스", "ecos": "한국은행 ECOS", "datago": "공공데이터포털", "fred": "FRED", "yahoo": "야후 파이낸스"}


def _brief(r: dict[str, Any]) -> dict[str, Any]:
    return {"series_id": r["series_id"], "provider_id": r["provider_id"], "name": r.get("name"), "target_from": r.get("target_from"),
            "target_to": r.get("target_to"), "lane": r.get("lane"), "reason": r.get("reason"), "status": r.get("status")}


def _est_calls(r: dict[str, Any]) -> int:
    from ..backfill import plan as BP

    try:
        s = mdcatalog.SERIES_BY_ID[r["series_id"]]
        return BP.estimate(r["provider_id"], s.frequency, r["target_from"], r["target_to"])["calls"]
    except Exception:  # noqa: BLE001
        return 1
