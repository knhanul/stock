"""장기 수집 후보·NAS 적재 준비 상태(STOCK-05A 3-4·9·10절).

- 집계는 '지표 기준'(표준 ID 하나 = 1)과 '공급처 연결 기준'(표준 ID × 공급처 = 1)을 섞지 않는다.
- NAS 적재 준비 상태(READY 등)는 실제 수신만으로 정하지 않는다. 다섯 조건을 모두 확인해야 READY:
  ① 실제 수신 또는 이관할 기존 자료 보유 확인 ② 공급처·코드 확인 ③ 단위·자료 정의 확인 ④ 장기 저장 가능(공급처 이용 정책)
  ⑤ NAS 대상 표·키 매핑 확인. 이용 정책은 프로그램 기본값(provider_policy)을 쓰므로 관리자가 입력하지 않는다(STOCK-FIX-01).
- 외부 호출·NAS 접속 없음(화면을 열 때 계산).
"""

from __future__ import annotations

import json
from typing import Any, Callable

from .. import mdcatalog
from . import verify_state as VS
from .sources import GROUPS
from .supply import SUPPLY_ITEMS, SUPPLY_STATUS

READY_STATES = {
    "READY": "NAS 적재 가능",
    "NEED_CREDENTIAL": "인증정보 필요",
    "NEED_PERMISSION": "활용 신청 필요",
    "NEED_IMPLEMENTATION": "구현 필요",
    "NEED_VERIFICATION": "실제 수신·정의 확인 필요",
    "STORAGE_REVIEW": "장기 저장 제한·확인 필요",
    "UNAVAILABLE": "공급처 미확보",
}
_RANK = ["READY", "STORAGE_REVIEW", "NEED_VERIFICATION", "NEED_PERMISSION", "NEED_CREDENTIAL", "NEED_IMPLEMENTATION", "UNAVAILABLE"]
NAS_TABLE = {"daily": "md_daily(series_id, provider_id, trade_date, adjust)", "observation": "md_observation(series_id, provider_id, obs_date)",
             "economic": "md_economic(series_id, provider_id, period_start, realtime_start)"}
_UNSURE = ("확인 필요", "미확인", "공급처 기준(")


def _usable(src: dict[str, Any]) -> str | None:
    """이 연결로 지금 쓸 수 있는 자료가 확인됐는가: external(실제 수신)·stored(기존 자료)·None."""
    v = src.get("verify") or {}
    if v.get("success_kind") == "external":
        return "external"
    if v.get("success_kind") == "stored" or (src.get("cap") == "stored" and (src.get("holding") or {}).get("last")):
        return "stored"
    return None


def counts(series: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    total_links = sum(len(s["sources"]) for s in series)
    recv = stored = both = multi = usable = 0
    by_state: dict[str, int] = {k: 0 for k in VS.STATES}
    for s in series:
        kinds = [_usable(x) for x in s["sources"]]
        r, st = "external" in kinds, "stored" in kinds
        recv += r
        stored += st
        both += r and st
        n_ok = sum(1 for k in kinds if k)
        multi += n_ok >= 2
        usable += n_ok >= 1
        for x in s["sources"]:
            k = (x.get("verify") or {}).get("state") or "not_checked"
            by_state[k] = by_state.get(k, 0) + 1
    out = {"total_series": len(series), "total_links": total_links, "received_series": recv, "stored_series": stored,
           "received_and_stored_series": both, "multi_source_series": multi, "usable_series": usable, "missing_series": len(series) - usable,
           "links_by_state": by_state}
    rules = {
        "total_series": "표준 지표 수(데이터 사전 md_series 기준, 공급처 수와 무관)",
        "total_links": "공급처 연결 수(표준 지표 × 공급처 매핑 = md_series_source 기준). 한 지표가 공급처 3곳이면 3",
        "received_series": "실제 수신 가능 지표: 외부 추출 검증에서 한 번 이상 실제 수신 성공한 연결이 하나라도 있는 지표(이후 미등록·미실행 결과로 지우지 않음)",
        "stored_series": "기존 자료 보유 지표: 기존 DB(야후·키움 수집기·토스 워커)에 저장 자료가 확인된 연결이 하나라도 있는 지표",
        "received_and_stored_series": "위 두 집계에 모두 들어간 지표(겹침 — 두 수를 더하면 이만큼 중복)",
        "multi_source_series": "중복 공급처 확보 지표: 수신 또는 보유가 확인된 연결이 2개 이상인 지표",
        "usable_series": "실제 이용 가능한 고유 지표: 수신 또는 보유 확인 연결이 1개 이상인 지표(= 실제 수신 + 기존 자료 − 겹침)",
        "missing_series": "미확보 지표: 전체 표준 지표 − 실제 이용 가능한 고유 지표",
        "links_by_state": "공급처 연결별 현재 검증 상태(연결 기준 — 지표 수와 더하지 않음)",
    }
    return out, rules


def _source_ready(s: dict[str, Any], x: dict[str, Any], terms_allow: Callable[[str, str, str | None], bool],
                  terms_reason: Callable[[str, str, str | None], str | None] | None = None) -> dict[str, Any]:
    v = x.get("verify") or {}
    use = _usable(x)
    unit = s.get("unit") or x.get("unit") or ""
    basis = x.get("basis") or {}
    ds_id = (x.get("registry_ref") or ":").split(":", 1)[1] or None
    checks = {
        "data": bool(use),
        "code": bool(x.get("code")) and not x.get("candidate") and x.get("cap") in ("external", "stored"),
        "definition": bool(unit) and not any(u in unit for u in _UNSURE) and not basis.get("unconfirmed") and basis.get("definition_confirmed", True),
        "long_term": bool(terms_allow(x["provider_id"], "long_term", ds_id)),
        "nas_mapping": s.get("store_kind") in NAS_TABLE and bool(x.get("registry_ref")) and len(str(x.get("code") or "")) <= 64,
    }
    reasons: list[str] = []
    cap = x.get("cap")
    vst = v.get("state")
    if cap == "unconfirmed":
        state = "UNAVAILABLE"
        reasons.append("공급처 코드 미확보")
    elif cap in ("needs_check", "not_supported"):
        state = "NEED_IMPLEMENTATION"
        reasons.append(x.get("cap_note") or "코드·구현 확인 필요")
    elif cap == "worker_needed":
        state = "NEED_IMPLEMENTATION"
        reasons.append("워커 연동 필요(웹은 이 공급처를 직접 부르지 않음)")
    elif vst == "needs_permission":
        state = "NEED_PERMISSION"
        reasons.append("서비스 활용 신청 필요")
    elif not use and cap == "external" and (not (x.get("cred") or {}).get("registered") or vst == "auth_failed"):
        state = "NEED_CREDENTIAL"
        reasons.append("인증정보 미등록" if vst != "auth_failed" else "인증 실패(키 확인)")
    elif not use:
        state = "NEED_VERIFICATION"
        reasons.append({"transient_fail": "최근 호출 실패 — 다시 검증", "empty": "수신 자료 없음 — 코드·기간 확인"}.get(vst or "", "실제 수신 검증 전"))
    elif not checks["code"] or not checks["definition"]:
        state = "NEED_VERIFICATION"
        if not checks["code"]:
            reasons.append("공급처 코드 미등록(후보)")
        if not checks["definition"]:
            reasons.append("단위·자료 정의 미확인" + (" — 공식 정의 확인·교차검증 전" if basis.get("definition_confirmed") is False else ""))
    elif not checks["long_term"]:
        state = "STORAGE_REVIEW"
        reasons.append((terms_reason and terms_reason(x["provider_id"], "long_term", ds_id)) or "장기 데이터 저장 확인 필요")
    elif not checks["nas_mapping"]:
        state = "NEED_IMPLEMENTATION"
        reasons.append("NAS 대상 표·키 매핑 없음")
    else:
        state = "READY"
    if vst == "transient_fail" and v.get("has_success"):
        reasons.append(f"최근 호출 실패(마지막 성공 {v.get('last_success_kst')})")
    if x["provider_id"] == "yahoo":
        reasons.append("야후 원본 외부 공개·외부 AI 전송 금지(D-029)")
    return {"provider_id": x["provider_id"], "code": x.get("code"), "state": state, "state_label": READY_STATES[state], "checks": checks,
            "reasons": reasons, "verify": v.get("label"), "usable": use}


def candidates(cat: dict[str, Any], terms_allow: Callable[[str, str, str | None], bool],
               terms_reason: Callable[[str, str, str | None], str | None] | None = None) -> dict[str, Any]:
    rows = []
    for s in cat["series"]:
        per = [_source_ready(s, x, terms_allow, terms_reason) for x in s["sources"]]
        pref = {p: i for i, p in enumerate(s.get("preference") or [])}
        per.sort(key=lambda r: (_RANK.index(r["state"]), pref.get(r["provider_id"], 99)))
        best = per[0] if per else {"state": "UNAVAILABLE", "state_label": READY_STATES["UNAVAILABLE"], "reasons": ["공급처 미확보"], "provider_id": None,
                                   "checks": {}}
        vs = [x.get("verify") or {} for x in s["sources"]]
        succ = [v for v in vs if v.get("has_success")]
        held = [(x.get("holding") or {}) for x in s["sources"] if (x.get("holding") or {}).get("last")]
        meta = s.get("meta") or mdcatalog.indicator_meta(s["series_id"])
        rows.append({
            "series_id": s["series_id"], "name": s["name"], "group": s.get("group"), "group_ko": s.get("group_ko"), "category_ko": s["category_ko"],
            "core": s["core"], "unit": s["unit"], "frequency": s["frequency"],
            "primary": best.get("provider_id"), "secondary": [r["provider_id"] for r in per[1:]],
            "reception": ", ".join(f"{x['provider_id']}:{(x.get('verify') or {}).get('label', '검증 전')}" for x in s["sources"]) or "공급처 없음",
            "received": any(v.get("success_kind") == "external" for v in vs),
            "first_checked_kst": min((v["first_success_kst"] for v in succ if v.get("first_success_kst")), default=None),
            "last_checked_kst": max((v["last_attempt_kst"] for v in vs if v.get("last_attempt_kst")), default=None),
            "sample_from": min((v["sample_from"] for v in succ if v.get("sample_from")), default=None),
            "sample_to": max((v["sample_to"] for v in succ if v.get("sample_to")), default=None),
            "db_range": (f"{min(h.get('first') or h['last'] for h in held)}~{max(h['last'] for h in held)}" if held else None),
            "long_term": bool(best.get("checks", {}).get("long_term")),
            "nas_target": NAS_TABLE.get(s.get("store_kind") or ""), "ready": best["state"], "ready_label": best["state_label"],
            "reasons": best["reasons"], "per_source": per, "official_start": meta.get("official_start"), "release": meta.get("release"),
            "pit_usable": meta.get("pit_usable"), "pit_note": meta.get("pit_note"), "kind": "series",
        })
    for it in SUPPLY_ITEMS:
        if it.get("series_id") and any(r["series_id"] == it["series_id"] for r in rows):
            continue
        rows.append({"series_id": it["id"], "name": it["name"], "group": it["group"], "group_ko": GROUPS[it["group"]], "category_ko": it["section"],
                     "core": False, "unit": it.get("unit"), "frequency": it.get("frequency", "D"), "primary": it.get("candidate_provider"), "secondary": [],
                     "reception": SUPPLY_STATUS[it["status"]], "received": False, "first_checked_kst": None, "last_checked_kst": None,
                     "sample_from": None, "sample_to": None, "db_range": it.get("db_range"), "long_term": False, "nas_target": it.get("nas_target"),
                     "ready": it["ready"], "ready_label": READY_STATES[it["ready"]], "reasons": [it["reason"]], "per_source": [],
                     "official_start": None, "release": None, "pit_usable": None, "pit_note": it.get("pit_note"), "kind": "research",
                     "supply_status": it["status"], "supply_status_label": SUPPLY_STATUS[it["status"]]})
    tally = {k: sum(1 for r in rows if r["ready"] == k) for k in READY_STATES}
    return {"rows": rows, "ready_states": [{"id": k, "label": v} for k, v in READY_STATES.items()], "tally": tally,
            "rule": "READY = ①실제 수신 또는 이관할 기존 자료 확인 ②공급처·코드 확인 ③단위·자료 정의 확인 ④공급처 이용 정책이 장기 저장을 막지 않음 "
                    "⑤NAS 대상 표·키 매핑 확인. 실제 API 수신만으로 READY 로 정하지 않음",
            "groups": [{"id": k, "label": v} for k, v in GROUPS.items()]}


def export_json(c: dict[str, Any], now_kst: str) -> str:
    out = {"generated_kst": now_kst, "rule": c["rule"], "tally": c["tally"],
           "items": [{k: r.get(k) for k in ("series_id", "name", "group_ko", "core", "unit", "frequency", "primary", "secondary", "reception",
                                             "first_checked_kst", "last_checked_kst", "sample_from", "sample_to", "db_range", "long_term", "nas_target",
                                             "ready", "ready_label", "reasons", "official_start", "pit_usable", "kind")} for r in c["rows"]],
           "note": "시세 값 없음. 대량 수집은 실행하지 않음(STOCK-06). READY 가 아니어도 이유를 해소하면 다시 판정"}
    return json.dumps(out, ensure_ascii=False, indent=1)


def export_md(c: dict[str, Any], now_kst: str) -> str:
    from .. import sysdiag

    T = sysdiag._tbl
    L = ["# STOCK-06 대량 적재 후보(NAS 적재 준비 상태)", "", f"- 기준시각: {now_kst} KST", f"- 판정 규칙: {c['rule']}",
         "- 시세 값은 담지 않습니다. 이 목록은 대량 수집을 실행하지 않습니다.", "", "## 상태별 개수", ""]
    L += T(["상태", "개수"], [[f"{k} {READY_STATES[k]}", n] for k, n in c["tally"].items()])
    for st in READY_STATES:
        rs = [r for r in c["rows"] if r["ready"] == st]
        if not rs:
            continue
        L += ["", f"## {st} — {READY_STATES[st]}({len(rs)})", ""]
        L += T(["표준 ID", "지표", "분류", "주 공급처", "보조", "수신 상태", "표본 기간", "DB 보유", "장기 저장", "NAS 대상", "과거 시점 분석", "사유"],
               [[r["series_id"], r["name"] + (" ★" if r["core"] else ""), r["group_ko"], r.get("primary") or "—", ", ".join(r.get("secondary") or []) or "—",
                 r["reception"], f"{r.get('sample_from') or '—'}~{r.get('sample_to') or '—'}", r.get("db_range") or "—",
                 "가능" if r["long_term"] else "제한·확인 필요", r.get("nas_target") or "—",
                 "가능" if r.get("pit_usable") else ("불가(발표일 미상)" if r.get("pit_usable") is False else "—"), " / ".join(r["reasons"])] for r in rs])
    return "\n".join(str(x) for x in L) + "\n"
