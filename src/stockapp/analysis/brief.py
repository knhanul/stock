"""STOCK-12 로 넘길 구조화된 분석 결과. 외부 AI 용은 이용조건이 허용으로 확인된 공급처의 값만 담는다(기본 차단).

이 모듈은 자료를 만들기만 하고 어디에도 보내지 않는다.
"""

from __future__ import annotations

from typing import Any, Callable

VERSION = "brief-v1"


def build(state: dict[str, Any], sim: dict[str, Any], *, external: bool, permitted: Callable[[str, str], bool]) -> dict[str, Any]:
    prov = {x["series_id"]: x["provider_id"] for g in state["groups"] for x in g["items"] if x.get("ok")}
    memo: dict[tuple[str, str], bool] = {}

    def ok(sid: str, pid: str | None = None) -> bool:
        p = pid or prov.get(sid)
        if p is None:
            return False
        if (sid, p) not in memo:
            memo[(sid, p)] = bool(permitted(sid, p))
        return memo[(sid, p)]

    def keep(ids: list[tuple[str, str | None]]) -> bool:
        return not external or (bool(ids) and all(ok(s, p) for s, p in ids))
    held: set[str] = set()
    changes = []
    for g in state["groups"]:
        for x in g["items"]:
            if not x.get("ok"):
                continue
            if keep([(x["series_id"], x["provider_id"])]):
                changes.append({k: x[k] for k in ("series_id", "name", "unit", "change_unit", "provider_id", "obs_date", "value", "changes", "streak")})
            else:
                held.add(x["name"])
    items = {(x["series_id"], x["provider_id"]) for c in sim["cases"] for x in c["items"]}
    sim_ok = keep(sorted(items))
    cases = []
    for c in sim["cases"][:10]:
        r: dict[str, Any] = {"rank": c["rank"], "date": c["date"], "span": c["span"]}
        if sim_ok:
            r.update(score=c["score"], coverage=c["coverage"], alike=c["alike"], unlike=c["unlike"], groups=c["groups"])
        o = {s: v for s, v in c["outcome"].items() if v is not None and keep([(s, sim["markets"][s]["provider_id"])])}
        if o:
            r["outcome"] = o
        cases.append(r)
    mk = {s: m for s, m in sim["markets"].items() if keep([(s, m["provider_id"])])}
    return {
        "version": VERSION, "audience": "external_ai" if external else "internal", "sent": False,
        "as_of_kst": state["when"]["as_of_kst"], "phase": state["when"]["phase"], "phase_ko": state["when"]["phase_ko"],
        "features": [s for s in state["sentences"] if keep([(x, None) for x in s["series"]])],
        "axes": [{k: a[k] for k in ("axis", "title", "code", "label", "level", "basis", "period", "coverage", "obs_date", "limits")} for a in state["axes"]
                 if keep([(u["series_id"], u.get("provider_id")) for u in a["inputs"]])],
        "changes": changes, "economics": [e for e in state["economics"] if e["ok"] and keep([(e["series_id"], e["provider_id"])])],
        "similar": cases, "stats": {s: {"name": m["name"], "top": m["top"], "baseline": m["baseline"]} for s, m in mk.items()},
        "missing": state["excluded"], "not_available": state["not_available"],
        "sources": sorted({c["provider_id"] for c in changes}), "algorithm": sim["algorithm"], "data_version": sim["data_version"],
        "permission": {"external_ai_allowed_only": external, "withheld": sorted(held), "similarity_withheld": external and not sim_ok,
                       "note": "외부 AI 전송 허용으로 확인되지 않은 공급처의 값·계산 결과는 뺐습니다. 유사 날짜(날짜만)는 사건 검색용으로 남깁니다." if external
                       else "내부용입니다. 외부로 보내지 마세요."},
        "rules": ["유사도는 확률·적중률이 아닙니다.", "과거 상승 비율을 미래 상승 확률로 쓰지 않습니다.", "여기 없는 수치를 만들지 않습니다."],
    }
