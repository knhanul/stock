"""10차: 전략 일괄 검증. 당시 후보군(편입 후 탈락한 종목 포함)에서 발굴 단계부터 반복하고, 개발·검증 기간을 나눠 비교한다.

- 후보 구간: 그날 5분 간격 발굴 판정에서 후보였던 시간 동안 나온 신호만 쓴다(그 시각까지의 자료로 판정).
- '나중에 오른 종목만 고른 실험'은 사후 선택 편향 비교로만 따로 보여준다.
- 결과 해시로 같은 설정 재실행 일치, 미래 자료 변경이 과거 판단에 영향이 없는지 시험한다.
- 합성 손익은 기능 확인용이다.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict
from typing import Any

from . import lab
from .discovery import Filters, candidates_at
from .engine.evaluate import engine_for, signals
from .engine.indicators import node_key
from .experiment import CALC_VERSION, CostModel, FillModel, simulate_day, summarize
from .repo import Ctx, Repo
from .timeutil import MINUTES, day_open_ts, minute_label


def candidate_windows(repo: Repo, date: str, f: Filters) -> dict[str, list[tuple[int, int]]]:
    """종목별 후보 구간[(시작 분, 끝 분)]. 판정 시점 j의 자료만 사용."""
    end = day_open_ts(date) + MINUTES * 60 + 60
    ctx = Ctx(date, end, mode="replay")
    wins: dict[str, list[tuple[int, int]]] = {}
    open_: dict[str, int] = {}
    for j in range(f.step_min - 1, MINUTES, f.step_min):
        snap = candidates_at(repo, ctx, j, f)
        now = {r["symbol"] for r in snap["rows"] if r["candidate"]}
        for s in now - set(open_):
            open_[s] = j
        for s in set(open_) - now:
            wins.setdefault(s, []).append((open_.pop(s), j))
    for s, st in open_.items():
        wins.setdefault(s, []).append((st, MINUTES - 1))
    return wins


def _env(repo: Repo, date: str) -> str:
    v = engine_for(repo, date).series(node_key("market_change_pct", "MARKET"))
    last = next((x for x in reversed(v) if x is not None), None)
    return "상승장(지수 +)" if last is not None and last > 0 else "하락장(지수 −)"


def _bucket(i: int) -> str:
    return "09:00~10:00" if i < 60 else ("10:00~12:00" if i < 180 else "12:00~15:30")


def symbol_day_trades(repo: Repo, spec: dict, symbol: str, date: str, sigs: list[int], *, capital: float, cost: CostModel,
                      fill: FillModel) -> list[dict[str, Any]]:
    """일괄 검증의 종목·하루 거래. 단일 실험과 같은 simulate_day(시간순 체결·보유·청산)를 그대로 쓴다."""
    return simulate_day(repo, spec, symbol, date, capital=capital, cost=cost, fill=fill, signal_list=sigs)


def run(repo: Repo, *, strategy_id: str, version: int | None = None, date_from: str, date_to: str, split_date: str,
        universe: str = "candidates", filters: Filters | None = None, capital: float = 10_000_000,
        cost: CostModel | None = None, fill: FillModel | None = None, save: bool = True, biased_top_n: int = 5) -> dict[str, Any]:
    f = filters or Filters()
    cost, fill = cost or CostModel(), fill or FillModel()
    s = lab.get(repo, strategy_id, version)
    if s["status"] != "valid":
        return {"status": "차단", "reason": s["analysis"]["label"], "analysis": s["analysis"]}
    days = [d for d in repo.all_days() if date_from <= d <= date_to]
    trades: list[dict] = []
    cand_log = []
    biased: list[dict] = []
    for d in days:
        wins = candidate_windows(repo, d, f) if universe == "candidates" else {x: [(0, MINUTES - 1)] for x in engine_for(repo, d).stock_universe()}
        n_dropped = sum(1 for w in wins.values() if any(b < MINUTES - 1 for _, b in w))
        cand_log.append({"date": d, "candidates": len(wins), "dropped_during_day": n_dropped,
                         "note": "상대 거래량 비교 표본(5거래일) 부족으로 후보 판정 보류" if not repo.prev_days(d, 5) or len(repo.prev_days(d, 5)) < 5 else ""})
        env = _env(repo, d)
        for sym, ws in sorted(wins.items()):
            sigs = [i for i in signals(repo, s["spec"], sym, d) if any(a <= i <= b for a, b in ws)]
            for t in symbol_day_trades(repo, s["spec"], sym, d, sigs, capital=capital, cost=cost, fill=fill):
                t["env"] = env
                t["bucket"] = _bucket(t["signal_i"])
                th = repo.themes_of(sym, d, day_open_ts(d))
                t["theme"] = repo.themes()[th[0]] if th else "테마 없음"
                t["period"] = "개발" if d < split_date else "검증"
                trades.append(t)
        # 사후 선택 편향 비교: 그날 종가 상승률 상위 종목(장 마감 후에야 알 수 있음)
        e = engine_for(repo, d)
        last = {x: next((v for v in reversed(e.series(node_key("change_pct", x))) if v is not None), None) for x in e.stock_universe()}
        top = sorted((x for x in last if last[x] is not None), key=lambda x: -last[x])[:biased_top_n]
        for sym in top:
            for t in simulate_day(repo, s["spec"], sym, d, capital=capital, cost=cost, fill=fill):
                biased.append(t)

    def group(key: str, rows: list[dict]) -> dict[str, Any]:
        out: dict[str, list] = {}
        for t in rows:
            out.setdefault(t[key], []).append(t)
        return {k: summarize(v) for k, v in sorted(out.items())}

    dev = [t for t in trades if t["period"] == "개발"]
    val = [t for t in trades if t["period"] == "검증"]

    def gross_view(rows):
        sm = summarize(rows, "gross")
        return {"before_cost": {k: sm.get(k) for k in ("trades", "win_rate", "total_net", "avg_ret_gross_pct")} | {"note": "total_net 자리에 비용 전 손익"}}

    params = {"strategy_id": strategy_id, "version": s["version"], "spec_hash": s["spec_hash"], "calc_version": CALC_VERSION,
              "date_from": date_from, "date_to": date_to,
              "split_date": split_date, "universe": universe, "filters": asdict(f), "capital": capital, "cost": asdict(cost), "fill": asdict(fill),
              "data_version": repo.data_version}
    res = {
        "status": "완료", "origin": "synthetic", "params": params,
        "periods": {"개발": summarize(dev) | gross_view(dev), "검증": summarize(val) | gross_view(val)},
        "by_env": group("env", trades), "by_time": group("bucket", trades), "by_theme": group("theme", trades),
        "candidates_per_day": cand_log,
        "biased_comparison": {"label": "사후 선택 편향(그날 많이 오른 종목만 고른 결과) — 비교용, 실제 검증 결과 아님", "summary": summarize(biased)},
        "trades": trades,
        "warnings": ["합성 손익은 기능 확인용(수익성 판단 근거 아님)", "표본이 적으면(30건 미만) 결론을 내리지 않는다"],
    }
    from .experiment import allocation_rule, report

    res["report"] = report(trades, capital=capital, allocation=allocation_rule(trades, multi_symbol=True))
    res["period_reports"] = {p: report([t for t in trades if t["period"] == p], capital=capital, allocation=allocation_rule([], multi_symbol=True))
                             for p in ("개발", "검증")}
    res["cases"] = _cases(trades)
    res["result_hash"] = hashlib.sha256(json.dumps({"params": params, "trades": trades}, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
    if save:
        res["run_id"] = repo.db.insert_id("INSERT INTO batch_runs (created_at, params, result, result_hash) VALUES (?,?,?,?)",
                                          (int(time.time()), json.dumps(params, ensure_ascii=False), json.dumps(res, ensure_ascii=False, default=str),
                                           res["result_hash"]), "run_id")
    return res


def _cases(trades: list[dict[str, Any]], n: int = 3) -> dict[str, Any]:
    """대표 사례: 순손익 상·하위, 미체결·부분 체결. 차트·재생으로 바로 이동할 수 있도록 key를 함께 둔다."""
    done = sorted((t for t in trades if t.get("status") == "체결"), key=lambda t: t["net"])
    pick = lambda rows: [{k: t.get(k) for k in ("key", "date", "symbol", "signal_t", "fill_t", "exit_t", "exit_reason", "net", "ret_net_pct", "status", "period")} for t in rows]  # noqa: E731
    return {"best": pick(done[::-1][:n]), "worst": pick(done[:n]),
            "unfilled": pick([t for t in trades if t.get("status") != "체결"][:n]),
            "partial": pick([t for t in done if t.get("qty_cancelled")][:n])}


def compare_runs(a: dict[str, Any], b: dict[str, Any], spec_a: dict | None = None, spec_b: dict | None = None) -> dict[str, Any]:
    """두 일괄 검증 결과 비교. 기준(기간·분리일·대상·비용·체결 가정·자료 버전)이 다르면 그 차이를 먼저 보여 준다."""
    from .lab import spec_diff

    pa, pb = a["params"], b["params"]
    keys = ["date_from", "date_to", "split_date", "universe", "filters", "capital", "cost", "fill", "data_version", "calc_version"]
    basis = [{"what": k, "a": pa.get(k), "b": pb.get(k)} for k in keys if pa.get(k) != pb.get(k)]
    side = lambda r: {"strategy_id": r["params"]["strategy_id"], "version": r["params"]["version"], "run_id": r.get("run_id"),  # noqa: E731
                      "periods": {p: r["period_reports"][p] if "period_reports" in r else None for p in ("개발", "검증")}}
    return {"a": side(a), "b": side(b), "same_basis": not basis, "basis_diff": basis,
            "basis_note": "같은 기준(기간·분리일·대상·비용·체결 가정·자료)으로 비교합니다" if not basis else "기준이 달라 직접 비교하면 안 됩니다. 아래 차이를 먼저 확인하세요",
            "condition_diff": spec_diff(spec_a, spec_b) if spec_a is not None and spec_b is not None else None}


def trades_until(res: dict[str, Any], date: str) -> list[dict[str, Any]]:
    return [t for t in res["trades"] if t["date"] <= date]
