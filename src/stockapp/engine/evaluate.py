"""기준 시각(ctx)에서의 기법 평가와 신호 추출. 실시간·재생·실험·일괄 검증이 이 함수를 공유한다."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..repo import Ctx, Repo
from ..timeutil import MINUTES, day_open_ts, kst, minute_label
from .conditions import INF, Evaluator, Interval, analyze, describe_leaf, leaves
from .indicators import IND, SeriesEngine, fmt_num, node_key


def engine_for(repo: Repo, date: str) -> SeriesEngine:
    cache = repo.__dict__.setdefault("_engines", {})
    e = cache.get(date)
    if e is None:
        if len(cache) > 24:
            cache.clear()
        e = cache[date] = SeriesEngine(repo, date)
    return e


def root_series(ev: Evaluator, root: dict) -> tuple[list, list[dict] | None]:
    if root.get("op") == "THEN":
        st = ev.then_states(root)
        return [s["state"] == "충족" for s in st], st
    return ev.eval(root), None


def signals(repo: Repo, spec: dict, symbol: str, date: str, upto: int = MINUTES) -> list[int]:
    """신호 = 조건이 거짓/모름 → 참으로 바뀐 분(완성 봉 기준). upto는 이용 가능한 분 수(미래 차단)."""
    ev = Evaluator(engine_for(repo, date), symbol)
    s, _ = root_series(ev, spec["root"])
    out = []
    prev = False
    for i in range(min(upto, len(s))):
        cur = s[i] is True
        if cur and not prev:
            out.append(i)
        prev = cur
    return out


def symbol_data_state(repo: Repo, ctx: Ctx, symbol: str) -> dict[str, Any]:
    """종목별 수신 상태: 정상 | 무체결 | 지연 | 끊김 | 데이터 없음. 다른 종목 수신 상황과 함께 판단한다."""
    feed = repo.feed_status(ctx)
    k = repo.cutoff(ctx, symbol)
    mk = repo.market_cutoff(ctx)
    gaps = [g for g in repo.gaps(ctx.date) if g["symbol"] == symbol and g["start_m"] < max(k, mk) + 1]
    if feed["state"] in ("끊김", "데이터 없음", "장 시작 전"):
        return {"state": feed["state"], "cutoff": k, "reason": feed.get("reason", "")}
    if feed["state"] == "지연":
        return {"state": "지연", "cutoff": k, "reason": f"피드 전체가 {feed['age_s']}초 늦음"}
    if k < mk:
        g = next((g for g in gaps if g["start_m"] <= mk - 1 <= g["end_m"] or g["start_m"] >= k - 1), None)
        if g and g["kind"] == "halt":
            return {"state": "무체결", "cutoff": k, "reason": "다른 종목은 정상 수신 중인데 이 종목만 체결 없음(" + g["note"] + ")"}
        if g and g["kind"] == "subscription_gap":
            return {"state": "수신 공백", "cutoff": k, "reason": g["note"]}
        hint = getattr(repo, "quote_hint", None)
        q = hint(ctx, symbol) if hint else None
        if q and q["price_ts"] >= day_open_ts(ctx.date) + 60 * k:  # 마지막 분봉 뒤에도 체결(현재가 갱신)이 있음 → 무체결 아님
            chg = f" {q['change_pct']:+.2f}%" if q["change_pct"] is not None else ""   # 전일 종가를 모르면 등락률이 비어 있다
            return {"state": "분봉 늦음", "cutoff": k,
                    "reason": ((f"실시간 분봉 구독 밖이라 분봉이 {minute_label(k - 1)}까지만 있습니다. " if k else "실시간 분봉 구독 밖이라 받은 실시간 분봉이 없습니다. ")
                               +
                               f"체결은 있음(현재가 {kst(q['price_ts'])[11:16]} 기준{chg})")}
        return {"state": "무체결", "cutoff": k, "reason": f"마지막 체결 {minute_label(k - 1) if k else '없음'}, 다른 종목은 {minute_label(mk - 1)}까지 수신"}
    return {"state": "정상", "cutoff": k, "reason": ""}


def missing_source(eng, spec: dict, symbol: str) -> str | None:
    """이 날짜·종목에 원천 자료가 아예 없는 지표(체결강도: 실시간 구독 안 한 종목·저장 전 날짜)가 있으면 그 사유. 값을 꾸며내지 않는다."""
    names = []
    for lf in leaves(spec["root"]):
        for ind in (lf.get("ind"), (lf.get("ref") or {}).get("ind")):
            if ind in IND and not eng.has_data(ind, symbol) and IND[ind].ko not in names:
                names.append(IND[ind].ko)
    if not names:
        return None
    return ", ".join(names) + f" — {eng.date} {symbol} 는 키움 실시간 체결(매수·매도 구분) 자료가 없음(실시간 구독 종목·저장 시작일부터만 있음)"


def gap_text(leaf: dict, unit: str, val: Any, ref_val: Any, ok: Any) -> str | None:
    """조건까지 남은 거리(마지막 완성 봉 기준). 가격은 현재값 대비 %, 나머지는 지표 단위의 차이. 말할 수 없으면 None."""
    if ok is not False or isinstance(val, bool) or not isinstance(val, (int, float)) or unit not in ("원", "%", "%p", "배", "비율"):
        return None
    if leaf.get("op") == "CROSS":
        ref = leaf.get("ref") or {}
        target, up = (ref_val if "ind" in ref else ref.get("value")), leaf.get("dir", "up") == "up"
        if not isinstance(target, (int, float)):
            return None
        if (val > target) if up else (val < target):
            return f"이미 기준 {'위' if up else '아래'}(다시 돌파해야 충족)"
    else:
        iv = Interval.of_leaf(leaf)
        target, up = (iv.lo, True) if iv.lo != -INF and val <= iv.lo else (iv.hi, False)
        if target in (INF, -INF):
            return None
    diff = abs(target - val)
    if unit == "원":
        if val <= 0:
            return None
        txt = f"{diff / val * 100:.2f}%"
    else:
        txt = f"{diff * 100:.1f}%p" if unit == "비율" else f"{diff:.2f}{'%p' if unit == '%' else unit}"
    return f"{txt} 더 {'올라야' if up else '내려야'} 함" if float(txt.rstrip("%p배")) > 0 else "기준에 거의 닿음"


def _reference_text(leaf: dict, unit: str, ref_val: Any) -> str | None:
    """조건표의 '기준' 칸: 견주는 지표의 지금 값, 없으면 조건에 정해 둔 값. 견줄 지표의 값을 아직 모르면 None."""
    if ref_val is not None:
        return fmt_num(ref_val, unit)
    if leaf.get("op") == "CROSS":
        ref = leaf.get("ref") or {}
        return None if "ind" in ref or ref.get("value") is None else fmt_num(ref["value"], unit)
    iv = Interval.of_leaf(leaf)
    return Interval(iv.lo * 100, iv.hi * 100, iv.lo_incl, iv.hi_incl).text("%") if unit == "비율" else iv.text(unit)


def evaluate_at(repo: Repo, ctx: Ctx, spec: dict, symbol: str, *, analysis: dict | None = None) -> dict[str, Any]:
    an = analysis or analyze(spec, symbol, data_level=repo.data_level)
    base = {"symbol": symbol, "as_of_kst": kst(ctx.as_of), "analysis_status": an["status"], "analysis_label": an["label"]}
    if an["status"] in ("conflict", "unsupported", "invalid", "unit_mismatch"):
        return base | {"status": "실행 차단", "reason": an["label"], "conditions": [], "progress": None, "alert_allowed": False,
                       "blocked": an["conflicts"] + an["errors"] + an["unit_mismatch"]}
    eng = engine_for(repo, ctx.date)
    ev = Evaluator(eng, symbol)
    ds = symbol_data_state(repo, ctx, symbol)
    idx = ds["cutoff"] - 1
    root = spec["root"]
    s, states = root_series(ev, root)
    lv = leaves(root)
    role: dict[str, tuple[str, int | None]] = {}
    if root.get("op") == "THEN":
        for si, stp in enumerate(root["steps"]):
            for x in leaves(stp["cond"]):
                role[x["id"]] = ("step", si + 1)
        if root.get("invalidate"):
            for x in leaves(root["invalidate"]):
                role[x["id"]] = ("invalidate", None)
    conds = []
    for lf in lv:
        d = IND[lf["ind"]]
        series = ev.eval(lf)
        val = eng.value(ev.key(lf), idx) if idx >= 0 else None
        first = next((i for i in range(0, idx + 1) if series[i] is True), None)
        ref_val = None
        if lf.get("op") == "CROSS" and "ind" in lf.get("ref", {}):
            ref_val = eng.value(node_key(lf["ref"]["ind"], symbol, lf["ref"].get("params")), idx) if idx >= 0 else None
        cur = series[idx] if idx >= 0 else None
        conds.append({"id": lf["id"], "text": describe_leaf(lf), "indicator": d.ko, "unit": d.unit,
                      "current": val, "current_text": fmt_num(val, d.unit), "reference": ref_val,
                      "reference_text": _reference_text(lf, d.unit, ref_val),
                      "satisfied_now": cur, "first_satisfied_kst": kst(day_open_ts(ctx.date) + 60 * (first + 1)) if first is not None else None,
                      "data_level": d.level, "missing": val is None, "gap_text": gap_text(lf, d.unit, val, ref_val, cur),
                      "role": role.get(lf["id"], ("condition", None))[0], "step": role.get(lf["id"], ("condition", None))[1]})
    if an["status"] == "data_missing":
        return base | {"status": "평가 불가", "reason": "필요 데이터 없음: " + "; ".join(x["reason"] for x in an["data_missing"]),
                       "conditions": conds, "progress": None, "alert_allowed": False, "data_state": ds}
    absent = missing_source(eng, spec, symbol)
    if absent:
        return base | {"status": "평가 불가", "reason": "필요 데이터 없음: " + absent, "conditions": conds, "progress": None,
                       "alert_allowed": False, "data_state": ds}
    if idx < 0:
        status, reason = "알 수 없음", "이용 가능한 자료 없음(" + ds["state"] + ")"
    elif states is not None:
        st = states[idx]
        status, reason = st["state"], ""
    else:
        v = s[idx]
        status = "알 수 없음" if v is None else ("충족" if v else "미충족")
        reason = ""
    if ds["state"] in ("지연", "끊김", "수신 공백", "분봉 늦음") and status in ("충족", "형성 중", "미충족", "대기"):
        reason = f"자료 {ds['state']}: 판단 보류(신규 충족 알림 없음)"
        status = "알 수 없음"
    missing = [c for c in conds if c["missing"]]
    if status == "알 수 없음" and missing and not reason:
        reason = "필수값 누락: " + ", ".join(c["indicator"] for c in missing)
    timeline = []
    if states is not None:
        prev = None
        for i in range(0, idx + 1):
            stt = states[i]
            if stt["state"] != prev or stt["events"]:
                timeline.append({"t": minute_label(i), "kst": kst(day_open_ts(ctx.date) + 60 * (i + 1)), "state": stt["state"],
                                 "events": stt["events"]})
            prev = stt["state"]
    else:
        prev = None
        for i in range(0, idx + 1):
            if s[i] != prev:
                timeline.append({"t": minute_label(i), "kst": kst(day_open_ts(ctx.date) + 60 * (i + 1)),
                                 "state": "알 수 없음" if s[i] is None else ("충족" if s[i] else "미충족"), "events": []})
            prev = s[i]
    sat = sum(1 for c in conds if c["satisfied_now"] is True)
    if states is not None and idx >= 0:
        k = states[idx]["step"]
        progress = f"{len(root['steps'])}단계 중 {k}단계 완료"
    else:
        progress = f"{len(conds)}개 조건 중 {sat}개 충족"
    inv_reason = None
    if status == "무효" and states is not None:
        inv_reason = next((e.get("reason") for e in states[idx]["events"] if e["type"] == "무효"), None)
    return base | {"status": status, "reason": reason, "conditions": conds, "progress": progress,
                   "progress_note": "진행 정도이며 수익 확률이 아님",
                   "remaining": _remaining(conds, states[idx]["step"] if states is not None and idx >= 0 else None),
                   "invalid_reason": inv_reason, "timeline": timeline[-60:], "data_state": ds,
                   "alert_allowed": status == "충족" and ds["state"] == "정상"}


def _remaining(conds: list[dict], done_steps: int | None) -> list[str]:
    """남은 조건: 무효 조건은 빼고, 순서 조건이면 아직 완료하지 않은 단계의 조건만."""
    out = []
    for c in conds:
        if c["role"] == "invalidate":
            continue
        if c["role"] == "step" and done_steps is not None:
            if c["step"] > done_steps:
                out.append(f"{c['step']}단계: {c['text']}")
        elif c["satisfied_now"] is not True:
            out.append(c["text"])
    return out


def evidence_hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
