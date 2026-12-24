"""7차: 기법 연구소. 조건 편집·조합 검증·저장·새 버전·이전 버전 복원·비교. 충돌·미지원·단위 불일치 전략은 실행을 차단한다.

- 버전은 바꾸지 않는다(불변). 수정하면 새 버전, 복원하면 옛 내용을 복사한 새 버전(parent_version 기록).
- 기본 제공 기법(12개 + ORB 사례)은 builtin:<key> 전략으로 미리 넣는다.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from .engine.conditions import analyze, describe_leaf, leaves, spec_hash
from .engine.library import ORB_STORY, TECHNIQUES
from .josa import josa
from .repo import Repo

RUNNABLE = {"valid"}


class Blocked(Exception):
    def __init__(self, analysis: dict[str, Any]) -> None:
        super().__init__(analysis["label"])
        self.analysis = analysis


def _clean_spec(spec: dict[str, Any]) -> dict[str, Any]:
    keep = {k: spec[k] for k in ("name", "description", "root", "exit", "experimental", "level", "theme") if k in spec}
    keep.setdefault("experimental", True)
    return keep


def seed_builtins(repo: Repo) -> int:
    n = 0
    for t in TECHNIQUES + [ORB_STORY]:
        sid = f"builtin:{t['key']}"
        if repo.db.one("SELECT 1 AS x FROM strategies WHERE strategy_id=?", (sid,)):
            continue
        create(repo, t["name"], _clean_spec(t), strategy_id=sid, note="기본 제공(실험용 설정)")
        n += 1
    return n


def create(repo: Repo, name: str, spec: dict[str, Any], *, strategy_id: str | None = None, note: str = "") -> dict[str, Any]:
    sid = strategy_id or "user:" + re.sub(r"[^0-9A-Za-z가-힣_-]", "_", name)[:30] + f"-{int(time.time() * 1000) % 10_000_000}"
    with repo.db.tx():
        repo.db.execute("INSERT INTO strategies VALUES (?,?,?)", (sid, name, int(time.time())))
        v = _insert_version(repo, sid, spec, None, note or "새 전략")
    return {"strategy_id": sid, "version": v}


def _insert_version(repo: Repo, sid: str, spec: dict[str, Any], parent: int | None, note: str) -> int:
    spec = _clean_spec(spec)
    an = analyze(spec, data_level=repo.data_level)
    v = int(repo.db.scalar("SELECT COALESCE(MAX(version),0)+1 FROM strategy_versions WHERE strategy_id=?", (sid,)))
    repo.db.execute("INSERT INTO strategy_versions VALUES (?,?,?,?,?,?,?,?,?)",
                    (sid, v, json.dumps(spec, ensure_ascii=False, sort_keys=True), spec_hash(spec), parent, note,
                     an["status"], json.dumps(an, ensure_ascii=False), int(time.time())))
    return v


def save_version(repo: Repo, sid: str, spec: dict[str, Any], *, base_version: int, note: str = "") -> dict[str, Any]:
    """새 버전 저장. base_version이 최신이 아니면 충돌(다른 창에서 먼저 저장)로 거부한다."""
    with repo.db.tx():
        latest = latest_version(repo, sid)
        if latest != base_version:
            return {"ok": False, "reason": f"동시 편집 충돌: 기준 버전 {base_version}, 최신 버전 {latest}. 새로고침 후 다시 저장"}
        cur = get(repo, sid, latest)
        if spec_hash(_clean_spec(spec)) == cur["spec_hash"]:
            return {"ok": True, "version": latest, "unchanged": True}
        v = _insert_version(repo, sid, spec, base_version, note or "수정")
    return {"ok": True, "version": v, "analysis": get(repo, sid, v)["analysis"]}


def restore(repo: Repo, sid: str, version: int) -> dict[str, Any]:
    old = get(repo, sid, version)
    with repo.db.tx():
        v = _insert_version(repo, sid, old["spec"], version, f"버전 {version} 복원")
    return {"ok": True, "version": v, "restored_from": version}


def latest_version(repo: Repo, sid: str) -> int:
    v = repo.db.scalar("SELECT MAX(version) FROM strategy_versions WHERE strategy_id=?", (sid,))
    if v is None:
        raise KeyError(sid)
    return int(v)


def get(repo: Repo, sid: str, version: int | None = None) -> dict[str, Any]:
    version = version or latest_version(repo, sid)
    r = repo.db.one("SELECT * FROM strategy_versions WHERE strategy_id=? AND version=?", (sid, version))
    if not r:
        raise KeyError(f"{sid} v{version}")
    name = repo.db.scalar("SELECT name FROM strategies WHERE strategy_id=?", (sid,))
    spec = json.loads(r["spec"])
    an = json.loads(r["analysis"])
    status = r["status"]
    if status == "data_missing":  # 저장 당시 없던 자료(예: 실시세 체결강도)가 지금 있으면 다시 검사한다. 내용·버전은 그대로
        an = analyze(spec, data_level=repo.data_level)
        status = an["status"]
    return {"strategy_id": sid, "name": name, "version": int(r["version"]), "spec": spec, "spec_hash": r["spec_hash"],
            "parent_version": r["parent_version"], "note": r["note"], "status": status, "analysis": an,
            "runnable": status in RUNNABLE, "created_at": r["created_at"],
            "conditions": [{"id": lf["id"], "text": describe_leaf(lf)} for lf in leaves(spec["root"])]}


def runnable(repo: Repo, sid: str, version: int | None = None) -> dict[str, Any]:
    s = get(repo, sid, version)
    if not s["runnable"]:
        raise Blocked(s["analysis"])
    return s


def list_all(repo: Repo) -> list[dict[str, Any]]:
    rows = repo.db.query("SELECT s.strategy_id, s.name, MAX(v.version) AS latest FROM strategies s JOIN strategy_versions v "
                         "ON s.strategy_id=v.strategy_id GROUP BY s.strategy_id, s.name ORDER BY s.strategy_id")
    from .story import panel_leaf

    out = []
    for r in rows:
        g = get(repo, r["strategy_id"], int(r["latest"]))
        lv = leaves(g["spec"]["root"]) if g["status"] == "valid" else []
        out.append({"strategy_id": r["strategy_id"], "name": r["name"], "latest": int(r["latest"]), "status": g["status"],
                    "label": g["analysis"]["label"], "builtin": r["strategy_id"].startswith("builtin:"),
                    "description": g["spec"].get("description", ""),
                    # 조건에 쓰인 지표와 종목 장면 차트의 지표 칸에 그려지는 지표(개념 배우기에서 맞는 기법을 찾을 때 쓴다)
                    "inds": sorted({x["ind"] for lf in lv for x in (lf, lf.get("ref") or {}) if x.get("ind")}),
                    "chart_ind": (panel_leaf(lv) or {}).get("ind")})
    return out


def versions(repo: Repo, sid: str) -> list[dict[str, Any]]:
    return [{"version": int(r["version"]), "status": r["status"], "note": r["note"], "parent_version": r["parent_version"],
             "spec_hash": r["spec_hash"], "created_at": r["created_at"]}
            for r in repo.db.query("SELECT version, status, note, parent_version, spec_hash, created_at FROM strategy_versions "
                                   "WHERE strategy_id=? ORDER BY version", (sid,))]


def compare(repo: Repo, sid: str, a: int, b: int) -> dict[str, Any]:
    va, vb = get(repo, sid, a), get(repo, sid, b)
    la = {lf["id"]: lf for lf in leaves(va["spec"]["root"])}
    lb = {lf["id"]: lf for lf in leaves(vb["spec"]["root"])}
    diff = []
    for k in sorted(set(la) | set(lb)):
        if k not in lb:
            diff.append({"id": k, "change": "삭제", "a": describe_leaf(la[k]), "b": None})
        elif k not in la:
            diff.append({"id": k, "change": "추가", "a": None, "b": describe_leaf(lb[k])})
        elif json.dumps(la[k], sort_keys=True) != json.dumps(lb[k], sort_keys=True):
            diff.append({"id": k, "change": "변경", "a": describe_leaf(la[k]), "b": describe_leaf(lb[k])})
    exit_diff = {k: (va["spec"].get("exit", {}).get(k), vb["spec"].get("exit", {}).get(k)) for k in
                 set(va["spec"].get("exit", {})) | set(vb["spec"].get("exit", {}))
                 if va["spec"].get("exit", {}).get(k) != vb["spec"].get("exit", {}).get(k)}
    return {"a": {"version": a, "status": va["status"], "label": va["analysis"]["label"]},
            "b": {"version": b, "status": vb["status"], "label": vb["analysis"]["label"]},
            "conditions": diff, "exit": exit_diff, "same": va["spec_hash"] == vb["spec_hash"]}


# ---------------------------------------------------------------------------------------------- UX-05 편집 경험
# 기본(문장 속 입력)·고급(구조)·전문가(JSON) 편집이 하나의 초안 spec을 공유한다. 서버는 다음을 돌려준다:
# 자연어 요약, 입력 위치(조건 ID·필드)별 문제(논리 모순·데이터 부족·형식 오류·단위 불일치·미지원 구분), 사람이 읽는 변경표.

CMP_KO = {">=": "이상", ">": "초과", "<=": "이하", "<": "미만", "==": "같음"}

GUIDE: dict[str, dict[str, str]] = {
    "orb_story": {"purpose": "장 초반 범위 고가를 거래 증가와 함께 넘은 뒤, 그 위에서 버티는지 확인합니다.",
                  "ok": "첫 5분 고가 10,300원을 거래 2배와 함께 넘고 10분 동안 그 위에 머묾 → 충족",
                  "bad": "넘은 뒤 10분 안에 다시 10,300원 아래로 내려옴 → 무효"},
    "orb5": {"purpose": "첫 5분 고가를 거래 증가와 함께 넘는 순간을 찾습니다.", "ok": "09:12 종가가 첫 5분 고가 위로 올라서고 거래가 평소의 2배 이상",
             "bad": "고가는 넘었지만 거래가 평소 수준 → 신호 아님"},
    "orb15": {"purpose": "첫 15분 고가를 거래 증가와 함께 넘는 순간을 찾습니다.", "ok": "첫 15분 고가 위로 거래 2배와 함께 올라섬", "bad": "15분이 끝나기 전에는 판단하지 않음"},
    "vwap_cross": {"purpose": "가격이 그날 평균 체결가(VWAP)를 아래에서 위로 넘는 순간을 찾습니다.", "ok": "직전 봉 VWAP 아래 → 이번 봉 VWAP 위", "bad": "계속 VWAP 위에 있었음 → 돌파가 아님"},
    "pullback_rebound": {"purpose": "크게 오른 뒤 거래가 줄며 쉬었다가 다시 오르는 흐름(눌림목)을 순서대로 확인합니다.",
                         "ok": "+3% → 60분 안에 고점 대비 -1%·거래 감소 → 45분 안에 3분 +0.8%", "bad": "조정 중 고점 대비 -4%까지 밀림 → 무효"},
    "failed_breakout": {"purpose": "전일 고가를 넘었다가 곧 다시 내려오는 실패 패턴을 관찰합니다.", "ok": "전일 고가 돌파 후 10분 안에 다시 아래로", "bad": "10분 넘게 위에서 유지 → 실패 아님"},
    "exec_strength": {"purpose": "매수 체결이 매도보다 강한지 봅니다.", "ok": "체결강도 120% 이상(키움 실시간 FID 228)",
                      "bad": "실시간 구독하지 않은 종목·저장 전 날짜, 합성 자료(분봉만) → 평가 불가"},
}


def _leaf_sentence(n: dict) -> str:
    from .engine.indicators import IND

    d = IND.get(n.get("ind"))
    name = d.ko if d else str(n.get("ind"))
    p = n.get("params") or {}
    if p.get("window") and n.get("ind") in ("or_high", "or_low", "dist_or_high_pct"):
        name = name.replace("장 초반 범위", f"첫 {p['window']}분 범위")
    if n.get("op") == "CROSS":
        r = n.get("ref") or {}
        rd = IND.get(r.get("ind"))
        rn = rd.ko if rd else str(r.get("value"))
        rp = r.get("params") or {}
        if rp.get("window") and r.get("ind") in ("or_high", "or_low"):
            rn = rn.replace("장 초반 범위", f"첫 {rp['window']}분 범위")
        return f"{josa(name, '이', '가')} {josa(rn, '을', '를')} {'아래에서 위로 넘음' if n.get('dir', 'up') == 'up' else '위에서 아래로 내려감'}"
    unit = d.unit if d else ""
    v = n.get("value")
    vt = f"{v:g}%(비율 {v:g})".replace(f"{v:g}%", f"{v * 100:g}%", 1) if unit == "비율" and isinstance(v, (int, float)) else f"{v}{unit}"
    return f"{name} {vt} {CMP_KO.get(n.get('cmp'), n.get('cmp'))}"


def explain(spec: dict) -> list[str]:
    """조건 트리를 쉬운 문장으로. 표현할 수 없는 연산도 지우지 않고 그대로 이름을 남긴다."""
    def node(n: dict) -> str:
        op = n.get("op")
        if op in ("CMP", "CROSS"):
            return _leaf_sentence(n)
        if op in ("AND", "OR"):
            parts = [node(a) for a in n.get("args") or []]
            return ("다음이 모두 맞음: " if op == "AND" else "다음 중 하나 이상: ") + " / ".join(parts)
        if op == "NOT":
            return f"다음이 아님: {node(n['arg'])}"
        if op == "HOLD":
            return f"{n.get('minutes')}분 동안 계속: {node(n['arg'])}"
        if op == "COUNT":
            return f"최근 {n.get('window')}분 중 {n.get('min_count')}번 이상: {node(n['arg'])}"
        return f"(알 수 없는 연산 {op})"

    root = spec.get("root") or {}
    out: list[str] = []
    if root.get("op") == "THEN":
        for i, st in enumerate(root.get("steps") or []):
            pre = f"{i + 1}단계" + (f"(앞 단계 뒤 {st['within_min']}분 안에)" if i > 0 and st.get("within_min") else "")
            hold = f", {st['hold_min']}분 동안 유지" if st.get("hold_min") else ""
            out.append(f"{pre}: {node(st['cond'])}{hold}")
        if root.get("invalidate"):
            out.append(f"진행 중 무효: {node(root['invalidate'])} → " + ("처음부터 다시 관찰" if root.get("reset", "restart") == "restart" else "그날은 중단"))
    elif root:
        out.append(node(root))
    ex = spec.get("exit") or {}
    if ex:
        out.append(f"가상 실험 청산 가정: 손절 {ex.get('stop_pct')}%, 목표 {ex.get('target_pct')}%, {ex.get('time_exit_min')}분 뒤" + (", 장 마감" if ex.get("eod") else ""))
    return out


def issues(an: dict) -> list[dict[str, Any]]:
    """입력 위치별 문제 목록. kind로 논리 모순과 데이터 부족을 구분한다."""
    out = []
    for c in an.get("conflicts", []):
        for cid in c.get("conds", []):
            out.append({"cond": cid, "kind": "논리 모순", "reason": c["reason"], "blocks": True})
    for e in an.get("errors", []):
        out.append({"cond": e.get("cond") if isinstance(e.get("cond"), str) else None, "field": e.get("field"),
                    "kind": "미지원" if e.get("unsupported") else "형식 오류", "reason": e["reason"], "blocks": True})
    for u in an.get("unit_mismatch", []):
        out.append({"cond": u.get("cond"), "kind": "단위 불일치", "reason": u["reason"], "blocks": True})
    for m in an.get("data_missing", []):
        out.append({"cond": m.get("cond"), "kind": "데이터 부족", "reason": m["reason"], "blocks": True})
    for w in an.get("warnings", []):
        out.append({"cond": None, "kind": "참고", "reason": w["reason"], "blocks": False})
    return out


def check(spec: dict, *, data_level: str = "minute") -> dict[str, Any]:
    if not isinstance(spec, dict) or not isinstance(spec.get("root"), dict):
        an = analyze({"root": None})
    else:
        an = analyze(spec, data_level=data_level)
    try:
        summary = explain(spec) if isinstance(spec, dict) else []
    except Exception as e:  # noqa: BLE001 — 형식이 깨진 초안도 요약 실패만 알리고 나머지는 계속
        summary = [f"요약을 만들 수 없음: {e}"]
    from .story import knobs

    try:
        kn = knobs(spec) if an["status"] != "invalid" or spec.get("root") else []
    except Exception:  # noqa: BLE001
        kn = []
    return {"analysis": an, "summary": summary, "issues": issues(an), "knobs": kn, "runnable": an["status"] in RUNNABLE}


def spec_diff(a: dict, b: dict) -> list[dict[str, Any]]:
    """사람이 읽는 변경표: 조건(추가·삭제·변경), 단계 유지·제한 시간, 무효·재시작, 청산 가정, 이름·설명."""
    rows: list[dict[str, Any]] = []
    la = {lf["id"]: lf for lf in leaves(a["root"])} if a.get("root") else {}
    lb = {lf["id"]: lf for lf in leaves(b["root"])} if b.get("root") else {}
    for k in list(la) + [x for x in lb if x not in la]:
        if k not in lb:
            rows.append({"what": f"조건 {k}", "change": "삭제", "before": _leaf_sentence(la[k]), "after": "—"})
        elif k not in la:
            rows.append({"what": f"조건 {k}", "change": "추가", "before": "—", "after": _leaf_sentence(lb[k])})
        elif json.dumps(la[k], sort_keys=True) != json.dumps(lb[k], sort_keys=True):
            rows.append({"what": f"조건 {k}", "change": "변경", "before": _leaf_sentence(la[k]), "after": _leaf_sentence(lb[k])})
    ra, rb = a.get("root") or {}, b.get("root") or {}
    if ra.get("op") != rb.get("op"):
        rows.append({"what": "묶음 방식", "change": "변경", "before": str(ra.get("op")), "after": str(rb.get("op"))})
    if ra.get("op") == "THEN" and rb.get("op") == "THEN":
        sa, sb = ra.get("steps") or [], rb.get("steps") or []
        if len(sa) != len(sb):
            rows.append({"what": "단계 수", "change": "변경", "before": f"{len(sa)}단계", "after": f"{len(sb)}단계"})
        for i in range(min(len(sa), len(sb))):
            for key, lab in (("hold_min", "유지 시간(분)"), ("within_min", "앞 단계 뒤 제한(분)")):
                if sa[i].get(key) != sb[i].get(key):
                    rows.append({"what": f"{i + 1}단계 {lab}", "change": "변경", "before": str(sa[i].get(key, "—")), "after": str(sb[i].get(key, "—"))})
        if bool(ra.get("invalidate")) != bool(rb.get("invalidate")):
            rows.append({"what": "무효 조건", "change": "추가" if rb.get("invalidate") else "삭제", "before": "있음" if ra.get("invalidate") else "없음",
                         "after": "있음" if rb.get("invalidate") else "없음"})
        if ra.get("reset", "restart") != rb.get("reset", "restart"):
            rows.append({"what": "무효 후", "change": "변경", "before": ra.get("reset", "restart"), "after": rb.get("reset", "restart")})
    ea, eb = a.get("exit") or {}, b.get("exit") or {}
    names = {"stop_pct": "손절(%)", "target_pct": "목표(%)", "time_exit_min": "시간 청산(분)", "eod": "장 마감 청산"}
    for k in sorted(set(ea) | set(eb)):
        if ea.get(k) != eb.get(k):
            rows.append({"what": f"청산 {names.get(k, k)}", "change": "변경", "before": str(ea.get(k, "—")), "after": str(eb.get(k, "—"))})
    for k, lab in (("name", "이름"), ("description", "설명")):
        if (a.get(k) or "") != (b.get(k) or ""):
            rows.append({"what": lab, "change": "변경", "before": a.get(k) or "—", "after": b.get(k) or "—"})
    return rows


def guide(repo: Repo, sid: str, version: int | None = None) -> dict[str, Any]:
    """기법 안내: 목적·필요 자료·성립 예시·무효 예시. 검증되지 않은 수익률은 넣지 않는다."""
    from .engine.indicators import IND, LEVEL_KO

    g = get(repo, sid, version)
    key = sid.split(":", 1)[1] if sid.startswith("builtin:") else None
    base = GUIDE.get(key or "", {})
    lv = leaves(g["spec"]["root"])
    need = []
    for lf in lv:
        for ind in [lf.get("ind"), (lf.get("ref") or {}).get("ind")]:
            d = IND.get(ind) if ind else None
            if d:
                lvl = LEVEL_KO.get(d.level, d.level)
                scope = {"theme": " · 테마 구성", "market": " · 시장 전체"}.get(d.scope, "")
                need.append(f"{d.ko}({lvl}{scope})")
    return {"strategy_id": sid, "purpose": base.get("purpose") or g["spec"].get("description") or "사용자가 만든 기법입니다.",
            "needs": sorted(set(need)), "ok_example": base.get("ok"), "bad_example": base.get("bad"),
            "summary": explain(g["spec"]), "no_returns": "검증되지 않은 수익률은 표시하지 않습니다(설명용 실험 설정)."}
