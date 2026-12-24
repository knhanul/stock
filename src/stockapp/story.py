"""6차: 이야기형 차트. 하나의 공통 시간축에서 가격·거래량·거래대금·지표·범위·기준선·테마·사건·신호·위험 레이어를 켜고 끈다.

- 장면 문장과 차트는 같은 계산 결과(엔진)를 참조한다. 조건(범위 분, 유지 분, 거래 배수)을 바꾸면 다시 계산된다.
- 커서(기준 시각) 이후의 봉·사건은 응답에 넣지 않는다(미래 정보 차단). 같은 커서는 항상 같은 값을 낸다.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from .engine.conditions import Evaluator, analyze
from .engine.evaluate import engine_for
from .engine.indicators import node_key
from .engine.library import ORB_STORY
from .repo import Ctx, Repo
from .timeutil import day_open_ts, kst, minute_label

LAYERS = ["price", "volume", "value", "indicator", "range", "baseline", "theme", "events", "signals", "risk", "explanation"]


def story_spec(or_window: int = 5, hold_min: int = 10, relvol: float = 2.0) -> dict[str, Any]:
    s = copy.deepcopy(ORB_STORY)
    st = s["root"]["steps"]
    st[0]["cond"]["args"][0]["ref"]["params"]["window"] = or_window
    st[0]["cond"]["args"][1]["value"] = relvol
    st[1]["cond"]["params"]["window"] = or_window
    st[1]["hold_min"] = hold_min
    st[1]["within_min"] = hold_min + 5
    s["root"]["invalidate"]["params"]["window"] = or_window
    s["name"] = f"{or_window}분 ORB 유지 확인(유지 {hold_min}분, 거래 {relvol:g}배)"
    return s


def build(repo: Repo, ctx: Ctx, symbol: str, *, or_window: int = 5, hold_min: int = 10, relvol: float = 2.0) -> dict[str, Any]:
    spec = story_spec(or_window, hold_min, relvol)
    an = analyze(spec, symbol, data_level=repo.data_level)
    e = engine_for(repo, ctx.date)
    ev = Evaluator(e, symbol)
    k = repo.cutoff(ctx, symbol)          # 커서까지 이용 가능한 분 수
    base = day_open_ts(ctx.date)
    b = repo.day(ctx.date).get(symbol)
    bars = []
    if b:
        for i in range(k):
            if b.c[i] is None:
                continue
            bars.append({"i": i, "t": minute_label(i), "o": b.o[i], "h": b.h[i], "l": b.l[i], "c": b.c[i], "v": b.v[i], "val": b.val[i]})
    S = lambda ind, p=None: e.series(node_key(ind, symbol, p))
    vwap, orh, orl, rv1 = S("vwap"), S("or_high", {"window": or_window}), S("or_low", {"window": or_window}), S("rel_volume_1m")
    states = ev.then_states(spec["root"], upto=k)
    or_ready = k >= or_window
    oh = orh[or_window - 1] if or_ready else None
    ol = orl[or_window - 1] if or_ready else None
    brk = next((i for i, st in enumerate(states) if any(x["type"] == "단계 충족" and x["step"] == 1 for x in st["events"])), None)
    held = next((i for i, st in enumerate(states) if any(x["type"] == "단계 충족" and x["step"] == 2 for x in st["events"])), None)
    inval = next((i for i, st in enumerate(states) if any(x["type"] in ("무효", "유지 실패") for x in st["events"]) and (brk is not None and i > brk)), None)
    themes = repo.themes_of(symbol, ctx.date, ctx.as_of)
    theme = themes[0] if themes else None
    breadth_at = None
    if theme and brk is not None:
        mem = repo.members(theme, ctx.date, ctx.as_of)
        others = [s for s in mem if s != symbol]
        ups = [s for s in others if (e.value(node_key("change_pct", s), brk) or 0) > 0]
        breadth_at = {"theme": repo.themes()[theme], "up": len(ups), "total": len(others), "t": minute_label(brk)}
    vol_jump = brk if brk is not None else None
    name = repo.symbols()[symbol]["name"]
    W = f"{or_window}분"
    fmt = lambda x: f"{int(x):,}원" if x is not None else "알 수 없음"
    first_px = bars[0]["o"] if bars else None
    scenes = [
        {"n": 1, "title": f"첫 {W} 가격", "layers": ["price", "explanation"], "focus": [0, or_window - 1], "ready": or_ready,
         "text": (f"처음 {W} 동안 {fmt(ol)}에서 {fmt(oh)} 사이를 움직였습니다." if or_ready else f"아직 첫 {W}이 끝나지 않았습니다(완성 전 고가는 쓰지 않음)."),
         "evidence": {"or_low": ol, "or_high": oh, "first_open": first_px}},
        {"n": 2, "title": "범위 고가·저가", "layers": ["price", "range", "baseline", "explanation"], "focus": [0, or_window - 1], "ready": or_ready,
         "text": (f"이때 가장 높았던 가격은 {fmt(oh)}입니다. 이 가격이 기준선입니다." if or_ready else "기준선은 범위가 끝난 뒤에 정해집니다."),
         "evidence": {"or_high": oh}},
        {"n": 3, "title": "거래량 따로 보기", "layers": ["volume", "explanation"], "focus": [vol_jump, vol_jump] if vol_jump is not None else None,
         "ready": vol_jump is not None,
         "text": (f"{minute_label(vol_jump)}에 평소 같은 시각보다 거래가 {rv1[vol_jump]:.1f}배로 늘었습니다." if vol_jump is not None
                  else f"아직 거래가 평소의 {relvol:g}배 이상인 돌파 시점이 없습니다."),
         "evidence": {"t": minute_label(vol_jump) if vol_jump is not None else None, "rel_volume_1m": rv1[vol_jump] if vol_jump is not None else None}},
        {"n": 4, "title": "가격과 거래량 결합", "layers": ["price", "volume", "baseline", "events", "explanation"],
         "focus": [brk, brk] if brk is not None else None, "ready": brk is not None,
         "text": (f"거래가 늘어난 시점에 주가도 {fmt(oh)}을 넘어섰습니다({fmt(bars[[x['i'] for x in bars].index(brk)]['c']) if brk is not None else ''})."
                  if brk is not None else "아직 기준선을 거래 증가와 함께 넘지 않았습니다."),
         "evidence": {"breakout_t": minute_label(brk) if brk is not None else None, "or_high": oh}},
        {"n": 5, "title": "테마 비교", "layers": ["price", "theme", "explanation"], "focus": [brk, brk] if brk is not None else None,
         "ready": breadth_at is not None,
         "text": (f"같은 테마({breadth_at['theme']}) {breadth_at['total']}개 종목 중 {breadth_at['up']}개도 오르고 있습니다({breadth_at['t']} 기준)."
                  if breadth_at else "테마 비교는 돌파 시점 이후에 표시합니다."),
         "evidence": breadth_at or {}},
        {"n": 6, "title": "조건과 사건 결합", "layers": ["price", "volume", "baseline", "events", "signals", "explanation"],
         "focus": [brk, k - 1] if brk is not None else None, "ready": brk is not None,
         "text": ("처음 고점은 넘었고 " + (f"{hold_min}분 동안 그 위에서 유지돼 조건을 충족했습니다({minute_label(held)})." if held is not None
                                         else "그 위에서 유지되는지는 더 지켜봐야 합니다.")) if brk is not None else "아직 사건이 없습니다.",
         "evidence": {"held_t": minute_label(held) if held is not None else None, "hold_min": hold_min}},
        {"n": 7, "title": "무효 구간", "layers": ["price", "baseline", "risk", "explanation"],
         "focus": [brk, min(k - 1, brk + hold_min)] if brk is not None else None, "ready": brk is not None,
         "text": (f"설정한 유지 시간({hold_min}분) 안에 다시 기준선({fmt(oh)}) 아래로 내려오면 이번 조건은 무효가 됩니다."
                  + (f" {minute_label(inval)}에 기준선 아래로 내려와 무효 처리됐습니다." if inval is not None else "")),
         "evidence": {"invalid_t": minute_label(inval) if inval is not None else None}},
    ]
    events = []
    if or_ready:
        events.append({"i": or_window - 1, "t": minute_label(or_window - 1), "kind": "range_done", "label": f"첫 {W} 범위 확정"})
    if brk is not None:
        events.append({"i": brk, "t": minute_label(brk), "kind": "breakout", "label": "기준선 돌파 + 거래 증가"})
    if held is not None:
        events.append({"i": held, "t": minute_label(held), "kind": "signal", "label": f"{hold_min}분 유지 → 충족"})
    if inval is not None:
        events.append({"i": inval, "t": minute_label(inval), "kind": "invalid", "label": "기준선 아래로 → 무효"})
    risk = [{"from": brk, "to": brk + hold_min, "below": oh, "label": "이 구간에 기준선 아래면 무효"}] if brk is not None else []
    th_series = []
    if theme:
        tb = e.series(node_key("theme_breadth", theme))
        th_series = [{"i": i, "v": tb[i]} for i in range(k) if tb[i] is not None]
    return {
        "symbol": symbol, "name": name, "date": ctx.date, "cursor_kst": kst(ctx.as_of), "cursor_index": k - 1,
        "params": {"or_window": or_window, "hold_min": hold_min, "relvol": relvol}, "spec_name": spec["name"], "analysis_status": an["status"],
        "bars": bars,
        "series": {"vwap": [{"i": i, "v": vwap[i]} for i in range(k) if vwap[i] is not None],
                   "rel_volume_1m": [{"i": i, "v": rv1[i]} for i in range(k) if rv1[i] is not None],
                   "theme_breadth": th_series},
        "range": {"high": oh, "low": ol, "until_i": or_window - 1} if or_ready else None,
        "baseline": oh,
        "events": events, "risk": risk,
        "state_now": states[-1]["state"] if states else "자료 없음",
        "scenes": scenes, "layers": LAYERS,
        "future_guard": "커서 이후 봉·사건은 포함하지 않음",
    }


# ---------------------------------------------------------------------------------------------- UX-04 공통 종목 장면 차트
# 요청 기준 = (종목, 전략 ID, 버전, 기준 시각, 편집 초안). ORB에 고정하지 않고 어떤 지원 전략이든 같은 평가 엔진(조건 트리·근거)으로
# 다섯 장면(가격과 기준 → 거래량 변화 → 조건 발생 → 유지·무효화 → 현재 판단)을 만든다. 커서 이후 봉·사건은 넣지 않는다.

SCENE_ORDER = ["price", "volume", "trigger", "hold", "now"]
BLOCKED = ("conflict", "unsupported", "invalid", "unit_mismatch", "data_missing")
PRICE_REF = {"or_high", "or_low", "vwap", "prev_high", "high_of_day"}
DIST_REF = {"dist_or_high_pct": "or_high", "dist_vwap_pct": "vwap"}


def knobs(spec: dict) -> list[dict[str, Any]]:
    """종목 장면 차트에서 바로 바꿀 수 있는 값(기간·배수·기준값·유지 시간). path는 spec['root'] 기준 경로."""
    from .engine.indicators import IND

    out: list[dict[str, Any]] = []

    def walk(n: dict, path: list) -> None:
        op = n.get("op")
        if op in ("CMP", "CROSS"):
            d = IND.get(n.get("ind"))
            if op == "CMP" and isinstance(n.get("value"), (int, float)):
                out.append({"path": path + ["value"], "id": n["id"], "label": f"{d.ko if d else n['ind']} 기준", "value": n["value"], "unit": d.unit if d else "", "kind": "value"})
            pars = n.get("params") or ({} if not d else {k: v for k, v in d.params.items() if k == "window"})
            if "window" in pars and n.get("ind") in ("or_high", "or_low", "dist_or_high_pct"):
                out.append({"path": path + ["params", "window"], "id": n["id"], "label": "첫 범위(분)", "value": pars["window"], "unit": "분", "kind": "window"})
            ref = n.get("ref") or {}
            if ref.get("ind") in ("or_high", "or_low"):
                w = (ref.get("params") or {}).get("window", IND[ref["ind"]].params.get("window"))
                out.append({"path": path + ["ref", "params", "window"], "id": n["id"], "label": "첫 범위(분)", "value": w, "unit": "분", "kind": "window"})
            return
        if op in ("AND", "OR"):
            for i, a in enumerate(n["args"]):
                walk(a, path + ["args", i])
        elif op in ("NOT", "HOLD", "COUNT"):
            walk(n["arg"], path + ["arg"])
        elif op == "THEN":
            for i, s in enumerate(n["steps"]):
                walk(s["cond"], path + ["steps", i, "cond"])
                for k, lab in (("hold_min", "유지 시간(분)"), ("within_min", "다음 단계 제한(분)")):
                    if s.get(k):
                        out.append({"path": path + ["steps", i, k], "id": f"{n['id']}.{i + 1}", "label": f"{i + 1}단계 {lab}", "value": s[k], "unit": "분", "kind": k})
            if n.get("invalidate"):
                walk(n["invalidate"], path + ["invalidate"])

    walk(spec["root"], [])
    # 같은 '첫 범위' 기간은 하나로 묶는다(기준선·거리·무효 조건이 같은 범위를 써야 의미가 맞음)
    merged: list[dict[str, Any]] = []
    win = None
    for x in out:
        x["paths"] = [x.pop("path")]
        if x["kind"] == "window":
            if win is None:
                win = x
                merged.append(x)
            else:
                win["paths"] += x["paths"]
                win["id"] += "," + x["id"]
                if win["value"] != x["value"]:
                    win["mixed"] = True
            continue
        merged.append(x)
    return merged


def _price_refs(spec: dict) -> list[tuple[str, dict | None]]:
    from .engine.conditions import leaves

    refs: list[tuple[str, dict | None]] = []
    for lf in leaves(spec["root"]):
        r = lf.get("ref") or {}
        if r.get("ind") in PRICE_REF:
            refs.append((r["ind"], r.get("params")))
        if lf.get("ind") in DIST_REF:
            refs.append((DIST_REF[lf["ind"]], lf.get("params")))
        if lf.get("ind") in PRICE_REF and lf.get("op") == "CMP":
            refs.append((lf["ind"], lf.get("params")))
    seen, out = set(), []
    for k, p in refs:
        key = (k, json.dumps(p or {}, sort_keys=True))
        if key not in seen:
            seen.add(key)
            out.append((k, p))
    return out


def build_for(repo: Repo, ctx: Ctx, symbol: str, spec: dict, *, strategy_id: str | None, version: int | None,
              name: str | None = None, draft: bool = False, example: bool = False) -> dict[str, Any]:
    from .engine.conditions import leaves
    from .engine.evaluate import evaluate_at, missing_source, root_series
    from .engine.indicators import IND, fmt_num

    an = analyze(spec, symbol, data_level=repo.data_level)
    e = engine_for(repo, ctx.date)
    ev = Evaluator(e, symbol)
    k = repo.cutoff(ctx, symbol)
    b = repo.day(ctx.date).get(symbol)
    bars = []
    if b:
        for i in range(k):
            if b.c[i] is None:
                continue
            bars.append({"i": i, "t": minute_label(i), "o": b.o[i], "h": b.h[i], "l": b.l[i], "c": b.c[i], "v": b.v[i], "val": b.val[i]})
    close_at = {x["i"]: x["c"] for x in bars}
    sname = name or spec.get("name") or strategy_id or "편집 초안"
    head = {"symbol": symbol, "name": repo.symbols()[symbol]["name"], "date": ctx.date, "cursor_kst": kst(ctx.as_of), "cursor_index": k - 1,
            "request": {"symbol": symbol, "strategy_id": strategy_id, "version": version, "as_of_kst": kst(ctx.as_of), "draft": draft, "example": example},
            "strategy_id": strategy_id, "version": version, "spec_name": sname, "draft": draft, "example": example,
            "analysis": an, "analysis_status": an["status"], "knobs": knobs(spec), "layers": LAYERS, "bars": bars,
            "future_guard": "커서(기준 시각) 이후 봉·사건은 응답에 넣지 않음", "params": None}
    W = lambda x: fmt_num(x, "원") if x is not None else "알 수 없음"
    absent = None if an["status"] in BLOCKED else missing_source(e, spec, symbol)
    if an["status"] in BLOCKED or absent:
        why = an["label"] + (": " + "; ".join(x.get("reason", "") for x in an.get("data_missing", [])) if an["status"] == "data_missing" else "")
        if absent:
            why = "필요 데이터 없음: " + absent
        scenes = [{"n": i + 1, "key": key, "title": t, "ready": False, "reason": f"이 기법은 종목 장면 차트로 설명할 수 없습니다({why}). 예시로 대체하지 않습니다.",
                   "text": "", "layers": ["price"], "focus": None, "evidence": {}, "highlight": [], "t": None}
                  for i, (key, t) in enumerate(zip(SCENE_ORDER, ["가격과 기준 범위", "거래량 변화", "조건 발생", "유지·무효화", "현재 판단"]))]
        return head | {"supported": False, "unsupported_reason": why, "scenes": scenes, "events": [], "risk": [], "range": None, "baseline": None,
                       "series": {"vwap": [], "rel_volume_1m": [], "theme_breadth": []}, "indicator": None, "judgement": None, "state_now": "실행 차단"}

    root = spec["root"]
    lv = leaves(root)
    s, states = root_series(ev, root)
    if states is not None:
        states = states[:k]
    S = lambda ind, p=None: e.series(node_key(ind, symbol, p))
    vwap = S("vwap")
    refs = _price_refs(spec)
    # 범위(장 초반)와 기준선
    orw = next(((p or {}).get("window", 5) for kk, p in refs if kk in ("or_high", "or_low")), None)
    rng = None
    if orw:
        oh, ol = S("or_high", {"window": orw}), S("or_low", {"window": orw})
        if k >= orw:
            rng = {"high": oh[orw - 1], "low": ol[orw - 1], "until_i": orw - 1}
    base_ref = next(((kk, p) for kk, p in refs if kk in ("or_high", "prev_high", "high_of_day")), None)
    baseline = None
    if base_ref and k > 0:
        baseline = e.value(node_key(base_ref[0], symbol, base_ref[1]), k - 1)
    # 신호(조건이 거짓/모름 → 참이 된 분)
    sig = []
    prev = False
    for i in range(min(k, len(s))):
        cur = s[i] is True
        if cur and not prev:
            sig.append(i)
        prev = cur
    # 장면 1: 가격과 기준 범위
    first_px = bars[0]["o"] if bars else None
    if not bars:
        sc1 = {"ready": False, "reason": "기준 시각까지 완성된 봉이 없습니다", "text": "", "focus": None, "evidence": {}}
    elif orw:
        sc1 = {"ready": rng is not None, "reason": None if rng else f"아직 첫 {orw}분이 끝나지 않았습니다(완성 전 고가는 쓰지 않음)",
               "text": f"처음 {orw}분 동안 {W(rng['low'])}에서 {W(rng['high'])} 사이를 움직였습니다. 기준선은 이 범위의 고가인 {W(rng['high'])}입니다." if rng else "",
               "focus": [0, orw - 1], "evidence": {"or_window": orw, "or_low": rng and rng["low"], "or_high": rng and rng["high"], "first_open": first_px}}
    else:
        lo = min(x["l"] for x in bars)
        hi = max(x["h"] for x in bars)
        extra = ""
        if base_ref and baseline is not None:
            extra = f" 이 기법의 기준은 {IND[base_ref[0]].ko} {W(baseline)}입니다."
        elif any(kk == "vwap" for kk, _ in refs):
            extra = f" 이 기법의 기준은 VWAP(지금 {W(vwap[k - 1])})입니다."
        else:
            extra = " 이 기법은 가격 기준선 대신 아래 지표 조건을 씁니다."
        sc1 = {"ready": True, "reason": None, "text": f"{bars[0]['t']}부터 {bars[-1]['t']}까지 {W(lo)}~{W(hi)} 사이에서 움직였습니다." + extra,
               "focus": [bars[0]["i"], bars[-1]["i"]], "evidence": {"low": lo, "high": hi, "baseline": baseline, "baseline_ind": base_ref[0] if base_ref else None}}
    # 장면 2: 거래량 변화
    vol_leaves = [lf for lf in lv if IND.get(lf.get("ind")) and IND[lf["ind"]].source == "volume"]
    if not bars:
        sc2 = {"ready": False, "reason": "봉이 없습니다", "text": "", "focus": None, "evidence": {}}
    elif not vol_leaves:
        sc2 = {"ready": False, "reason": "이 기법에는 거래량 조건이 없습니다(거래량은 참고로만 표시)", "text": "", "focus": None, "evidence": {}}
    else:
        lf = vol_leaves[0]
        ser = ev.eval(lf)
        first = next((i for i in range(k) if ser[i] is True), None)
        d = IND[lf["ind"]]
        if first is None:
            now_v = e.value(ev.key(lf), k - 1)
            sc2 = {"ready": False, "reason": f"아직 '{describe(lf)}' 조건을 만족한 적이 없습니다(지금 {fmt_num(now_v, d.unit)})", "text": "",
                   "focus": None, "evidence": {lf["id"]: now_v}}
        else:
            v = e.value(ev.key(lf), first)
            txt = (f"{minute_label(first)}에 평소 같은 시각보다 거래가 {fmt_num(v, d.unit)}로 늘었습니다(기준 {lf.get('value')}{d.unit})."
                   if lf["ind"].startswith("rel_volume") else f"{minute_label(first)}에 {d.ko}가 {fmt_num(v, d.unit)}로 '{describe(lf)}' 조건을 만족했습니다.")
            sc2 = {"ready": True, "reason": None, "text": txt, "focus": [first, first], "evidence": {lf["id"]: v, "t": minute_label(first)}}
        sc2["highlight"] = [x["id"] for x in vol_leaves]
    # 장면 3: 조건 발생
    step_done: list[tuple[int, int]] = []
    if states is not None:
        for i, st in enumerate(states):
            for x in st["events"]:
                if x["type"] == "단계 충족":
                    step_done.append((i, x["step"]))
    leaf_first = {}
    for lf in lv:
        ser = ev.eval(lf)
        leaf_first[lf["id"]] = next((i for i in range(k) if ser[i] is True), None)
    if states is not None:
        n_steps = len(root["steps"])
        if step_done:
            parts = [f"{minute_label(i)} {st}단계" for i, st in step_done[:4]]
            full = [i for i, st in step_done if st == n_steps]
            txt = "단계가 이렇게 채워졌습니다: " + ", ".join(parts) + (f". {minute_label(full[0])}에 모든 단계를 채워 조건을 충족했습니다." if full else ". 아직 마지막 단계는 남았습니다.")
            sc3 = {"ready": True, "reason": None, "text": txt, "focus": [step_done[0][0], (full or [step_done[-1][0]])[0]],
                   "evidence": {"steps": [{"t": minute_label(i), "step": st} for i, st in step_done[:10]]}}
        else:
            sc3 = {"ready": False, "reason": "아직 1단계 조건도 충족되지 않았습니다", "text": "", "focus": None, "evidence": {}}
    else:
        if sig:
            met = [f"{describe(lf)}({minute_label(leaf_first[lf['id']])}부터)" for lf in lv if leaf_first[lf["id"]] is not None]
            sc3 = {"ready": True, "reason": None, "text": f"{minute_label(sig[0])}에 모든 조건이 함께 맞아 신호가 났습니다. " + " · ".join(met[:4]) + (f". 이후 신호 {len(sig) - 1}번 더." if len(sig) > 1 else ""),
                   "focus": [sig[0], sig[0]], "evidence": {"signals": [minute_label(i) for i in sig[:10]], "first_true": {kk: (minute_label(v) if v is not None else None) for kk, v in leaf_first.items()}}}
        else:
            miss = [describe(lf) for lf in lv if leaf_first[lf["id"]] is None]
            sc3 = {"ready": False, "reason": "아직 모든 조건이 함께 맞은 적이 없습니다" + (f"(한 번도 맞지 않은 조건: {', '.join(miss[:3])})" if miss else ""),
                   "text": "", "focus": None, "evidence": {"first_true": {kk: (minute_label(v) if v is not None else None) for kk, v in leaf_first.items()}}}
    sc3["highlight"] = [lf["id"] for lf in lv]
    # 장면 4: 유지·무효화
    risk: list[dict] = []
    exit_ = spec.get("exit") or {}
    if states is not None:
        evs = [(i, x) for i, st in enumerate(states) for x in st["events"] if x["type"] in ("무효", "유지 실패", "초기화")]
        holds = [(si, stp["hold_min"]) for si, stp in enumerate(root["steps"]) if stp.get("hold_min")]
        lines = []
        if holds:
            lines.append("; ".join(f"{si + 1}단계는 {h}분 동안 유지돼야 합니다" for si, h in holds))
        if root.get("invalidate"):
            lines.append(f"진행 중 '{describe_node(root['invalidate'])}'이면 무효입니다")
        if evs:
            lines.append("실제로: " + ", ".join(f"{minute_label(i)} {x['type']}" for i, x in evs[:4]))
        elif step_done:
            lines.append("지금까지 무효·유지 실패는 없었습니다")
        brk = step_done[0][0] if step_done else None
        if brk is not None and holds and baseline is not None:
            risk.append({"from": brk, "to": min(k - 1, brk + holds[0][1]), "below": baseline, "label": "이 구간에 기준선 아래면 무효"})
        sc4 = {"ready": brk is not None, "reason": None if brk is not None else "유지·무효는 1단계 충족 뒤에 판단합니다", "text": ". ".join(lines) + ".",
               "focus": [brk, min(k - 1, brk + (holds[0][1] if holds else 5))] if brk is not None else None,
               "evidence": {"events": [{"t": minute_label(i), "type": x["type"]} for i, x in evs[:10]], "hold": holds}}
        sc4["highlight"] = [x["id"] for x in leaves(root["invalidate"])] if root.get("invalidate") else []
    else:
        if sig:
            i0 = sig[0]
            off = next((i for i in range(i0 + 1, min(k, len(s))) if s[i] is not True), None)
            stop = exit_.get("stop_pct")
            px = close_at.get(i0)
            txt = (f"{minute_label(off)}에 조건이 풀렸습니다(신호 뒤 {off - i0}분 유지)." if off is not None else "신호 뒤 지금까지 조건이 유지되고 있습니다.")
            if stop is not None and px:
                lvl = px * (1 + stop / 100)
                risk.append({"from": i0, "to": min(k - 1, i0 + int(exit_.get("time_exit_min") or 60)), "below": lvl, "label": f"실험 손절 기준({stop}%) 아래"})
                txt += f" 실험 가정의 손절선은 신호 봉 종가 {W(px)}의 {stop}%인 {W(lvl)}입니다."
            sc4 = {"ready": True, "reason": None, "text": txt, "focus": [i0, off if off is not None else k - 1],
                   "evidence": {"signal_t": minute_label(i0), "released_t": minute_label(off) if off is not None else None, "stop_pct": stop}}
        else:
            sc4 = {"ready": False, "reason": "유지·무효화는 신호가 난 뒤에 판단합니다", "text": "", "focus": None, "evidence": {}}
        sc4["highlight"] = []
    # 장면 5: 현재 판단(관찰 화면과 같은 평가 함수)
    j = evaluate_at(repo, ctx, spec, symbol, analysis=an)
    rem = j.get("remaining") or []
    txt5 = f"{kst(ctx.as_of)[11:16]} 기준 판단은 '{j['status']}'입니다. {j.get('progress') or ''}."
    if j.get("reason"):
        txt5 += f" ({j['reason']})"
    if rem and j["status"] not in ("충족",):
        txt5 += " 남은 조건: " + ", ".join(rem[:3]) + "."
    # 상태 표시 옆 한 줄: 같은 판단(j)으로 '왜 이 상태인지'를 말한다. 가격만 기준선 위인 경우를 따로 짚는다.
    why = None
    last_c = bars[-1]["c"] if bars else None
    if j["status"] in ("미충족", "대기", "형성 중", "알 수 없음"):
        parts = []
        if baseline is not None and last_c is not None and last_c >= baseline and j["status"] != "알 수 없음":
            parts.append(f"현재가 {W(last_c)}은 기준선 {W(baseline)} 위지만, 조건이 모두 맞아야 충족입니다")
        if j.get("reason"):
            parts.append(j["reason"])
        if rem:
            parts.append("남은 조건: " + ", ".join(rem[:2]))
        why = ". ".join(parts) or None
    sc5 = {"ready": k > 0, "reason": None if k > 0 else "기준 시각까지 자료가 없습니다", "text": txt5, "focus": [max(0, k - 5), k - 1] if k > 0 else None,
           "evidence": {"status": j["status"], "progress": j.get("progress"), "conditions": [{"id": c["id"], "now": c["current_text"], "ok": c["satisfied_now"]} for c in j.get("conditions", [])]},
           "highlight": [c["id"] for c in j.get("conditions", [])]}
    layer_of = {"price": ["price", "range", "baseline", "vwap", "explanation"], "volume": ["price", "volume", "indicator", "explanation"],
                "trigger": ["price", "volume", "baseline", "events", "signals", "explanation"], "hold": ["price", "baseline", "risk", "events", "explanation"],
                "now": ["price", "volume", "baseline", "events", "signals", "risk", "explanation"]}
    titles = {"price": "가격과 기준 범위", "volume": "거래량 변화", "trigger": "조건 발생", "hold": "유지·무효화", "now": "현재 판단"}
    scenes = []
    for n, (key, sc) in enumerate(zip(SCENE_ORDER, [sc1, sc2, sc3, sc4, sc5])):
        f = sc.get("focus")
        scenes.append({"n": n + 1, "key": key, "title": titles[key], "layers": layer_of[key], "highlight": sc.get("highlight", []),
                       "t": minute_label(f[0]) if f else None, "t_end": minute_label(f[1]) if f else None, **sc})
    events = []
    if rng:
        events.append({"i": orw - 1, "t": minute_label(orw - 1), "kind": "range_done", "label": f"첫 {orw}분 범위 확정"})
    if states is not None:
        n_steps = len(root["steps"])
        for i, st in step_done:
            events.append({"i": i, "t": minute_label(i), "kind": "signal" if st == n_steps else "breakout", "label": f"{st}단계 충족" + (" → 조건 충족" if st == n_steps else "")})
        for i, stt in enumerate(states):
            for x in stt["events"]:
                if x["type"] in ("무효", "유지 실패"):
                    events.append({"i": i, "t": minute_label(i), "kind": "invalid", "label": x["type"]})
    else:
        for i in sig:
            events.append({"i": i, "t": minute_label(i), "kind": "signal", "label": "조건 충족(신호)"})
    # 지표 패널: 기법이 쓰는 첫 비가격 지표(없으면 상대 거래량)
    ind_leaf = panel_leaf(lv)
    if ind_leaf:
        d = IND[ind_leaf["ind"]]
        ser = e.series(ev.key(ind_leaf))
        indicator = {"label": d.ko, "unit": d.unit, "threshold": ind_leaf.get("value"), "leaf": ind_leaf["id"],
                     "pts": [{"i": i, "v": ser[i]} for i in range(k) if ser[i] is not None]}
    else:
        rv = S("rel_volume_1m")
        indicator = {"label": "동시간 상대 거래량(1분)", "unit": "배", "threshold": None, "leaf": None, "pts": [{"i": i, "v": rv[i]} for i in range(k) if rv[i] is not None]}
    themes = repo.themes_of(symbol, ctx.date, ctx.as_of)
    th_series = []
    if themes:
        tb = e.series(node_key("theme_breadth", themes[0]))
        th_series = [{"i": i, "v": tb[i]} for i in range(k) if tb[i] is not None]
    rv1 = S("rel_volume_1m")
    return head | {"supported": True, "unsupported_reason": None, "scenes": scenes, "events": sorted(events, key=lambda x: x["i"]), "risk": risk,
                   "range": rng, "baseline": baseline, "indicator": indicator,
                   "series": {"vwap": [{"i": i, "v": vwap[i]} for i in range(k) if vwap[i] is not None],
                              "rel_volume_1m": [{"i": i, "v": rv1[i]} for i in range(k) if rv1[i] is not None], "theme_breadth": th_series},
                   "judgement": {"status": j["status"], "progress": j.get("progress"), "remaining": rem, "reason": j.get("reason"),
                                 "conditions": j.get("conditions", []), "same_as": "관찰 화면과 같은 평가 함수(evaluate_at)"},
                   "state_now": j["status"], "state_why": why}


def panel_leaf(lv: list[dict]) -> dict | None:
    """종목 장면 차트의 지표 칸에 그리는 조건: 첫 비가격(원 단위가 아닌) 비교 조건."""
    from .engine.indicators import IND

    return next((lf for lf in lv if IND.get(lf.get("ind")) and IND[lf["ind"]].unit not in ("원",) and lf.get("op") == "CMP"), None)


def describe(lf: dict) -> str:
    from .engine.conditions import describe_leaf

    return describe_leaf(lf)


def describe_node(n: dict) -> str:
    from .engine.conditions import describe_leaf, leaves

    return " 그리고 ".join(describe_leaf(x) for x in leaves(n))
