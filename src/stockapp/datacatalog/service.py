"""데이터 사전 서비스(STOCK-09).

- 화면(GET)은 운영 DB 의 집계(dc_*)와 등록부·자동 수집 상태·마지막 NAS 확인 결과만 읽는다. NAS·외부 접속 없음.
- 집계(refresh)는 관리자 버튼·CLI·NAS 상태 확인 뒤에만 별도 스레드로 돌고 NAS 는 읽기만 한다.
- 지표 정의는 mdcatalog, 이용조건은 provider_hub, 수집 상태는 autocollect 에서 가져온다(여기서 다시 정의하지 않음).
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .. import mdcatalog as M
from .. import provider_policy as PP
from .. import provider_registry as R
from .. import sysdiag
from ..analysis import state as AS
from ..autocollect import state as AC
from ..autocollect.markets import MARKET_BY_ID, market_for
from ..backfill import store as BS
from ..backfill.policy import link_datasets
from ..josa import josa
from ..mdnas import NasUnavailable, safe_error
from ..timeutil import KST, kst
from . import coverage as C
from . import helptext as H
from . import items as I
from . import policyhelp

META = "dc.refresh"
FULL_EVERY_S = 7 * 86400        # 증분 집계가 놓칠 수 있는 '중간 구간 채움'을 맞추려고 일주일에 한 번은 처음부터 다시 읽음
RESTRICT_ITEMS = ("long_term", "auto_collect")
TERMS_KO = dict(R.TERMS_ITEMS)
OTHER_PROV = {"internal": "이 서비스에서 생성"}
AI_INPUT = ("DS.SIMILAR", "DS.EVENT")
PLANNED_SERIES = ("투자기법 연계(STOCK-14)", "시뮬레이션(STOCK-15)")


class Busy(RuntimeError):
    pass


def _prov(pid: str) -> str:
    p = R.BY_ID.get(pid)
    return OTHER_PROV.get(pid) or (p.name if p is not None else pid)


class CatalogService:
    def __init__(self, *, db: Any, settings: Any, md_svc: Any, hub: Any, analysis_cfg: dict[str, Any], auto_rows: Callable[[], list[dict[str, Any]]] | None = None,
                 auto_info: Callable[[], dict[str, Any]] | None = None, storage: Callable[[], dict[str, Any]] | None = None, keep_days: Callable[[], int] | None = None,
                 paths: dict[str, str | None] | None = None, open_db: Callable[[], Any] | None = None, wall: Callable[[], float] = time.time) -> None:
        self.db, self.s, self.md, self.hub, self.acfg = db, settings, md_svc, hub, analysis_cfg
        self.auto_rows, self.auto_info, self.storage, self.keep_days = auto_rows, auto_info, storage, keep_days
        self.paths, self.open_db, self.wall = paths or {}, open_db, wall
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._progress = ""
        self.series = {s.series_id: s for s in M.SERIES}
        self.links: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for m in M.series_sources():
            self.links[m["series_id"]].append(m)
        self.ds = link_datasets()

    # ------------------------------------------------------------ 집계
    def status(self) -> dict[str, Any]:
        m = BS.load_meta(self.db, META) or {}
        return {"running": self._thread is not None and self._thread.is_alive(), "progress": self._progress, "at_kst": kst(m["at"]) if m.get("at") else None,
                "full_at_kst": kst(m["full_at"]) if m.get("full_at") else None, **{k: m.get(k) for k in ("ok", "nas", "errors", "changed", "ms")}}

    def refresh(self, *, full: bool = False, wait: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise Busy("이미 집계하고 있습니다")
            self._progress = "시작"
            self._thread = threading.Thread(target=self._run, args=(full,), name="data-catalog", daemon=True)
            self._thread.start()
        if wait:
            self._thread.join()
        return self.status()

    def _run(self, full: bool) -> None:
        db = self.open_db() if self.open_db else self.db
        t0, now = time.monotonic(), int(self.wall())
        prev = BS.load_meta(db, META) or {}
        full = full or now - int(prev.get("full_at") or 0) > FULL_EVERY_S

        def say(m: str) -> None:
            self._progress = m
        out: dict[str, Any] = {"at": now, "full_at": prev.get("full_at"), "ok": False, "nas": "확인 안 함", "errors": {}}
        try:
            b = C.Builder(db, now=now, full=full, progress=say)
            out["errors"].update(b.local(self.paths)["errors"])
            try:
                r = self.md.read(b.nas)
                out["errors"].update(r["errors"])
                out["nas"] = "일부 실패" if r["errors"] else "정상"
                if full and not r["errors"]:
                    out["full_at"] = now
            except NasUnavailable as e:
                out["nas"] = {"disabled": "NAS 기능 꺼짐", "not_configured": "NAS 접속 정보 미설정"}.get(e.kind, "NAS 연결 실패(이전 집계 유지)")
            out["ok"] = not out["errors"] and out["nas"] == "정상"
            out["changed"] = b.changed
        except Exception as e:  # noqa: BLE001
            out["errors"]["집계"] = safe_error(e)[:200]
        finally:
            out["ms"] = int((time.monotonic() - t0) * 1000)
            try:
                BS.save_meta(db, META, out)
            finally:
                self._progress = ""
                if db is not self.db:
                    db.close()

    # ------------------------------------------------------------ 공통 재료(요청마다 한 번 읽음)
    def _ctx(self) -> dict[str, Any]:
        cov = C.Coverage(self.db)
        for sid, s in self.series.items():
            if s.frequency == "D":
                cov.peers[market_for(sid)].append(sid)
        for d in I.DATASETS:
            if d.market and d.freq in ("D", "1m") and d.id != "DS.CALENDAR":
                cov.peers[d.market].append(d.id)
        rows = {}
        if self.auto_rows is not None:
            rows = {(r["series_id"], r["provider_id"]): r for r in self.auto_rows()}
        gaps = {k: v.get("items") or [] for k, v in (AC.gaps_cache(self.db).get("links") or {}).items()} if rows else {}
        terms: dict[tuple[str, str], dict[str, Any]] = {}
        tcache: dict[str, Any] = {}
        for (sid, pid), ds in self.ds.items():
            tcache.setdefault(pid, self.hub.terms(pid))
            terms[(sid, pid)] = {k: self.hub.terms_effective(pid, k, ds, terms=tcache[pid]) for k in (*RESTRICT_ITEMS, "external_ai", "public")}
        saved = self.md.saved()
        return {"cov": cov, "plan": rows, "gaps": gaps, "terms": terms, "saved": saved, "today": datetime.fromtimestamp(self.wall(), KST).date()}

    def _all(self) -> list[str]:
        return [*self.series, *I.DATASET_BY_ID]

    def _judge(self, item: str, ctx: dict[str, Any]) -> dict[str, Any]:
        """판정에 쓸 시장·주기·시작일·마지막 예정일."""
        s = self.series.get(item)
        checked = [r["checked_at"] for r in ctx["cov"].states.get(item, [])]
        base = ctx["today"]
        if checked:       # 집계한 뒤에 생긴 자료를 누락으로 보지 않는다
            base = min(base, datetime.fromtimestamp(max(checked), KST).date())
        if s is None:
            d = I.DATASET_BY_ID[item]
            return {"market": d.market, "freq": d.freq, "start": None, "upto": (base - timedelta(days=1)).isoformat(), "excused": []}
        rows = [ctx["plan"].get((item, m["provider_id"])) or {} for m in self.links[item]]
        exp = max((r["expected_date"] for r in rows if r.get("expected_date")), default=None)
        lag = (base - timedelta(days=C.LAG[s.frequency])).isoformat()
        exc = [(g["from"], g["to"]) for m in self.links[item] for g in ctx["gaps"].get(f"{item}|{m['provider_id']}", []) if g.get("state") in ("provider_absent", "ignored")]
        return {"market": market_for(item), "freq": s.frequency, "start": C.clean_start(M.indicator_meta(item)["official_start"]), "upto": min(exp or lag, base.isoformat()), "excused": exc}

    def _name(self, item: str) -> str:
        return self.series[item].name_ko if item in self.series else I.DATASET_BY_ID[item].name

    def _row(self, item: str, ctx: dict[str, Any]) -> dict[str, Any]:
        cov, s, d = ctx["cov"], self.series.get(item), I.DATASET_BY_ID.get(item)
        sts = [r for r in cov.states.get(item, []) if r["first_date"] or r["rows_n"]]
        first, last = min((r["first_date"] for r in sts if r["first_date"]), default=None), max((r["last_date"] for r in sts if r["last_date"]), default=None)
        held = bool(sts)

        def total(store: str) -> int | None:
            xs = [r["rows_n"] for r in sts if r["store"] == store]
            return None if any(x is None for x in xs) else sum(xs)
        plan = [ctx["plan"].get((item, m["provider_id"])) or {} for m in self.links.get(item, [])]
        j = self._judge(item, ctx)
        ms = [cov.month_status(item, m, **j) for m in C.month_iter(first, j["upto"])] if first and j["freq"] != "E" and item != "DS.FEATURE" else []
        miss = [x for m in ms for x in m["missing"]]
        inner = [x for x in miss if first and last and first < x < last]
        tail = [x for x in miss if last and x > last]
        unknown = any(m["status"] == "unknown" for m in ms)
        if not held:
            fresh = "none"
        elif j["freq"] == "E" or item == "DS.FEATURE" or not last:
            fresh = "na"
        elif last >= j["upto"] or not tail and (j["freq"] in ("M", "Q", "W") or not unknown):
            fresh = "latest"
        elif len(tail) > 1:
            fresh = "delayed"
        elif tail:
            fresh = "latest"        # 마지막 하루는 수집 시각 차이일 수 있음
        else:
            fresh = "delayed" if (date.fromisoformat(j["upto"]) - date.fromisoformat(last)).days > 5 else "latest"
        t = [ctx["terms"].get((item, m["provider_id"])) for m in self.links.get(item, [])]
        limits = sorted({TERMS_KO[k] for k in RESTRICT_ITEMS if t and not any(x and x[k]["permitted"] for x in t)})
        ai = bool(t) and any(x and x["external_ai"]["permitted"] for x in t)
        return {"id": item, "kind": "series" if s else "dataset", "name": self._name(item), "categories": list(I.series_cats(s) if s else d.cats),
                "frequency": I.FREQ_KO[s.frequency if s else d.freq], "unit": s.unit if s else d.unit,
                "providers": [{"id": p, "name": _prov(p)} for p in ([m["provider_id"] for m in self.links[item]] if s else d.providers)],
                "held": held, "first": first, "last": last, "nas_rows": total("nas"), "ovh_rows": total("ovh"),
                "stores": sorted({r["store"] for r in sts}), "collecting": any(p.get("enabled") for p in plan) if s else None, "freshness": fresh,
                "missing_days": len(inner), "gap_state": "none" if not held else ("unknown" if unknown and not inner else ("yes" if inner else "no")) if ms else "na",
                "limits": limits, "ai_allowed": ai, "core": item in M.CORE15}

    # ------------------------------------------------------------ 목록·요약
    def overview(self) -> dict[str, Any]:
        ctx = self._ctx()
        rows = [self._row(i, ctx) for i in self._all()]
        ser = [r for r in rows if r["kind"] == "series"]
        links = [m for ms in self.links.values() for m in ms]
        plan = ctx["plan"].values()
        st = self.storage() if self.storage else None
        cnt = lambda f, xs=rows: sum(1 for r in xs if f(r))  # noqa: E731
        nas = next((x for x in (st or []) if x["name"].startswith("NAS")), {})
        ovh = next((x for x in (st or []) if x["name"] == "OVH SQLite"), {})
        return {
            "status": self.status(),
            "summary": {
                "registered": len(rows), "held": cnt(lambda r: r["held"]), "not_held": cnt(lambda r: not r["held"]), "collecting": cnt(lambda r: r["collecting"], ser),
                "latest": cnt(lambda r: r["freshness"] == "latest"), "delayed": cnt(lambda r: r["freshness"] == "delayed"), "gaps": cnt(lambda r: r["gap_state"] == "yes"),
                "gap_unknown": cnt(lambda r: r["gap_state"] == "unknown"), "limited": cnt(lambda r: r["limits"]),
                "series": len(ser), "series_held": cnt(lambda r: r["held"], ser), "datasets": len(rows) - len(ser), "links": len(links),
                "providers": len({m["provider_id"] for m in links}), "candidates": sum(1 for p in plan if p.get("collectable") and not p.get("enabled")) if ctx["plan"] else None,
                "nas_rows": nas.get("rows"), "nas_bytes": nas.get("bytes"), "ovh_bytes": ovh.get("bytes"), "nas_checked_kst": nas.get("checked_kst")},
            "definitions": {
                "registered": "표준 지표와 저장 자료 묶음을 합한 수입니다. 등록되어 있어도 아직 받지 않았을 수 있습니다.", "series": "같은 지표를 여러 공급처가 줘도 하나로 셉니다.",
                "links": "지표마다 받을 수 있는 공급처를 모두 센 수라 지표 수보다 많습니다.", "candidates": "지금 받을 수 있는데 자동 수집을 켜지 않은 연결입니다.",
                "rows": "NAS 표 전체의 추정 건수(데이터베이스 통계)입니다."},
            "categories": [{"name": c, "registered": cnt(lambda r, c=c: c in r["categories"]), "held": cnt(lambda r, c=c: c in r["categories"] and r["held"])} for c in I.CATEGORIES],
            "items": rows}

    # ------------------------------------------------------------ 연도·월·일
    def years(self, y0: int, y1: int, category: str | None = None) -> dict[str, Any]:
        ctx = self._ctx()
        now_y = ctx["today"].year
        y0, y1 = max(1950, min(y0, y1)), min(now_y, max(y0, y1))
        out = []
        for i in self._all():
            s = self.series.get(i)
            cats = I.series_cats(s) if s else I.DATASET_BY_ID[i].cats
            j = self._judge(i, ctx)
            if category and category not in cats or j["freq"] == "E" or i == "DS.FEATURE":
                continue
            ys = [ctx["cov"].year_status(i, y, **j) for y in range(y0, y1 + 1)]
            out.append({"id": i, "name": self._name(i), "categories": list(cats), "frequency": I.FREQ_KO[j["freq"]],
                        "years": [{k: y[k] for k in ("year", "status", "days", "missing", "basis")} for y in ys]})
        return {"years": list(range(y0, y1 + 1)), "rows": out, "legend": [{"id": k, "label": v[0], "icon": v[1]} for k, v in C.STATUS.items()], "basis_label": C.EXP_NOTE,
                "status": self.status(), "note": "사건, 이야기, 분석 결과처럼 날마다 생기는 자료가 아닌 항목은 이 표에 넣지 않습니다. 분봉은 그날 자료가 있는지만 보고 하루 안의 빈 시간은 판정하지 않습니다."}

    def months(self, item: str, year: int) -> dict[str, Any]:
        self._known(item)
        ctx = self._ctx()
        j = self._judge(item, ctx)
        y = ctx["cov"].year_status(item, year, **j)
        for m in y["months"]:
            m.update(self._days(ctx["cov"], item, m, j))
        return {"id": item, "name": self._name(item), **y, "basis_label": C.EXP_NOTE, "upto": j["upto"], "official_start": j["start"],
                "market": MARKET_BY_ID[j["market"]].name if j["market"] in MARKET_BY_ID else None}

    @staticmethod
    def _days(cov: C.Coverage, item: str, m: dict[str, Any], j: dict[str, Any]) -> dict[str, Any]:
        """달력 칸: have 있음 · missing 빠짐 · closed 휴장 · unknown 확인 불가 · off 해당 없음."""
        mon, have, miss = m["month"], cov.union(item).get(m["month"], 0), set(m["missing"])
        rng, wd = C.range_mask(mon, j["start"], j["upto"]), C.weekday_mask(mon)
        cells = []
        for d in C.mask_days(mon, C.range_mask(mon, None, None)):
            b = C.bit(d)
            c = "have" if have & b else "missing" if d in miss else "off" if not rng & b or j["freq"] not in ("D", "1m") else \
                "unknown" if m["basis"] == "none" and wd & b else "closed"
            cells.append({"date": d, "state": c})
        return {"cells": cells}

    def _known(self, item: str) -> None:
        if item not in self.series and item not in I.DATASET_BY_ID:
            raise KeyError(item)

    # ------------------------------------------------------------ 상세
    def detail(self, item: str) -> dict[str, Any]:
        self._known(item)
        ctx = self._ctx()
        row = self._row(item, ctx)
        s, d = self.series.get(item), I.DATASET_BY_ID.get(item)
        j = self._judge(item, ctx)
        y1 = ctx["today"].year
        yrs = [ctx["cov"].year_status(item, y, **j) for y in range(int(row["first"][:4]), y1 + 1)] if row["first"] and j["freq"] != "E" and item != "DS.FEATURE" else []
        gaps = [x for y in yrs for m in y["months"] for x in m["missing"] if row["first"] < x < (row["last"] or "")]
        hold = [{"provider": _prov(r["provider_id"]), "store": "NAS" if r["store"] == "nas" else "OVHCloud", "rows": r["rows_n"], "first": r["first_date"], "last": r["last_date"],
                 "changed_kst": kst(r["changed_at"]) if r["changed_at"] else None, "checked_kst": kst(r["checked_at"]), "basis": r["basis"]}
                for r in ctx["cov"].states.get(item, [])]
        fn = self._series_detail if s else self._dataset_detail
        return {**row, **fn(item, ctx), "holdings": hold, "years": [{k: y[k] for k in ("year", "status", "days", "missing", "basis")} for y in yrs],
                "gap_ranges": _ranges(gaps, ctx["cov"], item)[:30], "legend": [{"id": k, "label": v[0], "icon": v[1]} for k, v in C.STATUS.items()], "basis_label": C.EXP_NOTE,
                "judged_upto": j["upto"], "changed_kst": max((h["changed_kst"] for h in hold if h["changed_kst"]), default=None), "general_note": H.GENERAL_NOTE,
                "flow": self.flow(item, ctx), "refresh": self.status()}

    def _tech(self, tables: list[tuple[str, str]], formula: str, origin: bool, collect: list[str], analyze: list[str]) -> dict[str, Any]:
        defs = I.table_defs()
        return {"tables": [{"db": db, "table": t, "columns": (defs.get(t) or {}).get("columns", []), "key": (defs.get(t) or {}).get("pk", [])} for db, t in tables],
                "origin": "원본" if origin else "계산해서 만든 자료(파생)", "formula": formula or "공급처가 준 값을 그대로 저장", "collect_modules": collect, "analysis_modules": analyze}

    @staticmethod
    def _policy(key: str | None) -> dict[str, Any]:
        r = next((x for x in M.RETENTION if x.dataset_key == key), None)
        return {} if r is None else {"now_ovh": r.current_local, "now_nas": r.current_nas, "reco_ovh": r.recommended_local, "reco_nas": r.recommended_nas, "state": r.current_state, "basis": r.basis}

    def _used(self, sid: str) -> list[dict[str, str]]:
        """지표가 실제로 쓰이는 곳. 분석 코드의 지표 목록·유사 시장 설정에서 읽는다."""
        out = []
        g = [label for _k, label, xs in AS.GROUPS if sid in xs] + (["경제통계"] if sid in {x for x, _ in AS.ECO} else [])
        if g and self.s.md_analysis_enabled:
            out.append({"label": f"시장 상태 요약({', '.join(g)})", "path": "/stories/similar", "kind": "analysis"})
        members = {k.split("#")[0] for v in self.acfg["groups"].values() for k in v}
        if sid in members and self.s.md_analysis_enabled:
            out.append({"label": "과거 유사 시장 비교", "path": "/stories/similar", "kind": "analysis"})
        elif sid in self.acfg["substitutes"].values() and self.s.md_analysis_enabled:
            main = next(k for k, v in self.acfg["substitutes"].items() if v == sid)
            out.append({"label": f"과거 유사 시장 비교({josa(self.series[main].name_ko, '을', '를')} 못 쓸 때 대신)", "path": "/stories/similar", "kind": "analysis"})
        if g and self.s.md_analysis_enabled and self.s.md_story_enabled:
            out.append({"label": "오늘의 시장 이야기", "path": "/stories", "kind": "screen"})
        return out

    @staticmethod
    def _guide(pid: str, t: dict[str, Any] | None) -> dict[str, Any]:
        """공급처 기본 이용안내와 이 지표에 걸린 저장 조건·제한·확인할 항목(읽기 전용)."""
        d = PP.DEFAULTS.get(pid) or {}
        t = t or {}
        why = [x for x in (PP.block_reason(t[k]) for k in RESTRICT_ITEMS if k in t) if x]
        return {"guide": d.get("summary"), "guide_url": d.get("url"), "conditions": [t[k]["restriction"] for k in RESTRICT_ITEMS if k in t and t[k]["permitted"] and t[k]["restriction"]],
                "restricted": [x for x in why if " 제한:" in x], "to_confirm": [x for x in why if " 확인 필요:" in x],
                "external": " · ".join(f"{TERMS_KO[k]} {PP.use_label(t[k])}" for k in ("external_ai", "public") if k in t)}

    def _series_detail(self, sid: str, ctx: dict[str, Any]) -> dict[str, Any]:
        s, meta = self.series[sid], M.indicator_meta(sid)
        up, down, rel, caution = H.HELP[sid]
        srcs = []
        for m in self.links[sid]:
            p = ctx["plan"].get((sid, m["provider_id"])) or {}
            t = ctx["terms"].get((sid, m["provider_id"]))
            srcs.append({"provider_id": m["provider_id"], "provider": _prov(m["provider_id"]), "code": " / ".join(str(m[k]) for k in ("table_code", "item_code", "provider_code") if m[k]) or None,
                         "verify": m["verify_status"], "supply": m["supply_status"], "auto": bool(p.get("enabled")) if p else None, "auto_state": p.get("status_label"),
                         "schedule": p.get("schedule_text"), "next_kst": p.get("next_run_kst") if p.get("enabled") else None, "blocked": p.get("blocked") or [],
                         "terms": [{"item": TERMS_KO[k], "label": PP.use_label(t[k]), "permitted": t[k]["permitted"], "restriction": t[k]["restriction"]} for k in t] if t else [],
                         "collectable": bool(p.get("collectable")) if p else None, **self._guide(m["provider_id"], t)})
        table, _ = I.MD_TABLE[s.store_kind]
        tabs = [("NAS MySQL", table)] + ([("OVHCloud SQLite(yahoo.db)", "yahoo_daily")] if any(x["provider_id"] == "yahoo" for x in srcs) else [])
        used = self._used(sid)
        return {
            "name_en": s.name_en, "meaning": meta["meaning"], "why": s.purpose.replace("1차 핵심 15개(사용자 지정): ", ""), "up": up, "down": down,
            "related": [{"id": r, "name": self.series[r].name_ko} for r in rel], "caution": caution, "note": s.note, "sources": srcs, "used": used, "planned": list(PLANNED_SERIES),
            "official_start": meta["official_start"], "release": meta["release"], "revisable": meta["revisable"], "pit_note": meta["pit_note"],
            "calendar": MARKET_BY_ID[market_for(sid)].name if market_for(sid) in MARKET_BY_ID else None,
            "management": {"location": "NAS(장기 원본). 야후 자료는 OVHCloud yahoo.db 에도 있음" if len(tabs) > 1 else "NAS(장기 원본)", "retention": {**self._policy(I.retention_key(s)), "now_nas": "받은 자료 전체 보관(기간 제한 없음)",
                                         "now_ovh": "야후 원본 전체(yahoo.db)" if len(tabs) > 1 else "두지 않음(화면용 분석 결과만)"},
                           "recollect": M.RECOLLECT[s.recollectable], "transfer": "해당 없음. 수집 프로그램이 NAS 에 바로 저장", "delete_rule": "이 서비스는 NAS 자료를 지우지 않습니다.",
                           "long_term": "공급처 기본 이용 정책이 저장을 막지 않는 연결만 저장. 관리자가 따로 승인하지 않음", "ai_rule": "외부 AI 전달이 허용된 연결의 값만 보냄" + ("" if any(x["external_ai"]["permitted"] for x in ctx["terms"].values()) else "(지금은 허용된 연결이 없어 보내지 않음)")},
            "tech": self._tech(tabs, "", True, ["extract/", "backfill/", "autocollect/"] + (["yahoo.py"] if len(tabs) > 1 else []),
                               (["analysis/state.py", "analysis/features.py"] if used else []) + (["analysis/similar.py"] if any("유사" in u["label"] for u in used) else []))}

    def _dataset_detail(self, did: str, ctx: dict[str, Any]) -> dict[str, Any]:
        d = I.DATASET_BY_ID[did]
        coll = {"toss": "토스 수집기가 항상 수집", "kiwoom": "키움 수집기가 장중 실시간 수집"}.get(d.providers[0], "이 서비스가 만들 때 저장")
        return {
            "name_en": d.name_en, "meaning": d.meaning, "why": d.why, "up": None, "down": None, "related": [], "caution": d.caution, "note": "",
            "sources": [{"provider_id": p, "provider": _prov(p), "code": None, "verify": None, "supply": coll, "auto": None, "auto_state": coll, "schedule": None, "next_kst": None, "blocked": [], "terms": []} for p in d.providers],
            "used": [{"label": a, "path": b, "kind": "screen"} for a, b in d.used], "planned": list(d.planned), "official_start": None, "release": None, "revisable": None, "pit_note": None,
            "calendar": MARKET_BY_ID[d.market].name if d.market in MARKET_BY_ID else None,
            "management": {"location": " · ".join((["NAS"] if d.nas else []) + (["OVHCloud"] if d.ovh else [])), "retention": self._policy(d.retention), "recollect": M.RECOLLECT[d.recollect],
                           "transfer": "OVHCloud 에 먼저 저장한 뒤 NAS 로 옮기고 대조" if d.nas and d.ovh and d.providers[0] != "internal" else ("NAS 에 저장" if d.nas else "OVHCloud 에만 둠"),
                           "delete_rule": d.delete_rule, "long_term": "NAS 대조가 일치한 자료를 장기 원본으로 봄" if d.nas else "장기 저장하지 않음", "ai_rule": "이용조건이 허용된 값만 포함해 보냄" if did in AI_INPUT else "외부 AI 로 보내지 않음"},
            "tech": self._tech([("NAS MySQL", t) for t in d.nas] + [(f"OVHCloud SQLite({x.split(':')[0]})", x.split(":")[1]) for x in d.ovh], d.formula, d.origin, list(d.modules), [])}

    # ------------------------------------------------------------ 흐름
    def flow(self, item: str, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """원본 → 저장 → 계산 → 분석 → 화면. state: confirmed 소스에서 확인 · held 실제 보유 · planned 예정."""
        s, d = self.series.get(item), I.DATASET_BY_ID.get(item)
        held = {r["provider_id"] for r in ctx["cov"].states.get(item, []) if r["first_date"]}
        pids = [m["provider_id"] for m in self.links[item]] if s else list(d.providers)
        out = [{"stage": "원본", "nodes": [{"label": _prov(p), "state": "held" if p in held else "confirmed", "note": "자료 있음" if p in held else "연결만 등록"} for p in pids]},
               {"stage": "저장", "nodes": [{"label": x, "state": "confirmed"} for x in ((["NAS " + {"daily": "일별 자료", "observation": "일별 관측값", "economic": "경제통계 발표판"}[s.store_kind]]) if s else
                                                                                  (["OVHCloud 최근 자료"] if d.ovh else []) + (["NAS 장기 자료"] if d.nas else []))]}]
        used = self._used(item) if s else [{"label": a, "path": b, "kind": "screen"} for a, b in d.used]
        if s and used:
            out.append({"stage": "가공", "nodes": [{"label": "변화량·변동성·표준화 계산", "state": "confirmed", "path": "/data/catalog?item=DS.FEATURE"}]})
        elif d and d.formula:
            out.append({"stage": "가공", "nodes": [{"label": d.formula, "state": "confirmed"}]})
        an = [u for u in used if u["kind"] == "analysis"]
        if an:
            out.append({"stage": "분석", "nodes": [{"label": u["label"], "state": "confirmed", "path": u["path"]} for u in an]})
        scr = [u for u in used if u["kind"] == "screen"]
        if scr:
            out.append({"stage": "화면", "nodes": [{"label": u["label"], "state": "confirmed", "path": u["path"]} for u in scr]})
        plan = PLANNED_SERIES if s else d.planned
        if plan:
            out.append({"stage": "활용 예정", "nodes": [{"label": p, "state": "planned"} for p in plan]})
        return out

    # ------------------------------------------------------------ 도움말
    def help(self) -> dict[str, Any]:
        saved = self.md.saved()
        n = {"links": len(self.ds), "long_term": 0, "external_ai": 0}
        for (_sid, pid), ds in self.ds.items():
            for k in ("long_term", "external_ai"):
                n[k] += bool(self.hub.terms_allow(pid, k, ds))
        c = self.acfg
        ok = (saved.get("last_ok") or {}).get("checked_at")
        facts = {"nas_configured": saved.get("configured"), "nas_checked_kst": kst(int(ok)) if ok else None, "auto": self.auto_info() if self.auto_info else {}, "terms": n,
                 "close_lag": c["market_margin_min"], **({"keep_days": self.keep_days()} if self.keep_days else {}),
                 "sim": {"distance": round(c["similar"]["w_distance"] * 100), "direction": round(c["similar"]["w_direction"] * 100), "path": round(c["similar"]["w_path"] * 100),
                         "coverage": round(c["similar"]["min_coverage"]), "stale": c["stale_days"]}}
        return {"topics": policyhelp.topics(self.s, facts), "note": "'지금 적용'은 실행 중인 설정과 마지막 확인 결과이고, '권장'은 아직 적용하지 않았을 수 있는 제안입니다.", "generated_kst": sysdiag.kst(int(self.wall()))}


def _ranges(days: list[str], cov: C.Coverage, item: str) -> list[dict[str, Any]]:
    """빠진 날을 구간으로 묶는다. 두 날 사이에 보유한 날이 없으면 같은 구간."""
    out: list[dict[str, Any]] = []
    u = cov.union(item)
    for d in sorted(days):
        if out:
            x, joined = date.fromisoformat(out[-1]["to"]) + timedelta(days=1), True
            while x.isoformat() < d:
                if u.get(x.isoformat()[:7], 0) & C.bit(x.isoformat()):
                    joined = False
                    break
                x += timedelta(days=1)
            if joined:
                out[-1]["to"], out[-1]["days"] = d, out[-1]["days"] + 1
                continue
        out.append({"from": d, "to": d, "days": 1})
    return sorted(out, key=lambda r: r["from"], reverse=True)
