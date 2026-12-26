"""3차: 종목 찾기. 유형 필터(사용자 조정), 거래대금·상대거래량·상대강도 기반 후보, 편입·탈락·재진입 이력.

- 상승률 1위, 거래대금 1위, 먼저 움직인 종목을 구분해 각각 선정 이유를 보여준다.
- ETF·우선주·스팩은 별도 표시하고 기본 제외, 미분류는 '미분류'로 표시하고 기본 제외(사용자가 포함 가능).
- 후보 판정은 5분 간격 시점마다 그 시점까지의 자료만으로 하고, 입력·시각·이유를 함께 남긴다(재현 가능).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .engine.evaluate import engine_for
from .engine.indicators import node_key
from .repo import Ctx, Repo, theme_label
from .timeutil import day_open_ts, kst, minute_label

KIND_KO = {"stock": "보통주", "etf": "ETF", "preferred": "우선주", "spac": "스팩", "unclassified": "미분류"}


@dataclass
class Filters:
    kinds: list[str] = field(default_factory=lambda: ["stock"])
    min_value_rank: int = 15          # 누적 거래대금 순위 이내
    min_rel_volume: float = 2.0       # 최근 15분 상대 거래량(같은 시각 5일 평균 대비)
    min_rel_strength: float = 1.0     # 시장 대비 %p
    exclude_halted: bool = True
    step_min: int = 5
    version: str = "discovery-v1"

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:12]


def _idle_inputs(i: int) -> dict[str, Any]:
    """그날 분봉이 없는 종목: 이용 가능한 분이 없으므로 모든 입력이 없음(엔진 계산 없이 같은 결과)."""
    return {"value_rank": None, "value_cum": None, "rel_volume_15m": None, "rel_volume_cum": None, "rel_strength": None,
            "change_pct": None, "close": None, "data_until": None, "stale": -1 < i}


def _inputs(repo: Repo, ctx: Ctx, i: int, s: str, active: Any = None) -> dict[str, Any]:
    if active is not None and s not in active:
        return _idle_inputs(i)
    e = engine_for(repo, ctx.date)
    ii = min(i, repo.cutoff(ctx, s) - 1) if i >= 0 else -1
    g = lambda ind: e.value(node_key(ind, s), ii) if ii >= 0 else None  # noqa: E731
    return {"value_rank": g("value_rank"), "value_cum": g("value_cum"), "rel_volume_15m": g("rel_volume_15m"), "rel_volume_cum": g("rel_volume_cum"),
            "rel_strength": g("rel_strength"), "change_pct": g("change_pct"), "close": g("close"),
            "data_until": minute_label(ii) if ii >= 0 else None, "stale": ii < i}


def judge(inp: dict[str, Any], f: Filters) -> tuple[bool | None, list[str]]:
    reasons = []
    vals = [inp["value_rank"], inp["rel_volume_15m"], inp["rel_strength"]]
    if inp["rel_volume_15m"] is None:
        return None, ["상대 거래량 비교 표본 부족(최근 5거래일 미만) → 판단 보류"]
    if None in vals:
        return None, ["필수값 누락 → 판단 보류"]
    ok = True
    for cond, txt_ok, txt_no in (
        (inp["value_rank"] <= f.min_value_rank, f"거래대금 {inp['value_rank']}위(기준 {f.min_value_rank}위 이내)", f"거래대금 {inp['value_rank']}위로 기준 밖"),
        (inp["rel_volume_15m"] >= f.min_rel_volume, f"최근 15분 거래량이 같은 시각 평소의 {inp['rel_volume_15m']:.2f}배(기준 {f.min_rel_volume}배)",
         f"최근 15분 상대 거래량 {inp['rel_volume_15m']:.2f}배로 기준 미달"),
        (inp["rel_strength"] >= f.min_rel_strength, f"시장보다 {inp['rel_strength']:+.2f}%p 강함(기준 {f.min_rel_strength}%p)",
         f"시장 대비 {inp['rel_strength']:+.2f}%p로 기준 미달")):
        reasons.append(txt_ok if cond else txt_no)
        ok = ok and cond
    return ok, reasons


def candidates_at(repo: Repo, ctx: Ctx, i: int, f: Filters) -> dict[str, Any]:
    syms = repo.symbols()
    listed = repo.listed_on(ctx.date)
    active = repo.day(ctx.date)
    tnames = {t: theme_label(n) for t, n in repo.themes().items()}
    rows, excluded = [], []
    for s in listed:
        info = syms[s]
        if info["kind"] not in f.kinds:
            excluded.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]],
                             "reason": "미분류 종목(유형 확인 전 기본 제외)" if info["kind"] == "unclassified" else f"{KIND_KO[info['kind']]}(필터에서 제외)"})
            continue
        inp = _inputs(repo, ctx, i, s, active)
        if f.exclude_halted and inp["stale"] and i >= 0:
            excluded.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]], "reason": f"최근 체결 없음({inp['data_until']}까지)"})
            continue
        ok, reasons = judge(inp, f)
        rows.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]], "candidate": ok, "reasons": reasons, "inputs": inp,
                     "themes": [tnames[t] for t in repo.themes_of(s, ctx.date, ctx.as_of)]})
    return {"t": minute_label(i) if i >= 0 else None, "rows": rows, "excluded": excluded}


def discover(repo: Repo, ctx: Ctx, f: Filters | None = None) -> dict[str, Any]:
    f = f or Filters()
    i = repo.market_cutoff(ctx) - 1
    cur = candidates_at(repo, ctx, i, f)
    hist = history(repo, ctx, f)
    cand = [r for r in cur["rows"] if r["candidate"]]
    cand.sort(key=lambda r: (r["inputs"]["value_rank"] or 999))
    known = [r for r in cur["rows"] if r["inputs"]["change_pct"] is not None]
    top_gain = max(known, key=lambda r: (r["inputs"]["change_pct"], r["symbol"]), default=None)
    top_value = min(known, key=lambda r: (r["inputs"]["value_rank"] or 999, r["symbol"]), default=None)
    first = first_movers(repo, ctx, f, i)
    status = {r["symbol"]: hist["last_action"].get(r["symbol"]) for r in cand}
    return {
        "filters": asdict(f), "filter_hash": f.hash(), "as_of_kst": kst(ctx.as_of), "data_until": minute_label(i) if i >= 0 else None,
        "candidates": [r | {"history_status": status.get(r["symbol"])} for r in cand],
        "not_selected": [r for r in cur["rows"] if not r["candidate"]],
        "excluded": cur["excluded"],
        "highlights": {
            "top_gain": top_gain and {"symbol": top_gain["symbol"], "name": top_gain["name"], "change_pct": top_gain["inputs"]["change_pct"],
                                      "why": "전일 대비 상승률이 가장 높음(거래 동반 여부는 별도)"},
            "top_value": top_value and {"symbol": top_value["symbol"], "name": top_value["name"], "value_cum": top_value["inputs"]["value_cum"],
                                        "why": "누적 거래대금이 가장 많음(상승 여부와 별개)"},
            "first_movers": first,
        },
        "history": hist["events"],
        "quick": quick_filters(repo, ctx, cur["rows"], i),
    }


ES_MIN, ES_LOOKBACK = 120.0, 5  # 빠른 필터 '체결강도 증가': 기준값·비교 간격(분)

QUICK_FILTERS = {
    "value_surge": {"label": "거래대금 급증", "formula": "최근 15분 상대 거래량 ≥ 3배 이면서 거래대금 순위 10위 이내"},
    "theme_spread": {"label": "상승 확산 테마", "formula": "속한 테마의 움직임 유형이 '상승 확산'(여러 종목 동반 상승)"},
    "theme_leader": {"label": "테마 대장주", "formula": "확산·주도 상태 테마에서 최근 10분 거래대금 1위(대장주)"},
    "laggard": {"label": "후발 상승", "formula": "확산·주도 테마 소속, 등락률이 테마 평균보다 낮고 최근 5분 +0.5% 이상"},
    "slow_volume": {"label": "완만한 거래량 증가", "formula": "최근 5분 거래량 ÷ 직전 5분 1.2~2배 이면서 누적 상대 거래량 ≥ 1.2배"},
    "exec_strength": {"label": "체결강도 증가", "formula": "체결 틱(매수·매도 구분) 필요", "available": False,
                      "reason": "1분봉 자료로는 계산할 수 없어 비활성(분봉으로 꾸며내지 않음)"},
}


def quick_filters(repo: Repo, ctx: Ctx, rows: list[dict[str, Any]], i: int) -> dict[str, Any]:
    """빠른 필터: 실제로 계산 가능한 유형만 활성화하고, 각 유형의 계산식과 해당 종목을 돌려준다."""
    from .market import market_snapshot

    out = {k: dict(v, available=v.get("available", True), symbols=[]) for k, v in QUICK_FILTERS.items()}
    if i < 0:
        for v in out.values():
            v["available"], v["reason"] = False, v.get("reason") or "기준 시각에 자료 없음"
        return out
    e = engine_for(repo, ctx.date)
    themes = {t["theme_id"]: t for t in market_snapshot(repo, ctx, "full")["themes"]}
    xs = out["exec_strength"]
    use_es = repo.data_level == "trade" and bool(repo.trade_side(ctx.date))
    if use_es:
        xs.update(available=True, reason=None, formula=f"체결강도(실시간 체결, 당일 누적 매수÷매도 체결량×100) ≥ {ES_MIN:g}% 이면서 "
                                                      f"{ES_LOOKBACK}분 전보다 높음 · 실시간 구독 종목만")
    elif repo.data_level == "trade":
        xs["reason"] = "이 날짜에는 실시간 체결 구분(매수·매도) 자료가 없음"
    for r in rows:
        s, inp = r["symbol"], r["inputs"]
        ii = min(i, repo.cutoff(ctx, s) - 1)
        if ii < 0:
            continue
        rv15, rank = inp["rel_volume_15m"], inp["value_rank"]
        if rv15 is not None and rank is not None and rv15 >= 3 and rank <= 10:
            out["value_surge"]["symbols"].append(s)
        tids = repo.themes_of(s, ctx.date, ctx.as_of)
        ch5 = e.value(node_key("change_5m", s), ii)
        for t in tids:
            th = themes.get(t)
            if not th:
                continue
            if th["movement"]["kind"] == "상승 확산" and s not in out["theme_spread"]["symbols"]:
                out["theme_spread"]["symbols"].append(s)
            if th["state"] in ("확산", "주도"):
                if th["leader"] == s and s not in out["theme_leader"]["symbols"]:
                    out["theme_leader"]["symbols"].append(s)
                if (inp["change_pct"] is not None and th["avg_change_pct"] is not None and inp["change_pct"] < th["avg_change_pct"]
                        and ch5 is not None and ch5 >= 0.5 and s not in out["laggard"]["symbols"]):
                    out["laggard"]["symbols"].append(s)
        if use_es:
            es, es0 = e.value(node_key("exec_strength", s), ii), e.value(node_key("exec_strength", s), ii - ES_LOOKBACK)
            if es is not None and es0 is not None and es >= ES_MIN and es > es0:
                xs["symbols"].append(s)
        vt, rvc = e.value(node_key("vol_trend", s), ii), inp["rel_volume_cum"]
        if vt is not None and rvc is not None and 1.2 <= vt <= 2 and rvc >= 1.2:
            out["slow_volume"]["symbols"].append(s)
    return out


def symbol_story(repo: Repo, ctx: Ctx, symbol: str, f: Filters | None = None) -> dict[str, Any]:
    """종목의 발견 이야기: 최초 발견 시각·그때의 근거(그 시각 자료로 남긴 값), 현재 변화, 탈락 조건.
    현재 수치로 과거 선정 근거를 다시 만들지 않는다. 발견 이력이 없으면 '직접 선택'."""
    f = f or Filters()
    i = repo.market_cutoff(ctx) - 1
    ev = [e for e in history(repo, ctx, f)["events"] if e["symbol"] == symbol]
    first = next((e for e in ev if e["action"] == "편입"), None)
    cur = None
    if i >= 0:
        cur = next((r for r in candidates_at(repo, ctx, i, f)["rows"] if r["symbol"] == symbol), None)
    inp = cur["inputs"] if cur else None
    drop = []
    if inp and None not in (inp["value_rank"], inp["rel_volume_15m"], inp["rel_strength"]):
        drop = [
            # cond = 후보에서 빠지는 조건(후보일 때), need = 후보가 되는 조건(후보가 아닐 때). 화면이 상태에 맞는 문장을 고른다
            {"cond": f"거래대금 순위가 {f.min_value_rank}위 밖으로 밀리면", "need": f"거래대금 순위 {f.min_value_rank}위 이내", "now": f"지금 {inp['value_rank']}위",
             "ok": inp["value_rank"] <= f.min_value_rank},
            {"cond": f"최근 15분 상대 거래량이 {f.min_rel_volume:g}배 아래로 내려가면", "need": f"최근 15분 상대 거래량 {f.min_rel_volume:g}배 이상",
             "now": f"지금 {inp['rel_volume_15m']:.2f}배", "ok": inp["rel_volume_15m"] >= f.min_rel_volume},
            {"cond": f"시장 대비 강도가 {f.min_rel_strength:+g}%p 아래로 내려가면", "need": f"시장 대비 강도 {f.min_rel_strength:+g}%p 이상",
             "now": f"지금 {inp['rel_strength']:+.2f}%p", "ok": inp["rel_strength"] >= f.min_rel_strength},
        ]
    status = ev[-1]["action"] if ev else None
    return {
        "origin": "발굴" if first else "직접 선택",
        "origin_note": None if first else "기준 시각까지 이 종목을 후보로 뽑은 기록이 없습니다(직접 고른 종목).",
        "first_found": first and {"t": first["t"], "reasons": first["reasons"], "inputs": first["inputs"],
                                  "note": "발견 당시 자료로 남긴 근거(현재 값으로 다시 만들지 않음)"},
        "events": ev, "status": status, "status_t": ev[-1]["t"] if ev else None,
        "now": cur and {"candidate": cur["candidate"], "reasons": cur["reasons"], "inputs": inp, "t": minute_label(i)},
        "drop_conditions": drop, "filters": asdict(f),
    }


def first_movers(repo: Repo, ctx: Ctx, f: Filters, i: int, pct: float = 3.0, rv: float = 2.0) -> list[dict[str, Any]]:
    """테마별로 '먼저 움직인 종목': 상승률 3% 이상·상대 거래량 2배 이상을 가장 먼저 동시에 만족한 종목."""
    e = engine_for(repo, ctx.date)
    active = repo.day(ctx.date)
    out = []
    for t, name in ((t, theme_label(n)) for t, n in repo.themes().items()):
        best = None
        for s in repo.members(t, ctx.date, ctx.as_of):
            if s not in active:
                continue  # 분봉 없는 종목은 이용 가능한 분이 없음
            ch = e.series(node_key("change_pct", s))
            r = e.series(node_key("rel_volume_cum", s))
            lim = min(i, repo.cutoff(ctx, s) - 1)
            for j in range(0, lim + 1):
                if ch[j] is not None and r[j] is not None and ch[j] >= pct and r[j] >= rv:
                    if best is None or j < best[1]:
                        best = (s, j)
                    break
        if best:
            out.append({"theme": name, "symbol": best[0], "name": repo.symbols()[best[0]]["name"], "at": minute_label(best[1]),
                        "why": f"테마에서 처음으로 +{pct:g}% 이상·거래량 {rv:g}배 이상 동시 충족"})
    return sorted(out, key=lambda x: x["at"])


def history(repo: Repo, ctx: Ctx, f: Filters) -> dict[str, Any]:
    """편입·탈락·재진입 이력. 각 판정 시점까지의 자료만 사용한다."""
    i = repo.market_cutoff(ctx) - 1
    key = ("disc_hist", repo.calc_key(ctx, i), f.hash())
    cache = repo.__dict__.setdefault("_disc_cache", {})
    if key in cache:
        return cache[key]
    prev: dict[str, bool] = {}
    ever: set[str] = set()
    events, last = [], {}
    for j in range(f.step_min - 1, i + 1, f.step_min):
        snap = candidates_at(repo, ctx, j, f)
        for r in snap["rows"]:
            s = r["symbol"]
            now = bool(r["candidate"])
            was = prev.get(s, False)
            if now and not was:
                act = "재진입" if s in ever else "편입"
                ever.add(s)
            elif was and not now:
                act = "탈락"
            else:
                act = None
            if act:
                events.append({"t": minute_label(j), "symbol": s, "name": r["name"], "action": act, "reasons": r["reasons"], "inputs": r["inputs"]})
                last[s] = act
            prev[s] = now
    res = {"events": events, "last_action": last}
    if len(cache) > 300:
        cache.clear()
    cache[key] = res
    return res


def save_snapshot(repo: Repo, ctx: Ctx, f: Filters) -> dict[str, Any]:
    """후보 결정을 입력·시각·이유와 함께 저장. 같은 (날짜, 기준 시각, 필터, 데이터 버전)은 한 번만."""
    d = discover(repo, ctx, f)
    payload = json.dumps({"candidates": [{k: r[k] for k in ("symbol", "candidate", "reasons", "inputs")} for r in d["candidates"]],
                          "not_selected": [{k: r[k] for k in ("symbol", "reasons", "inputs")} for r in d["not_selected"]]},
                         sort_keys=True, ensure_ascii=False)
    h = hashlib.sha256(payload.encode()).hexdigest()[:16]
    ex = repo.db.one("SELECT snap_id, payload_hash FROM candidate_snapshots WHERE date=? AND as_of=? AND filter_hash=? AND data_version=?",
                     (ctx.date, ctx.as_of, f.hash(), repo.data_version))
    if ex:
        return {"snap_id": ex["snap_id"], "payload_hash": ex["payload_hash"], "reproduced": ex["payload_hash"] == h, "new": False}
    sid = repo.db.insert_id("INSERT INTO candidate_snapshots (date, as_of, filter_hash, data_version, payload, payload_hash, created_at) VALUES (?,?,?,?,?,?,?)",
                            (ctx.date, ctx.as_of, f.hash(), repo.data_version, payload, h, int(time.time())), "snap_id")
    return {"snap_id": sid, "payload_hash": h, "reproduced": True, "new": True}


def replay_snapshot(repo: Repo, snap_id: int) -> dict[str, Any]:
    row = repo.db.one("SELECT * FROM candidate_snapshots WHERE snap_id=?", (snap_id,))
    if not row:
        raise KeyError(snap_id)
    return {"stored_hash": row["payload_hash"], "date": row["date"], "as_of_kst": kst(row["as_of"]), "payload": json.loads(row["payload"])}
