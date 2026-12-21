"""공급처 간 값 비교(STOCK-05 13절).

같은 표준 ID 라도 산출 기준이 다르면 값 차이를 정합성 오류로 보지 않는다.
정합성 오류 '후보'는 상품·거래일·단위·가격 기준·통계 정의·수정 방식이 모두 같을 때만.
다른 표준 ID(원달러 시장환율 ↔ 매매기준율, DXY ↔ 광의 달러지수, 국채 가격 ↔ 수익률, WTI 선물 ↔ 현물)는 같은 시계열로 비교하지 않는다.
"""

from __future__ import annotations

from typing import Any

from . import units

# 같은 시계열로 비교하지 않는 표준 ID 쌍(서로 다른 지표, D-026·D-058)
NEVER_SAME = [
    ({"FX.USDKRW"}, {"FX.USDKRW.BOK_BASE"}, "원·달러 시장 환율과 한국은행 매매기준율은 산출 기준이 다름"),
    ({"FX.DXY"}, {"FX.USD_BROAD"}, "ICE 달러인덱스와 연준 광의 달러지수는 다른 지수(D-026)"),
]
# 허용오차(상대·절대). 같은 기준일 때만 쓴다.
TOL = {"price": ("rel", 0.001), "index": ("rel", 0.001), "fx": ("rel", 0.002), "rate": ("abs", 0.02), "stat": ("rel", 0.0)}


def basis_key(b: dict[str, Any]) -> tuple:
    return (b.get("instrument"), b.get("price_basis"), b.get("unit"), b.get("adjust"), b.get("definition"))


def pair(series_id: str, a: dict[str, Any], b: dict[str, Any], *, other_series: str | None = None) -> dict[str, Any]:
    """a·b: {"provider_id", "provider_name", "basis": {...}, "rows": [...]}. 같은 표준 ID 의 두 공급처 결과."""
    out: dict[str, Any] = {"series_id": series_id, "a": a["provider_id"], "b": b["provider_id"], "a_name": a.get("provider_name"),
                           "b_name": b.get("provider_name")}
    if other_series:
        for x, y, why in NEVER_SAME:
            if (series_id in x and other_series in y) or (series_id in y and other_series in x):
                return {**out, "comparable": False, "verdict": "비교 안 함", "reason": why, "rows": [], "needs_check": False}
    ba, bb = a.get("basis") or {}, b.get("basis") or {}
    diffs = [k for k, ka, kb in (("상품", ba.get("instrument"), bb.get("instrument")), ("가격 기준", ba.get("price_basis"), bb.get("price_basis")),
                                 ("단위", ba.get("unit"), bb.get("unit")), ("수정 방식", ba.get("adjust"), bb.get("adjust")),
                                 ("통계 정의", ba.get("definition"), bb.get("definition"))) if ka != kb]
    # 정의 차이(시장환율·매매기준율, 현물·선물, 국채 가격·수익률, 수익률 산출 방식, 실효·목표 금리) — STOCK-05A units.definition_conflict
    for d in units.definition_conflict(series_id, ba, other_series or series_id, bb):
        if d not in diffs:
            diffs.append(d)
    if ba.get("unit") and bb.get("unit") and "단위" in diffs:
        verdict_u, _ = units.compare(ba.get("unit"), bb.get("unit"), context=units.unit_context(series_id))
        if verdict_u == units.SAME:
            diffs.remove("단위")
    unknown = [p for p, bx in ((a["provider_id"], ba), (b["provider_id"], bb)) if bx.get("unconfirmed")]
    ra = {r["date"]: r.get("value") for r in a.get("rows") or [] if r.get("date") and r.get("value") is not None}
    rb = {r["date"]: r.get("value") for r in b.get("rows") or [] if r.get("date") and r.get("value") is not None}
    common = sorted(set(ra) & set(rb))
    mode, tol = TOL.get(ba.get("kind") or "price", ("rel", 0.001))
    same_basis = not diffs and not unknown
    rows = []
    over = 0
    for d in common[-60:]:
        va, vb = ra[d], rb[d]
        ad = vb - va
        rd = (ad / va) if va else None
        exceeds = (abs(ad) > tol) if mode == "abs" else (rd is not None and abs(rd) > tol)
        if exceeds:
            over += 1
        rows.append({"date": d, "a": va, "b": vb, "abs_diff": round(ad, 6), "rel_diff_pct": None if rd is None else round(rd * 100, 4),
                     "exceeds": exceeds})
    tol_label = f"±{tol:g}%p" if mode == "abs" else f"±{tol * 100:g}%"
    if not common:
        verdict, reason = "비교 불가", "같은 기준일 자료 없음(두 공급처 모두 수신한 날이 없음)"
    elif unknown:
        verdict, reason = "기준 미확인", "기준(가격·수익률 등) 미확인 공급처가 있어 값 차이를 오류로 판정하지 않음: " + ", ".join(unknown)
    elif diffs:
        verdict, reason = "기준 다름", "다른 점: " + ", ".join(diffs) + " — 값 차이를 오류로 판정하지 않음"
    elif over:
        verdict, reason = "정합성 오류 후보", f"허용오차 {tol_label} 초과 {over}일 — 원본 확인 필요"
    else:
        verdict, reason = "일치(허용오차 안)", f"허용오차 {tol_label} 안"
    return {**out, "comparable": bool(common) and same_basis, "verdict": verdict, "reason": reason, "tolerance": tol_label,
            "common_days": len(common), "exceed_days": over, "rows": rows, "needs_check": verdict in ("정합성 오류 후보", "기준 미확인"),
            "basis_a": ba, "basis_b": bb, "basis_diff": diffs}


def compare_results(results: list[dict[str, Any]], rows_of) -> list[dict[str, Any]]:
    """한 실행의 결과들에서 같은 표준 ID 를 두 공급처 이상이 수신한 경우 모든 쌍을 비교. rows_of(key) → 행 목록."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        if r.get("status") in ("ok", "stored_ok") and r.get("series_id") and not str(r["series_id"]).startswith("~"):
            by.setdefault(r["series_id"], []).append(r)
    out = []
    for sid, rs in by.items():
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                a, b = rs[i], rs[j]
                if a["provider_id"] == b["provider_id"]:
                    continue
                out.append(pair(sid, {"provider_id": a["provider_id"], "provider_name": a.get("provider_name"), "basis": a.get("basis"),
                                      "rows": rows_of(a["key"])},
                                {"provider_id": b["provider_id"], "provider_name": b.get("provider_name"), "basis": b.get("basis"),
                                 "rows": rows_of(b["key"])}))
    return out


NOT_SAME_SERIES = [
    {"a": "FX.USDKRW(원·달러 시장 환율)", "b": "FX.USDKRW.BOK_BASE(한국은행 매매기준율)", "why": "산출 기준이 다름(D-058)"},
    {"a": "FX.DXY(ICE 달러인덱스)", "b": "FX.USD_BROAD(FRED 광의 달러지수)", "why": "다른 지수(D-026) — 대체하지 않음"},
    {"a": "미국 국채 가격", "b": "미국 국채 수익률", "why": "가격·수익률은 다른 지표"},
    {"a": "한투 Y0202·Y0201(시장 수익률, 운영 관측 %)", "b": "FRED DGS10·DGS30(만기 고정 수익률 CMT)",
     "why": "둘 다 수익률이지만 산출 방식이 달라 같은 시계열로 병합하지 않음 — 교차검증(차이 확인)만"},
    {"a": "RATE.US.EFFR(실효 연방기금금리 DFF)", "b": "RATE.US.FFR_TARGET_UPPER·LOWER(정책 목표 범위)", "why": "시장 결과와 정책 목표는 다른 지표"},
    {"a": "CMD.WTI(근월물 선물)", "b": "WTI 현물(Cushing)", "why": "선물·현물은 다른 지표"},
]
