"""6차: 이야기형 차트. 하나의 공통 시간축에서 가격·거래량·거래대금·지표·범위·기준선·테마·사건·신호·위험 레이어를 켜고 끈다.

- 장면 문장과 차트는 같은 계산 결과(엔진)를 참조한다. 조건(범위 분, 유지 분, 거래 배수)을 바꾸면 다시 계산된다.
- 커서(기준 시각) 이후의 봉·사건은 응답에 넣지 않는다(미래 정보 차단). 같은 커서는 항상 같은 값을 낸다.
"""

from __future__ import annotations

import copy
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
    an = analyze(spec, symbol)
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
    S = lambda ind, p=None: e.series(node_key(ind, symbol, p))  # noqa: E731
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
    fmt = lambda x: f"{int(x):,}원" if x is not None else "알 수 없음"  # noqa: E731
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
