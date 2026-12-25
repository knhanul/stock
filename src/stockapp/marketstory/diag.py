"""관리자용 시장 이야기 준비 진단(STOCK-FIX-02). 운영 DB 에 남은 기록만 읽는다: NAS·공급처·외부 AI 에 연결하지 않는다.

지표마다 '공급처 연결 → 실제 수신 → 원본 보유 → 표준 분석 표 → 특징값' 어디까지 왔는지, 전체로는 이야기·유사 시장·AI 사건이 가능한지 나누어 보여 준다.
확인할 기록이 없으면 '확인 전'으로 두고 없다고 단정하지 않는다.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from .. import mdcatalog
from ..analysis import legacy
from ..analysis.service import META_SOURCES
from ..backfill import store as S
from ..provider_registry import BY_ID
from .build import GROUP_KO, LEVEL_KO, SHORT
from .service import newest

CORE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kr", ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ")), ("us", ("IDX.US.SPX", "IDX.US.COMP", "IDX.US.DJI", "IDX.US.SOX", "IDX.US.VIX")),
    ("fx", ("FX.USDKRW", "FX.USDKRW.BOK_BASE", "FX.DXY")), ("rate", ("RATE.US.UST10Y", "RATE.US.UST2Y", "RATE.KR.KTB3Y", "RATE.KR.KTB10Y", "RATE.KR.BASE")),
    ("cmd", ("CMD.WTI", "CMD.GOLD", "CMD.COPPER", "CMD.NATGAS")), ("flow", ("FLOW.KR.KOSPI.FOREIGN_NET", "FLOW.KR.KOSPI.INSTITUTION_NET")))
STATE = {"ready": "분석에 쓰는 중", "convert": "원본 자료 보유·분석용 변환 필요", "blocked": "원본 자료 보유·이용 정책으로 막힘", "received": "수신 확인·저장 전", "connected": "연결됨·수신 확인 전", "none": "미보유"}
LINKS = [{"to": "/data/providers", "label": "데이터 공급처"}, {"to": "/data/extract", "label": "데이터 추출 검증"}, {"to": "/data/backfill", "label": "과거 데이터 수집·보유 자료 변환"},
         {"to": "/data/schedule", "label": "자동 수집 관리"}, {"to": "/data/storage", "label": "저장공간"}, {"to": "/stories/similar", "label": "과거 유사 시장"}]


def _kst(ts: Any) -> str | None:
    return None if not ts else datetime.fromtimestamp(int(ts), legacy.KST).strftime("%Y-%m-%d %H:%M")


def _name(pid: str) -> str:
    return BY_ID[pid].name if pid in BY_ID else pid


def series_rows(catalog: dict[str, Any], nas: dict[str, Any], src: dict[str, Any], bases: dict[str, Any]) -> list[dict[str, Any]]:
    by = {s["series_id"]: s for s in catalog.get("series") or []}
    tracks: dict[str, list[dict[str, Any]]] = {}
    for t in src.get("tracks") or []:
        tracks.setdefault(t["series_id"], []).append(t)
    raw: dict[str, list[dict[str, Any]]] = {}
    for x in src.get("legacy") or []:
        raw.setdefault(x["series_id"], []).append(x)
    links = nas.get("links") or {}
    out = []
    for g, sids in CORE:
        for sid in sids:
            ss = (by.get(sid) or {}).get("sources") or []
            conn = [x["provider_id"] for x in ss if x["cap"] == "stored" or (x.get("cred") or {}).get("registered")]
            recv = [x for x in ss if (x.get("verify") or {}).get("success_kind") == "external"]
            hold = [x["provider_id"] for x in ss if (x.get("holding") or {}).get("last")] + [x["provider_id"] for x in raw.get(sid, []) if x.get("ok")]
            std = {k.split("|")[1]: v for k, v in links.items() if k.split("|")[0] == sid and int((v or {}).get("rows") or 0) > 0}
            ts = tracks.get(sid) or []
            used = bases.get(sid)
            why = next((x.get("reason") for x in raw.get(sid, []) if not x.get("ok")), None)
            held = bool(hold or std)
            blocked = held and not ts and any("이용 정책" in str(x.get("reason") or "") for x in raw.get(sid, []))
            st = "ready" if ts else "blocked" if blocked else "convert" if held else "received" if recv else "connected" if conn else "none"
            out.append({"series_id": sid, "name": SHORT.get(sid, mdcatalog.SERIES_BY_ID[sid].name_ko), "group": g, "group_ko": GROUP_KO[g], "state": st, "state_ko": STATE[st],
                        "connected": [_name(p) for p in conn], "received": [_name(x["provider_id"]) for x in recv], "raw": [_name(p) for p in dict.fromkeys(hold)],
                        "standard": [{"provider": _name(p), "rows": v.get("rows"), "last": v.get("last")} for p, v in std.items()],
                        "features": [{"provider": _name(t["provider_id"]), "first": t["first"], "last": t["last"], "n": t["n"], "how": "읽을 때 집계" if t["read_time"] else "저장된 특징값"} for t in ts],
                        "used": None if used is None else {"provider": _name(used["provider_id"]), "obs_date": used["obs_date"], "method_ko": used.get("method_ko"), "status_ko": used.get("status_ko")},
                        "reason": None if ts else why})
    return out


def report(*, db: Any, catalog: dict[str, Any], analysis: Any, ai: Any | None, cal_basis: dict[str, Any], now: int,
           schedule: tuple[bool | None, str] | None = None) -> dict[str, Any]:
    src, nas = S.load_meta(db, META_SOURCES) or {}, S.load_meta(db, S.META_NAS) or {}
    last = db.one(f"SELECT * FROM st_story {newest(now)} LIMIT 1")
    p = json.loads(last["payload"]) if last else {}
    rd, scenes = p.get("readiness") or {}, p.get("scene_status") or {}
    rows = series_rows(catalog, nas, src, {x["series_id"]: x for x in p.get("basis") or []})
    n = lambda k: sum(1 for r in rows if r[k])  # noqa: E731
    sim = scenes.get("similar")
    ok_groups = sorted({r["group"] for r in rows if r["state"] == "ready"})
    story_ok = bool(ok_groups) if src else None

    def step(key: str, label: str, ok: bool | None, text: str) -> dict[str, Any]:
        return {"key": key, "label": label, "state": "확인 전" if ok is None else "가능" if ok else "안 됨", "text": text}
    total = len(rows)
    nas_known = bool(nas.get("links") is not None and nas.get("at"))
    steps = [
        step("connected", "공급처 연결", n("connected") > 0, f"핵심 지표 {total}개 중 {n('connected')}개에 연결된 공급처가 있음"),
        step("received", "실제 수신", n("received") > 0, f"외부에서 실제로 받아 본 지표 {n('received')}개(추출 검증 기록)"),
        step("raw", "원본 자료 보유", (n("raw") + n("standard")) > 0, f"원본 {n('raw')}개, 그중 분석용 변환·계산이 필요한 것 {sum(r['state'] in ('convert', 'blocked') for r in rows)}개"),
        step("standard", "표준 분석 표 저장", n("standard") > 0 if nas_known else None, f"{n('standard')}개 · 마지막 확인 {_kst(nas.get('at'))}" if nas_known else "NAS 보유 요약을 아직 만들지 않음(과거 데이터 수집 화면의 새로고침)"),
        step("features", "특징값 계산", n("features") > 0 if src else None, f"{n('features')}개(저장된 특징값 또는 읽을 때 집계) · 마지막 분석 {_kst(src.get('at'))}" if src else "이 판으로 분석을 실행한 적이 없음"),
        step("story", "시장 이야기 생성", story_ok, (f"마지막 이야기 {last['story_date']} {p['phase_ko']} · {LEVEL_KO.get(rd.get('level'), '수준 기록 없음')}" if last else "만든 이야기 없음")
             + (f" · 지금 쓸 수 있는 묶음: {', '.join(GROUP_KO[g] for g in ok_groups)}" if ok_groups else "")),
        *([step("schedule", "정해진 시각 생성", *schedule)] if schedule else []),
        step("similar", "과거 유사 시장 탐색", None if sim is None else sim["state"] == "ok", "마지막 이야기에 기록 없음" if sim is None else (sim["reason"] or "최근 이야기에서 닮은 때를 찾음")),
        step("ai", "AI 사건 연결", False if ai is None else ai.online(), "기능 꺼짐" if ai is None else "조사 도우미가 최근 접속함" if ai.online() else "조사 도우미가 최근 접속하지 않음(규칙으로 만든 이야기는 계속 나옴)"),
    ]
    return {"steps": steps, "rows": rows, "states": STATE, "legacy": [{**x, "provider": _name(x["provider_id"]), "name": SHORT.get(x["series_id"], x["series_id"])} for x in src.get("legacy") or []],
            "last_analysis_kst": _kst(src.get("at")), "last_story": None if last is None else {"story_id": last["story_id"], "created_kst": _kst(last["created_at"]), "level": rd.get("level"),
                                                                                              "level_text": rd.get("level_text"), "scenes": scenes, "missing": rd.get("missing") or []},
            "last_collect_kst": _kst(db.scalar("SELECT MAX(last_ok_at) FROM bf_task")), "today": cal_basis, "links": LINKS, "now_kst": _kst(now),
            "legacy_on": analysis.legacy is not None, "note": "이 진단은 서버에 남은 기록만 읽습니다. NAS 와 공급처에는 연결하지 않습니다."}
