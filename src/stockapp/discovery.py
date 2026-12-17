"""3차: 종목 발굴. 유형 필터(사용자 조정), 거래대금·상대거래량·상대강도 기반 후보, 편입·탈락·재진입 이력.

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
from .repo import Ctx, Repo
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


def _inputs(repo: Repo, ctx: Ctx, i: int, s: str) -> dict[str, Any]:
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
    rows, excluded = [], []
    for s in listed:
        info = syms[s]
        if info["kind"] not in f.kinds:
            excluded.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]],
                             "reason": "미분류 종목(유형 확인 전 기본 제외)" if info["kind"] == "unclassified" else f"{KIND_KO[info['kind']]}(필터에서 제외)"})
            continue
        inp = _inputs(repo, ctx, i, s)
        if f.exclude_halted and inp["stale"] and i >= 0:
            excluded.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]], "reason": f"최근 체결 없음({inp['data_until']}까지)"})
            continue
        ok, reasons = judge(inp, f)
        rows.append({"symbol": s, "name": info["name"], "kind": KIND_KO[info["kind"]], "candidate": ok, "reasons": reasons, "inputs": inp,
                     "themes": [repo.themes()[t] for t in repo.themes_of(s, ctx.date, ctx.as_of)]})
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
    }


def first_movers(repo: Repo, ctx: Ctx, f: Filters, i: int, pct: float = 3.0, rv: float = 2.0) -> list[dict[str, Any]]:
    """테마별로 '먼저 움직인 종목': 상승률 3% 이상·상대 거래량 2배 이상을 가장 먼저 동시에 만족한 종목."""
    e = engine_for(repo, ctx.date)
    out = []
    for t, name in repo.themes().items():
        best = None
        for s in repo.members(t, ctx.date, ctx.as_of):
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
    key = ("disc_hist", ctx.key(), f.hash())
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
