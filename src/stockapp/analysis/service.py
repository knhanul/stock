"""시장 분석 서비스. 화면 열기(GET)는 운영 DB 캐시만 읽고, '분석 실행'만 NAS 를 읽는다(쓰기 없음, 제한시간·쉬는 시간은 MdNasService.read).

같은 기준시각·자료 버전·설정·알고리즘이면 저장된 결과를 그대로 돌려준다. NAS 가 끊기면 메모리에 남은 자료로 계산하거나 마지막 결과를 보여 준다.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta
from typing import Any, Callable

from .. import mdnas
from . import CALC_VER, brief, outcomes, similar, state, store
from .config import digest

log = logging.getLogger("stockapp.analysis")
KST = store.KST
META_CALENDAR = "an.calendar"       # 마지막 분석 때 NAS 에서 읽은 거래일 달력(최근 구간) — 화면이 NAS 없이 거래일을 판단할 때 쓴다
META_SOURCES = "an.sources"         # 마지막 분석 때 실제로 쓸 수 있던 지표·공급처(값 없음, 관리자 진단용)
CALENDAR_DAYS = 400
PATH_SERIES = ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ", "IDX.US.SPX", "IDX.US.COMP", "IDX.US.SOX", "IDX.US.VIX", "FX.USDKRW", "FX.USDKRW.BOK_BASE", "FX.DXY", "RATE.US.UST10Y",
               "RATE.KR.KTB3Y", "CMD.WTI", "CMD.GOLD", "CMD.COPPER")
YEARS = (1, 3, 5, 10, 20)
TOPS = (5, 10, 20, 30)


def compact(o: Any) -> Any:
    """저장·전송용 반올림(소수 넷째 자리). 계산은 원래 값으로 끝난 뒤다."""
    if isinstance(o, float):
        return round(o, 4)
    if isinstance(o, dict):
        return {k: compact(v) for k, v in o.items()}
    return [compact(v) for v in o] if isinstance(o, (list, tuple)) else o


class NotReady(Exception):
    """분석할 자료가 없음(사유 포함) — 빈 상태로 보여 준다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class AnalysisService:
    def __init__(self, *, db: Any, md: Any, cfg: dict[str, Any], now: Callable[[], float], intraday: Callable[[int], dict[str, Any] | None] | None = None,
                 cache_keep: int = 60, permitted: Callable[[str, str], bool] | None = None,
                 events: Callable[[str, int], list[dict[str, Any]]] | None = None, legacy: Any | None = None) -> None:
        self.db, self.md, self.cfg, self.now = db, md, cfg, now
        self.intraday_fn = intraday
        self.permitted = permitted or (lambda _s, _p: False)      # 외부 AI 전송 허용(모르면 차단)
        self.events_fn = events                                   # (과거 날짜, 결과 기준시각) → 저장된 사건(STOCK-12 가 붙임). 캐시에는 넣지 않는다
        self.legacy = legacy                                      # 기존 보유 자료를 읽을 때 집계하는 원천(analysis.legacy.LegacySource). 없으면 저장된 특징값만
        self.cache = store.ResultCache(db, cache_keep)
        self.bundle: store.Bundle | None = None
        self._lock = threading.Lock()      # 자료 읽기·계산은 한 번에 하나(4 vCPU 서버에서 실시간 화면을 막지 않게)

    # ---------------------------------------------------------------- 자료
    def _read(self, fn: Callable[[Callable[..., list[tuple]], Any], Any]) -> Any:
        return self.md.read(lambda nas, limit, killer: fn(lambda sql, p=(): mdnas.timed_query(nas, sql, p, limit_s=limit, killer=killer), nas))

    def ensure(self) -> tuple[store.Bundle, str | None]:
        """최신 자료 묶음과 경고. 자료 버전만 확인해 같으면 메모리 것을 쓴다."""
        now = int(self.now())
        try:
            def go(q: Callable[..., list[tuple]], _nas: Any) -> store.Bundle:
                b = self.bundle
                sig = self.legacy.signature(q, now) if self.legacy is not None else None
                if b is not None and store.data_version(q)[0] == b.stored_version and sig == b.signature:
                    b.checked_at = now
                    return b
                b = store.load_bundle(q, now)
                b.priority, b.min_history, b.signature = self.cfg["source_priority"], int(self.cfg["min_history"]), sig
                if self.legacy is not None:
                    b.overlay(*self.legacy.load(q, b.cal, now, margin_min=int(self.cfg["market_margin_min"]), receipt_h=float(self.cfg["receipt_window_h"])))
                return b
            old, self.bundle = self.bundle, self._read(go)
            if self.bundle is not old:
                self._note(self.bundle, now)
        except mdnas.NasUnavailable as e:
            if self.bundle is not None:
                return self.bundle, f"NAS 에 연결하지 못해({mdnas.ERROR_KIND_KO.get(e.kind, e.kind)}) 메모리에 남은 자료로 계산했습니다."
            if e.kind == "schema":
                raise NotReady("schema", "NAS 에 분석 특징값 표가 없습니다. 운영자가 `stockapp nas-md apply --yes` 로 적용해야 합니다.") from None
            raise NotReady(e.kind, f"NAS 자료를 읽지 못했습니다: {mdnas.ERROR_KIND_KO.get(e.kind, e.kind)}") from None
        if not self.bundle.tracks:
            raise NotReady("not_built", "계산된 특징값이 없습니다. 운영자가 `stockapp md-analysis build --yes` 를 실행해야 합니다.")
        return self.bundle, None

    def _note(self, b: store.Bundle, now: int) -> None:
        """달력 요약과 쓸 수 있는 자료 목록을 운영 DB 에 남긴다(값 없음). 화면은 이것만 읽고 NAS 에 접속하지 않는다."""
        lo = (datetime.fromtimestamp(now, KST) - timedelta(days=CALENDAR_DAYS)).date().isoformat()
        cal = {mk: {d: r for d, r in days.items() if d >= lo} for mk, days in b.cal.data.items()}
        tr = [{"series_id": t.series_id, "provider_id": t.provider_id, "first": t.dates[0], "last": t.dates[-1], "n": len(t.dates), "read_time": t.read_time}
              for ts in b.tracks.values() for t in ts]
        self.db.upsert("meta", ["k", "v"], ["k"], [(k, json.dumps(v, ensure_ascii=False)) for k, v in
                                                     ((META_CALENDAR, {"at": now, "markets": cal}), (META_SOURCES, {"at": now, "tracks": tr, "legacy": b.legacy}))])

    def _economics(self, as_of: int) -> list[dict[str, Any]]:
        try:
            return self._read(lambda _q, nas: state.economics(lambda sid, start: mdnas.economic_as_of(nas, sid, as_of, start=start), as_of))
        except mdnas.NasUnavailable:
            return []

    def _cached(self, kind: str, when: dict[str, Any], params: dict[str, Any], b: store.Bundle, fn: Callable[[], dict[str, Any]], warning: str | None) -> dict[str, Any]:
        key = digest([kind, CALC_VER, b.version, when["as_of"], self.cfg, params])
        hit = self.cache.get(key)
        if hit is not None and warning is None:
            return hit
        out = {**compact(fn()), "data_version": b.version, "calc_ver": CALC_VER, "config_hash": digest(self.cfg), "warning": warning,
               "data_checked_kst": datetime.fromtimestamp(b.checked_at, KST).strftime("%Y-%m-%d %H:%M")}
        now = int(self.now())
        full = {**params, "phase": when["phase"], "date": when["date"], "time": when["time"]}
        if warning is None:
            self.cache.put(key, kind, when["as_of"], when["phase"], full, out, now)
        return {**out, "cache": {"key": key, "created_at": now, "params": full}}

    # ---------------------------------------------------------------- 시장 상태(STOCK-10)
    def when(self, req: dict[str, Any]) -> dict[str, Any]:
        return state.resolve_time(self.cfg, int(self.now()), phase=req.get("phase"), day=req.get("date"), t=req.get("time"))

    def _state(self, b: store.Bundle, when: dict[str, Any], warning: str | None) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            intr = self.intraday_fn(when["as_of"]) if self.intraday_fn and when["phase"] == "intraday" else None
            return state.snapshot(b, when, self.cfg, eco=self._economics(when["as_of"]), intraday=intr)
        return self._cached("state", when, {}, b, go, warning)

    def _locked(self, fn: Callable[[], Any]) -> Any:
        if not self._lock.acquire(timeout=45):
            raise NotReady("busy", "다른 분석이 실행 중입니다. 잠시 뒤 다시 눌러 주세요.")
        try:
            return fn()
        finally:
            self._lock.release()

    def run_state(self, req: dict[str, Any]) -> dict[str, Any]:
        when = self.when(req)

        def go() -> dict[str, Any]:
            b, warn = self.ensure()
            return self._state(b, when, warn)
        return self._locked(go)

    # ---------------------------------------------------------------- 과거 유사 시장(STOCK-11)
    def options(self, req: dict[str, Any]) -> dict[str, Any]:
        """요청 → 검증된 검색 조건(기본값은 설정)."""
        sc = self.cfg["similar"]

        def num(k: str, lo: float, hi: float) -> float:
            x = req.get(k)
            if x is None:
                return sc[k]
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not lo <= x <= hi:
                raise ValueError(f"{k} 는 {lo:g}~{hi:g}")
            return x
        years = req.get("years")
        if years not in (None, 0, *YEARS):
            raise ValueError("검색 기간은 1·3·5·10·20년 또는 전체")
        typ = req.get("type") or "all"
        for k in ("weights", "group_weights"):
            if req.get(k) is not None and not isinstance(req[k], dict):
                raise ValueError(f"{k} 형식 오류")
        custom, gw = (req.get("weights") or None) if typ == "custom" else None, (req.get("group_weights") or None) if typ != "custom" else None
        w = similar.weights_for(self.cfg, typ, custom, gw)
        return {"type": typ, "weights": w, "years": years or None, "from": req.get("from") or None, "to": req.get("to") or None,
                "exclude_recent": int(num("exclude_recent", 0, 250)), "min_gap": 0 if req.get("dedupe") is False else int(num("min_gap", 0, 250)),
                "min_coverage": float(num("min_coverage", 30, 100)), "asked": {"weights": custom, "group_weights": gw, "dedupe": req.get("dedupe") is not False}}

    def run_similar(self, req: dict[str, Any]) -> dict[str, Any]:
        when, o = self.when(req), self.options(req)

        def go() -> dict[str, Any]:
            b, warn = self.ensure()
            st = self._state(b, when, warn)
            return {"state": st, "similar": self.with_events(self._similar_cached(b, when, o, st, warn))}
        return self._locked(go)

    def _similar_cached(self, b: store.Bundle, when: dict[str, Any], o: dict[str, Any], st: dict[str, Any], warn: str | None) -> dict[str, Any]:
        return self._cached("similar", when, {k: v for k, v in o.items() if k != "weights"} | {"sim": similar.SIM_VER}, b,
                            lambda: {**self._similar(b, when, o), "state_key": st["cache"]["key"]}, warn)

    def run_story(self, req: dict[str, Any]) -> dict[str, Any]:
        """시장 이야기용(STOCK-FIX-02): 시장 상태를 먼저 만들고 과거 유사 시장은 따로 시도한다. 유사 시장을 찾지 못해도 상태는 돌려준다.
        자료가 모자란 경우(NotReady)와 예상 밖 오류를 나눈다: 뒤의 것은 기록에 남기고 결과에도 '오류'로 표시한다."""
        when, o = self.when(req), self.options({})

        def go() -> dict[str, Any]:
            b, warn = self.ensure()
            st = self._state(b, when, warn)
            try:
                sim = self._similar_cached(b, when, o, st, warn)
            except NotReady as e:
                sim = self._no_similar(b, when, o, st, warn, "no_data", e.code, str(e))
            except Exception as e:  # noqa: BLE001 - 유사 시장 계산 오류가 이야기 전체를 막지 않게. 숨기지 않고 기록·표시한다
                log.exception("과거 유사 시장 계산 오류(%s)", when["as_of_kst"])
                self._ops_log("market-story", f"과거 유사 시장 계산 오류 {type(e).__name__} ({when['as_of_kst']})")
                sim = self._no_similar(b, when, o, st, warn, "error", type(e).__name__, "과거 비교를 계산하는 중 오류가 났습니다. 운영자가 기록을 확인해야 합니다.")
            return {"state": st, "similar": self.with_events(sim)}
        return self._locked(go)

    def _ops_log(self, kind: str, detail: str) -> None:
        try:
            self.db.execute("INSERT INTO ops_log (created_at, kind, detail) VALUES (?,?,?)", (int(self.now()), kind, detail[:500]))
        except Exception:  # noqa: BLE001 - 기록 표가 없어도 본래 작업은 계속(로그에는 이미 남음)
            log.warning("운영 기록 남기기 실패")

    def _no_similar(self, b: store.Bundle, when: dict[str, Any], o: dict[str, Any], st: dict[str, Any], warn: str | None, status: str, code: str, reason: str) -> dict[str, Any]:
        """유사 시장 결과가 없을 때의 빈 결과(형식은 _similar 와 같음). 'similar' 종류로 저장하지 않아 유사 시장 화면의 마지막 결과를 덮지 않는다."""
        def go() -> dict[str, Any]:
            v = state.View(b, when["as_of"], self.cfg)
            return {"when": when, "unavailable": {"status": status, "code": code, "reason": reason}, "cases": [], "limited": [], "markets": {},
                    "population": {"n": 0, "min": int(self.cfg["similar"]["percentile_min"]), "reliable": False, "text": ""}, "query_coverage": None, "query_note": None, "core_missing": [], "excluded": [],
                    "conditions": {k: o[k] for k in ("exclude_recent", "min_gap", "min_coverage")}, "period": {"from": None, "to": None, "asked_from": None, "years": o["years"]},
                    "measure": {"base": None, "text": ""}, "current_paths": self._current_paths(self._path_tracks(v)), "algorithm": {"version": similar.SIM_VER, "calc": CALC_VER},
                    "state_key": st["cache"]["key"]}
        return self._cached("story_base", when, {"why": [status, code], "sim": similar.SIM_VER}, b, go, warn)

    @staticmethod
    def _path_tracks(v: state.View) -> dict[str, tuple[store.Track, int]]:
        return {s: (t, i) for s in PATH_SERIES if (t := v.get(s)[0]) is not None and (i := v.get(s)[1]) >= 0}

    @staticmethod
    def _current_paths(tracks: dict[str, tuple[store.Track, int]]) -> dict[str, Any]:
        return {s: {**p, "name": state.name(s)} for s, (t, i) in tracks.items() if (p := outcomes.path(t, i, 0))}

    def _similar(self, b: store.Bundle, when: dict[str, Any], o: dict[str, Any]) -> dict[str, Any]:
        cfg, sc, as_of = self.cfg, self.cfg["similar"], when["as_of"]
        v = state.View(b, as_of, cfg)
        mk = {s: t for s in outcomes.MARKETS if (t := v.get(s)[0]) is not None}
        if not mk:
            raise NotReady("no_kr_index", "이 시점에 쓸 수 있는 코스피·코스닥 일별 자료가 없어 거래일을 정할 수 없습니다.")
        cal = next(iter(mk.values()))
        days = [d for d in cal.dates if d < when["date"]]
        a, z = similar.period(when, years=o["years"], start=o["from"], end=o["to"])
        r = similar.search(b, when, cfg, weights=o["weights"], days=days, start=a, end=z, exclude_recent=o["exclude_recent"], min_gap=o["min_gap"],
                           min_coverage=o["min_coverage"])
        cases = [similar.explain(x, k + 1, r["excluded"], r["items"]) for k, x in enumerate(r["cases"])]
        limited = [similar.explain(x, k + 1, r["excluded"], r["items"]) for k, x in enumerate(r["limited"])]
        # ---- 여기부터 이후 결과(선정이 끝난 뒤)
        tracks = self._path_tracks(v)
        for c in cases + limited:
            c["outcome"] = {s: outcomes.after(b, t, c["date"], when["phase"], as_of) for s, t in mk.items()}
            c["events"] = []                      # 당시 주요 사건은 STOCK-12 에서 연결. 지어내지 않는다
            ts, paths = similar.kst_ts(c["date"], when["time"]), {}
            for s, (t, i) in tracks.items():
                j = t.upto(ts)
                if j >= 0 and (p := outcomes.path(t, j, min(outcomes.SPAN, i - j))):
                    paths[s] = p
            c["paths"] = paths
        flat, small = sc["flat_pct"], int(sc["small_sample"])
        markets = {}
        for s, t in mk.items():
            base = [outcomes.after(b, t, days[p], when["phase"], as_of) for p in r["pool"]]
            markets[s] = {"name": state.name(s), "provider_id": t.provider_id, "baseline": outcomes.table(base, flat, small),
                          "top": {str(n): outcomes.table([c["outcome"][s] for c in cases[:n]], flat, small) for n in TOPS}}
        ko = "직전 거래일 종가" if when["phase"] != "post" else "그날 종가"
        short = r["query_coverage"] < o["min_coverage"]
        return {
            "when": when, "type": o["type"], "type_ko": similar.TYPE_KO.get(o["type"], o["type"]), "period": {"from": r["first"] or a, "to": r["last"] or z, "asked_from": a, "years": o["years"]},
            "conditions": {k: o[k] for k in ("exclude_recent", "min_gap", "min_coverage")}, "counts": r["counts"], "typical": r["typical"], "population": r["population"], "query_coverage": r["query_coverage"],
            "query_note": f"현재 자료의 충족률이 {r['query_coverage']:.0f}%라 기준({o['min_coverage']:.0f}%)에 못 미칩니다. 아래 '비교 제한' 결과만 참고할 수 있습니다." if short else None,
            "core_missing": r["core_missing"], "excluded": r["excluded"], "cases": cases, "limited": limited, "markets": markets,
            "weights": [{"group": g, "name": similar.GROUP_KO[g], "weight": sum(p.values()) * 100, "items": [{"item": k, "name": similar.item_name(k), "weight": x * 100} for k, x in p.items()]}
                        for g, p in o["weights"].items()],
            "current_paths": self._current_paths(tracks),
            "measure": {"base": ko, "text": f"이후 성과는 {ko}부터 셉니다. " + ("1거래일은 비슷했던 날 당일 종가까지입니다." if when["phase"] != "post" else "1거래일은 다음 거래일 종가까지입니다.")},
            "events_status": "당시 주요 사건은 조사해 저장한 날짜에만 표시합니다.",
            "algorithm": {"version": similar.SIM_VER, "calc": CALC_VER, "main": "지표별 표준화 거리 + 방향 일치도", "aux": "최근 4주 경로 유사도",
                          "mix": {k: sc[k] for k in ("w_distance", "w_direction", "w_path")}, "half_distance": sc["half_distance"]},
            "notes": ["유사도는 두 시점의 움직임이 닮은 정도이며 확률이나 적중률이 아닙니다.", "가중치는 초기 분석 가정이며 투자 성과로 검증된 값이 아닙니다.",
                      "사례가 적거나 서로 가까운 시기면 우연의 영향이 큽니다.", "상장 폐지·지수 구성 변경의 영향은 반영하지 않았습니다."],
        }

    def with_events(self, sim: dict[str, Any]) -> dict[str, Any]:
        """저장된 사건 자료만 붙인다(조사를 새로 시작하지 않음)."""
        if self.events_fn is None:
            return sim
        as_of = int(sim["when"]["as_of"])
        return {**sim, "cases": [{**c, "events": self.events_fn(c["date"], as_of)} for c in sim["cases"]]}

    def result(self, key: str) -> dict[str, Any]:
        sim = self.cache.get(key)
        if sim is None or "cases" not in sim:
            raise KeyError(key)
        return {"state": self.cache.get(sim["state_key"]), "similar": self.with_events(sim)}

    def latest_similar(self) -> dict[str, Any] | None:
        sim = self.cache.latest("similar")
        return None if sim is None else {"state": self.cache.get(sim["state_key"]) or self.cache.latest("state"), "similar": self.with_events(sim)}

    def brief(self, key: str, *, external: bool) -> dict[str, Any]:
        r = self.result(key)
        if r["state"] is None:
            raise KeyError(key)
        return brief.build(r["state"], r["similar"], external=external, permitted=self.permitted)

    def catalog(self) -> dict[str, Any]:
        """화면 조건 목록(NAS 접속 없음)."""
        return {"types": [{"id": k, "name": similar.TYPE_KO.get(k, k)} for k in [*self.cfg["types"], "custom"]], "years": list(YEARS), "tops": list(TOPS),
                "items": [{"item": k, "name": similar.item_name(k), "group": g, "group_name": similar.GROUP_KO[g]} for g, p in self.cfg["groups"].items() for k in p],
                "group_weights": self.cfg["types"], "groups": similar.GROUP_KO, "phase_time": self.cfg["phase_time"],
                "defaults": {k: self.cfg["similar"][k] for k in ("exclude_recent", "min_gap", "min_coverage")}}

    def latest(self, kind: str) -> dict[str, Any] | None:
        return self.cache.latest(kind)
