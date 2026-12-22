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
from .engine.evaluate import engine_for, missing_source, signals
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


CALC_VERSION = "exp-2"
CALC_HISTORY = {
    "exp-1": "여러 봉의 매수 체결을 먼저 합산한 뒤 첫 체결 봉부터 청산을 검사(순서 오류). 신호 봉 다음 봉 시가 체결(자료 도착 전 체결 가능).",
    "exp-2": "봉 순서대로 체결·보유·청산 갱신, 청산 시 미체결 잔량 취소, 시점별 보유량·평균단가로 손익. 체결은 신호 자료 이용 가능 시각 이후 첫 봉 시가.",
}


def calc_status(params: dict[str, Any] | None) -> dict[str, Any]:
    """저장된 결과의 계산 규칙 버전과 재계산 필요 여부. 원본은 바꾸지 않는다."""
    v = (params or {}).get("calc_version") or "exp-1"
    return {"calc_version": v, "current": CALC_VERSION, "recalc_needed": v != CALC_VERSION,
            "rule": CALC_HISTORY.get(v, "알 수 없음"),
            "note": "" if v == CALC_VERSION else f"이전 계산 규칙({v})으로 만든 결과입니다. 원본은 그대로 보존하며, 같은 설정으로 다시 실행하면 현재 규칙({CALC_VERSION})으로 새 기록을 만듭니다."}


def _hms(ts: int | None) -> str | None:
    return kst(ts)[11:] if ts is not None else None


def simulate_day(repo: Repo, spec: dict, symbol: str, date: str, *, capital: float, cost: CostModel, fill: FillModel,
                 exit_rule: dict | None = None, signal_list: list[int] | None = None) -> list[dict[str, Any]]:
    """하루 가상 거래를 봉 순서대로 계산한다(단일 실험·일괄 검증 공용).

    시각 구분: 봉 시작(bar_start) · 봉 마감(bar_end) · 자료 최초 이용 가능(data_available, 분봉 avail) ·
    신호 확정(signal_confirmed = 자료 이용 가능 시각, 완성 봉으로 판정) · 가상 체결(fill = 체결 봉 시작 시각의 시가).
    체결 봉은 '신호 봉 + latency_bars 이후이면서 봉 시작 시각 ≥ 신호 확정 시각'인 첫 봉이다.
    1분봉보다 세밀한 자료가 없으므로, 확정 시각이 봉 중간이면 그 다음 봉 시가를 '다음 사용 가능한 체결 시점'으로 가정한다.

    매 봉: (1) 미체결 매수 잔량을 시가에 체결(참여 상한까지) → (2) 그 시점 보유량·평균단가로 손절·목표 검사 → (3) 시간·장 마감 청산.
    청산하면 남은 매수 잔량은 취소한다. 같은 봉에서 손절·목표가 모두 관측되면 순서 불명(보수적: 손절, 낙관적 대안 병기).
    """
    b = repo.day(date).get(symbol)
    if b is None:
        return []
    ex = {**{"stop_pct": -2.0, "target_pct": 3.0, "time_exit_min": 60, "eod": True}, **(spec.get("exit") or {}), **(exit_rule or {})}
    sigs = signal_list if signal_list is not None else signals(repo, spec, symbol, date)
    base = day_open_ts(date)
    trades: list[dict[str, Any]] = []
    busy_until = -1
    n = len(b.c)
    last_bar = max((i for i in range(n) if b.c[i] is not None), default=-1)
    for si in sigs:
        if si <= busy_until:
            continue  # 보유 중 신호는 중복 진입하지 않는다
        bar_start, bar_end = base + 60 * si, base + 60 * (si + 1)
        avail = b.avail[si] if b.avail[si] is not None else bar_end + repo.bar_latency_s
        tr: dict[str, Any] = {"date": date, "symbol": symbol, "signal_i": si, "signal_t": minute_label(si),
                              "signal_kst": kst(avail), "flags": [], "calc_version": CALC_VERSION,
                              "times": {"bar_start": _hms(bar_start), "bar_end": _hms(bar_end), "data_available": _hms(avail),
                                        "signal_confirmed": _hms(avail)}}
        j = si + max(1, fill.latency_bars)
        while j < n and (b.o[j] is None or base + 60 * j < avail):
            j += 1
        if j >= n:
            tr["status"] = "체결 불가(장 마감)"
            tr["assumption"] = "신호 확정 뒤 체결할 수 있는 봉이 남지 않음"
            trades.append(tr)
            continue
        fill_ts = base + 60 * j
        tr["times"]["fill"] = _hms(fill_ts)
        tr["fill_rule"] = (f"신호 자료 이용 가능 {_hms(avail)} → 그 이후 첫 봉 시작 {_hms(fill_ts)} 시가에 체결 시도"
                           + (" (1분봉보다 세밀한 자료가 없어 다음 봉 시가를 가정)" if fill_ts - avail < 60 and avail % 60 else ""))
        px0 = b.o[j] + cost.slippage_ticks * _tick_step(b.o[j])
        want = math.floor(capital / px0)
        if want <= 0:
            tr["status"] = "체결 불가(자금 부족)"
            trades.append(tr)
            continue
        qty, cost_in, fills = 0, 0.0, []
        sold_any = False
        exit_i = exit_px = reason = alt = None
        cancelled = 0
        first_fill_i = None
        for m in range(j, n):
            if b.o[m] is None:
                continue  # 공백·정지 분: 체결·청산하지 않는다
            # (1) 매수 잔량 체결(체결 창 안에서만)
            if qty < want and m < j + fill.fill_bars and b.v[m] is not None:
                q = min(want - qty, math.floor(b.v[m] * fill.max_participation))
                if q > 0:
                    p = b.o[m] + cost.slippage_ticks * _tick_step(b.o[m])
                    qty += q
                    cost_in += q * p
                    if first_fill_i is None:
                        first_fill_i = m
                    fills.append({"i": m, "t": minute_label(m), "kst": kst(base + 60 * m), "qty": q, "price": p,
                                  "position_after": qty, "avg_after": round(cost_in / qty, 2)})
                    if len(fills) > 1:
                        tr["flags"].append(f"{minute_label(m)} 추가 체결 {q}주: 같은 봉의 시가 체결이 이후 가격 움직임보다 먼저라고 가정")
            if qty == 0:
                if m >= j + fill.fill_bars - 1:
                    break
                continue
            avg = cost_in / qty
            stop, target = avg * (1 + ex["stop_pct"] / 100), avg * (1 + ex["target_pct"] / 100)
            hit_stop, hit_tgt = b.l[m] <= stop, b.h[m] >= target
            if hit_stop and hit_tgt:
                exit_i, reason = m, "손절(순서 불명·보수적)"
                exit_px = min(b.o[m], stop) - cost.slippage_ticks * _tick_step(stop)
                alt = {"reason": "목표(순서 불명·낙관적)", "price": max(b.o[m], target)}
                tr["flags"].append("한 봉 안에서 손절·목표 모두 관측 → 순서 불명")
            elif hit_stop:
                exit_i, reason = m, "손절"
                exit_px = min(b.o[m], stop) - cost.slippage_ticks * _tick_step(stop)
            elif hit_tgt:
                exit_i, reason, exit_px = m, "목표", max(b.o[m], target)
            elif ex.get("time_exit_min") and m - first_fill_i + 1 >= ex["time_exit_min"]:
                exit_i, reason, exit_px = m, f"시간 청산({ex['time_exit_min']}분)", b.c[m]
            elif m == last_bar:
                exit_i, reason, exit_px = m, "장 마감 청산", b.c[m]
            if exit_i is not None:
                sold_any = True
                cancelled = want - qty
                break
        if qty == 0:
            tr["status"] = "체결 불가(유동성)"
            tr["qty_wanted"] = want
            trades.append(tr)
            continue
        if not sold_any:  # 자료 끝: 마지막 봉 종가로 청산
            exit_i, reason, exit_px = last_bar, "장 마감 청산", b.c[last_bar]
        entry = cost_in / qty
        if qty < want:
            tr["flags"].append(f"부분 체결 {qty}/{want}주(잔량 {want - qty}주 " + ("청산 시 취소" if cancelled and exit_i < j + fill.fill_bars else "체결 창 종료로 취소") + ")")
        busy_until = exit_i
        tr["times"]["exit"] = _hms(base + 60 * (exit_i + 1)) if reason.startswith(("시간", "장 마감")) else f"{minute_label(exit_i)} 봉 안"

        def pnl(px_out: float) -> dict[str, float]:
            gross = px_out * qty - cost_in
            fees = (cost_in + px_out * qty) * cost.commission_bps / 1e4 + px_out * qty * cost.sell_tax_bps / 1e4
            return {"gross": round(gross, 1), "fees": round(fees, 1), "net": round(gross - fees, 1),
                    "ret_gross_pct": round((px_out / entry - 1) * 100, 3), "ret_net_pct": round((gross - fees) / cost_in * 100, 3)}

        tr.update({"fill_i": first_fill_i, "fill_t": minute_label(first_fill_i), "fill_kst": kst(base + 60 * first_fill_i), "qty": qty,
                   "qty_wanted": want, "qty_cancelled": want - qty, "entry": round(entry, 2), "fills": fills,
                   "exit_i": exit_i, "exit_t": minute_label(exit_i), "exit_price": round(exit_px, 2), "exit_reason": reason,
                   "hold_min": exit_i - first_fill_i + 1, "status": "체결"} | pnl(exit_px))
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
    days = [d for d in repo.all_days() if date_from <= d <= date_to]
    trades, skipped = [], []
    for d in days:
        if symbol not in repo.listed_on(d):
            skipped.append({"date": d, "reason": "상장 전 또는 폐지 후(당시 존재하지 않음)"})
            continue
        absent = missing_source(engine_for(repo, d), s["spec"], symbol)
        if absent:
            skipped.append({"date": d, "reason": "필요 데이터 없음: " + absent})
            continue
        trades += simulate_day(repo, s["spec"], symbol, d, capital=capital, cost=cost, fill=fill, exit_rule=exit_rule)
    summary = summarize(trades)
    params = {"symbol": symbol, "date_from": date_from, "date_to": date_to, "strategy_id": strategy_id, "version": s["version"],
              "calc_version": CALC_VERSION,
              "spec_hash": s["spec_hash"], "capital": capital, "cost": asdict(cost), "fill": asdict(fill), "exit_rule": exit_rule,
              "data_version": repo.data_version, "data_level": "1분봉·실시간 체결 구분(실시세)" if repo.is_live else "1분봉(합성)"}
    result = {"status": "완료", "origin": repo.origin, "params": params, "trades": trades, "skipped_days": skipped, "summary": summary,
              "assumptions": ["봉 시작·봉 마감·자료 이용 가능·신호 확정·가상 체결 시각을 구분. 신호는 완성 봉 자료가 도착한 시각에 확정",
                              "체결은 신호 확정 시각 이후 시작하는 첫 봉의 시가(1분봉보다 세밀한 자료가 없어 그 사이 가격은 쓰지 않음)",
                              "봉 순서대로 체결·보유·청산을 갱신하고, 청산하면 남은 매수 잔량은 취소",
                              f"매수 슬리피지 {cost.slippage_ticks}틱, 수수료 {cost.commission_bps}bp(양방향), 매도세 {cost.sell_tax_bps}bp(가정, 적용일 {cost.applied_from})",
                              f"봉 거래량의 {fill.max_participation:.0%}까지만 체결, {fill.fill_bars}개 봉 안에 못 채우면 잔량 취소",
                              "청산은 전량 체결 가정" if fill.exit_full_fill else "청산도 유동성 제한",
                              "한 봉에서 손절·목표 모두 관측 시 순서 불명: 보수적(손절) 결과를 기본, 낙관적 결과 병기",
                              "1분봉 자료: 체결 틱·호가 순서를 만들어 내지 않음", "합성 손익은 기능 확인용"]}
    h = hashlib.sha256(json.dumps({"params": params, "trades": trades}, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
    result["result_hash"] = h
    result["report"] = report(trades, capital=capital, allocation=allocation_rule(trades))  # 해시 계산 뒤(표시용 파생값)
    if save:
        result["exp_id"] = repo.db.insert_id("INSERT INTO experiments (created_at, params, result, result_hash) VALUES (?,?,?,?)",
                                             (int(time.time()), json.dumps(params, ensure_ascii=False), json.dumps(result, ensure_ascii=False, default=str), h),
                                             "exp_id")
    return result


# ---------------------------------------------------------------------------------------------- UX-06 결과 보고 순서
# 표본 수 → 신호·체결·미체결 → 비용 전후 성과 → 최대 손실 → 한계와 근거. 거래 0~1건이면 승률을 보여주지 않는다.
# 자산 곡선·낙폭은 자본 배분이 정의된 경우(보유 기간이 겹치지 않음)에만 만든다.

def trade_key(t: dict[str, Any]) -> str:
    return f"{t['date']}|{t['symbol']}|{t['signal_i']}"


def allocation_rule(trades: list[dict[str, Any]], *, multi_symbol: bool = False) -> dict[str, Any]:
    if multi_symbol:
        return {"defined": False, "reason": "여러 종목을 같은 시간에 보유할 수 있고 종목 간 자금 배분 규칙이 없어 자산 곡선·낙폭을 만들지 않습니다"}
    done = sorted((t for t in trades if t.get("status") == "체결"), key=lambda t: (t["date"], t["fill_i"]))
    for a, b in zip(done, done[1:]):
        if a["date"] == b["date"] and b["fill_i"] <= a["exit_i"]:
            return {"defined": False, "reason": f"{b['date']} {a['fill_t']}~{a['exit_t']} 보유 중 다음 거래({b['fill_t']})가 겹쳐 자금 배분 규칙이 없습니다"}
    return {"defined": True, "reason": "거래마다 같은 투입 금액, 보유 기간이 겹치지 않음(한 번에 한 거래)"}


def report(trades: list[dict[str, Any]], *, capital: float, allocation: dict[str, Any]) -> dict[str, Any]:
    for t in trades:
        t["key"] = trade_key(t)
    done = [t for t in trades if t.get("status") == "체결"]
    unfilled: dict[str, int] = {}
    for t in trades:
        if t.get("status") != "체결":
            unfilled[t["status"]] = unfilled.get(t["status"], 0) + 1
    n = len(done)
    sample = {"signals": len(trades), "filled": n, "unfilled": sum(unfilled.values()), "unfilled_by_reason": unfilled,
              "partial": sum(1 for t in done if t.get("qty_cancelled")), "days": len({t["date"] for t in trades}),
              "small_sample": n < 30,
              "note": ("거래가 없어 성과를 말할 수 없습니다" if n == 0 else "거래 1건: 승률을 계산하지 않습니다(결론 없음)" if n == 1
                       else f"표본 {n}건(30건 미만): 결론을 내리지 않습니다" if n < 30 else f"표본 {n}건")}
    perf = None
    if n:
        gross = sum(t["gross"] for t in done)
        net = sum(t["net"] for t in done)
        perf = {"gross": round(gross, 1), "net": round(net, 1), "cost": round(gross - net, 1),
                "avg_ret_gross_pct": round(sum(t["ret_gross_pct"] for t in done) / n, 3), "avg_ret_net_pct": round(sum(t["ret_net_pct"] for t in done) / n, 3),
                "win_rate": round(sum(1 for t in done if t["net"] > 0) / n, 3) if n >= 2 else None,
                "win_rate_note": None if n >= 30 else ("거래 0~1건은 승률을 보여주지 않습니다" if n < 2 else "표본이 적어 승률은 참고만 합니다")}
    loss = None
    if n:
        worst = min(done, key=lambda t: t["net"])
        loss = {"worst_trade": {"key": worst["key"], "date": worst["date"], "symbol": worst["symbol"], "net": worst["net"], "ret_net_pct": worst["ret_net_pct"]},
                "max_consecutive_losses": summarize(trades)["max_consecutive_losses"], "allocation": allocation}
        if allocation["defined"]:
            eq, peak, mdd, curve = 0.0, 0.0, 0.0, []
            for t in sorted(done, key=lambda t: (t["date"], t["exit_i"])):
                eq += t["net"]
                peak = max(peak, eq)
                mdd = min(mdd, eq - peak)
                curve.append({"key": t["key"], "label": f"{t['date'][5:]} {t['exit_t']}", "equity": round(capital + eq, 1)})
            loss |= {"equity_curve": curve, "max_drawdown": round(mdd, 1), "max_drawdown_pct": round(mdd / capital * 100, 3) if capital else None}
    limits = [sample["note"]]
    amb = sum(1 for t in done if "alternative" in t)
    if amb:
        limits.append(f"한 봉 안에서 손절·목표가 모두 보인 거래 {amb}건: 보수적(손절) 결과를 기본으로 함")
    if sample["partial"]:
        limits.append(f"부분 체결 {sample['partial']}건: 남은 수량은 취소")
    if unfilled:
        limits.append("미체결: " + ", ".join(f"{k} {v}건" for k, v in unfilled.items()))
    limits += ["1분봉 합성 자료: 체결 틱·호가 순서는 알 수 없음", "합성 손익은 기능 확인용(수익성 근거 아님)"]
    return {"order": ["sample", "perf", "loss", "limits"], "sample": sample, "perf": perf, "loss": loss, "limits": limits}
