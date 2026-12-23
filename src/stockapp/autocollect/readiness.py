"""시장 이야기용 데이터 준비 상태(STOCK-07 10절). 공통 서비스 — STOCK-10~13 이야기 엔진이 그대로 다시 쓴다.

외부 호출·NAS 접속 없음: 자동 수집 계획 행(planner.plan_link 결과, NAS 보유 요약 포함)만 본다.
핵심 지표가 일부 없어도 예외를 내지 않고 상태만 돌려준다(서비스 전체를 멈추지 않음).
"""

from __future__ import annotations

from typing import Any

from . import rules as R

READY = {
    "fresh": "최신 자료 확보", "holiday": "정상 휴장", "waiting": "공급처 발표 대기", "stale": "이전 자료만 보유", "failed": "수집 실패",
    "lacking": "자료 부족", "terms": "이용 제한·확인 필요",
}


def series_state(links: list[dict[str, Any]]) -> dict[str, Any]:
    """한 지표의 여러 공급처 연결 중 가장 좋은 상태."""
    if not links:
        return {"state": "lacking", "label": READY["lacking"], "reason": "등록된 공급처 연결 없음", "provider_id": None, "last_date": None}
    exp = max((x.get("expected_date") or "" for x in links), default="") or None

    def pick(cond):
        c = [x for x in links if cond(x)]
        return max(c, key=lambda x: x.get("last_date") or "") if c else None

    fresh = pick(lambda x: x.get("last_date") and exp and x["last_date"] >= (x.get("expected_date") or exp))
    if fresh:
        st = "holiday" if fresh.get("status") == "holiday" else "fresh"
        return _out(st, fresh, exp, "마지막 거래일 자료 보유(오늘·어제 휴장)" if st == "holiday" else "기대 최신일까지 보유")
    w = pick(lambda x: x.get("status") in ("waiting_provider", "due", "queued", "running", "no_data") and x.get("enabled"))
    if w and w.get("status") == "waiting_provider":
        return _out("waiting", w, exp, "장 마감·발표 뒤 공급처 반영 대기")
    f = pick(lambda x: x.get("status") in ("failed", "retry_wait") or int(x.get("consec_fail") or 0) > 0)
    if f:
        return _out("failed", f, exp, f"{f.get('last_error_label') or '수집 실패'} — {f.get('reason') or ''}".strip(" —"))
    old = pick(lambda x: bool(x.get("last_date")))
    if old:
        return _out("stale", old, exp, f"마지막 자료 {old['last_date']}(기대 {exp or '—'})")
    if all((x.get("status") in ("blocked", "unsupported")) and any(("이용조건" in b or "장기 데이터 저장" in b or "자동 수집" in b)
                                                                    for b in (x.get("blocked") or [])) for x in links):
        return _out("terms", links[0], exp, next(b for b in links[0]["blocked"] if "이용조건" in b or "장기 데이터 저장" in b or "자동 수집" in b))
    if any(x.get("status") in ("blocked", "unsupported") for x in links) and not any(x.get("collectable") for x in links):
        b = next((x for x in links if x.get("blocked")), links[0])
        return _out("terms" if any("장기 데이터 저장" in y or "자동 수집" in y for y in (b.get("blocked") or [])) else "lacking", b, exp,
                    "; ".join((b.get("blocked") or [])[:2]) or "자동 수집 가능한 공급처 없음")
    return _out("lacking", links[0], exp, "아직 수집한 자료 없음")


def _out(state: str, x: dict[str, Any], exp: str | None, reason: str) -> dict[str, Any]:
    return {"state": state, "label": READY[state], "reason": reason, "provider_id": x.get("provider_id"), "last_date": x.get("last_date"),
            "expected_date": exp, "market": x.get("market")}


def story_readiness(plan_rows: list[dict[str, Any]], *, now_kst: str | None = None) -> dict[str, Any]:
    """오늘의 시장 이야기 준비 현황. 결과는 화면·보고서·향후 이야기 엔진 공통."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in plan_rows:
        by.setdefault(r["series_id"], []).append(r)
    items = []
    for sid, label in R.STORY_CORE:
        st = series_state(by.get(sid, []))
        items.append({"series_id": sid, "label": label, **st})
    cnt: dict[str, int] = {}
    for it in items:
        cnt[it["state"]] = cnt.get(it["state"], 0) + 1
    ok = cnt.get("fresh", 0) + cnt.get("holiday", 0)
    parts = [f"핵심 지표 {len(items)}개 중 {ok}개 확보"]
    for k in ("waiting", "stale", "failed", "lacking", "terms"):
        if cnt.get(k):
            parts.append(f"{READY[k]} {cnt[k]}개")
    return {"total": len(items), "ready": ok, "counts": cnt, "items": items, "summary": " · ".join(parts), "at_kst": now_kst,
            "usable": ok > 0, "note": "핵심 지표가 모두 없어도 서비스는 계속 동작한다(있는 자료로만 이야기를 만들고 빠진 자료를 표시)"}


def freshness(plan_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """지표별 최신성(DATA-FRESHNESS) — 지표마다 가장 좋은 연결 1줄."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in plan_rows:
        by.setdefault(r["series_id"], []).append(r)
    out = []
    for sid, links in sorted(by.items()):
        st = series_state(links)
        out.append({"series_id": sid, "name": links[0].get("name"), "group": links[0].get("group"), **st})
    return out
