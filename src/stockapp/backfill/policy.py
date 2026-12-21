"""공급처 이용조건 일괄 관리(STOCK-06 4절).

- 원본은 기존 OVH 운영 DB provider_terms(STOCK-03, 추가만 하는 이력 표)다. 이 모듈은 새 저장소를 만들지 않고 그 표에 쓴다.
- 공급처 기본 정책(dataset '') + 지표별 예외(dataset = 공급처 데이터 항목 ID). 화면은 표준 지표(series_id)로 고르고,
  여기서 공급처 데이터 항목 ID 로 바꾼다(62개 지표를 하나씩 다시 입력하지 않게 여러 지표에 같은 예외를 한 번에).
- 일괄 적용 전 미리보기: 바뀌는 항목·영향 받는 공급처 연결·NAS 적재 준비 상태(READY 등) 개수 변화를 쓰기 없이 계산한다.
  적용은 미리보기에서 받은 확인 값(token)이 같을 때만(미리보기와 다른 내용이 적용되지 않게).
- 정책 후보(POLICY_CANDIDATES)는 그록봇 운영 조사 보고서(STOCK-05A-PROVIDER-TERMS, 2026-12-21)를 옮긴 '검토용 후보'다.
  자동으로 적용·승인하지 않고, 미확인 항목을 허용으로 바꾸지 않는다. 관리자가 고르고 미리보기를 본 뒤 적용한다.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

from .. import mdcatalog
from .. import provider_registry as R

SOURCE_REF = "STOCK-05A-PROVIDER-TERMS(그록봇 운영 조사, 확인일 2026-12-21)"
CHECKED = "2026-12-21"
_U = {
    "datago": "https://www.data.go.kr/data/15094807/openapi.do",
    "ecos": "https://ecos.bok.or.kr/api/#/",
    "fred": "https://fred.stlouisfed.org/docs/api/terms_of_use.html",
    "fred_legal": "https://fred.stlouisfed.org/legal/",
    "vix": "https://fred.stlouisfed.org/series/VIXCLS",
    "hy": "https://fred.stlouisfed.org/series/BAMLH0A0HYM2",
    "kis": "https://apiportal.koreainvestment.com/about",
    "kiwoom": "https://openapi.kiwoom.com/intro/serviceInfo",
    "yahoo": "https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
}
_NURI = "공공누리 제1유형(출처표시)"


def _c(item: str, status: str, basis: str, restriction: str | None = None, url: str | None = None) -> dict[str, Any]:
    return {"item": item, "status": status, "basis": basis, "restriction": restriction, "url": url}


# 공급처 기본 정책 후보(보고서 1절 표). 'unknown' 은 그대로 미확인 — 후보라도 허용으로 바꾸지 않는다.
POLICY_CANDIDATES: dict[str, dict[str, Any]] = {
    "datago": {"label": "공공데이터포털(금융위원회)", "summary": "공공누리 제1유형 — 출처표시 조건으로 저장·가공·내부 표시 허용", "url": _U["datago"], "items": [
        _c("personal_view", "allowed", f"{_NURI}, 비용 무료·자동 승인"),
        _c("internal_stats", "allowed", f"{_NURI}"),
        _c("long_term", "conditional", f"{_NURI} — 저장·가공 허용", "출처표시(금융위원회·공공데이터포털)"),
        _c("auto_collect", "conditional", "개발/운영 계정 자동 승인, 기본 일 10,000건", "서비스별 일 트래픽 한도 안에서만(수집 워커 일일 상한)"),
        _c("internal_display", "conditional", f"{_NURI}", "화면에 출처표시"),
        _c("external_ai", "conditional", f"{_NURI}", "출처표시"),
        _c("public", "conditional", f"{_NURI}", "출처표시"),
        _c("redistribute", "conditional", f"{_NURI}", "출처표시"),
    ]},
    "ecos": {"label": "한국은행 ECOS", "summary": "한국은행 생산 통계는 공공누리 제1유형. 외부 기관 원천 통계는 그 기관 조건 별도", "url": _U["ecos"], "items": [
        _c("personal_view", "allowed", f"한국은행 생산 통계 {_NURI}"),
        _c("internal_stats", "allowed", f"한국은행 생산 통계 {_NURI}"),
        _c("long_term", "conditional", f"한국은행 생산 통계 {_NURI}", "출처표시(한국은행 경제통계시스템). 외부 기관 원천 통계는 원천 조건 별도 확인"),
        _c("auto_collect", "conditional", "Open API 공식 제공(호출 한도 공개 문서 미확인 U7, 과도한 호출 ERROR-602)", "호출 한도 준수(수집 워커 간격·일일 상한)"),
        _c("internal_display", "conditional", f"{_NURI}", "화면에 출처표시"),
        _c("external_ai", "conditional", f"{_NURI}", "출처표시"),
        _c("public", "conditional", f"{_NURI}", "출처표시"),
        _c("redistribute", "conditional", f"{_NURI}", "출처표시, 원천 기관별 조건 확인"),
    ]},
    "fred": {"label": "FRED(미 연방정부 공공데이터 18종)", "summary": "개인 비상업 용도의 API 활용 허용, FRED 데이터 상품화·재판매·스크래핑 금지. 원저작권자 조건이 우선",
             "url": _U["fred"], "items": [
        _c("personal_view", "allowed", "FRED API Terms of Use(개인 비상업)"),
        _c("internal_stats", "allowed", "FRED API Terms of Use(개인 비상업)"),
        _c("long_term", "conditional", "FRED API Terms of Use: 개인 비상업 용도. 연방정부 자료(Federal Reserve Board·BLS·BEA·DOL) 18종 기준",
           "개인 비상업 용도만, FRED 출처 표시·저작권 고지 유지. 제3자 저작권 시리즈(VIXCLS·BAMLH0A0HYM2)는 개별 예외로 따로 판단"),
        _c("auto_collect", "conditional", "공식 API 분당 120회(FRED errors 문서), 스크래핑 금지", "공식 API 로만, 분당 120회 미만(수집 워커 간격)"),
        _c("internal_display", "conditional", "FRED API Terms of Use", "FRED 출처 표시"),
        _c("external_ai", "unknown", "명시적 근거 확인 불가 — 개인 분석 범위 검토 필요"),
        _c("public", "conditional", "FRED 출처 표시 조건, FRED 자체 상품화 금지", "FRED 출처 표시, 상품화 금지"),
        _c("redistribute", "forbidden", "FRED 전체 데이터 상품화·재판매 금지(Terms of Use)"),
    ], "exceptions": [
        # 개별 검토 대상(사용자 지시): 공급처 기본 정책을 물려받지 않는다. 후보는 따로 보여 주고 기본 선택하지 않는다.
        {"dataset": "VIXCLS", "series_id": "IDX.US.VIX", "review": True, "url": _U["vix"], "items": [
            _c("internal_stats", "conditional", "Copyright CBOE — FRED Legal Q3: 개인 용도 외 CBOE 사전 허가", "개인 비상업 분석만"),
            _c("long_term", "conditional", "Copyright CBOE — 개인 용도 한정, 원저작권자 조건 우선", "개인 비상업 용도 한정 보관, 외부 공유·외부 AI 전달 금지"),
            _c("auto_collect", "conditional", "공식 API", "공식 API 로만, 분당 120회 미만"),
            _c("internal_display", "unknown", "명시적 근거 확인 불가(개인 전용 외 CBOE 허가 필요)"),
            _c("external_ai", "forbidden", "개인 외 제3자 전달은 CBOE 허가 필요"),
            _c("public", "forbidden", "CBOE 사전 허가 필수"),
            _c("redistribute", "forbidden", "CBOE 사전 허가 필수"),
        ]},
        {"dataset": "BAMLH0A0HYM2", "series_id": "RATE.US.HY_OAS", "review": True, "url": _U["hy"], "items": [
            _c("internal_stats", "conditional", "Copyright ICE Data Indices — internal use only", "내부 사용 한정"),
            _c("long_term", "forbidden", "ICE: Reproduction of this data in any form is prohibited except with prior written permission. FRED 는 최근 3년만 제공(U30)"),
            _c("auto_collect", "conditional", "공식 API", "공식 API 로만"),
            _c("internal_display", "conditional", "ICE internal use only", "내부 사용 한정, 외부 노출 금지"),
            _c("external_ai", "forbidden", "제3자 제공 금지(ICE)"),
            _c("public", "forbidden", "ICE 서면 허가 필수"),
            _c("redistribute", "forbidden", "ICE 서면 허가 필수"),
        ]},
    ]},
    "kis": {"label": "한국투자증권", "summary": "공개 안내에서 장기 DB 저장·내부 표시·외부 AI 조항 확인 불가 — 약관 전문(로그인)·고객센터 문의 전까지 미확인",
            "url": _U["kis"], "items": [
        _c("personal_view", "allowed", "개인 계좌 Open API 조회"),
        _c("internal_stats", "allowed", "개인 계좌 Open API 조회"),
        _c("long_term", "unknown", "명시적 근거 확인 불가 — 약관 전문 확인·문의 필요(U8a)"),
        _c("auto_collect", "conditional", "공식 API 유량 제한", "공식 API 유량 제한 안에서만"),
        _c("internal_display", "unknown", "명시적 근거 확인 불가"),
        _c("external_ai", "unknown", "명시적 근거 확인 불가"),
        _c("public", "forbidden", "거래소 시세 재배포 제한"),
        _c("redistribute", "forbidden", "거래소 시세 재배포 금지"),
    ]},
    "kiwoom": {"label": "키움증권", "summary": "한투와 같음 — 장기 저장 근거 확인 전 미확인", "url": _U["kiwoom"], "items": [
        _c("personal_view", "allowed", "개인 계좌 Open API 조회"),
        _c("internal_stats", "allowed", "개인 계좌 Open API 조회"),
        _c("long_term", "unknown", "명시적 근거 확인 불가 — 약관 전문 확인·문의 필요(U8a)"),
        _c("auto_collect", "conditional", "공식 API 유량 제한", "공식 API 유량 제한 안에서만(수집기 운영 그대로)"),
        _c("internal_display", "unknown", "명시적 근거 확인 불가"),
        _c("external_ai", "unknown", "명시적 근거 확인 불가"),
        _c("public", "forbidden", "거래소 시세 재배포 제한"),
        _c("redistribute", "forbidden", "거래소 시세 재배포 금지"),
    ]},
    "toss": {"label": "토스증권", "summary": "약관 공개 웹 전문 미확인 — 장기 저장 근거 확인 전 미확인", "url": None, "items": [
        _c("personal_view", "allowed", "토스증권 Open API(개인)", url=None),
        _c("internal_stats", "allowed", "토스증권 Open API(개인)", url=None),
        _c("long_term", "unknown", "명시적 근거 확인 불가 — 약관 전문 확인·문의 필요(U8a)"),
        _c("auto_collect", "conditional", "공식 API 한도(토스 워커만 호출)", "공식 API 한도 안에서만(토스 워커 운영 그대로)"),
        _c("internal_display", "unknown", "명시적 근거 확인 불가"),
        _c("external_ai", "unknown", "명시적 근거 확인 불가"),
        _c("public", "forbidden", "거래소 시세 재배포 제한"),
        _c("redistribute", "forbidden", "거래소 시세 재배포 금지"),
    ]},
    "yahoo": {"label": "Yahoo Finance", "summary": "비공식 경로·비상업 개인 이용 한정. 자동 수집·재배포 금지 — 기존 yahoo.db 보관분만 참조(D-029 유지)",
              "url": _U["yahoo"], "items": [
        _c("personal_view", "allowed", "Yahoo Terms(비상업 개인)"),
        _c("internal_stats", "conditional", "Yahoo Terms(비상업 개인)", "비상업 개인 분석만"),
        _c("long_term", "forbidden", "비공식 API·장기 저장/수집 제한(그록봇 조사) — 이관하려면 관리자가 근거를 다시 확인해 바꿔야 함"),
        _c("auto_collect", "forbidden", "자동화 수집·스크래핑 금지"),
        _c("internal_display", "forbidden", "그록봇 조사: 금지 확인"),
        _c("external_ai", "forbidden", "D-029 + Yahoo Terms"),
        _c("public", "forbidden", "D-029 + Yahoo Terms"),
        _c("redistribute", "forbidden", "Yahoo Terms"),
    ]},
}


def candidate_changes(pid: str, *, include_review: bool = False, items: list[str] | None = None) -> list[dict[str, Any]]:
    """후보 → set_terms 변경 목록(검토용). include_review 가 False 면 개별 검토 대상 예외는 넣지 않는다."""
    c = POLICY_CANDIDATES.get(pid)
    if not c:
        raise KeyError(pid)
    out = []
    for it in c["items"]:
        if items and it["item"] not in items:
            continue
        out.append({"provider": pid, "dataset": "", "item": it["item"], "status": it["status"], "basis": it["basis"],
                    "restriction": it.get("restriction"), "url": it.get("url") or c.get("url"), "checked_on": CHECKED, "source_ref": SOURCE_REF})
    for ex in c.get("exceptions", []):
        if ex.get("review") and not include_review:
            continue
        for it in ex["items"]:
            if items and it["item"] not in items:
                continue
            out.append({"provider": pid, "dataset": ex["dataset"], "series_id": ex.get("series_id"), "item": it["item"], "status": it["status"],
                        "basis": it["basis"], "restriction": it.get("restriction"), "url": it.get("url") or ex.get("url"), "checked_on": CHECKED,
                        "source_ref": SOURCE_REF})
    return out


def candidates_view(hub: Any) -> list[dict[str, Any]]:
    """화면용: 공급처별 후보와 현재 값 비교(쓰기 없음)."""
    out = []
    for pid, c in POLICY_CANDIDATES.items():
        if pid not in R.BY_ID:
            continue
        t = hub.terms(pid)
        cur = {i["item"]: i for i in t["items"]}
        rows = [{**it, "label": dict(R.TERMS_ITEMS).get(it["item"], it["item"]), "status_label": R.TERMS_STATUS.get(it["status"], it["status"]),
                 "current": cur.get(it["item"], {}).get("status"), "current_label": cur.get(it["item"], {}).get("status_label"),
                 "same": cur.get(it["item"], {}).get("status") == it["status"]} for it in c["items"]]
        exs = []
        for ex in c.get("exceptions", []):
            ce = {(e["dataset"], e["item"]): e for e in t["exceptions"]}
            exs.append({"dataset": ex["dataset"], "series_id": ex.get("series_id"), "review": bool(ex.get("review")),
                        "review_reason": R.TERMS_INDIVIDUAL_REVIEW.get((pid, ex["dataset"])),
                        "items": [{**it, "label": dict(R.TERMS_ITEMS).get(it["item"], it["item"]), "status_label": R.TERMS_STATUS.get(it["status"], it["status"]),
                                   "current": (ce.get((ex["dataset"], it["item"])) or {}).get("status"),
                                   "same": (ce.get((ex["dataset"], it["item"])) or {}).get("status") == it["status"]} for it in ex["items"]]})
        out.append({"provider": pid, "label": c["label"], "summary": c["summary"], "url": c.get("url"), "checked_on": CHECKED, "source_ref": SOURCE_REF,
                    "items": rows, "exceptions": exs})
    return out


# ------------------------------------------------------------------ 표준 지표 ↔ 공급처 데이터 항목
def link_datasets() -> dict[tuple[str, str], str]:
    """(series_id, provider_id) → 공급처 데이터 항목 ID(provider_registry Dataset.id). md_series_source.registry_ref 와 같은 기준."""
    out: dict[tuple[str, str], str] = {}
    for m in mdcatalog.series_sources():
        ref = str(m.get("registry_ref") or "")
        if ":" in ref:
            out.setdefault((m["series_id"], m["provider_id"]), ref.split(":", 1)[1])
    return out


def dataset_series(pid: str, dataset: str) -> list[str]:
    return sorted({sid for (sid, p), ds in link_datasets().items() if p == pid and ds == dataset})


def resolve_changes(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """화면 변경(공급처 + [series_id 여러 개 | dataset] + 항목 + 상태) → 공급처 데이터 항목 단위 변경. series_id 는 dataset 으로 바꾼다."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("changes 가 필요합니다")
    if len(changes) > 400:
        raise ValueError("한 번에 400개 변경까지")
    links = link_datasets()
    out: list[dict[str, Any]] = []
    for c in changes:
        if not isinstance(c, dict):
            raise ValueError("항목 형식 오류")
        pid = str(c.get("provider") or "")
        if pid not in R.BY_ID:
            raise ValueError(f"알 수 없는 공급처: {pid[:20]}")
        sids = c.get("series_ids") or ([c["series_id"]] if c.get("series_id") else [])
        if sids and c.get("dataset"):
            raise ValueError("series_ids 와 dataset 은 함께 쓰지 않습니다")
        if sids:
            for sid in sids:
                ds = links.get((str(sid), pid))
                if not ds:
                    raise ValueError(f"{sid} 는 {pid} 공급처 연결이 없습니다")
                out.append({**{k: v for k, v in c.items() if k not in ("series_ids",)}, "provider": pid, "dataset": ds, "series_id": str(sid)})
        else:
            out.append({**c, "provider": pid, "dataset": str(c.get("dataset") or "")})
    # 같은 (공급처, 항목 ID, 이용 항목)이 두 번이면 뒤의 것이 이긴다 — 미리보기에서 겹침을 알린다
    seen: dict[tuple[str, str, str], int] = {}
    for i, r in enumerate(out):
        seen[(r["provider"], r["dataset"], str(r.get("item")))] = i
    return [r for i, r in enumerate(out) if seen[(r["provider"], r["dataset"], str(r.get("item")))] == i]


def token_of(rows: list[dict[str, Any]]) -> str:
    keys = ("provider", "dataset", "item", "status", "url", "checked_on", "basis", "note", "restriction", "series_id", "source_ref")
    norm = sorted(json.dumps({k: r.get(k) for k in keys}, ensure_ascii=False, sort_keys=True) for r in rows)
    return hashlib.sha256("\n".join(norm).encode()).hexdigest()[:24]


class Overlay:
    """적용 전 이용조건(미리보기): hub.terms 결과에 변경을 덮어 계산한다. 쓰기 없음."""

    def __init__(self, hub: Any, rows: list[dict[str, Any]]) -> None:
        self.hub = hub
        self.by: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            self.by.setdefault(r["provider"], []).append(r)
        self._cache: dict[str, dict[str, Any]] = {}

    def terms(self, pid: str) -> dict[str, Any]:
        if pid in self._cache:
            return self._cache[pid]
        t = self.hub.terms(pid)
        t = {**t, "items": [dict(i) for i in t["items"]], "exceptions": [dict(e) for e in t["exceptions"]]}
        for r in self.by.get(pid, []):
            row = {"item": r["item"], "status": r["status"], "status_label": R.TERMS_STATUS.get(r["status"], r["status"]), "basis": r.get("basis"),
                   "url": r.get("url"), "checked_on": r.get("checked_on"), "restriction": r.get("restriction"), "default": False}
            if r["dataset"]:
                t["exceptions"] = [e for e in t["exceptions"] if not (e["dataset"] == r["dataset"] and e["item"] == r["item"])]
                t["exceptions"].append({**row, "dataset": r["dataset"], "series_id": r.get("series_id")})
            else:
                t["items"] = [({**i, **row} if i["item"] == r["item"] else i) for i in t["items"]]
        self._cache[pid] = t
        return t

    def effective(self, pid: str, item: str, dataset: str | None) -> dict[str, Any]:
        return self.hub.terms_effective(pid, item, dataset, terms=self.terms(pid))

    def allow(self, pid: str, item: str, dataset: str | None) -> bool:
        try:
            return bool(self.effective(pid, item, dataset)["permitted"])
        except Exception:  # noqa: BLE001
            return False


def preview(hub: Any, xsvc: Any, changes: list[dict[str, Any]]) -> dict[str, Any]:
    """일괄 적용 미리보기(쓰기 없음): 변경 검사 → 항목별 전후 → 영향 받는 연결 → 준비 상태 개수 전후."""
    rows = resolve_changes(changes)
    checked: list[dict[str, Any]] = []
    by_p: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_p.setdefault(r["provider"], []).append(r)
    for pid, rs in by_p.items():
        checked += hub.validate_terms(pid, rs, max_changes=400)
    ov = Overlay(hub, checked)
    links = link_datasets()
    detail = []
    for r in checked:
        before = hub.terms_effective(r["provider"], r["item"], r["dataset"] or None)
        after = ov.effective(r["provider"], r["item"], r["dataset"] or None)
        affected = ([r["series_id"]] if r.get("series_id") else dataset_series(r["provider"], r["dataset"])) if r["dataset"] else \
            sorted({sid for (sid, p) in links if p == r["provider"]})
        detail.append({"provider": r["provider"], "dataset": r["dataset"] or "(공급처 기본)", "item": r["item"],
                       "item_label": dict(R.TERMS_ITEMS).get(r["item"], r["item"]), "before": before["status_label"], "before_source": before["source_label"],
                       "after": after["status_label"], "restriction": r.get("restriction"), "permitted_before": before["permitted"],
                       "permitted_after": after["permitted"], "changed": (before["status"], before.get("restriction")) != (after["status"], after.get("restriction"))
                       or before["source"] != after["source"], "affected_series": affected[:80], "affected_count": len(affected),
                       "individual_review": after.get("individual_review")})
    cat = xsvc.catalog()
    c0 = xsvc.candidates(cat)
    c1 = xsvc.candidates(cat, allow=ov.allow)
    st0 = {r["series_id"]: r["ready"] for r in c0["rows"]}
    moved = [{"series_id": r["series_id"], "name": r["name"], "before": st0.get(r["series_id"]), "after": r["ready"]}
             for r in c1["rows"] if st0.get(r["series_id"]) != r["ready"]]
    return {"changes": detail, "count": len(checked), "token": token_of(checked), "tally_before": c0["tally"], "tally_after": c1["tally"],
            "ready_changes": moved, "note": "아직 적용하지 않았습니다. 이 미리보기의 확인 값(token)으로 적용하면 같은 내용만 기록됩니다(이전 값은 이력으로 남음)."}


def apply(hub: Any, changes: list[dict[str, Any]], token: str, by: str | None) -> dict[str, Any]:
    rows = resolve_changes(changes)
    checked: list[dict[str, Any]] = []
    by_p: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_p.setdefault(r["provider"], []).append(r)
    for pid, rs in by_p.items():
        checked += hub.validate_terms(pid, rs, max_changes=400)
    if token_of(checked) != str(token or ""):
        raise ValueError("미리보기와 내용이 다릅니다 — 다시 미리보기를 한 뒤 적용하세요")
    n = hub.write_terms(checked, by)
    return {"applied": n, "providers": sorted(by_p)}


def collect_permission(hub: Any, series_id: str, pid: str, *, need_collect: bool = True, get: Callable[..., Any] | None = None) -> dict[str, Any]:
    """수집·적재 가능 여부(이용조건만): 장기 데이터 저장은 언제나, 자동 수집은 외부에서 새로 받을 때만 필요(장기 보관과 자동 수집 구분)."""
    ds = link_datasets().get((series_id, pid))
    eff = get or hub.terms_effective
    lt = eff(pid, "long_term", ds)
    ac = eff(pid, "auto_collect", ds) if need_collect else None
    reasons = []
    if not lt["permitted"]:
        reasons.append(f"장기 데이터 저장 {lt['status_label']}({lt['source_label']})" + (f" — 개별 검토 대상: {lt['individual_review']}" if lt.get("individual_review") else ""))
    if ac is not None and not ac["permitted"]:
        reasons.append(f"자동 수집 {ac['status_label']}({ac['source_label']})" + (f" — 개별 검토 대상: {ac['individual_review']}" if ac.get("individual_review") else ""))
    conds = [x["restriction"] for x in (lt, ac) if x and x.get("restriction") and x["permitted"]]
    return {"ok": not reasons, "long_term": lt, "auto_collect": ac, "reasons": reasons, "conditions": conds, "dataset": ds}
