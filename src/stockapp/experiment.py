"""8차: 종목 지정 가상 실험. 신호 시각과 가상 체결 시각을 분리하고 비용·슬리피지·부분 체결·유동성 가정을 표시한다.

- 신호: 완성 봉 기준(신호 봉 종료 시각). 체결: 지연 봉 수 뒤 봉의 시가 + 슬리피지 틱.
- 부분 체결: 한 봉에서 거래량의 max_participation까지만 체결, 이어지는 봉(최대 fill_bars개)에서 잔량, 남으면 취소.
- 한 봉 안에서 손절가와 목표가를 모두 지나면 순서를 알 수 없으므로 '순서 불명'으로 표시하고 보수적(손절 먼저)·낙관적 결과를 함께 낸다.
- 자료 해상도(1분봉)로 평가할 수 없는 기법(체결 틱·호가 필요)은 실행을 막는다.
- 합성 손익은 기능 확인용이다.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import asdict, dataclass
from typing import Any

from . import lab
from .engine.conditions import analyze
from .engine.evaluate import signals
from .repo import Repo
from .timeutil import day_open_ts, kst, minute_label


@dataclass
class CostModel:
    commission_bps: float = 1.5        # 매수·매도 각각(가정)
    sell_tax_bps: float = 18.0         # 매도 시(가정, 적용일 2026-12 합성)
    slippage_ticks: int = 1
    applied_from: str = "2026-01-01"
    note: str = "가정값. 실제 수수료·세율·호가 단위와 다를 수 있음"


@dataclass
class FillModel:
    latency_bars: int = 1              # 신호 봉 다음 봉 시가에 체결 시도
    max_participation: float = 0.1     # 봉 거래량 대비 최대 체결 비율
    fill_bars: int = 3                 # 잔량 체결을 시도할 봉 수
    exit_full_fill: bool = True        # 청산은 전량 체결 가정(유동성 가정)


def _tick_step(p: float) -> int:
    for lim, step in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return step
    return 1000


def simulate_day(repo: Repo, spec: dict, symbol: str, date: str, *, capital: float, cost: CostModel, fill: FillModel,
                 exit_rule: dict | None = None, signal_list: list[int] | None = None) -> list[dict[str, Any]]:
    b = repo.day(date).get(symbol)
    if b is None:
        return []
    ex = {**{"stop_pct": -2.0, "target_pct": 3.0, "time_exit_min": 60, "eod": True}, **(spec.get("exit") or {}), **(exit_rule or {})}
    sigs = signal_list if signal_list is not None else signals(repo, spec, symbol, date)
    base = day_open_ts(date)
    trades = []
    busy_until = -1
    n = len(b.c)
    for si in sigs:
        if si <= busy_until:
            continue  # 보유 중 신호는 중복 진입하지 않는다
        tr: dict[str, Any] = {"date": date, "symbol": symbol, "signal_i": si, "signal_t": minute_label(si),
                              "signal_kst": kst(base + 60 * (si + 1)), "flags": []}
        j = si + fill.latency_bars
        while j < n and b.o[j] is None:
            j += 1
        if j >= n:
            tr["status"] = "체결 불가(장 마감)"
            trades.append(tr)
            continue
        step = _tick_step(b.o[j])
        px = b.o[j] + cost.slippage_ticks * step
        want = math.floor(capital / px)
        got, cost_in, fills = 0, 0.0, []
        k = j
        while k < min(n, j + fill.fill_bars) and got < want:
            if b.v[k] is None:
                k += 1
                continue
            cap = math.floor(b.v[k] * fill.max_participation)
            q = min(want - got, cap)
            p = (b.o[k] + cost.slippage_ticks * _tick_step(b.o[k]))
            if q > 0:
                got += q
                cost_in += q * p
                fills.append({"t": minute_label(k), "qty": q, "price": p})
            k += 1
        if got == 0:
            tr["status"] = "체결 불가(유동성)"
            trades.append(tr)
            continue
        entry = cost_in / got
        if got < want:
            tr["flags"].append(f"부분 체결 {got}/{want}주(잔량 취소)")
        fill_i = j
        tr.update({"fill_i": fill_i, "fill_t": minute_label(fill_i), "fill_kst": kst(base + 60 * fill_i), "qty": got, "qty_wanted": want,
                    "entry": round(entry, 2), "fills": fills})
        stop = entry * (1 + ex["stop_pct"] / 100)
        target = entry * (1 + ex["target_pct"] / 100)
        exit_i, exit_px, reason, alt = None, None, None, None
        for m in range(fill_i, n):
            if b.h[m] is None:
                continue
            hit_stop, hit_tgt = b.l[m] <= stop, b.h[m] >= target
            if hit_stop and hit_tgt:
                exit_i, reason = m, "손절(순서 불명·보수적)"
                exit_px = min(b.o[m], stop) - cost.slippage_ticks * _tick_step(stop)
                alt = {"reason": "목표(순서 불명·낙관적)", "price": max(b.o[m], target) if b.o[m] > target else target}
                tr["flags"].append("한 봉 안에서 손절·목표 모두 관측 → 순서 불명")
                break
            if hit_stop:
                exit_i, reason = m, "손절"
                exit_px = min(b.o[m], stop) - cost.slippage_ticks * _tick_step(stop)
                break
            if hit_tgt:
                exit_i, reason, exit_px = m, "목표", max(b.o[m], target) if b.o[m] > target else target
                break
            if ex.get("time_exit_min") and m - fill_i + 1 >= ex["time_exit_min"]:
                exit_i, reason, exit_px = m, f"시간 청산({ex['time_exit_min']}분)", b.c[m]
                break
        if exit_i is None:
            last = max(i for i in range(n) if b.c[i] is not None)
            exit_i, reason, exit_px = last, "장 마감 청산", b.c[last]
        busy_until = exit_i

        def pnl(px_out: float) -> dict[str, float]:
            gross = (px_out - entry) * got
            fees = (entry * got + px_out * got) * cost.commission_bps / 1e4 + px_out * got * cost.sell_tax_bps / 1e4
            return {"gross": round(gross, 1), "fees": round(fees, 1), "net": round(gross - fees, 1),
                    "ret_gross_pct": round((px_out / entry - 1) * 100, 3), "ret_net_pct": round((gross - fees) / (entry * got) * 100, 3)}

        tr.update({"exit_i": exit_i, "exit_t": minute_label(exit_i), "exit_price": round(exit_px, 2), "exit_reason": reason,
                   "hold_min": exit_i - fill_i + 1, "status": "체결"} | pnl(exit_px))
        if alt:
            tr["alternative"] = {"exit_reason": alt["reason"], "exit_price": round(alt["price"], 2)} | pnl(alt["price"])
        c_sig = b.c[si]
        later = min(n - 1, si + 30)
        while later > si and b.c[later] is None:
            later -= 1
        tr["after_signal_30m_pct"] = round((b.c[later] / c_sig - 1) * 100, 3) if c_sig and b.c[later] else None
        trades.append(tr)
    return trades


def summarize(trades: list[dict[str, Any]], key: str = "net") -> dict[str, Any]:
    done = [t for t in trades if t.get("status") == "체결"]
    if not done:
        return {"trades": 0, "note": "체결된 거래 없음(표본 부족)"}
    nets = [t[key] for t in done]
    rets = [t["ret_net_pct"] for t in done]
    retg = [t["ret_gross_pct"] for t in done]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    eq, peak, mdd = 0.0, 0.0, 0.0
    for x in nets:
        eq += x
        peak = max(peak, eq)
        mdd = min(mdd, eq - peak)
    streak = mx = 0
    for x in nets:
        streak = streak + 1 if x <= 0 else 0
        mx = max(mx, streak)
    avg_w = sum(wins) / len(wins) if wins else 0
    avg_l = -sum(losses) / len(losses) if losses else 0
    return {"trades": len(done), "win_rate": round(len(wins) / len(done), 3), "avg_net": round(sum(nets) / len(done), 1),
            "total_net": round(sum(nets), 1), "total_gross": round(sum(t["gross"] for t in done), 1),
            "avg_ret_net_pct": round(sum(rets) / len(rets), 3), "avg_ret_gross_pct": round(sum(retg) / len(retg), 3),
            "payoff_ratio": round(avg_w / avg_l, 3) if avg_l else None, "expectancy": round(sum(nets) / len(done), 1),
            "max_drawdown": round(mdd, 1), "max_consecutive_losses": mx,
            "avg_hold_min": round(sum(t["hold_min"] for t in done) / len(done), 1),
            "ambiguous_bars": sum(1 for t in done if "alternative" in t), "partial_fills": sum(1 for t in done if any("부분" in f for f in t["flags"])),
            "small_sample": len(done) < 30}


def run(repo: Repo, *, symbol: str, date_from: str, date_to: str, strategy_id: str, version: int | None = None,
        capital: float = 10_000_000, cost: CostModel | None = None, fill: FillModel | None = None, exit_rule: dict | None = None,
        save: bool = True) -> dict[str, Any]:
    cost, fill = cost or CostModel(), fill or FillModel()
    s = lab.get(repo, strategy_id, version)
    an = s["analysis"] if s["analysis"] else analyze(s["spec"])
    if s["status"] != "valid":
        reason = an["label"]
        if s["status"] == "data_missing":
            reason = "자료 해상도 부족: " + "; ".join(x["reason"] for x in an["data_missing"]) + " → 지원하지 않는 기법(체결 순서·호가를 분봉으로 꾸며내지 않음)"
        return {"status": "차단", "reason": reason, "analysis": an}
    if symbol not in repo.symbols():
        return {"status": "차단", "reason": f"알 수 없는 종목 {symbol}"}
    days = [d for d in repo.days() if date_from <= d <= date_to]
    trades, skipped = [], []
    for d in days:
        if symbol not in repo.listed_on(d):
            skipped.append({"date": d, "reason": "상장 전 또는 폐지 후(당시 존재하지 않음)"})
            continue
        trades += simulate_day(repo, s["spec"], symbol, d, capital=capital, cost=cost, fill=fill, exit_rule=exit_rule)
    summary = summarize(trades)
    params = {"symbol": symbol, "date_from": date_from, "date_to": date_to, "strategy_id": strategy_id, "version": s["version"],
              "spec_hash": s["spec_hash"], "capital": capital, "cost": asdict(cost), "fill": asdict(fill), "exit_rule": exit_rule,
              "data_version": repo.data_version, "data_level": "1분봉(합성)"}
    result = {"status": "완료", "origin": "synthetic", "params": params, "trades": trades, "skipped_days": skipped, "summary": summary,
              "assumptions": ["신호 시각 = 신호 봉 완성 시각, 체결 시각 = 지연 봉 시가(서로 다름)",
                              f"매수 슬리피지 {cost.slippage_ticks}틱, 수수료 {cost.commission_bps}bp(양방향), 매도세 {cost.sell_tax_bps}bp(가정, 적용일 {cost.applied_from})",
                              f"봉 거래량의 {fill.max_participation:.0%}까지만 체결, {fill.fill_bars}개 봉 안에 못 채우면 잔량 취소",
                              "청산은 전량 체결 가정" if fill.exit_full_fill else "청산도 유동성 제한",
                              "한 봉에서 손절·목표 모두 관측 시 순서 불명: 보수적(손절) 결과를 기본, 낙관적 결과 병기",
                              "1분봉 자료: 체결 틱·호가 순서를 만들어 내지 않음", "합성 손익은 기능 확인용"]}
    h = hashlib.sha256(json.dumps({"params": params, "trades": trades}, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
    result["result_hash"] = h
    if save:
        result["exp_id"] = repo.db.insert_id("INSERT INTO experiments (created_at, params, result, result_hash) VALUES (?,?,?,?)",
                                             (int(time.time()), json.dumps(params, ensure_ascii=False), json.dumps(result, ensure_ascii=False, default=str), h),
                                             "exp_id")
    return result
