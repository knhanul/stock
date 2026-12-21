"""누락 데이터 관리 화면 계층(/data/gaps, STOCK-07 8절). 화면 열기 = 외부 호출 0·NAS 0(워커가 남긴 요약 meta ac.gaps).

탐색·재수집은 대기열(bf_job kind='gapscan'·'auto')에만 넣고 수집 워커가 실행한다. 무시·무시 해제는 운영 DB ac_gap_note 에 적고
워커가 NAS md_gap 에 반영한다(웹은 NAS 에 쓰지 않음).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .. import mdcatalog
from ..backfill import store as S
from . import gaps as G
from . import state as A
from .service import AUTO_KIND, GAPSCAN_KIND, AutoService, _PROV, kst
from .markets import KST

MAX_SCAN_LINKS = 120


class GapService:
    def __init__(self, auto: AutoService) -> None:
        self.auto = auto
        self.db = auto.db

    def overview(self) -> dict[str, Any]:
        cache = A.gaps_cache(self.db)
        ign = A.ignored(self.db)
        pending = {(n["series_id"], n["provider_id"], n["gap_from"], n["gap_kind"]): n["action"] for n in A.gap_notes(self.db, pending_only=True)}
        plan = {(r["series_id"], r["provider_id"]): r for r in self.auto.plan_rows()} if self.auto.ready else {}
        rows = []
        for key, v in (cache.get("links") or {}).items():
            sid, pid = key.split("|")
            p = plan.get((sid, pid)) or {}
            for it in v.get("items") or []:
                k4 = (sid, pid, it["from"], it["kind"])
                code, lab = it["code"], it["label"]
                if k4 in ign and it["state"] != "ignored":
                    code, lab = "ignored", "무시(반영 대기)"
                rows.append({"series_id": sid, "provider_id": pid, "provider_ko": _PROV.get(pid, pid),
                             "name": (mdcatalog.SERIES_BY_ID.get(sid).name_ko if mdcatalog.SERIES_BY_ID.get(sid) else sid), **it, "code": code, "label": lab,
                             "detected_kst": kst(it.get("detected_at")), "last_attempt_kst": kst(it.get("last_attempt_at")),
                             "next_retry": p.get("next_run_kst") if it["state"] == "open" and p.get("config", {}).get("auto_repair") and p.get("enabled") else None,
                             "auto_repair": bool(p.get("config", {}).get("auto_repair")) and bool(p.get("enabled")),
                             "pending_note": pending.get(k4), "cause": _cause(it)})
        rows.sort(key=lambda r: (r["state"] != "open", r["series_id"], r["from"]), reverse=False)
        c = cache.get("counts") or {}
        summary = {
            "links_with_gaps": c.get("links_with_gaps", 0), "missing": c.get("open_missing", 0), "suspect": c.get("suspect", 0),
            "waiting_provider": sum(1 for r in plan.values() if r.get("status") in ("waiting_provider", "delayed")),
            "recollectable": sum(1 for r in rows if r["state"] == "open"), "filled": c.get("filled", 0), "review": c.get("review", 0),
            "absent": c.get("provider_absent", 0), "ignored": c.get("ignored", 0), "limited": c.get("limited", 0), "at_kst": kst(cache.get("at")),
        }
        scans = S.jobs(self.db, 30)
        return {"summary": summary, "rows": rows[:2000], "states": G.GAP_STATES, "scans": [j for j in scans if j["kind"] in (GAPSCAN_KIND, AUTO_KIND)][:15],
                "links": [{"series_id": r["series_id"], "provider_id": r["provider_id"], "name": r["name"], "provider_ko": r["provider_ko"],
                           "enabled": r["enabled"], "auto_repair": bool(r["config"].get("auto_repair")), "collectable": r["collectable"],
                           "last_date": r["last_date"]} for r in plan.values() if r["status"] != "unsupported"],
                "rules": {"no_external_on_view": "화면은 외부 공급처·NAS 에 연결하지 않습니다(수집 워커가 남긴 마지막 누락 요약).",
                          "holiday": "휴장일·주말·경제통계 미발표 기간은 누락으로 세지 않습니다. 달력이 확인되지 않은 평일은 '누락 의심'(확정 아님).",
                          "repair": "확정 누락은 3회, 누락 의심은 1회까지 자동으로 다시 받고, 그래도 남으면 '관리자 확인 필요'·'원천 자료 없음'."}}

    def scan(self, req: dict[str, Any], by: str | None) -> dict[str, Any]:
        """누락 탐색 요청(외부 호출 없음 — 워커가 NAS 만 읽고 md_gap 기록)."""
        self.auto._check()
        today = datetime.fromtimestamp(self.auto.wall(), KST).date()
        start = str(req.get("start") or (today - timedelta(days=366)).isoformat())[:10]
        end = str(req.get("end") or today.isoformat())[:10]
        date.fromisoformat(start)
        date.fromisoformat(end)
        if start > end:
            raise ValueError("시작일이 종료일보다 늦습니다")
        plan = self.auto.plan_rows()
        if req.get("scope") == "all":
            picked = [r for r in plan if r["last_date"]]
        else:
            ks = {(x["series_id"], x["provider_id"]) for x in (req.get("links") or [])}
            if not ks:
                raise ValueError("탐색할 지표를 고르거나 전체 탐색을 누르세요")
            picked = [r for r in plan if (r["series_id"], r["provider_id"]) in ks]
        if len(picked) > MAX_SCAN_LINKS:
            raise ValueError(f"한 번에 최대 {MAX_SCAN_LINKS}개")
        if not picked:
            return {"job_id": None, "tasks": 0, "note": "NAS 에 자료가 있는 연결이 없습니다(워커 요약 기준)"}
        tasks = [{"series_id": r["series_id"], "provider_id": r["provider_id"], "code": r.get("code"),
                  "store_kind": mdcatalog.SERIES_BY_ID[r["series_id"]].store_kind, "frequency": r["frequency"], "target_from": start,
                  # 공급처 공개 시각 전(기대 최신일 뒤)은 누락으로 보지 않는다 — 오늘·발표 전 자료를 '누락 의심'으로 세지 않기
                  "target_to": min(end, r["expected_date"]) if r.get("expected_date") else end,
                  "priority": -10, "estimate": {"segments": 1}} for r in picked]
        res = S.create_job(self.db, kind=GAPSCAN_KIND, mode="scan", label=f"누락 탐색 {start}~{end}", params={"start": start, "end": end}, tasks=tasks,
                           by=by)
        return {"job_id": res["job_id"], "tasks": res["tasks"], "skipped": res["skipped"], "external_calls": 0}

    def recollect(self, req: dict[str, Any], by: str | None) -> dict[str, Any]:
        """선택 누락 재수집: 연결별로 고른 누락 구간을 감싸는 기간을 '누락 복구' 작업으로(이용조건·중복 작업 검사 그대로)."""
        self.auto._check()
        items = req.get("items") or []
        if not items:
            raise ValueError("다시 받을 누락을 고르세요")
        span: dict[tuple[str, str], list[str]] = {}
        for x in items[:500]:
            k = (str(x["series_id"]), str(x["provider_id"]))
            a, b = str(x["from"])[:10], str(x.get("to") or x["from"])[:10]
            date.fromisoformat(a)
            date.fromisoformat(b)
            cur = span.get(k)
            span[k] = [min(a, cur[0]), max(b, cur[1])] if cur else [a, b]
        plan = {(r["series_id"], r["provider_id"]): r for r in self.auto.plan_rows()}
        ok, refused = [], []
        for k, (a, b) in span.items():
            r = plan.get(k)
            if not r or r["status"] in ("unsupported", "blocked"):
                refused.append({"series_id": k[0], "provider_id": k[1], "reason": (r or {}).get("reason") or "알 수 없는 연결"})
                continue
            ok.append({**r, "target_from": a, "target_to": b})
        # 다시 받기 전에 시도 횟수 제한을 푼다(관리자 명시 요청) — 워커가 반영
        for x in items[:500]:
            A.add_gap_note(self.db, str(x["series_id"]), str(x["provider_id"]), str(x["from"])[:10], str(x.get("kind") or "missing"), "reset", None)
        made = self.auto._enqueue(ok, kind=AUTO_KIND, mode="repair", label="선택 누락 재수집(관리자)", now=self.auto.wall(), lane=4, by=by) if ok else \
            {"job_id": None, "tasks": 0, "skipped": []}
        return {"job_id": made["job_id"], "tasks": made["tasks"], "refused": refused + made["skipped"]}

    def note(self, req: dict[str, Any], action: str) -> dict[str, Any]:
        self.auto._check()
        A.add_gap_note(self.db, str(req.get("series_id") or ""), str(req.get("provider_id") or ""), str(req.get("from") or "")[:10],
                       str(req.get("kind") or "missing"), action, req.get("reason"))
        return {"ok": True, "note": "수집 워커가 다음 확인 때 NAS 누락 기록에 반영합니다(웹은 NAS 에 쓰지 않음)"}

    def history(self, sid: str, pid: str) -> dict[str, Any]:
        ev = S.link_events(self.db, sid, pid, 100, kinds=("gap_scan", "gap_repair", "done", "error", "plan"))
        return {"series_id": sid, "provider_id": pid, "events": [{**e, "at_kst": kst(e["at"])} for e in ev],
                "summary": (A.gaps_cache(self.db).get("links") or {}).get(f"{sid}|{pid}")}


def _cause(it: dict[str, Any]) -> str:
    if it.get("reason"):
        return it["reason"]
    if it["kind"] == "missing":
        return "달력상 개장일(또는 발표 주기상 있어야 할 기간)인데 자료 없음"
    return "달력 미확인 평일에 자료 없음(휴장일일 수 있음)"
