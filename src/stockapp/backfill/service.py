"""과거 데이터 수집 화면·CLI 공통 계층(STOCK-06 5절). 웹은 이것만 부른다.

- 화면 열기·조건 바꾸기·계획 미리보기: 외부 공급처 호출 0, NAS 접속 0(운영 DB 의 작업 상태 + 워커가 남긴 NAS 보유 요약만).
- 수집 요청: OVH bf_job·bf_task 에 대기 작업만 만든다. 실제 수신·NAS 적재는 별도 프로세스(stockapp md-backfill worker).
- NAS 를 읽는 것은 관리자가 누른 버튼(상세보기·NAS 새로고침·야후 이관 미리보기·검증)뿐이고, 읽기 전용·제한시간(MdNasService.read).
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .. import mdcatalog, mdnas
from ..extract.sources import registered
from . import nasview
from . import plan as P
from . import store as S
from .policy import collect_permission, link_datasets

KST = ZoneInfo("Asia/Seoul")
MAX_ITEMS = 120

# 수집 우선순위(STOCK-06 9절, 사용자 지시). 우선순위와 수집 가능 여부는 따로 판단한다.
P1 = {"IDX.KR.KOSPI", "IDX.KR.KOSDAQ", "RATE.KR.BASE", "RATE.KR.KTB3Y", "RATE.KR.KTB10Y", "FX.USDKRW", "IDX.US.DJI", "IDX.US.SPX", "IDX.US.COMP",
      "IDX.US.NDX", "IDX.US.SOX", "IDX.US.VIX", "RATE.US.UST2Y", "RATE.US.UST10Y", "RATE.US.UST30Y", "RATE.US.T10Y2Y", "RATE.US.T10Y3M",
      "CMD.WTI", "CMD.BRENT", "CMD.NATGAS", "CMD.GOLD", "CMD.SILVER", "CMD.COPPER"}
P2_CATS = {"ECO", "FLOW"}
P2 = {"IDX.JP.N225", "IDX.CN.SHCOMP", "IDX.HK.HSI", "IDX.TW.TAIEX", "IDX.DE.DAX", "IDX.GB.FTSE", "FX.USDJPY", "FX.USDCNY", "FX.USDKRW.BOK_BASE",
      "CMD.CORN", "CMD.SOYBEAN", "CMD.WHEAT"}
CAT_KO = {"IDX": "지수", "CMD": "원자재", "FX": "환율", "RATE": "금리", "ECO": "경제통계", "FLOW": "투자자별 매매"}
COUNTRY_KO = {"KR": "한국", "US": "미국", "JP": "일본", "CN": "중국", "HK": "홍콩", "TW": "대만", "DE": "독일", "GB": "영국"}
FREQ_KO = {"D": "일별", "W": "주별", "M": "월별", "Q": "분기별", "A": "연간"}


def priority(sid: str) -> int:
    s = mdcatalog.SERIES_BY_ID[sid]
    if sid in P1:
        return 1
    if sid in P2 or s.category in P2_CATS:
        return 2
    return 3


def kst(ts: int | None) -> str | None:
    return None if not ts else datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d %H:%M")


class BackfillService:
    def __init__(self, *, db: Any, xsvc: Any, hub: Any, md_svc: Any = None, yahoo_path: str | None = None, enabled: bool = True,
                 settings: dict[str, Any] | None = None, wall: Callable[[], float] = time.time) -> None:
        self.db, self.xsvc, self.hub, self.md = db, xsvc, hub, md_svc
        self.yahoo_path = yahoo_path
        self.enabled = enabled
        self.settings = settings or {}
        self.wall = wall
        self.ready = S.has_tables(db)
        self._src = {(s.series_id, s.provider_id): s for s in registered()}

    def today(self) -> date:
        return datetime.fromtimestamp(self.wall(), KST).date()

    def _check(self) -> None:
        if not self.enabled:
            raise PermissionError("과거 데이터 수집 기능이 꺼져 있습니다(STOCKAPP_MD_BACKFILL_ENABLED=0)")
        if not self.ready:
            raise PermissionError("운영 DB 마이그레이션 007(과거 데이터 수집 상태 표)이 아직 적용되지 않았습니다")

    # ------------------------------------------------------------ 대상 목록(외부 호출·NAS 0)
    def targets(self) -> list[dict[str, Any]]:
        cand = self.xsvc.candidates()
        snap = (S.load_meta(self.db, S.META_NAS) or {}).get("links") or {}
        latest = S.latest_by_link(self.db) if self.ready else {}
        ds = link_datasets()
        out = []
        for row in cand["rows"]:
            if row.get("kind") != "series":
                continue
            sid = row["series_id"]
            ser = mdcatalog.SERIES_BY_ID.get(sid)
            if ser is None:
                continue
            for ps in row.get("per_source") or []:
                pid = ps["provider_id"]
                src = self._src.get((sid, pid))
                kind = "migrate" if pid == "yahoo" else ("collect" if pid in P.SUPPORTED_BACKFILL and src is not None and src.cap == "external" else None)
                perm = collect_permission(self.hub, sid, pid, need_collect=(kind == "collect"))
                h = snap.get(f"{sid}|{pid}") or {}
                t = latest.get((sid, pid)) or {}
                block = []
                if kind is None:
                    block.append({"kiwoom": "키움 저장 자료는 수집기 소관(과거 수집 대상 아님)", "toss": "토스는 토스 워커 소관(토스 백필과 분리)"}.get(
                        pid, ps.get("reasons", ["수집 방식 미지원"])[0] if ps.get("reasons") else "수집 방식 미지원"))
                elif ps["state"] not in ("READY",):
                    block += ps.get("reasons") or [ps.get("state_label") or ps["state"]]
                if kind and not perm["ok"]:
                    block += [r for r in perm["reasons"] if r not in block]
                segs = int(t.get("segments_est") or 0)
                out.append({
                    "series_id": sid, "provider_id": pid, "name": ser.name_ko, "code": src.code if src else None, "frequency": ser.frequency,
                    "frequency_ko": FREQ_KO.get(ser.frequency, ser.frequency), "unit": (src.unit if src and src.unit else ser.unit),
                    "category": ser.category, "category_ko": CAT_KO.get(ser.category, ser.category), "country": ser.country,
                    "country_ko": COUNTRY_KO.get(ser.country, ser.country), "core": sid in mdcatalog.CORE15, "priority": priority(sid),
                    "store_kind": ser.store_kind, "official_start": row.get("official_start"), "first_checked_kst": row.get("first_checked_kst"),
                    "dataset": ds.get((sid, pid)), "kind": kind, "ready": ps["state"], "ready_label": ps.get("state_label"),
                    "terms_ok": perm["ok"], "terms_reasons": perm["reasons"], "conditions": perm["conditions"],
                    "collectable": bool(kind) and not block, "blocked": block,
                    "nas_rows": h.get("rows"), "nas_first": h.get("first"), "nas_last": h.get("last"), "gaps_open": h.get("gaps_open"),
                    "nas_at_kst": kst(h.get("at")), "task_id": t.get("id"), "job_id": t.get("job_id"), "state": t.get("state") or "none",
                    "state_label": t.get("state_label") or ("NAS 보유" if h.get("rows") else "미수집"),
                    "progress": (min(100, int(int(t.get("segments_done") or 0) * 100 / segs)) if segs else (100 if t.get("state") == "done" else 0)),
                    "last_ok_kst": kst(t.get("last_ok_at")), "error": t.get("last_error"), "provider_end": t.get("provider_end"),
                })
        out.sort(key=lambda r: (r["priority"], not r["core"], r["series_id"], r["provider_id"]))
        return out

    def overview(self) -> dict[str, Any]:
        rows = self.targets()
        snap = S.load_meta(self.db, S.META_NAS) or {}
        tables = snap.get("tables") or {}
        cnt: dict[str, int] = {}
        for r in rows:
            cnt[r["state"]] = cnt.get(r["state"], 0) + 1
        ok_ext, why = self.xsvc.external_allowed()
        return {
            "summary": {
                "series_total": len(mdcatalog.SERIES), "links_total": len(rows),
                "series_without_source": len(mdcatalog.SERIES) - len({r["series_id"] for r in rows}),
                "collectable": sum(r["collectable"] for r in rows), "queued": cnt.get("queued", 0) + cnt.get("paused", 0) + cnt.get("waiting_nas", 0),
                "running": cnt.get("running", 0), "done": cnt.get("done", 0), "partial": cnt.get("partial", 0), "failed": cnt.get("failed", 0),
                "terms_needed": sum(1 for r in rows if r["kind"] and not r["terms_ok"]),
                "nas_rows": sum(int(r["nas_rows"] or 0) for r in rows), "nas_bytes": sum(int((v or {}).get("bytes") or 0) for v in tables.values()) or None,
                "nas_at_kst": kst(snap.get("at")),
            },
            "summary_rules": {
                "collectable": "수집 가능 = 수집 방식 지원(한투·공공데이터·ECOS·FRED 외부 수집, 야후는 기존 자료 이관) + 적재 준비 READY "
                               "+ 공급처 기본 이용 정책이 저장·수집을 막지 않음(관리자 입력 불필요)",
                "nas_rows": "NAS 저장 건수 = 수집 워커·관리자 새로고침이 마지막으로 센 md_* 건수(화면을 열 때 NAS 에 연결하지 않음)",
                "nas_bytes": "NAS 저장 용량 = md_* 표 information_schema 추정(InnoDB)",
                "count_basis": "목록은 표준 지표 × 공급처 연결 단위(같은 지표도 공급처마다 따로 저장, 덮어쓰지 않음)",
            },
            "rows": rows, "jobs": S.jobs(self.db, 20) if self.ready else [], "worker": S.worker_state(self.db) if self.ready else {"alive": False},
            "periods": [{"id": k, "label": v[0]} for k, v in P.PERIODS.items()], "modes": [{"id": k, "label": v} for k, v in P.MODES.items()],
            "profiles": {k: {"seg_days_daily": v.seg_days_daily, "seg_days_low": v.seg_days_low, "min_interval_s": v.min_interval_s,
                             "daily_cap": v.daily_cap, "note": v.note} for k, v in P.PROFILES.items()},
            "external_allowed": ok_ext, "external_blocked_reason": why, "enabled": self.enabled, "ready": self.ready,
            "nas_configured": bool(self.md and self.md.configured), "settings": self.settings, "now_kst": kst(int(self.wall())),
            "calls_today": (S.load_meta(self.db, S.META_CALLS) or {}),
        }

    # ------------------------------------------------------------ 계획 미리보기(외부 호출·NAS 0)
    def plan(self, req: dict[str, Any]) -> dict[str, Any]:
        period = str(req.get("period") or "all")
        mode = str(req.get("mode") or "full")
        if mode not in P.MODES:
            raise ValueError(f"알 수 없는 수집 방식: {mode}")
        scope = str(req.get("scope") or "selected")
        rows = self.targets()
        by = {(r["series_id"], r["provider_id"]): r for r in rows}
        if scope == "collectable":
            picked = [r for r in rows if r["collectable"]]
        elif scope == "missing":
            picked = [r for r in rows if r["collectable"] and not r["nas_rows"]]
        elif scope == "gaps":
            picked = [r for r in rows if r["collectable"] and (r["gaps_open"] or 0) > 0]
            mode = "gaps"
        elif scope == "failed":
            picked = [r for r in rows if r["state"] in ("failed", "partial")]
        else:
            links = req.get("links") or []
            if not isinstance(links, list) or not links:
                raise ValueError("수집할 지표를 하나 이상 고르세요")
            picked = []
            for x in links[:MAX_ITEMS + 1]:
                k = (str(x.get("series_id")), str(x.get("provider_id")))
                if k not in by:
                    raise ValueError(f"알 수 없는 연결: {k[0]} / {k[1]}")
                picked.append(by[k])
        if len(picked) > MAX_ITEMS:
            raise ValueError(f"한 번에 최대 {MAX_ITEMS}개 연결")
        today = self.today()
        items, blocked = [], []
        act = S.active_links(self.db) if self.ready else {}
        for r in picked:
            k = (r["series_id"], r["provider_id"])
            if not r["collectable"]:
                blocked.append({**_brief(r), "reasons": r["blocked"] or ["수집 대상 아님"]})
                continue
            if k in act:
                blocked.append({**_brief(r), "reasons": [f"진행 중 작업 {act[k]['job_id']} 있음(중복 실행 방지)"]})
                continue
            if r["kind"] == "migrate":
                ys = self._yahoo_src().get(r["code"] or "") or {}
                if not ys.get("rows"):
                    blocked.append({**_brief(r), "reasons": ["yahoo.db 에 이 종목 자료 없음"]})
                    continue
                a, b = ys.get("first") or "1990-01-01", ys.get("last") or today.isoformat()
                est = {"segments": max(1, (date.fromisoformat(b) - date.fromisoformat(a)).days // 366 + 1), "calls": 0,
                       "rows_est": int(ys.get("rows") or 0), "seconds_est": 5}
                items.append({**_brief(r), "kind": "migrate", "target_from": a, "target_to": b, "mode": "full", "estimate": est,
                              "bytes_est": P.bytes_estimate("daily", est["rows_est"]), "conditions": r["conditions"],
                              "priority": r["priority"], "store_kind": r["store_kind"], "frequency": r["frequency"], "code": r["code"]})
                continue
            src = self._src[k]
            a, b, probe = P.resolve_period(period, today, start=req.get("start"), end=req.get("end"), official_start=r["official_start"] or src.official_start,
                                           pid=r["provider_id"])
            est = P.estimate(r["provider_id"], r["frequency"], a, b)
            if mode == "missing_only" and r["nas_first"] and r["nas_last"]:
                note = f"NAS 보유 {r['nas_first']}~{r['nas_last']} 구간은 외부 호출 없이 건너뜀(누락 구간 제외)"
            else:
                note = None
            items.append({**_brief(r), "kind": "collect", "target_from": a, "target_to": b, "probe_end": probe, "mode": mode, "estimate": est,
                          "bytes_est": P.bytes_estimate(r["store_kind"], est["rows_est"]), "conditions": r["conditions"], "note": note,
                          "priority": r["priority"], "store_kind": r["store_kind"], "frequency": r["frequency"], "code": r["code"]})
        items.sort(key=lambda x: (x["priority"], x["series_id"]))
        summ = P.summarize([i for i in items if i["kind"] == "collect"])
        summ["bytes_est"] = sum(i["bytes_est"] for i in items)
        summ["migrate_rows"] = sum(i["estimate"]["rows_est"] for i in items if i["kind"] == "migrate")
        return {"period": period, "period_label": P.PERIODS.get(period, ("?",))[0], "mode": mode, "mode_label": P.MODES[mode], "scope": scope,
                "items": items, "blocked": blocked, "summary": summ, "external_calls_now": 0,
                "note": "계획 미리보기는 외부 공급처·NAS 에 연결하지 않습니다. 실제 수신·적재는 수집 워커가 공급처별 호출 간격·하루 상한을 지키며 진행합니다."}

    def _yahoo_src(self) -> dict[str, dict[str, Any]]:
        """yahoo.db 종목별 건수·기간(OVH 파일 읽기 전용, 외부·NAS 0)."""
        from . import yahoo_migrate as Y

        try:
            ro = Y.YahooRO(self.yahoo_path or "")
        except (FileNotFoundError, OSError):
            return {}
        try:
            return {k: {"rows": int(v["n"] or 0), "first": v["a"], "last": v["b"]} for k, v in ro.summary().items()}
        except Exception:  # noqa: BLE001
            return {}
        finally:
            ro.close()

    def enqueue(self, req: dict[str, Any], by: str | None) -> dict[str, Any]:
        self._check()
        p = self.plan(req)
        if not p["items"]:
            raise ValueError("수집할 수 있는 항목이 없습니다: " + "; ".join(f"{b['name']}({b['provider_id']}): {b['reasons'][0]}" for b in p["blocked"][:5]))
        label = str(req.get("label") or f"{p['period_label']} · {p['mode_label'][:20]} · {len(p['items'])}개")
        tasks = [{**i, "mode": i["mode"]} for i in p["items"]]
        r = S.create_job(self.db, kind="migrate" if all(i["kind"] == "migrate" for i in tasks) else "collect", mode=p["mode"], label=label,
                         params={"period": p["period"], "mode": p["mode"], "scope": p["scope"], "start": req.get("start"), "end": req.get("end")},
                         tasks=tasks, by=by, now=int(self.wall()))
        r["blocked"] = p["blocked"]
        r["worker"] = S.worker_state(self.db)
        if not r["worker"].get("alive"):
            r["note"] = "수집 워커가 실행 중이 아닙니다 — 작업은 대기열에 남고, 워커(stockapp md-backfill worker)를 켜면 시작합니다"
        return r

    def control(self, job_id: str, action: str) -> dict[str, Any]:
        self._check()
        if not S.job(self.db, job_id):
            raise KeyError(job_id)
        fn = {"pause": S.pause, "resume": S.resume, "stop": S.stop, "retry": S.retry_failed}.get(action)
        if fn is None:
            raise ValueError("알 수 없는 동작")
        n = fn(self.db, job_id)
        st = S.refresh_job(self.db, job_id) if action in ("retry",) else (S.job(self.db, job_id) or {}).get("state")
        return {"job_id": job_id, "action": action, "tasks_changed": n, "state": st}

    def job_detail(self, job_id: str) -> dict[str, Any]:
        j = S.job(self.db, job_id)
        if not j:
            raise KeyError(job_id)
        j["state_label"] = S.JOB_STATES.get(j["state"], j["state"])
        return {"job": j, "tasks": S.tasks(self.db, job_id=job_id)}

    # ------------------------------------------------------------ 지표 상세(로컬) + NAS 읽기(관리자 버튼)
    def detail(self, sid: str, pid: str) -> dict[str, Any]:
        ser = mdcatalog.SERIES_BY_ID.get(sid)
        if ser is None:
            raise KeyError(sid)
        rows = [r for r in self.targets() if r["series_id"] == sid and r["provider_id"] == pid]
        if not rows:
            raise KeyError(f"{sid}/{pid}")
        meta = mdcatalog.indicator_meta(sid)
        tasks = S.tasks(self.db, series_id=sid, limit=50) if self.ready else []
        tasks = [t for t in tasks if t["provider_id"] == pid]
        evs = S.link_events(self.db, sid, pid, 100) if self.ready else []
        return {"row": rows[0], "series": {"name": ser.name_ko, "name_en": ser.name_en, "unit": ser.unit, "market": ser.market, "currency": ser.currency,
                                           "price_type": ser.price_type, "purpose": ser.purpose, "note": ser.note, "tz": ser.tz,
                                           "description": getattr(ser, "description", "") or meta.get("description"), "meta": meta},
                "tasks": tasks, "events": evs, "errors": [e for e in evs if e["kind"] in ("error", "nas_down")][:30],
                "last_ok_kst": kst(max((int(t["last_ok_at"]) for t in tasks if t.get("last_ok_at")), default=0) or None)}

    def _nas_read(self, fn: Callable[[Any, float, Any], Any]) -> Any:
        if self.md is None:
            raise PermissionError("NAS 기능 없음")
        return self.md.read(fn)

    def detail_nas(self, sid: str, pid: str, what: str, args: dict[str, Any]) -> dict[str, Any]:
        if what == "summary":
            return self._nas_read(lambda nas, ls, k: nasview.summary(nas, sid, pid, limit_s=ls, killer=k))
        if what == "page":
            return self._nas_read(lambda nas, ls, k: nasview.page(nas, sid, pid, before=args.get("before"), after=args.get("after"),
                                                                 limit=int(args.get("limit") or 50), limit_s=ls, killer=k))
        if what == "chart":
            end = str(args.get("end") or self.today().isoformat())
            start = str(args.get("start") or "1990-01-01")
            return self._nas_read(lambda nas, ls, k: nasview.chart(nas, sid, pid, start, end, max_points=int(args.get("points") or 600), limit_s=ls, killer=k))
        raise ValueError("알 수 없는 조회")

    def refresh_snapshot(self) -> dict[str, Any]:
        from .engine import nas_snapshot

        snap = self._nas_read(lambda nas, ls, k: nas_snapshot(nas, killer=k, limit_s=ls))
        S.save_meta(self.db, S.META_NAS, snap)
        return {"ok": True, "links": len(snap["links"]), "at_kst": kst(snap["at"])}

    # ------------------------------------------------------------ 보유 분봉 → 일별 집계(STOCK-FIX-02). 웹은 미리보기(읽기)와 대기열 만들기만
    def convert_preview(self, req: dict[str, Any]) -> dict[str, Any]:
        from . import convert as C

        C.check_request(req)
        now = int(self.wall())
        r = self._nas_read(lambda nas, ls, k: C.preview(lambda sql, p=(): mdnas.timed_query(nas, sql, p, limit_s=ls, killer=k), db=self.db, hub=self.hub, now=now,
                                                        code=str(self.settings.get("index_code") or "001"), req=req))
        return {**r, "generated_kst": kst(now)}

    def convert_enqueue(self, req: dict[str, Any], by: str | None) -> dict[str, Any]:
        from . import convert as C

        self._check()
        return C.enqueue(self.db, self.hub, req, by=by, now=int(self.wall()), today=self.today())

    # ------------------------------------------------------------ 야후 이관(미리보기·검증은 읽기만)
    def yahoo_preview(self, *, with_nas: bool = True) -> dict[str, Any]:
        from . import yahoo_migrate as Y

        if not self.yahoo_path:
            raise FileNotFoundError("yahoo.db 경로 없음")
        now = int(self.wall())
        nas_err = None
        res = None
        if with_nas and self.md is not None and self.md.configured:
            try:
                res = self._nas_read(lambda nas, ls, k: Y.preview(self.yahoo_path, nas, now=now, today=self.today()))
            except Exception as e:  # noqa: BLE001 - NAS 실패는 원본 미리보기만
                nas_err = getattr(e, "kind", type(e).__name__)
        if res is None:
            res = Y.preview(self.yahoo_path, None, now=now, today=self.today())
        res["nas_error"] = nas_err
        res["terms"] = {s["series_id"]: collect_permission(self.hub, s["series_id"], "yahoo", need_collect=False) for s in res["symbols"]}
        res["terms_ok"] = all(v["ok"] for v in res["terms"].values())
        res["generated_kst"] = kst(now)
        return res

    def yahoo_verify(self) -> dict[str, Any]:
        from . import yahoo_migrate as Y

        now = int(self.wall())
        r = self._nas_read(lambda nas, ls, k: Y.verify(self.yahoo_path or "", nas, now=now, today=self.today()))
        r["generated_kst"] = kst(now)
        return r


def _brief(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in ("series_id", "provider_id", "name", "frequency")}
