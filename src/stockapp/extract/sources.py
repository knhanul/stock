"""추출 대상 목록(STOCK-05): 지표 사전 34개 × 공급처 매핑 46개(mdcatalog.series_sources) + 추가 조사 후보.

같은 정의를 다시 적지 않는다. 지표·매핑은 mdcatalog(원본 provider_registry)에서 만들고, 여기서는 어댑터가 쓰는
'추출 방식(cap)·호출 인자·가격 기준(basis)'만 덧붙인다.
- 표준 ID 가 없는 후보(FRED 추가 시리즈, ECOS 항목 검색 결과)는 series_id 를 '~공급처:코드' 로 두고 '미등록 후보'로 표시한다.
  후보를 정식 지표로 등록하려면 mdcatalog.SERIES·provider_registry 에 추가하고 nas-md seed 로 반영한다(D-057).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .. import macro, mdcatalog
from .. import provider_registry as reg
from .model import CAP


@dataclass(frozen=True)
class Source:
    key: str
    series_id: str
    provider_id: str
    code: str | None
    cap: str
    frequency: str = "D"
    kind: str = "price"             # price·index·fx·rate·stat·unknown
    unit: str | None = None         # 등록 단위(공급처 문서·사전 기준)
    registry_ref: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    basis: dict[str, Any] = field(default_factory=dict)
    cap_note: str = ""
    official_start: str | None = None   # 공식 문서로 확인한 제공 시작(없으면 None)
    candidate: bool = False
    name: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["cap_label"] = CAP.get(self.cap, self.cap)
        return d


_KIND = {"IDX": "index", "CMD": "price", "FX": "fx", "RATE": "rate", "ECO": "stat"}
_PRICE_BASIS = {
    "kis": "일 종가(공급처 일별 시세)", "datago": "일 종가(공급처 일별 시세)", "fred": "일 종가·관측값(공급처 산출)",
    "kiwoom": "분봉 마지막 값(수집기 index_1m)", "toss": "분봉 마지막 값(토스 지수 1분봉)", "yahoo": "선물 연속 근월물 일 종가(야후)",
    "ecos": "공급처 산출(통계)",
}
# 표준 ID 그룹별 주 공급처 선호 순서(개발자 제안 — 실제 수신 검증 결과로 바꿀 수 있음)
PREFERENCE = [
    ("IDX.KR.", ["datago", "kiwoom", "toss"]),
    ("IDX.US.VIX", ["fred", "kis"]),
    ("IDX.", ["kis", "fred"]),
    ("CMD.", ["yahoo", "kis"]),
    ("FX.USDKRW.BOK_BASE", ["ecos"]),
    ("FX.USD_BROAD", ["fred"]),
    ("FX.", ["kis", "ecos", "fred"]),
    ("RATE.US.", ["fred", "kis"]),
    ("RATE.KR.", ["ecos"]),
    ("RATE.", ["fred", "kis", "ecos"]),
]


def preference(series_id: str) -> list[str]:
    for p, order in PREFERENCE:
        if series_id.startswith(p):
            return order
    return []


def _cap(pid: str, ds: reg.Dataset, code: str | None) -> tuple[str, str, dict[str, Any]]:
    """(cap, 설명, 인자)."""
    if pid == "kis":
        ind = macro.BY_ID.get(ds.id)
        if ind is None or not ind.ready or not ind.code:
            return "needs_check", (ind.note if ind else ds.note) or "조회 코드·시장 구분 미확인", {}
        return "external", "한투 해외지수 일별 시세 FHKST03030100(조회 전용)", {"div": ind.div, "code": ind.code}
    if pid == "kiwoom":
        if ds.id == "kw_kospi":
            return "stored", "수집기가 저장한 코스피(001) 지수 분봉의 날짜별 마지막 값(웹은 키움 토큰을 발급하지 않음)", {"code": "001"}
        return "worker_needed", "수집기는 코스피(001) 지수만 저장 — 키움 직접 조회는 수집기에 요청을 위임할 경로가 없어 워커 연동 필요", {"code": code}
    if pid == "toss":
        return "stored", "토스 워커가 남긴 지수 마지막 값(quotes.db) + NAS toss_index_1m(관리자 실행 때 NAS 읽기)", {"code": code}
    if pid == "yahoo":
        return "stored", "yahoo.db 저장 자료(외부 요청 없음)", {"symbol": code}
    if pid == "ecos":
        if not code or "/" not in code:
            return "needs_check", "통계표·항목 코드 미확인(U7) — ECOS 항목 검색으로 확인 후 실행", {}
        t, i = code.split("/", 1)
        return "external", "ECOS StatisticSearch", {"table": t, "item": i, "cycle": "D"}
    if pid == "datago":
        return "external", "금융위원회 지수시세정보 getStockMarketIndex_V3", {"op": "index", "idx": code}
    if pid == "fred":
        if not code:
            return "not_supported", ds.note, {}
        return "external", "FRED series/observations(API v1)", {"series": code}
    return "not_supported", "", {}


def registered() -> list[Source]:
    """md_series_source 와 같은 행(46개) → 추출 대상."""
    dsmap = {f"{pid}:{d.id}": d for pid, items in reg.DATASETS.items() for d in items}
    out: list[Source] = []
    for m in mdcatalog.series_sources():
        s = mdcatalog.SERIES_BY_ID[m["series_id"]]
        ds = dsmap[m["registry_ref"]]
        pid = m["provider_id"]
        code = m["provider_code"]
        cap, note, params = _cap(pid, ds, code)
        kind = _KIND.get(s.category, "price")
        unconfirmed = False
        if pid == "kis" and s.category == "RATE":
            kind, unconfirmed = "unknown", True     # 한투 국채 값이 수익률인지 가격인지 미확인(마스터 표기만)
        if pid == "ecos" and m["series_id"].startswith("FX."):
            kind = "fx"
        basis = {"instrument": s.instrument, "price_basis": _PRICE_BASIS.get(pid, ""), "unit": s.unit, "adjust": "none",
                 "definition": s.series_id, "kind": "rate" if kind == "rate" else kind, "unconfirmed": unconfirmed}
        if pid == "fred" and s.category == "RATE":
            basis["price_basis"] = "만기 고정 수익률(일별)"
        if pid in ("kis", "datago") and s.category == "IDX":
            basis["price_basis"] = "일 종가"
        if pid == "fred" and s.series_id == "IDX.US.VIX":
            basis["price_basis"] = "일 종가"
        hist = ds.history if ds.history and ds.history != "확인 필요" else None
        out.append(Source(key=f"{m['series_id']}|{pid}|{code or '-'}", series_id=m["series_id"], provider_id=pid, code=code, cap=cap,
                          frequency=s.frequency, kind=kind, unit=s.unit or ds.unit, registry_ref=m["registry_ref"], params=params,
                          basis=basis, cap_note=note, official_start=hist, name=s.name_ko))
    return out


# 추가 조사 후보(지시서 8.6). 이름·단위·주기·계절조정은 하드코딩하지 않고 실행 때 FRED series 정보 API 응답으로 표시한다.
FRED_CANDIDATES = ("DGS30", "T10Y2Y", "CPIAUCSL", "CPILFESL", "PCEPI", "UNRATE", "PAYEMS", "ICSA", "GDP", "INDPRO", "RSAFS", "M2SL", "WALCL", "T10YIE")
# 이미 등록된 FRED 매핑(DGS2·DGS10·DFF·VIXCLS·DTWEXBGS)은 registered() 에 있음


def fred_candidate(code: str) -> Source:
    return Source(key=f"~FRED:{code}|fred|{code}", series_id=f"~FRED:{code}", provider_id="fred", code=code, cap="external",
                  frequency="?", kind="unknown_meta", unit=None, params={"series": code, "meta": True},
                  basis={"instrument": "fred", "price_basis": "FRED 시리즈 정의", "unit": None, "adjust": "none", "definition": code, "kind": "stat"},
                  cap_note="미등록 후보 — 공식 이름·단위·주기·계절조정은 FRED series 정보로 확인", candidate=True, name=f"FRED {code}")


def ecos_candidate(table: str, item: str, cycle: str, name: str = "") -> Source:
    code = f"{table}/{item}"
    return Source(key=f"~ECOS:{code}:{cycle}|ecos|{code}", series_id=f"~ECOS:{code}:{cycle}", provider_id="ecos", code=code, cap="external",
                  frequency={"D": "D", "M": "M", "Q": "Q", "A": "A"}.get(cycle, "D"), kind="stat", unit=None,
                  params={"table": table, "item": item, "cycle": cycle},
                  basis={"instrument": "stat", "price_basis": "ECOS 통계", "unit": None, "adjust": "none", "definition": code, "kind": "stat"},
                  cap_note="ECOS 항목 검색으로 고른 미등록 후보", candidate=True, name=name or f"ECOS {code}")


def all_sources() -> list[Source]:
    return registered() + [fred_candidate(c) for c in FRED_CANDIDATES]


def series_list() -> list[dict[str, Any]]:
    """지표 34개 + 매핑(정의 기준, 실행 결과 없음)."""
    srcs = registered()
    by: dict[str, list[Source]] = {}
    for s in srcs:
        by.setdefault(s.series_id, []).append(s)
    out = []
    for s in mdcatalog.SERIES:
        mine = by.get(s.series_id, [])
        pref = preference(s.series_id)
        mine.sort(key=lambda x: (pref.index(x.provider_id) if x.provider_id in pref else 99, x.provider_id))
        out.append({"series_id": s.series_id, "name": s.name_ko, "category": s.category, "category_ko": mdcatalog.CATEGORY_KO.get(s.category, s.category),
                    "unit": s.unit, "frequency": s.frequency, "priority": s.priority, "core": s.priority == 1, "note": s.note,
                    "negative_allowed": s.negative_allowed, "instrument": s.instrument, "price_type": s.price_type,
                    "calendar_id": s.calendar_id, "yahoo": any(x.provider_id == "yahoo" for x in mine),
                    "sources": [x.to_dict() for x in mine], "preference": pref})
    return out
