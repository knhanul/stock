"""데이터 추출 검증 보고서(Markdown·JSON, STOCK-05 18절).

허용 목록 방식: 아래에서 고른 필드만 담는다. 시세 값(최근 값·행·추세)은 담지 않는다(공급처 이용조건·야후 D-029, 외부 AI 검토용).
API Key·Secret·토큰·회원 ID·DB 접속 문자열·서버 내부 경로·인증정보가 든 주소는 애초에 입력에 없고, 문자열은 REDACTOR 로 한 번 더 가린다.
기존 시스템 진단 내려받기(sysdiag 의 표 만들기)를 재사용한다.
"""

from __future__ import annotations

import re
from typing import Any

from stockp0.secrets import REDACTOR

from .. import sysdiag
from .model import STATUS

_PATH = re.compile(r"(/[\w.-]+){2,}\.(db|sqlite|json|env)|/(data|srv|home|root|mnt)/[\w./-]+")


def _s(v: Any) -> Any:
    if isinstance(v, str):
        return _PATH.sub("[경로 생략]", REDACTOR.text(v))[:400]
    if isinstance(v, list):
        return [_s(x) for x in v]
    if isinstance(v, dict):
        return {k: _s(x) for k, x in v.items()}
    return v


def build(cat: dict[str, Any], job: dict[str, Any] | None, now_kst: str) -> dict[str, Any]:
    series = []
    for s in cat["series"]:
        srcs = []
        for x in s["sources"]:
            lt = x.get("latest") or {}
            q = lt.get("quality") or {}
            rng = lt.get("range") or {}
            srcs.append({"provider": x["provider_id"], "code": x.get("code"), "cap": x.get("cap_label"), "state": x.get("state"),
                         "registered_cred": (x.get("cred") or {}).get("registered"), "last_status": lt.get("status_label"),
                         "last_checked_kst": lt.get("checked_kst"), "first_date": lt.get("got_from"), "last_date": lt.get("got_to"),
                         "rows": lt.get("n_rows"), "unit": s.get("unit"), "unit_state": lt.get("unit_state"), "quality": q.get("summary"),
                         "quality_fail": q.get("fails"), "quality_warn": q.get("warns"), "official_start": rng.get("official_start") or x.get("official_start"),
                         "oldest_seen": rng.get("oldest_seen"), "db_first": rng.get("db_first") or (x.get("holding") or {}).get("first"),
                         "db_last": (x.get("holding") or {}).get("last"), "max_rows_per_call": q.get("max_rows_per_call"),
                         "error_type": lt.get("error_type"), "note": x.get("cap_note")})
        series.append({"series_id": s["series_id"], "name": s["name"], "category": s["category_ko"], "core": s["core"], "unit": s["unit"],
                       "frequency": s["frequency"], "flags": s.get("flags"), "primary": s.get("primary"), "primary_basis": s.get("primary_basis"),
                       "secondary": s.get("secondary"), "receivable": s.get("receivable"), "sources": srcs})
    jobpart = None
    if job:
        jobpart = {"id": job["id"], "mode": job.get("mode_label"), "state": job.get("state_label"), "created_kst": job.get("created_kst"),
                   "calls": job.get("calls"), "items": [{"series_id": i["series_id"], "provider": i["provider_id"], "status": i.get("status_label"),
                                                        "first": i.get("first"), "last": i.get("last"), "rows": i.get("n"), "unit": i.get("unit"),
                                                        "unit_state": i.get("unit_state"), "quality": (i.get("quality") or {}).get("summary"),
                                                        "error_type": i.get("error_type"), "duration_ms": i.get("duration_ms"), "calls": i.get("calls"),
                                                        "range": {k: (i.get("range") or {}).get(k) for k in ("official_start", "oldest_seen", "db_first", "limited")}
                                                        if i.get("range") else None} for i in job.get("items", [])],
                   "compare": [{k: c.get(k) for k in ("series_id", "a", "b", "verdict", "reason", "tolerance", "common_days", "exceed_days", "needs_check")}
                               for c in job.get("compare", [])]}
    not_impl = sorted({f"{x['provider_id']}: {x['cap_label']} — {x['series_id']}" for s in cat["series"] for x in s["sources"]
                       if x["cap"] in ("needs_check", "worker_needed", "not_supported")})
    unconfirmed = [s["series_id"] for s in cat["series"] if "unconfirmed" in (s.get("flags") or [])]
    out = {"generated_kst": now_kst, "basis": "실제 현재 시각(서버). 시세 값은 담지 않음 — 건수·기간·단위·품질 요약만",
           "summary": cat["summary"], "summary_rules": cat["summary_rules"], "series": series,
           "providers": [{"id": p["id"], "name": p["name"], "management": p["management"], "external": p["external"], "paging": p["paging"],
                          "rate_note": p["rate_note"], "unsupported": p["unsupported"],
                          "dims": {k: v.get("state") for k, v in p["dims"].items() if isinstance(v, dict)}} for p in cat["providers"]],
           "allowlist": [{k: r[k] for k in ("provider", "method", "path", "purpose", "max_calls_per_run", "min_interval_s", "confirmed")} for r in cat["allowlist"]],
           "limits": cat["limits"], "not_implemented": not_impl, "unconfirmed": unconfirmed,
           "fred_candidates": [{"code": c["code"], "last_status": (c.get("latest") or {}).get("status_label")} for c in cat["fred_candidates"]],
           "not_same_series": cat["not_same_series"], "job": jobpart,
           "recommendation_rule": "주 공급처 = 실제 수신·보유가 확인된 공급처 중 선호 순서(지수 국내: 공공데이터포털>키움>토스, 해외 지수: 한투>FRED, "
                                  "미국 금리: FRED>한투, 원자재: 야후>한투). 수신 미확인 공급처는 '후보'로만 표시"}
    return _s(out)


def markdown(r: dict[str, Any]) -> str:
    T = sysdiag._tbl
    L = ["# 이야기가 있는 스톡 데이터 추출 검증 보고서", "",
         f"- 검증 기준시각: {r['generated_kst']} KST", f"- {r['basis']}",
         "- API Key·Secret·토큰·회원 ID·DB 접속 문자열·서버 내부 경로·인증정보가 든 주소·원본 시세는 담지 않습니다.", ""]
    s = r["summary"]
    L += ["## 1. 요약", ""]
    L += T(["항목", "값"], [["전체 등록 지표", s["total"]], ["실제 수신 검증 완료", s["received"]], ["기존 DB 조회 가능", s["stored"]],
                          ["인증정보 미등록", s["no_cred"]], ["공급처 미확정", s["unconfirmed"]], ["구현 확인 필요", s["needs_check"]],
                          ["최근 검증 실패", s["recent_fail"]]])
    L += [""] + [f"- {k}: {v}" for k, v in r["summary_rules"].items()] + [""]
    L += ["## 2. 지표별 공급처 결과", ""]
    rows = []
    for x in r["series"]:
        for p in x["sources"] or [{"provider": "—", "state": "공급처 미확정"}]:
            rows.append([x["series_id"], x["name"] + (" ★" if x["core"] else ""), p.get("provider"), p.get("code"), p.get("state"), p.get("last_status"),
                         p.get("first_date"), p.get("last_date"), p.get("rows"), x["unit"], p.get("unit_state"), p.get("quality"),
                         p.get("official_start"), p.get("oldest_seen"), p.get("db_first"), p.get("max_rows_per_call"), p.get("error_type")])
    L += T(["표준 ID", "지표(★핵심)", "공급처", "코드", "판정", "최근 결과", "최초 확인일", "최근 확인일", "건수", "단위", "단위 확인", "품질",
            "공식 시작", "표본 가장 오래된 날", "DB 최초", "1회 최대 반환(관측)", "오류"], rows)
    L += ["", "## 3. 권장 공급처 결정 근거", "", f"- 규칙: {r['recommendation_rule']}", ""]
    L += T(["표준 ID", "주 공급처", "근거", "보조", "수신·보유 확인"],
           [[x["series_id"], x.get("primary") or "—", x.get("primary_basis"), ", ".join(x.get("secondary") or []) or "—", ", ".join(x.get("receivable") or []) or "—"]
            for x in r["series"]])
    L += ["", "## 4. 공급처별 구성·상태", ""]
    L += T(["공급처", "관리", "웹 외부 호출", "페이지 처리", "호출 제한", "인증정보", "연결 확인", "실제 수신", "보유 자료", "최신성", "수집기"],
           [[p["name"], p["management"], "예" if p["external"] else "아니오", p["paging"], p["rate_note"], p["dims"].get("cred"), p["dims"].get("conn_test"),
             p["dims"].get("reception"), p["dims"].get("holding"), p["dims"].get("freshness"), p["dims"].get("worker")] for p in r["providers"]])
    L += ["", "### 지원하지 않음·확인 필요", ""] + [f"- {p['name']}: " + " / ".join(p["unsupported"]) for p in r["providers"] if p["unsupported"]]
    L += ["", "## 5. 조회 전용 API 허용 목록·호출 제한", ""]
    L += T(["공급처", "방식", "경로", "용도", "실행당 상한", "최소 간격(초)", "공식 확인"],
           [[a["provider"], a["method"], a["path"], a["purpose"], a["max_calls_per_run"], a["min_interval_s"], "예" if a["confirmed"] else "오퍼레이션 이름 추정"]
            for a in r["allowlist"]])
    L += ["", f"- 한 실행 외부 호출 상한 {r['limits']['max_job_calls']}회, 한 번에 최대 {r['limits']['max_items']}개, 사용자 지정 기간 최대 {r['limits']['max_custom_days']}일"]
    L += ["", "## 6. 미구현·미확인", ""] + [f"- {x}" for x in r["not_implemented"]] + [f"- 공급처 미확정: {x}" for x in r["unconfirmed"]]
    L += ["", "### 같은 시계열로 취급하지 않는 지표", ""] + [f"- {x['a']} ↔ {x['b']}: {x['why']}" for x in r["not_same_series"]]
    L += ["", "### FRED 추가 조사 후보(미등록)", ""] + [f"- {c['code']}: {c.get('last_status') or '미확인'}" for c in r["fred_candidates"]]
    j = r.get("job")
    if j:
        L += ["", f"## 7. 이번 실행 결과({j['mode']}, {j['state']}, {j['created_kst']})", "", f"- 공급처별 호출 수: {j.get('calls')}", ""]
        L += T(["표준 ID", "공급처", "상태", "최초", "최종", "건수", "단위", "단위 확인", "품질", "오류", "소요(ms)", "호출", "공식 시작", "표본 가장 오래된 날", "DB 최초", "추가 확인"],
               [[i["series_id"], i["provider"], i["status"], i["first"], i["last"], i["rows"], i["unit"], i["unit_state"], i["quality"], i["error_type"],
                 i["duration_ms"], i["calls"], (i.get("range") or {}).get("official_start"), (i.get("range") or {}).get("oldest_seen"),
                 (i.get("range") or {}).get("db_first"), "예" if (i.get("range") or {}).get("limited") else ""] for i in j["items"]])
        if j["compare"]:
            L += ["", "### 공급처 간 비교", ""]
            L += T(["표준 ID", "A", "B", "판정", "사유", "허용오차", "같은 기준일", "초과일", "확인 필요"],
                   [[c["series_id"], c["a"], c["b"], c["verdict"], c["reason"], c.get("tolerance"), c.get("common_days"), c.get("exceed_days"),
                     "예" if c.get("needs_check") else ""] for c in j["compare"]])
    L += ["", "---", "표본 조회로 확인한 가장 오래된 날짜는 실제 최초 제공일이 아닐 수 있습니다. 전체 이력은 수집하지 않았습니다(STOCK-06).", ""]
    return "\n".join(str(x) for x in L)


STATUS_LABELS = STATUS
