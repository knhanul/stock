"""공급처 기본 이용 정책(STOCK-FIX-01).

공급처마다 확인한 이용 범위와 제한을 프로그램이 갖고 있다. 관리자가 provider_terms 표를 채우지 않아도 적용된다.
- 확인된 범위만 적는다. 근거를 찾지 못한 항목은 'unknown' 으로 두고 허용으로 바꾸지 않는다.
- 적용 순서(provider_hub.terms_effective): 지표별 기록 → 지표별 기본 정책 → 공급처 기록 → 공급처 기본 정책.
  다만 공급처 기록이 금지면 지표별 기본 정책보다 우선한다. 기존 provider_terms 기록은 그대로 쓰되,
  근거 없이 허용으로만 적힌 기록(unverified)은 적용하지 않고 기본 정책을 쓴다.
- 정책을 바꾸려면 근거(주소·확인일)와 함께 이 파일을 고친다.
"""

from __future__ import annotations

from typing import Any

from . import provider_registry as R

_SURVEY = "STOCK-05A-PROVIDER-TERMS(운영 조사 2026-12-21)"
_RECHECK = "STOCK-FIX-01 공식 페이지 재확인(2026-12-23)"
_NURI4 = "공공누리 제4유형(출처표시·상업적 이용금지·변경금지)"
_KRX = "포털 안내: 상업적 목적과 관계없이 제3자 무단 제공·재배포 금지"
_BOK = "한국은행 저작권 안내: 공개한 공공데이터는 별도 절차 없이 이용 가능"
_FRED_STORE = "FRED 이용약관이 사전 서면 동의 없는 저장·캐시·보관과 데이터베이스 편입을 금지(금지 조항 p, API 조항 l)"
_FRED_USER = "사용자 결정(D-139 보완, 2026-12-23): 저장 허용. FRED 이용약관은 사전 서면 동의 없는 저장을 금지(금지 조항 p, API 조항 l)하며 동의는 받지 않은 상태"
_FRED_KEEP = "개인 비상업 이용, FRED 출처와 저작권 고지 유지, 제3자 제공·외부 AI 전달 금지"
_FRED_COPY = "FRED 이용약관: 사전 서면 허가 없는 배포·재게시 금지"
_D029 = "사용자 결정 D-029: 야후 원본 외부 공개·외부 AI 전송 제외"
_YAHOO_USER = "사용자 결정(D-172, 2026-12-24): 원자재 9종의 매일 자동 수집과 저장 허용. 비공식 경로이고 야후 약관은 자동화 수집을 제한(운영 조사 2026-12-21)하며 동의는 받지 않은 상태"
_KIS_UNK = "공개 안내에서 장기 저장 조항을 찾지 못함. 로그인 뒤 볼 수 있는 약관 전문이나 고객센터 확인 필요(U8a)"
_NO_BASIS = "공개 안내에서 근거를 찾지 못함"


def _c(item: str, status: str, basis: str, restriction: str | None = None, url: str | None = None) -> dict[str, Any]:
    return {"item": item, "status": status, "basis": basis, "restriction": restriction, "url": url}


def _broker(limit: str) -> list[dict[str, Any]]:
    """증권사 Open API 공통(한투·키움·토스): 조회는 가능, 장기 저장은 근거 확인 전."""
    return [
        _c("personal_view", "allowed", "개인 계좌 Open API 조회"),
        _c("internal_stats", "allowed", "개인 계좌 Open API 조회"),
        _c("long_term", "unknown", _KIS_UNK),
        _c("auto_collect", "conditional", "공식 API 호출 한도", limit),
        _c("internal_display", "unknown", _NO_BASIS),
        _c("external_ai", "unknown", _NO_BASIS),
        _c("public", "forbidden", "거래소 시세 재배포 제한"),
        _c("redistribute", "forbidden", "거래소 시세 재배포 금지"),
    ]


DEFAULTS: dict[str, dict[str, Any]] = {
    "ecos": {"label": "한국은행 ECOS", "url": "https://www.bok.or.kr/portal/main/contents.do?menuNo=200228", "checked_on": "2026-12-23", "source_ref": _RECHECK,
             "summary": "출처를 밝히면 저장하고 분석할 수 있습니다. 가공했으면 그 사실도 밝혀야 합니다. 물가·수출입·시장금리처럼 다른 기관이 만든 통계는 그 기관의 조건도 따릅니다.",
             "items": [
        _c("personal_view", "allowed", _BOK),
        _c("internal_stats", "allowed", _BOK),
        _c("long_term", "conditional", _BOK, "출처(한국은행) 표시, 다른 기관이 만든 통계는 그 기관 조건 준수"),
        _c("auto_collect", "conditional", "Open API 공식 제공. 과도하게 호출하면 ERROR-602 로 제한", "수집 워커의 호출 간격과 하루 상한 준수"),
        _c("internal_display", "conditional", _BOK, "화면에 출처 표시"),
        _c("external_ai", "conditional", _BOK, "출처 표시. 외부 AI 전송은 허용으로 확인되기 전까지 차단"),
        _c("public", "conditional", _BOK, "출처 표시. 이 서비스는 기본 차단"),
        _c("redistribute", "conditional", _BOK, "출처 표시, 원천 기관 조건 확인. 이 서비스는 기본 차단"),
    ]},
    "datago": {"label": "공공데이터포털(금융위원회)", "url": "https://www.data.go.kr/data/15094807/openapi.do", "checked_on": "2026-12-23", "source_ref": _RECHECK,
               "summary": "공공누리 제4유형입니다. 출처를 밝히고 비상업으로, 값을 바꾸지 않고 써야 합니다. 다른 사람에게 제공하거나 재배포할 수 없습니다.", "items": [
        _c("personal_view", "allowed", f"{_NURI4}, 무료·자동 승인"),
        _c("internal_stats", "conditional", _NURI4, "비상업 개인 분석만"),
        _c("long_term", "conditional", f"{_NURI4}. 저장을 금지하는 문구 없음", "출처(금융위원회·한국거래소) 표시, 비상업 개인 이용, 받은 값 그대로 보관, 제3자 제공·재배포 금지"),
        _c("auto_collect", "conditional", "개발계정 하루 10,000건, 자동 승인", "하루 호출 한도 준수(수집 워커 상한)"),
        _c("internal_display", "unknown", f"{_KRX}. 다른 사용자에게 보여 주는 것이 제3자 제공인지 확인 필요"),
        _c("external_ai", "forbidden", _KRX),
        _c("public", "forbidden", _KRX),
        _c("redistribute", "forbidden", _KRX),
        _c("derived", "unknown", f"{_NURI4}. 개인 분석용 계산값이 변경금지에 해당하는지 확인 필요"),
    ]},
    "fred": {"label": "FRED", "url": "https://fred.stlouisfed.org/legal/terms/", "checked_on": "2026-12-23", "source_ref": _RECHECK,
             "summary": "개인 비상업 용도로 조회할 수 있습니다. 약관은 사전 서면 동의 없는 저장을 금지하지만, 사용자 결정으로 NAS 에 저장합니다. VIX 와 하이일드 스프레드는 제외합니다.", "items": [
        _c("personal_view", "allowed", "FRED 이용약관: 개인 비상업 이용"),
        _c("internal_stats", "conditional", "FRED 이용약관: 개인 비상업 이용", "개인 비상업 이용, 저작권 고지 유지, AI 개발·학습에 사용 금지"),
        _c("long_term", "conditional", _FRED_USER, _FRED_KEEP),
        _c("auto_collect", "conditional", "공식 API 분당 120회(FRED 오류 코드 문서)", "공식 API 로만, 분당 120회 미만"),
        _c("internal_display", "conditional", "FRED 이용약관: 개인 비상업 이용", "FRED 출처와 저작권 고지 표시"),
        _c("external_ai", "forbidden", "FRED 이용약관: AI 개발·학습 사용 금지, 저장본 제3자 제공 금지"),
        _c("public", "forbidden", _FRED_COPY),
        _c("redistribute", "forbidden", _FRED_COPY),
        _c("raw_store", "conditional", _FRED_USER, _FRED_KEEP),
    ], "exceptions": [
        {"dataset": "VIXCLS", "series_id": "IDX.US.VIX", "review": True, "url": "https://fred.stlouisfed.org/series/VIXCLS", "items": [
            _c("long_term", "forbidden", f"{_FRED_STORE}. CBOE 저작권 자료"),
            _c("auto_collect", "conditional", "공식 API", "공식 API 로만, 분당 120회 미만"),
            _c("external_ai", "forbidden", "CBOE 저작권: 개인 용도 밖은 사전 허가 필요"),
            _c("public", "forbidden", "CBOE 사전 허가 필요"),
            _c("redistribute", "forbidden", "CBOE 사전 허가 필요"),
        ]},
        {"dataset": "BAMLH0A0HYM2", "series_id": "RATE.US.HY_OAS", "review": True, "url": "https://fred.stlouisfed.org/series/BAMLH0A0HYM2", "items": [
            _c("long_term", "forbidden", "ICE Data Indices 저작권: 서면 허가 없는 복제 금지. FRED 는 최근 3년만 제공(U30)"),
            _c("auto_collect", "conditional", "공식 API", "공식 API 로만"),
            _c("external_ai", "forbidden", "제3자 제공 금지(ICE)"),
            _c("public", "forbidden", "ICE 서면 허가 필요"),
            _c("redistribute", "forbidden", "ICE 서면 허가 필요"),
        ]},
    ]},
    "kis": {"label": "한국투자증권", "url": "https://apiportal.koreainvestment.com/about", "checked_on": "2026-12-21", "source_ref": _SURVEY,
            "summary": "개인 계좌로 조회하고 분석할 수 있습니다. 장기 저장을 허용하거나 금지하는 공개 근거를 찾지 못해 확인 전까지 NAS 에 적재하지 않습니다.",
            "items": _broker("공식 호출 한도 준수")},
    "kiwoom": {"label": "키움증권", "url": "https://openapi.kiwoom.com/intro/serviceInfo", "checked_on": "2026-12-21", "source_ref": _SURVEY,
               "summary": "개인 계좌로 조회하고 분석할 수 있습니다. 장기 저장 근거는 확인이 필요합니다. 수집은 기존 키움 수집기가 맡습니다.",
               "items": _broker("공식 호출 한도 준수(기존 수집기 운영 그대로)")},
    "toss": {"label": "토스증권", "url": None, "checked_on": "2026-12-21", "source_ref": _SURVEY,
             "summary": "개인 계좌로 조회하고 분석할 수 있습니다. 장기 저장 근거는 확인이 필요합니다. 수집은 기존 토스 워커가 맡습니다.",
             "items": _broker("공식 호출 한도 준수(토스 워커만 호출)")},
    "yahoo": {"label": "Yahoo Finance", "url": "https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html", "checked_on": "2026-12-21", "source_ref": _SURVEY,
              "summary": "비공식 경로이며 비상업 개인 이용만 가능합니다. 약관은 자동화 수집을 제한하지만, 사용자 결정으로 원자재 9종을 하루 한 번 받아 저장합니다. 외부 공개와 외부 AI 전달은 막습니다.", "items": [
        _c("personal_view", "allowed", "Yahoo 이용약관: 비상업 개인 이용"),
        _c("internal_stats", "conditional", "Yahoo 이용약관: 비상업 개인 이용", "비상업 개인 분석만"),
        _c("long_term", "conditional", _YAHOO_USER, "개인 내부 조회·분석용, 외부 공개·외부 AI 전달 금지"),
        _c("auto_collect", "conditional", _YAHOO_USER, "원자재 9종 일별 시세만, 하루 한 번과 재확인, 하루 호출 상한 준수"),
        _c("internal_display", "forbidden", "운영 조사 2026-12-21: 금지 확인. 본인 조회만"),
        _c("external_ai", "policy_block", _D029),
        _c("public", "policy_block", _D029),
        _c("redistribute", "policy_block", _D029),
    ]},
}

_NOT_SURVEYED = {"status": "unknown", "basis": "조사하지 않은 항목", "restriction": None, "url": None}
BLOCKING = ("forbidden", "policy_block")


PLACEHOLDER = "확인 전(D-032"      # 예전 입력 화면이 근거 칸에 넣어 두던 기본 문구. 근거로 보지 않는다


def unverified(rec: dict[str, Any]) -> bool:
    """허용으로 적었지만 근거·주소·확인일이 모두 없는 기록. 이런 기록은 기본 정책을 풀지 못한다(표에는 그대로 둔다)."""
    basis = str(rec.get("basis") or "").strip()
    return rec["status"] in ("allowed", "conditional") and (not basis or basis.startswith(PLACEHOLDER)) and not rec.get("url") and not rec.get("checked_on")


def default_item(pid: str, item: str) -> dict[str, Any]:
    p = DEFAULTS.get(pid) or {}
    row = next((i for i in p.get("items", []) if i["item"] == item), None)
    if row is None:
        return {**_NOT_SURVEYED, "item": item, "checked_on": None, "source_ref": None}
    return {**row, "url": row["url"] or p["url"], "checked_on": p["checked_on"], "source_ref": p["source_ref"]}


def default_exceptions(pid: str) -> list[dict[str, Any]]:
    p = DEFAULTS.get(pid) or {}
    return [{**i, "dataset": ex["dataset"], "series_id": ex["series_id"], "url": i["url"] or ex["url"], "checked_on": p["checked_on"], "source_ref": p["source_ref"]}
            for ex in p.get("exceptions", []) for i in ex["items"]]


def use_label(eff: dict[str, Any]) -> str:
    """화면용: 이 항목이 지금 프로그램에서 어떻게 적용되는지."""
    st, item = eff["status"], eff["item"]
    if item in ("public", "redistribute") and not eff["permitted"]:
        return "차단"
    if st in BLOCKING:
        return "제한"
    if st == "unknown":
        return "확인 필요"
    if item == "external_ai" and not eff["permitted"]:
        return "차단"
    if eff.get("individual_review") and not eff["permitted"]:
        return "확인 필요"
    return "가능" if st == "allowed" else "조건부 가능"


def block_reason(eff: dict[str, Any]) -> str | None:
    """막힌 구체적 이유. 쓸 수 있으면 None."""
    if eff["permitted"]:
        return None
    label = dict(R.TERMS_ITEMS).get(eff["item"], eff["item"])
    basis = eff.get("basis") or "근거 기록 없음"
    if eff["status"] in BLOCKING:
        return f"{label} 제한: {basis}"
    if eff.get("individual_review"):
        return f"{label} 확인 필요: {eff['individual_review']}"
    if eff["status"] == "conditional":
        return f"{label} 확인 필요: 지켜야 할 조건이 기록되지 않음"
    return f"{label} 확인 필요: {basis}"
