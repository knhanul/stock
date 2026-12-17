"""2차: 오늘의 시장·테마 발견. 모든 숫자는 기준 시각까지 이용 가능한 분봉으로 계산하고, 기본 해설은 근거 ID를 단다.

- 전일 대비(등락률)와 최근 1·3·5분 변화는 다른 값으로 따로 보여준다.
- 전일 같은 시각 비교 표본이 없으면 '판단 보류'.
- 여러 테마에 속한 종목의 거래대금은 시장 합계에 한 번만 반영한다(테마 점유율 합은 100%를 넘을 수 있음).
- 상위 일부만 관측하는 설정(top:N)에서는 '전체 시장'이라고 표시하지 않는다.
- 단일 종목 쏠림은 테마 확산으로 설명하지 않는다.
"""

from __future__ import annotations

import math
from typing import Any

from .engine.evaluate import engine_for
from .engine.indicators import node_key
from .repo import Ctx, Repo
from .timeutil import day_open_ts, kst, minute_label

THEME_STATE_PARAMS = {
    "version": "theme-state-v1", "step_min": 5,
    "detect_value_ratio": 1.5, "detect_share_up_pp": 1.0,
    "spread_breadth": 0.6, "spread_min_up2": 3, "concentration_max": 0.6,
    "lead_min_steps": 3, "weak_breadth": 0.5, "fade_value_ratio": 1.0, "fade_breadth": 0.4,
    "note": "실험용 기준(설명용 수치). 검증된 판정 기준이 아님",
}
STATES = ["잠잠", "움직임 감지", "확산", "주도", "약화", "소멸"]


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b in (None, 0) else round((a / b - 1) * 100, 3)


class MarketView:
    def __init__(self, repo: Repo, ctx: Ctx, scope: str = "full") -> None:
        self.repo, self.ctx, self.scope = repo, ctx, scope
        self.e = engine_for(repo, ctx.date)
        self.i = repo.market_cutoff(ctx) - 1
        syms = repo.symbols()
        self.stocks = [s for s in repo.listed_on(ctx.date) if syms[s]["kind"] == "stock"]
        self.others = [s for s in repo.listed_on(ctx.date) if syms[s]["kind"] != "stock"]

    # ------------------------------------------------------------ 기본 값
    def v(self, ind: str, target: str, i: int, params: dict | None = None) -> Any:
        if i < 0:
            return None
        return self.e.value(node_key(ind, target, params), i)

    def sym_idx(self, s: str, i: int) -> int:
        """종목의 i분 시점 값: 정지·공백이면 그 이전 마지막 값(ffill 시계열)."""
        return min(i, self.repo.cutoff(self.ctx, s) - 1) if i == self.i else i

    def observed(self, i: int) -> list[str]:
        if self.scope.startswith("top:"):
            n = int(self.scope.split(":")[1])
            vals = sorted(self.stocks, key=lambda s: (-(self.v("value_cum", s, i) or 0), s))
            return sorted(vals[:n])
        return list(self.stocks)

    def breadth(self, i: int) -> dict[str, Any]:
        obs = self.observed(i)
        chs = [(s, self.v("change_pct", s, self.sym_idx(s, i))) for s in obs]
        known = [(s, c) for s, c in chs if c is not None]
        up = sum(1 for _, c in known if c > 0)
        down = sum(1 for _, c in known if c < 0)
        flat = len(known) - up - down
        return {"up": up, "down": down, "flat": flat, "observed": len(known), "ratio": round(up / len(known), 3) if known else None}

    def market_value(self, i: int, syms: list[str] | None = None) -> int:
        """시장 거래대금 합계: 종목당 한 번(테마 중복 없음)."""
        syms = syms if syms is not None else self.observed(i)
        return sum(self.v("value_cum", s, self.sym_idx(s, i)) or 0 for s in sorted(set(syms)))

    def prev_same_time_value(self, i: int) -> int | None:
        pd = self.repo.prev_day(self.ctx.date)
        if not pd:
            return None
        pe = engine_for(self.repo, pd)
        tot = 0
        syms = self.observed(i)
        have = 0
        for s in syms:
            if s in self.repo.day(pd):
                tot += pe.value(node_key("value_cum", s), i) or 0
                have += 1
        return tot if have else None

    # ------------------------------------------------------------ 시장
    def snapshot(self) -> dict[str, Any]:
        i = self.i
        ctx = self.ctx
        ev: dict[str, dict] = {}

        def E(eid: str, label: str, value: Any, unit: str, basis: str) -> str:
            ev[eid] = {"id": eid, "label": label, "value": value, "unit": unit, "basis": basis, "as_of_kst": kst(ctx.as_of),
                       "data_until": minute_label(i) if i >= 0 else None}
            return eid

        if i < 0:
            return {"status": "자료 없음", "index": None, "breadth": None, "themes": [], "commentary": [], "evidence": {},
                    "scope": self.scope_info(0)}
        idx_chg = self.v("market_change_pct", "MARKET", i)
        idx_val = self.repo.index_day(ctx.date)[i][0]
        b = self.breadth(i)
        bchg = {n: (None if i - n < 0 or (bp := self.breadth(i - n)["ratio"]) is None or b["ratio"] is None else round((b["ratio"] - bp) * 100, 1))
                for n in (1, 3, 5)}
        ichg = {n: (None if i - n < 0 else _pct(self.repo.index_day(ctx.date)[i][0], self.repo.index_day(ctx.date)[i - n][0])) for n in (1, 3, 5)}
        mv = self.market_value(i)
        pv = self.prev_same_time_value(i)
        ratio = round(mv / pv, 3) if pv else None
        rets = []
        arr = self.repo.index_day(ctx.date)
        for j in range(max(1, i - 29), i + 1):
            if arr[j] and arr[j - 1]:
                rets.append(arr[j][0] / arr[j - 1][0] - 1)
        vol = round(math.sqrt(sum(r * r for r in rets) / len(rets)) * 100, 4) if len(rets) >= 10 else None
        E("E-idx", "지수 등락률(전일 종가 대비)", idx_chg, "%", "합성 지수")
        E("E-adv", "상승 종목 비율", b["ratio"], "비율", f"관측 {b['observed']}종목")
        E("E-up", "상승 종목 수", b["up"], "개", "관측 종목")
        E("E-down", "하락 종목 수", b["down"], "개", "관측 종목")
        E("E-val", "누적 거래대금(종목당 1회)", mv, "원", "관측 종목 합계")
        E("E-valratio", "전일 동시간 대비 거래대금", ratio, "배", "전일 같은 분까지 누적" if pv else "전일 표본 없음")
        E("E-adv5", "최근 5분 상승 비율 변화", bchg[5], "%p", "5분 전 대비")
        themes = self.themes(i)
        snap = {
            "status": "ok",
            "index": {"value": round(idx_val, 2), "change_pct": idx_chg, "change_recent": ichg,
                      "note": "change_pct는 전일 종가 대비, change_recent는 최근 1·3·5분 변화(서로 다른 값)"},
            "breadth": b | {"ratio_change_pp": bchg},
            "divergence": self._divergence(idx_chg, b["ratio"]),
            "trade_value": {"cum": mv, "prev_same_time": pv, "ratio": ratio,
                            "status": "비교 가능" if pv else "판단 보류(전일 같은 시각 표본 없음)"},
            "volatility_1m_pct": vol,
            "scope": self.scope_info(i),
            "others": [{"symbol": s, "name": self.repo.symbols()[s]["name"], "kind": self.repo.symbols()[s]["kind"],
                        "change_pct": self.v("change_pct", s, self.sym_idx(s, i))} for s in self.others],
            "themes": themes,
            "evidence": ev,
        }
        snap["commentary"] = self.commentary(snap, ev)
        return snap

    def scope_info(self, i: int) -> dict[str, Any]:
        full = len(self.stocks)
        if self.scope.startswith("top:"):
            n = len(self.observed(i)) if i >= 0 else 0
            return {"mode": self.scope, "observed": n, "universe": full, "label": f"거래대금 상위 {n}종목 기준(전체 시장 아님)", "full_market": False}
        return {"mode": "full", "observed": full, "universe": full, "label": f"합성 시장 전체 {full}종목(ETF·우선주·스팩·미분류 별도)", "full_market": True}

    @staticmethod
    def _divergence(idx: float | None, ratio: float | None) -> dict[str, Any]:
        if idx is None or ratio is None:
            return {"flag": None, "text": "판단 보류"}
        if idx > 0 and ratio < 0.5:
            return {"flag": "index_up_breadth_weak", "text": "지수는 올랐지만 실제로 오른 종목은 절반이 안 됩니다"}
        if idx < 0 and ratio > 0.5:
            return {"flag": "index_down_breadth_strong", "text": "지수는 내렸지만 오른 종목이 절반을 넘습니다"}
        return {"flag": None, "text": "지수와 상승 종목 비율의 방향이 같습니다"}

    # ------------------------------------------------------------ 테마
    def theme_stat(self, t: str, i: int, market_total: int | None = None) -> dict[str, Any]:
        mem = self.repo.members(t, self.ctx.date, self.ctx.as_of)
        obs_set = set(self.observed(i))
        obs = [s for s in mem if s in obs_set]
        vals = {s: self.v("value_cum", s, self.sym_idx(s, i)) or 0 for s in obs}
        chs = {s: self.v("change_pct", s, self.sym_idx(s, i)) for s in obs}
        tv = sum(vals.values())
        mt = market_total if market_total is not None else self.market_value(i)
        known = [c for c in chs.values() if c is not None]
        up = sum(1 for c in known if c > 0)
        up2 = sum(1 for c in known if c >= 2.0)
        lead = max(vals, key=lambda s: (vals[s], s)) if vals else None
        recent = {s: (vals[s] - (self.v("value_cum", s, i - 10) or 0)) if i >= 10 else vals[s] for s in obs}
        rtot = sum(recent.values())
        leader_now = max(recent, key=lambda s: (recent[s], s)) if recent else None
        conc = round(max(recent.values()) / rtot, 3) if rtot else None
        vr = self.v("theme_value_ratio", t, i) if self.scope == "full" else None
        avg = round(sum(known) / len(known), 3) if known else None
        mk = self.v("market_change_pct", "MARKET", i)
        return {"theme_id": t, "name": self.repo.themes()[t], "members_total": len(mem), "members_observed": len(obs),
                "value": tv, "share": round(tv / mt, 4) if mt else None, "breadth": round(up / len(known), 3) if known else None,
                "up": up, "up2": up2, "avg_change_pct": avg, "rel_strength_pp": None if avg is None or mk is None else round(avg - mk, 3),
                "value_ratio_prev_day": vr, "concentration_10m": conc,
                "leader": leader_now, "leader_name": self.repo.symbols()[leader_now]["name"] if leader_now else None,
                "top_value_member": lead}

    def themes(self, i: int) -> list[dict[str, Any]]:
        mt = self.market_value(i)
        cur = {t: self.theme_stat(t, i, mt) for t in self.repo.themes()}
        prev_i = max(-1, i - 10)
        prev = {t: self.theme_stat(t, prev_i, self.market_value(prev_i)) for t in self.repo.themes()} if prev_i >= 0 else {}
        order = sorted(cur, key=lambda t: (-(cur[t]["share"] or 0), t))
        porder = sorted(prev, key=lambda t: (-(prev[t]["share"] or 0), t)) if prev else []
        hist = self.theme_states(i)
        out = []
        for rank, t in enumerate(order, 1):
            c = cur[t]
            p = prev.get(t)
            c["rank"] = rank
            c["rank_10m_ago"] = porder.index(t) + 1 if p else None
            c["rank_change"] = (c["rank_10m_ago"] - rank) if p else None
            c["share_change_10m_pp"] = round(((c["share"] or 0) - (p["share"] or 0)) * 100, 2) if p and p["share"] is not None else None
            c["leader_10m_ago"] = p["leader"] if p else None
            c["leader_changed"] = bool(p and p["leader"] and c["leader"] != p["leader"])
            c["avg_change_recent"] = {n: (None if i - n < 0 else self._avg_change_delta(t, i, n)) for n in (1, 3, 5)}
            h = hist.get(t, [])
            c["state"] = h[-1]["state"] if h else "잠잠"
            c["state_history"] = h
            c["single_stock_concentration"] = bool(c["concentration_10m"] and c["concentration_10m"] >= THEME_STATE_PARAMS["concentration_max"])
            c["top3_since"] = self._top3_since(t, i)
            c["coverage_label"] = f"관측 {c['members_observed']}/{c['members_total']}종목"
            out.append(c)
        return out

    def _avg_change_delta(self, t: str, i: int, n: int) -> float | None:
        a = self.theme_stat(t, i)["avg_change_pct"]
        b = self.theme_stat(t, i - n)["avg_change_pct"]
        return None if a is None or b is None else round(a - b, 3)

    def _top3_since(self, t: str, i: int) -> str | None:
        since = None
        step = THEME_STATE_PARAMS["step_min"]
        for j in range(i, -1, -step):
            mt = self.market_value(j)
            shares = {x: self.theme_stat(x, j, mt)["share"] or 0 for x in self.repo.themes()}
            top3 = sorted(shares, key=lambda x: (-shares[x], x))[:3]
            if t in top3:
                since = j
            else:
                break
        return minute_label(since) if since is not None else None

    def theme_states(self, i: int) -> dict[str, list[dict]]:
        """테마 상태 전환 이력(잠잠→움직임 감지→확산→주도→약화→소멸, 재점화). 5분 간격 판정, 각 판정은 그 시점까지 자료만."""
        P = THEME_STATE_PARAMS
        key = ("theme_states", self.ctx.key(), self.scope)
        cache = self.repo.__dict__.setdefault("_ts_cache", {})
        if key in cache:
            return cache[key]
        hist: dict[str, list[dict]] = {t: [] for t in self.repo.themes()}
        state = {t: "잠잠" for t in self.repo.themes()}
        lead_count = {t: 0 for t in self.repo.themes()}
        prev_share: dict[str, float | None] = {}
        checkpoints = list(range(P["step_min"] - 1, i + 1, P["step_min"]))
        if i >= 0 and (not checkpoints or checkpoints[-1] != i):
            checkpoints.append(i)
        for j in checkpoints:
            mt = self.market_value(j)
            stats = {t: self.theme_stat(t, j, mt) for t in self.repo.themes()}
            share_up = {t: ((stats[t]["share"] or 0) - (prev_share.get(t) or stats[t]["share"] or 0)) * 100 for t in stats}
            top = max(stats, key=lambda t: (share_up[t], t))
            for t, s in stats.items():
                old = state[t]
                br, vr, conc = s["breadth"], s["value_ratio_prev_day"], s["concentration_10m"]
                single = conc is not None and conc >= P["concentration_max"]
                spread = br is not None and br >= P["spread_breadth"] and s["up2"] >= P["spread_min_up2"] and not single
                detect = (vr is not None and vr >= P["detect_value_ratio"]) or share_up[t] >= P["detect_share_up_pp"]
                new = old
                reason = ""
                if old in ("잠잠", "소멸"):
                    if spread:
                        new, reason = "확산", f"상승 비율 {br:.0%}, 2% 이상 {s['up2']}종목"
                    elif detect:
                        new, reason = "움직임 감지", ("단일 종목 쏠림(확산 아님)" if single else "거래대금·점유율 증가")
                elif old == "움직임 감지":
                    if spread:
                        new, reason = "확산", f"상승 비율 {br:.0%}, 2% 이상 {s['up2']}종목"
                    elif not detect:
                        new, reason = "잠잠", "증가 신호 사라짐"
                elif old in ("확산", "주도"):
                    if br is not None and br < P["weak_breadth"]:
                        new, reason = "약화", f"상승 비율 {br:.0%}로 하락"
                    elif old == "확산" and t == top and spread:
                        lead_count[t] += 1
                        if lead_count[t] >= P["lead_min_steps"]:
                            new, reason = "주도", f"점유율 증가 1위 {P['lead_min_steps']}회 연속"
                    elif t != top:
                        lead_count[t] = 0
                elif old == "약화":
                    if spread:
                        new, reason = "확산", "재점화"
                    elif (vr is not None and vr < P["fade_value_ratio"]) and (br is not None and br < P["fade_breadth"]):
                        new, reason = "소멸", "거래대금·상승 비율 모두 감소"
                if new != old or not hist[t]:
                    hist[t].append({"t": minute_label(j), "state": new, "from": old if hist[t] else None, "reason": reason or "시작",
                                    "breadth": br, "value_ratio": vr, "concentration": conc, "version": P["version"]})
                    state[t] = new
                prev_share[t] = s["share"]
        if len(cache) > 500:
            cache.clear()
        cache[key] = hist
        return hist

    # ------------------------------------------------------------ 기본 해설
    def commentary(self, snap: dict, ev: dict) -> list[dict[str, Any]]:
        from .engine.indicators import fmt_num

        out = []
        b = snap["breadth"]
        scope = "관측 종목 중" if not snap["scope"]["full_market"] else "합성 시장에서"
        out.append({"id": "S1", "text": f"{scope} 오른 종목은 {b['up']}개, 내린 종목은 {b['down']}개로 상승 비율은 {fmt_num(b['ratio'], '비율')}입니다. "
                                        f"지수는 전일 대비 {fmt_num(snap['index']['change_pct'], '%')}입니다.",
                    "evidence": ["E-up", "E-down", "E-adv", "E-idx"]})
        if snap["divergence"]["flag"]:
            out.append({"id": "S2", "text": snap["divergence"]["text"] + ".", "evidence": ["E-idx", "E-adv"]})
        tv = snap["trade_value"]
        if tv["ratio"] is not None:
            out.append({"id": "S3", "text": f"거래대금은 전일 같은 시각의 {fmt_num(tv['ratio'], '배')}입니다.", "evidence": ["E-valratio"]})
        else:
            out.append({"id": "S3", "text": "전일 같은 시각 자료가 없어 거래대금 비교는 보류합니다.", "evidence": ["E-valratio"]})
        if b["ratio_change_pp"][5] is not None:
            out.append({"id": "S4", "text": f"최근 5분 동안 상승 비율은 {fmt_num(b['ratio_change_pp'][5], '%p')} 변했습니다(전일 대비 등락과 다른 값).",
                        "evidence": ["E-adv5"]})
        if snap["themes"]:
            t = snap["themes"][0]
            tid = f"E-theme-{t['theme_id']}"
            ev[tid] = {"id": tid, "label": f"{t['name']} 거래대금 점유율", "value": t["share"], "unit": "비율", "basis": "시장 합계(종목당 1회) 대비",
                       "as_of_kst": kst(self.ctx.as_of)}
            ev[tid + "-chg"] = {"id": tid + "-chg", "label": f"{t['name']} 점유율 10분 변화", "value": t["share_change_10m_pp"], "unit": "%p",
                                "basis": "10분 전 대비", "as_of_kst": kst(self.ctx.as_of)}
            chg = f", 10분 전보다 {fmt_num(t['share_change_10m_pp'], '%p')}" if t["share_change_10m_pp"] is not None else ""
            out.append({"id": "S5", "text": f"거래가 가장 많이 몰린 테마는 {t['name']}입니다(점유율 {fmt_num(t['share'], '비율')}{chg}). 상태: {t['state']}.",
                        "evidence": [tid, tid + "-chg"]})
            for th in snap["themes"]:
                if th["single_stock_concentration"] and th["leader_name"]:
                    cid = f"E-conc-{th['theme_id']}"
                    ev[cid] = {"id": cid, "label": f"{th['name']} 최근 10분 거래대금 중 {th['leader_name']} 비중", "value": th["concentration_10m"],
                               "unit": "비율", "basis": "최근 10분 증가분", "as_of_kst": kst(self.ctx.as_of)}
                    out.append({"id": f"S6-{th['theme_id']}", "text": f"{th['name']}은 {th['leader_name']} 한 종목이 최근 10분 테마 거래대금의 "
                                                                       f"{fmt_num(th['concentration_10m'], '비율')}를 차지해 테마 전체 확산으로 보기 어렵습니다.",
                                "evidence": [cid]})
                    break
        out.append({"id": "S0", "text": "거래대금 변화만으로 같은 자금의 이동이나 상승 원인을 단정하지 않습니다.", "evidence": []})
        return out


def theme_detail(repo: Repo, ctx: Ctx, theme_id: str, scope: str = "full") -> dict[str, Any]:
    mv = MarketView(repo, ctx, scope)
    i = mv.i
    if i < 0:
        return {"theme_id": theme_id, "status": "자료 없음", "members": []}
    stat = next(t for t in mv.themes(i) if t["theme_id"] == theme_id)
    mem = repo.members(theme_id, ctx.date, ctx.as_of)
    rows = []
    for s in mem:
        si = mv.sym_idx(s, i)
        rows.append({"symbol": s, "name": repo.symbols()[s]["name"], "change_pct": mv.v("change_pct", s, si),
                     "change_5m": mv.v("change_5m", s, si), "value_cum": mv.v("value_cum", s, si),
                     "rel_volume_cum": mv.v("rel_volume_cum", s, si), "value_rank": mv.v("value_rank", s, si),
                     "other_themes": [repo.themes()[x] for x in repo.themes_of(s, ctx.date, ctx.as_of) if x != theme_id]})
    rows.sort(key=lambda r: -(r["value_cum"] or 0))
    series = []
    for j in range(0, i + 1, 5):
        series.append({"t": minute_label(j), "breadth": mv.v("theme_breadth", theme_id, j), "rel_strength": mv.v("theme_rel_strength", theme_id, j),
                       "value_ratio": mv.v("theme_value_ratio", theme_id, j)})
    return {"theme": stat, "members": rows, "series": series, "params": THEME_STATE_PARAMS,
            "membership_note": "기준일에 유효하고 기준 시각까지 알려진 구성만 사용(현재 구성으로 과거를 채우지 않음)"}
