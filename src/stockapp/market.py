"""2차: 시장 현황·테마 발견. 모든 숫자는 기준 시각까지 이용 가능한 분봉으로 계산하고, 기본 해설은 근거 ID를 단다.

- 전일 대비(등락률)와 최근 1·3·5분 변화는 다른 값으로 따로 보여준다.
- 전일 같은 시각 비교 표본이 없으면 '판단 보류'.
- 여러 테마에 속한 종목의 거래대금은 시장 합계에 한 번만 반영한다(테마 점유율 합은 100%를 넘을 수 있음).
- 상위 일부만 관측하는 설정(top:N)에서는 '전체 시장'이라고 표시하지 않는다.
- 단일 종목 쏠림은 테마 확산으로 설명하지 않는다.
"""

from __future__ import annotations

import math
import threading
from typing import Any

from .engine.evaluate import engine_for
from .engine.indicators import node_key
from .repo import Ctx, Repo, theme_label  # noqa: F401  (theme_label 은 여기서도 쓰고 다른 모듈에 다시 내보낸다)
from .timeutil import MINUTES, day_open_ts, kst, minute_label

PREV_COVER_MIN = 0.8  # 전일 대비 거래대금: 오늘 관측 종목 중 어제도 자료가 있는 종목이 이 비율 이상일 때만 비교

THEME_STATE_PARAMS = {
    "version": "theme-state-v2", "step_min": 5,
    "detect_value_ratio": 1.5, "detect_share_up_pp": 1.0,
    # v2(2026-12-27): 평균 등락이 이만큼(%) 넘고 절반 이상이 오르면 거래대금 비교가 없어도 '움직임 감지'(평균 +6%인데 '잠잠'으로 남던 문제)
    "detect_avg_change_pct": 2.0, "detect_price_breadth": 0.5,
    "spread_breadth": 0.6, "spread_min_up2": 3, "concentration_max": 0.6,
    "lead_min_steps": 3, "weak_breadth": 0.5, "fade_value_ratio": 1.0, "fade_breadth": 0.4,
    "note": "실험용 기준(설명용 수치). 검증된 판정 기준이 아님",
}
STATES = ["잠잠", "움직임 감지", "확산", "주도", "약화", "소멸"]

# 시장 현황 '움직임 유형' 기준(설명용 실험값, 버전 관리). 설정 화면과 테마 화면에 그대로 표시한다.
MOVEMENT_PARAMS = {
    "version": "movement-v1",
    "new_within_min": 15,          # 최근 N분 안에 '움직임 감지·확산'으로 바뀌었거나 상위 3위에 들어오면 '새로 움직임'
    "quiet_value_ratio": 1.3,      # 전일 동시간 대비 거래대금 ≥ 1.3배
    "quiet_max_move_pp": 0.3,      # 그런데 최근 5분 평균 등락 변화가 ±0.3%p 이내 → '조용한 거래대금 증가'
    "min_observed": 3,             # 관측 구성 종목이 3개 미만이면 '관측 부족'
    "first_move_pct": 2.0,         # 테마 상세 '먼저 움직인 종목': 전일 대비 +2% 이상을 처음 기록
    "formulas": {
        "상승 확산": "테마 상태가 확산·주도이고 지금도 구성 60% 이상 상승·2% 이상 3종목 이상(한 종목 쏠림 60% 이하)",
        "일부 종목 쏠림": "최근 10분 테마 거래대금 증가분 중 한 종목 비중 ≥ 60%(구성 60% 이상이 함께 오르면 '오름 속 거래 쏠림'으로 따로 적음)",
        "새로 움직임": "최근 15분 안에 '움직임 감지' 또는 '확산'으로 전환, 또는 거래대금 점유 상위 3위에 새로 진입",
        "약화": "테마 상태가 약화·소멸(상승 비율 50% 미만 등)",
        "조용한 거래대금 증가": "전일 동시간 대비 거래대금 ≥ 1.3배이면서 최근 5분 평균 등락 변화 ±0.3%p 이내",
        "관측 부족": "관측 구성 종목 3개 미만이거나 등락률을 알 수 없음",
    },
    "note": "실험용 기준(설명용 수치). 외부 원인(뉴스 등)은 추정하지 않음",
}


def _m(label: str) -> int:
    h, mm = map(int, label.split(":")[:2])
    return (h - 9) * 60 + mm


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b in (None, 0) else round((a / b - 1) * 100, 3)


def _base(c: dict[str, Any]) -> str:
    """테마 상승 비율의 분모를 문장에 그대로: 등락을 확인한 종목 수(관측 구성 중 오늘 분봉 있는 종목)."""
    n, obs = c.get("members_priced"), c["members_observed"]
    return f"관측 {obs}종목 중" if n is None or n == obs else f"관측 {obs}종목 중 등락 확인 {n}종목에서"


class MarketView:
    def __init__(self, repo: Repo, ctx: Ctx, scope: str = "full") -> None:
        self.repo, self.ctx, self.scope = repo, ctx, scope
        self.e = engine_for(repo, ctx.date)
        self.i = repo.market_cutoff(ctx) - 1
        syms = repo.symbols()
        self.stocks = [s for s in repo.listed_on(ctx.date) if syms[s]["kind"] == "stock"]
        self.others = [s for s in repo.listed_on(ctx.date) if syms[s]["kind"] != "stock"]
        # 그날 분봉이 하나도 없는 종목은 어느 분이든 거래대금 0·등락률 없음이므로 계산을 건너뛴다(결과는 같고 비용은 분봉 있는 종목 수에 비례).
        self.active = frozenset(repo.day(ctx.date))
        self._obs: dict[int, list[str]] = {}
        self._obs_set: dict[int, frozenset] = {}
        self._mv: dict[int, int] = {}
        self._stats: dict[int, dict[str, dict]] = {}
        self._top3: dict[int, list[str]] = {}
        self._breadth: dict[int, dict] = {}

    # ------------------------------------------------------------ 기본 값
    def v(self, ind: str, target: str, i: int, params: dict | None = None) -> Any:
        if i < 0:
            return None
        return self.e.value(node_key(ind, target, params), i)

    def sym_idx(self, s: str, i: int) -> int:
        """종목의 i분 시점 값: 정지·공백이면 그 이전 마지막 값(ffill 시계열)."""
        return min(i, self.repo.cutoff(self.ctx, s) - 1) if i == self.i else i

    def observed(self, i: int) -> list[str]:
        """관측 종목(반환 목록은 공유하므로 고치지 말 것)."""
        o = self._obs.get(i)
        if o is None:
            if self.scope.startswith("top:"):
                n = int(self.scope.split(":")[1])
                vals = sorted(self.stocks, key=lambda s: (-((self.v("value_cum", s, i) if s in self.active else None) or 0), s))
                o = sorted(vals[:n])
            else:
                o = self.stocks
            self._obs[i] = o
        return o

    def observed_set(self, i: int) -> frozenset:
        o = self._obs_set.get(i)
        if o is None:
            o = self._obs_set[i] = frozenset(self.observed(i))
        return o

    def breadth(self, i: int) -> dict[str, Any]:
        b = self._breadth.get(i)
        if b is not None:
            return dict(b)
        act = self.active
        chs = [(s, self.v("change_pct", s, self.sym_idx(s, i))) for s in self.observed(i) if s in act]
        known = [(s, c) for s, c in chs if c is not None]
        up = sum(1 for _, c in known if c > 0)
        down = sum(1 for _, c in known if c < 0)
        flat = len(known) - up - down
        b = self._breadth[i] = {"up": up, "down": down, "flat": flat, "observed": len(known), "ratio": round(up / len(known), 3) if known else None}
        return dict(b)

    def market_value(self, i: int, syms: list[str] | None = None) -> int:
        """시장 거래대금 합계: 종목당 한 번(테마 중복 없음)."""
        if syms is None and i in self._mv:
            return self._mv[i]
        act = self.active
        src = syms if syms is not None else self.observed(i)
        tot = sum(self.v("value_cum", s, self.sym_idx(s, i)) or 0 for s in sorted(set(src)) if s in act)
        if syms is None:
            self._mv[i] = tot
        return tot

    def prev_same_time_value(self, i: int) -> dict[str, Any] | None:
        """전일 같은 분까지 누적 거래대금: 어제도 자료가 있는 종목끼리만(오늘 합계도 같은 종목으로) 비교한다.
        실시세에서는 구독 종목이 날마다 바뀌므로, 오늘 관측 종목 전체 합을 어제 일부 종목 합으로 나누면 크게 부풀려진다."""
        pd = self.repo.prev_day(self.ctx.date)
        if not pd:
            return None
        pe = engine_for(self.repo, pd)
        act = self.active
        syms = [s for s in sorted(set(self.observed(i))) if s in act]
        prev_day = self.repo.day(pd)
        common = [s for s in syms if s in prev_day]
        if not common:
            return None
        prev = sum(pe.value(node_key("value_cum", s), i) or 0 for s in common)
        today = sum(self.v("value_cum", s, self.sym_idx(s, i)) or 0 for s in common)
        return {"prev": prev, "today_same": today, "symbols": len(common), "symbols_today": len(syms)}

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
        arr = self.repo.index_day(ctx.date)
        # 실시세 지수 분봉은 체결 없는 분(장 마감 동시호가 등)이 비어 있을 수 있다: 마지막으로 값이 있는 분을 쓴다
        def _iv(k: int):
            while k >= 0 and not arr[k]:
                k -= 1
            return arr[k][0] if k >= 0 else None
        idx_val = _iv(i)
        b = self.breadth(i)
        bchg = {n: (None if i - n < 0 or (bp := self.breadth(i - n)["ratio"]) is None or b["ratio"] is None else round((b["ratio"] - bp) * 100, 1))
                for n in (1, 3, 5)}
        # 지수 분봉이 빈 구간(장 마감 동시호가 15:20~15:30 등)에 걸리는 n분 변화는 비우고, 빈 구간 직전 대비 변화를 따로 준다
        k_prev = i - 1
        while k_prev >= 0 and not arr[k_prev]:
            k_prev -= 1
        gap = None
        if arr[i] and k_prev >= 0 and i - k_prev > 1:
            pct = _pct(idx_val, arr[k_prev][0])
            auction = minute_label(k_prev) == "15:19" and i >= MINUTES - 1
            gap = {"from": minute_label(k_prev + 1), "to": minute_label(i), "since": minute_label(k_prev), "pct": pct,
                   "text": (f"15:20~15:30 동시호가: 15:19 대비 마감 {pct:+.2f}%" if auction and pct is not None else
                            f"{minute_label(k_prev + 1)}~{minute_label(i)} 지수 분봉 없음: {minute_label(k_prev)} 대비 "
                            f"{'' if pct is None else f'{pct:+.2f}%'}")}
        ichg = {n: (None if i - n < 0 or idx_val is None or _iv(i - n) is None or (gap is not None and i - n > k_prev)
                    else _pct(idx_val, _iv(i - n))) for n in (1, 3, 5)}
        mv = self.market_value(i)
        pvd = self.prev_same_time_value(i)
        cover = pvd["symbols"] / pvd["symbols_today"] if pvd and pvd["symbols_today"] else 0.0
        pv = pvd["prev"] if pvd and cover >= PREV_COVER_MIN else None
        ratio = round(pvd["today_same"] / pvd["prev"], 3) if pv else None
        pv_status = ("비교 가능" if pv else
                     f"판단 보류(어제도 자료가 있는 종목 {pvd['symbols']}/{pvd['symbols_today']}개뿐)" if pvd else
                     "판단 보류(전일 같은 시각 표본 없음)")
        rets = []
        for j in range(max(1, i - 29), i + 1):
            if arr[j] and arr[j - 1]:
                rets.append(arr[j][0] / arr[j - 1][0] - 1)
        vol = round(math.sqrt(sum(r * r for r in rets) / len(rets)) * 100, 4) if len(rets) >= 10 else None
        E("E-idx", "지수 등락률(전일 종가 대비)", idx_chg, "%", "코스피 지수" if self.repo.is_live else "합성 지수")
        E("E-adv", "상승 종목 비율", b["ratio"], "비율", f"관측 {b['observed']}종목")
        E("E-up", "상승 종목 수", b["up"], "개", "관측 종목")
        E("E-down", "하락 종목 수", b["down"], "개", "관측 종목")
        E("E-val", "누적 거래대금(종목당 1회)", mv, "원", "관측 종목 합계")
        E("E-valratio", "전일 동시간 대비 거래대금", ratio, "배",
          f"전일 같은 분까지 누적, 같은 종목 {pvd['symbols']}개끼리" if pv else pv_status)
        E("E-adv5", "최근 5분 상승 비율 변화", bchg[5], "%p", "5분 전 대비")
        themes = self.themes(i)
        snap = {
            "status": "ok",
            "index": {"value": round(idx_val, 2) if idx_val is not None else None, "change_pct": idx_chg, "change_recent": ichg,
                      "gap": gap,
                      "note": "change_pct는 전일 종가 대비, change_recent는 최근 1·3·5분 변화(서로 다른 값). 분봉이 빈 구간에 걸리면 비움(gap)"},
            "breadth": b | {"ratio_change_pp": bchg},
            "divergence": self._divergence(idx_chg, b["ratio"]),
            "trade_value": {"cum": mv, "prev_same_time": pv, "ratio": ratio, "status": pv_status,
                            "compare": pvd and {**pvd, "cover": round(cover, 3)}},
            "volatility_1m_pct": vol,
            "scope": self.scope_info(i),
            "others": [{"symbol": s, "name": self.repo.symbols()[s]["name"], "kind": self.repo.symbols()[s]["kind"],
                        "change_pct": self.v("change_pct", s, self.sym_idx(s, i)) if s in self.active else None} for s in self.others],
            "themes": themes,
            "evidence": ev,
        }
        snap["commentary"] = self.commentary(snap, ev)
        for t in themes:  # 테마 근거(이야기 근거 줄에서 참조)
            ev.setdefault(f"E-theme-{t['theme_id']}", {"id": f"E-theme-{t['theme_id']}", "label": f"{t['name']} 거래대금 점유율", "value": t["share"],
                                                       "unit": "비율", "basis": "시장 합계(종목당 1회) 대비", "as_of_kst": kst(ctx.as_of)})
        snap["story"] = self.story(snap)
        snap["timeline"] = self.timeline()
        snap["movement_params"] = MOVEMENT_PARAMS
        snap["value_dedup"] = {"market_total": mv, "theme_sum": sum(t["value"] for t in themes),
                               "note": "여러 테마에 속한 종목의 거래대금은 시장 합계에 한 번만 넣습니다(테마 합은 시장 합계보다 클 수 있음)"}
        return snap

    def scope_info(self, i: int) -> dict[str, Any]:
        full = len(self.stocks)
        if self.scope.startswith("top:"):
            n = len(self.observed(i)) if i >= 0 else 0
            return {"mode": self.scope, "observed": n, "universe": full, "label": f"거래대금 상위 {n}종목 기준(전체 시장 아님)", "full_market": False}
        return {"mode": "full", "observed": full, "universe": full, "label": (f"전체 시장 {full}종목(ETF·우선주·스팩·미분류 별도)" if self.repo.is_live else f"합성 시장 전체 {full}종목(ETF·우선주·스팩·미분류 별도)"), "full_market": True}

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
        obs_set = self.observed_set(i)
        obs = [s for s in mem if s in obs_set]
        act = self.active
        # 분봉 없는 종목: 거래대금 0, 등락률 없음(엔진 계산 생략, 동점 처리 순서는 그대로)
        vals = {s: (self.v("value_cum", s, self.sym_idx(s, i)) or 0) if s in act else 0 for s in obs}
        chs = {s: self.v("change_pct", s, self.sym_idx(s, i)) for s in obs if s in act}
        tv = sum(vals.values())
        mt = market_total if market_total is not None else self.market_value(i)
        known = [c for c in chs.values() if c is not None]
        up = sum(1 for c in known if c > 0)
        up2 = sum(1 for c in known if c >= 2.0)
        lead = max(vals, key=lambda s: (vals[s], s)) if vals else None
        recent = {s: (vals[s] - ((self.v("value_cum", s, i - 10) if s in act else None) or 0)) if i >= 10 else vals[s] for s in obs}
        rtot = sum(recent.values())
        leader_now = max(recent, key=lambda s: (recent[s], s)) if recent else None
        conc = round(max(recent.values()) / rtot, 3) if rtot else None
        vr = self.v("theme_value_ratio", t, i) if self.scope == "full" else None
        avg = round(sum(known) / len(known), 3) if known else None
        mk = self.v("market_change_pct", "MARKET", i)
        raw = self.repo.themes()[t]
        return {"theme_id": t, "name": theme_label(raw), "raw_name": raw, "members_total": len(mem), "members_observed": len(obs), "members_priced": len(known),
                "value": tv, "share": round(tv / mt, 4) if mt else None, "breadth": round(up / len(known), 3) if known else None,
                "up": up, "up2": up2, "avg_change_pct": avg, "rel_strength_pp": None if avg is None or mk is None else round(avg - mk, 3),
                "value_ratio_prev_day": vr, "concentration_10m": conc,
                "leader": leader_now, "leader_name": self.repo.symbols()[leader_now]["name"] if leader_now else None,
                "top_value_member": lead}

    def stats_at(self, j: int) -> dict[str, dict[str, Any]]:
        """j분 시점 모든 테마 통계(한 번만 계산해 공유한다. 반환값은 고치지 말 것)."""
        st = self._stats.get(j)
        if st is None:
            mt = self.market_value(j)
            st = self._stats[j] = {t: self.theme_stat(t, j, mt) for t in self.repo.themes()}
        return st

    def themes(self, i: int) -> list[dict[str, Any]]:
        cur = {t: dict(x) for t, x in self.stats_at(i).items()}
        prev_i = max(-1, i - 10)
        prev = self.stats_at(prev_i) if prev_i >= 0 else {}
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
            c["movement"] = self._movement(c, i)
            out.append(c)
        return out

    def _movement(self, c: dict[str, Any], i: int) -> dict[str, Any]:
        """테마 움직임 유형을 기존 지표·이력으로만 설명한다. 근거가 없으면 '관측 부족'."""
        P = MOVEMENT_PARAMS
        name = c["name"]
        if c["members_observed"] < P["min_observed"] or c["breadth"] is None:
            return {"kind": "관측 부족", "text": f"{name}: 관측 구성 종목이 {c['members_observed']}개뿐이라 판단을 보류합니다."}
        lead = c["leader_name"]
        conc = c["concentration_10m"]
        h = c.get("state_history") or []
        last = h[-1] if h else None
        recent_turn = bool(last and last.get("from") and last["state"] in ("움직임 감지", "확산")
                           and _m(last["t"]) >= i - P["new_within_min"])
        top3_new = bool(c.get("top3_since") and _m(c["top3_since"]) >= i - P["new_within_min"] and c["rank"] <= 3
                        and (c.get("rank_10m_ago") or 99) > 3)
        a5 = (c.get("avg_change_recent") or {}).get(5)
        vr = c["value_ratio_prev_day"]
        ev = {"breadth": c["breadth"], "up": c["up"], "observed": c["members_observed"], "up2": c["up2"], "concentration_10m": conc,
              "value_ratio_prev_day": vr, "avg_change_5m_pp": a5, "state": c["state"]}
        if c["single_stock_concentration"]:
            if c["breadth"] >= THEME_STATE_PARAMS["spread_breadth"]:     # 대부분 오르는데 거래만 한 종목에 몰린 경우: 숫자와 반대되는 말을 하지 않는다
                return {"kind": "일부 종목 쏠림", "evidence": ev,
                        "text": f"{name}: {_base(c)} {c['up']}종목이 올랐지만({c['breadth']:.0%}), 최근 10분 테마 거래대금의 {conc:.0%}는 {lead} 한 종목에 몰렸습니다."}
            return {"kind": "일부 종목 쏠림", "evidence": ev,
                    "text": f"{name}: {lead} 한 종목이 최근 10분 테마 거래대금의 {conc:.0%}를 차지합니다. 테마 전체가 함께 오르는 것은 아닙니다."}
        if c["state"] in ("약화", "소멸"):
            return {"kind": "약화", "evidence": ev, "text": f"{name}: 상승 종목 비율이 {c['breadth']:.0%}로 낮아져 상태가 '{c['state']}'입니다."}
        SP = THEME_STATE_PARAMS
        spread_now = c["breadth"] >= SP["spread_breadth"] and (c["up2"] or 0) >= SP["spread_min_up2"]
        if c["state"] in ("확산", "주도") and spread_now:  # 상태(이전 판정 유지)만이 아니라 지금 숫자도 조건을 만족해야 '함께 오름'
            return {"kind": "상승 확산", "evidence": ev,
                    "text": f"{name}: {_base(c)} {c['up']}종목이 오르고({c['breadth']:.0%}) 2% 이상이 {c['up2']}종목입니다. 여러 종목이 함께 오릅니다."}
        if recent_turn or top3_new:
            why = f"{last['t']}에 '{last['state']}'{'으로' if last['state'] == '확산' else '로'} 바뀜" if recent_turn else f"{c['top3_since']}부터 거래대금 점유 상위 3위"
            return {"kind": "새로 움직임", "evidence": ev, "text": f"{name}: {why}. 아직 여러 종목 확산은 확인되지 않았습니다."}
        if vr is not None and a5 is not None and vr >= P["quiet_value_ratio"] and abs(a5) <= P["quiet_max_move_pp"]:
            return {"kind": "조용한 거래대금 증가", "evidence": ev,
                    "text": f"{name}: 거래대금이 전일 같은 시각의 {vr:.2f}배지만 최근 5분 평균 등락 변화는 {a5:+.2f}%p로 가격은 조용합니다."}
        if c["state"] in ("확산", "주도"):
            return {"kind": "변화 없음", "evidence": ev,
                    "text": (f"{name}: {_base(c)} {c['up']}종목 상승({c['breadth']:.0%}), 2% 이상 {c['up2'] or 0}종목으로 "
                             f"지금은 확산 조건(상승 {SP['spread_breadth']:.0%} 이상·2% 이상 {SP['spread_min_up2']}종목)에 못 미칩니다.")}
        return {"kind": "변화 없음", "evidence": ev, "text": f"{name}: 뚜렷한 변화 기준에 해당하지 않습니다."}

    # ------------------------------------------------------------ 첫 화면 이야기
    def story(self, snap: dict[str, Any]) -> dict[str, Any]:
        """핵심 문장 1줄, 근거 2줄, 관련 테마. 모든 숫자는 snap(=상세 원자료)과 같은 값이다. 원인은 꾸며내지 않는다."""
        from .engine.indicators import fmt_num

        if snap.get("status") != "ok":
            return {"headline": "기준 시각에 이용할 수 있는 자료가 없습니다.", "reasons": [], "themes": []}
        b, idx, tv, sc = snap["breadth"], snap["index"], snap["trade_value"], snap["scope"]
        where = ("전체 시장" if self.repo.is_live else "합성 시장") if sc["full_market"] else f"관측한 {sc['observed']}종목(전체 시장 아님)"
        th = snap["themes"]
        spread = [t for t in th if t["movement"]["kind"] == "상승 확산"]
        conc = [t for t in th if t["movement"]["kind"] == "일부 종목 쏠림"]
        new = [t for t in th if t["movement"]["kind"] == "새로 움직임"]
        div = snap["divergence"]
        ko = (snap.get("indices") or {}).get("KOSDAQ") or {}
        kq = ko.get("change_pct")
        up, down = "올랐", "내렸"
        if idx["change_pct"] and kq and (idx["change_pct"] > 0) != (kq > 0):   # 두 지수가 반대로 움직이면 한쪽만 말하지 않는다
            head = (f"코스피는 {abs(idx['change_pct']):.2f}% {up if idx['change_pct'] > 0 else down}지만 "
                    f"코스닥은 {abs(kq):.2f}% {up if kq > 0 else down}습니다. 오른 종목은 {fmt_num(b['ratio'], '비율')}입니다.")
            kind = "두 지수 엇갈림"
        elif div["flag"] == "index_up_breadth_weak":
            head = f"{where}에서 지수는 올랐지만 실제로 오른 종목은 {fmt_num(b['ratio'], '비율')}로 절반이 안 됩니다."
            kind = "지수와 확산 차이"
        elif div["flag"] == "index_down_breadth_strong":
            head = f"{where}에서 지수는 내렸지만 오른 종목이 {fmt_num(b['ratio'], '비율')}로 절반을 넘습니다."
            kind = "지수와 확산 차이"
        elif spread:
            head = f"{spread[0]['name']} 테마에서 여러 종목이 함께 오르고 있습니다."
            kind = "테마 확산"
        elif conc:
            head = (f"{conc[0]['name']} 테마는 대부분 올랐지만 거래는 {conc[0]['leader_name']} 한 종목에 몰려 있습니다."
                    if (conc[0]["breadth"] or 0) >= THEME_STATE_PARAMS["spread_breadth"] else
                    f"{conc[0]['name']} 테마는 {conc[0]['leader_name']} 한 종목에 거래가 몰리고 있습니다(테마 전체 확산 아님).")
            kind = "한 종목 쏠림"
        elif new:
            head = f"{new[0]['name']} 테마에 새로 거래가 몰리기 시작했습니다."
            kind = "새로 움직임"
        else:
            head = f"{where}은 지수 {fmt_num(idx['change_pct'], '%')}, 오른 종목 비율 {fmt_num(b['ratio'], '비율')}로 뚜렷한 테마 확산은 아직 없습니다."
            kind = "뚜렷한 변화 없음"
        idx_txt = f"지수 전일 대비 {fmt_num(idx['change_pct'], '%')}" if kq is None else \
            f"전일 대비 코스피 {fmt_num(idx['change_pct'], '%')}·코스닥 {fmt_num(kq, '%')}"
        r1 = {"text": f"{idx_txt}, 오른 종목 {b['up']}개·내린 종목 {b['down']}개(상승 비율 {fmt_num(b['ratio'], '비율')}, 관측 {b['observed']}종목{'' if sc['full_market'] else '·전체 시장 아님'}).",
              "evidence": ["E-idx", "E-up", "E-down", "E-adv"]}
        focus = (spread or conc or new or [None])[0]
        if focus is not None:
            r2 = {"text": focus["movement"]["text"], "evidence": [f"E-theme-{focus['theme_id']}"], "theme_id": focus["theme_id"]}
        elif tv["ratio"] is not None:
            r2 = {"text": f"누적 거래대금은 전일 같은 시각의 {fmt_num(tv['ratio'], '배')}입니다(종목당 한 번 합산).", "evidence": ["E-valratio"]}
        else:
            r2 = {"text": "전일 같은 시각과 같은 종목끼리 비교할 표본이 부족해 거래대금 비교는 보류합니다.", "evidence": ["E-valratio"]}
        related = [t for t in (spread + conc + new) if t is not None][:3] or th[:2]
        return {"kind": kind, "headline": head, "reasons": [r1, r2],
                "related_themes": [{"theme_id": t["theme_id"], "name": t["name"], "kind": t["movement"]["kind"], "state": t["state"]} for t in related],
                "prev_compare": tv["status"], "no_cause": "외부 원인(뉴스·수급)은 추정하지 않습니다"}

    def timeline(self) -> list[dict[str, Any]]:
        """주요 변화 시간표: 테마 상태 전환, 상승 비율 50% 교차, 지수·확산 방향 차이 시작. 각 항목은 그 시각 자료로 판정."""
        i = self.i
        if i < 0:
            return []
        out = []
        for t, hist in self.theme_states(i).items():
            for h in hist[1:]:
                out.append({"t": h["t"], "kind": "theme", "theme_id": t, "label": f"{theme_label(self.repo.themes()[t])} {h['from']} → {h['state']}",
                            "reason": h["reason"]})
        prev_side = prev_div = None
        for j in range(4, i + 1, 5):
            r = self.breadth(j)["ratio"]
            side = None if r is None else r >= 0.5
            if prev_side is not None and side is not None and side != prev_side:
                out.append({"t": minute_label(j), "kind": "breadth", "theme_id": None,
                            "label": f"상승 비율 {'50% 이상으로' if side else '50% 아래로'}({r:.0%})", "reason": "5분 간격 판정"})
            prev_side = side if side is not None else prev_side
            dv = self._divergence(self.v("market_change_pct", "MARKET", j), r)["flag"]
            if dv and dv != prev_div:
                out.append({"t": minute_label(j), "kind": "divergence", "theme_id": None, "label": "지수와 상승 종목 비율 방향이 엇갈림",
                            "reason": self._divergence(self.v("market_change_pct", "MARKET", j), r)["text"]})
            prev_div = dv
        arr = self.repo.index_day(self.ctx.date)
        for x in out:
            m = _m(x["t"])
            x["avail_kst"] = kst(arr[m][1]) if arr[m] else None
        out.sort(key=lambda x: (x["t"], x["kind"]), reverse=True)
        return out[:20]

    def _avg_change_delta(self, t: str, i: int, n: int) -> float | None:
        a = self.stats_at(i)[t]["avg_change_pct"]
        b = self.stats_at(i - n)[t]["avg_change_pct"]
        return None if a is None or b is None else round(a - b, 3)

    def top3_at(self, j: int) -> list[str]:
        top3 = self._top3.get(j)
        if top3 is None:
            st = self.stats_at(j)
            shares = {x: st[x]["share"] or 0 for x in self.repo.themes()}
            top3 = self._top3[j] = sorted(shares, key=lambda x: (-shares[x], x))[:3]
        return top3

    def _top3_since(self, t: str, i: int) -> str | None:
        since = None
        step = THEME_STATE_PARAMS["step_min"]
        for j in range(i, -1, -step):
            top3 = self.top3_at(j)
            if t in top3:
                since = j
            else:
                break
        return minute_label(since) if since is not None else None

    def theme_states(self, i: int) -> dict[str, list[dict]]:
        """테마 상태 전환 이력(잠잠→움직임 감지→확산→주도→약화→소멸, 재점화). 5분 간격 판정, 각 판정은 그 시점까지 자료만."""
        P = THEME_STATE_PARAMS
        key = ("theme_states", self.repo.calc_key(self.ctx, i), self.scope)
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
            stats = self.stats_at(j)
            share_up = {t: ((stats[t]["share"] or 0) - (prev_share.get(t) or stats[t]["share"] or 0)) * 100 for t in stats}
            if not stats:
                continue
            top = max(stats, key=lambda t: (share_up[t], t))
            for t, s in stats.items():
                old = state[t]
                br, vr, conc = s["breadth"], s["value_ratio_prev_day"], s["concentration_10m"]
                single = conc is not None and conc >= P["concentration_max"]
                spread = br is not None and br >= P["spread_breadth"] and s["up2"] >= P["spread_min_up2"] and not single
                avg = s.get("avg_change_pct")
                priced = avg is not None and avg >= P["detect_avg_change_pct"] and br is not None and br >= P["detect_price_breadth"]
                detect = (vr is not None and vr >= P["detect_value_ratio"]) or share_up[t] >= P["detect_share_up_pp"] or priced
                new = old
                reason = ""
                if old in ("잠잠", "소멸"):
                    if spread:
                        new, reason = "확산", f"상승 비율 {br:.0%}, 2% 이상 {s['up2']}종목"
                    elif detect:
                        new, reason = "움직임 감지", ("단일 종목 쏠림(확산 아님)" if single else f"평균 등락 {avg:+.1f}%" if priced and not (
                            (vr is not None and vr >= P["detect_value_ratio"]) or share_up[t] >= P["detect_share_up_pp"]) else "거래대금·점유율 증가")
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
        scope = "관측 종목 중" if not snap["scope"]["full_market"] else ("전체 시장에서" if self.repo.is_live else "합성 시장에서")
        out.append({"id": "S1", "text": f"{scope} 오른 종목은 {b['up']}개, 내린 종목은 {b['down']}개로 상승 비율은 {fmt_num(b['ratio'], '비율')}입니다. "
                                        f"지수는 전일 대비 {fmt_num(snap['index']['change_pct'], '%')}입니다.",
                    "evidence": ["E-up", "E-down", "E-adv", "E-idx"]})
        if snap["divergence"]["flag"]:
            out.append({"id": "S2", "text": snap["divergence"]["text"] + ".", "evidence": ["E-idx", "E-adv"]})
        tv = snap["trade_value"]
        if tv["ratio"] is not None:
            out.append({"id": "S3", "text": f"거래대금은 전일 같은 시각의 {fmt_num(tv['ratio'], '배')}입니다.", "evidence": ["E-valratio"]})
        else:
            out.append({"id": "S3", "text": "전일 같은 시각과 같은 종목끼리 비교할 표본이 부족해 거래대금 비교는 보류합니다.", "evidence": ["E-valratio"]})
        if b["ratio_change_pp"][5] is not None:
            cb = f", {b['change_basis']}" if b.get("change_basis") else ""
            out.append({"id": "S4", "text": f"최근 5분 동안 상승 비율은 {fmt_num(b['ratio_change_pp'][5], '%p')} 변했습니다(전일 대비 등락과 다른 값{cb}).",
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


_SNAP_MAX = 64
_snap_guard = threading.Lock()


def market_snapshot(repo: Repo, ctx: Ctx, scope: str = "full") -> dict[str, Any]:
    """시장 스냅샷을 (날짜, 기준 분, 관측 범위, 자료 세대) 단위로 한 번만 계산해 /api/market·/api/ai/market·테마 상세가 함께 쓴다.
    같은 조건이 동시에 들어오면 하나만 계산하고 나머지는 그 결과를 기다린다(single-flight). 반환값은 공유하므로 고치지 말 것."""
    ctx = Ctx(ctx.date, ctx.as_of, ctx.feed, ctx.mode, scope)
    key = repo.calc_key(ctx, repo.market_cutoff(ctx) - 1)
    with _snap_guard:
        cache = repo.__dict__.setdefault("_snap_cache", {})
        locks = repo.__dict__.setdefault("_snap_locks", {})
        if key in cache:
            return cache[key]
        lk = locks.setdefault(key, threading.Lock())
    with lk:
        with _snap_guard:
            if key in cache:
                return cache[key]
        snap = MarketView(repo, ctx, scope).snapshot()
        with _snap_guard:
            if len(cache) >= _SNAP_MAX:
                cache.clear()
            # 자료 세대가 바뀌어 캐시가 비워진 뒤라도 이 결과는 계산 당시 자료 기준으로 맞다(키에 세대가 들어 있음)
            cache[key] = snap
            locks.pop(key, None)
        return snap


def theme_detail(repo: Repo, ctx: Ctx, theme_id: str, scope: str = "full") -> dict[str, Any]:
    mv = MarketView(repo, ctx, scope)
    i = mv.i
    if i < 0:
        return {"theme_id": theme_id, "status": "자료 없음", "members": []}
    stat = next(t for t in market_snapshot(repo, ctx, scope)["themes"] if t["theme_id"] == theme_id)
    mem = repo.members(theme_id, ctx.date, ctx.as_of)
    rows = []
    for s in mem:
        si = mv.sym_idx(s, i)
        rows.append({"symbol": s, "name": repo.symbols()[s]["name"], "change_pct": mv.v("change_pct", s, si),
                     "change_5m": mv.v("change_5m", s, si), "value_cum": mv.v("value_cum", s, si),
                     "rel_volume_cum": mv.v("rel_volume_cum", s, si), "value_rank": mv.v("value_rank", s, si),
                     "missing": None if mv.v("change_pct", s, si) is not None else
                     ("오늘 실시간 분봉이 없음" if s not in mv.active else "전일 종가가 없거나 첫 체결 전"),
                     "other_themes": [repo.themes()[x] for x in repo.themes_of(s, ctx.date, ctx.as_of) if x != theme_id]})
    rows.sort(key=lambda r: -(r["value_cum"] or 0))
    valid = [r for r in rows if r["change_pct"] is not None]
    # 먼저 움직인 종목: 기준 시각까지 전일 대비 +2% 이상을 가장 먼저 기록(그 시각 자료로 판정)
    P = MOVEMENT_PARAMS
    first = None
    for r in rows:
        ser = mv.e.series(node_key("change_pct", r["symbol"]))
        lim = min(i, repo.cutoff(ctx, r["symbol"]) - 1)
        j = next((j for j in range(lim + 1) if ser[j] is not None and ser[j] >= P["first_move_pct"]), None)
        if j is not None and (first is None or j < first[1]):
            first = (r, j)
    gain = max(valid, key=lambda r: (r["change_pct"], r["symbol"]), default=None)
    val = max(rows, key=lambda r: ((r["value_cum"] or 0), r["symbol"]), default=None)
    roles = {
        "first_mover": first and {"symbol": first[0]["symbol"], "name": first[0]["name"], "at": minute_label(first[1]),
                                  "why": f"구성 종목 중 처음으로 전일 대비 +{P['first_move_pct']:g}% 이상"},
        "top_value": val and {"symbol": val["symbol"], "name": val["name"], "value_cum": val["value_cum"], "why": "누적 거래대금 1위(상승 여부와 별개)"},
        "top_gain": gain and {"symbol": gain["symbol"], "name": gain["name"], "change_pct": gain["change_pct"], "why": "전일 대비 상승률 1위"},
    }
    # 단계 경로: 실제 관측한 단계만 표시하고, 재점화·현재 단계 지속시간·대장주 교체를 함께
    hist = stat["state_history"]
    seen = [h["state"] for h in hist]
    cur = hist[-1] if hist else None
    since_m = _m(cur["t"]) if cur else None
    stages = [{"state": st_, "observed": st_ in seen, "current": bool(cur and cur["state"] == st_),
               "first_at": next((h["t"] for h in hist if h["state"] == st_), None)} for st_ in STATES]
    reignite = [h for h in hist if h.get("reason") == "재점화"]
    leaders = []
    prev = None
    for j in range(4, i + 1, 5):
        ld = mv.stats_at(j)[theme_id]["leader"]
        if ld and ld != prev:
            leaders.append({"t": minute_label(j), "symbol": ld, "name": repo.symbols()[ld]["name"], "from": repo.symbols()[prev]["name"] if prev else None})
            prev = ld
    series = []
    for j in range(0, i + 1, 5):
        series.append({"t": minute_label(j), "breadth": mv.v("theme_breadth", theme_id, j), "rel_strength": mv.v("theme_rel_strength", theme_id, j),
                       "value_ratio": mv.v("theme_value_ratio", theme_id, j)})
    counts = {"total": stat["members_total"], "observed": stat["members_observed"], "valid": len(valid),
              "excluded": [{"symbol": r["symbol"], "name": r["name"], "reason": r["missing"]} for r in rows if r["missing"]],
              "note": "전체 = 그날 구성, 관측 = 관측 범위 안, 유효 = 등락률을 계산할 수 있는 종목"}
    return {"theme": stat, "members": rows, "series": series, "params": THEME_STATE_PARAMS, "movement_params": MOVEMENT_PARAMS,
            "roles": roles, "stages": stages, "current_state": cur and {"state": cur["state"], "since": cur["t"], "minutes": i - since_m + 1,
                                                                        "reason": cur["reason"]},
            "reignite": reignite, "leader_changes": leaders, "counts": counts,
            "changes": {"vs_prev_close_pct": stat["avg_change_pct"], "recent_pp": stat["avg_change_recent"],
                        "note": "전일 대비(평균 등락률)와 최근 1·3·5분 변화(%p)는 다른 값입니다"},
            "membership_note": "기준일에 유효하고 기준 시각까지 알려진 구성만 사용(현재 구성으로 과거를 채우지 않음)"}


def with_wide(repo: Repo, ctx: Ctx, snap: dict[str, Any], w: dict[str, Any] | None) -> dict[str, Any]:
    """실시세·오늘·전체 시장: 대표 수치(상승 비율·오른/내린 종목·누적 거래대금)를 전 종목 현재가(토스) 기준 하나로 통일한다.
    키움 실시간 분봉 기준 값은 *_realtime 으로 옆에 남기고, 문장(이야기·해설)과 근거 값도 같은 기준으로 다시 만든다.
    snap 은 공유 캐시이므로 고치지 않고 얕은 복사본을 돌려준다."""
    if not w or w.get("status") not in ("ok", "stale") or not (w.get("breadth") or {}).get("observed") or snap.get("status") != "ok":
        return snap
    s = dict(snap)
    ev = {k: dict(v) for k, v in snap["evidence"].items()}
    rt, wb = snap["breadth"], w["breadth"]
    basis = f"전 종목 {wb['observed']:,}개(토스 현재가)"
    s["breadth_realtime"] = rt
    s["breadth"] = {**wb, "ratio_change_pp": rt["ratio_change_pp"], "basis": basis,
                    "change_basis": f"1·3·5분 변화는 키움 실시간 {rt['observed']}종목 기준"}
    s["divergence"] = MarketView._divergence(snap["index"]["change_pct"], wb["ratio"])
    for eid, val in (("E-adv", wb["ratio"]), ("E-up", wb["up"]), ("E-down", wb["down"])):
        ev[eid]["value"], ev[eid]["basis"] = val, basis
    tv = snap["trade_value"]
    s["trade_value_realtime"] = tv
    if w.get("total_value") is not None:
        cum = w["total_value_stock"] if w.get("total_value_stock") is not None else w["total_value"]
        pc = w.get("prev_compare") or {"status": "판단 보류(전일 비교 없음)", "ratio": None}
        ok = pc.get("ratio") is not None
        rb = (f"토스 1분봉 {pc['prev_date']} {pc['until']}까지 합과 같은 종목 {pc['symbols']:,}개끼리 비교" if ok else pc["status"])
        s["trade_value"] = {**tv, "cum": cum, "with_preferred": w["total_value"], "basis": w.get("value_basis"), "asof_kst": w.get("value_asof_kst"),
                            "ratio": pc.get("ratio"), "prev_same_time": pc.get("prev") if ok else None, "status": pc["status"],
                            "compare": pc, "ratio_basis": rb}
        ev["E-val"]["value"], ev["E-val"]["basis"] = cum, w.get("value_basis") or "토스"
        ev["E-valratio"]["value"], ev["E-valratio"]["basis"] = pc.get("ratio"), rb
    if w.get("indices"):
        s["indices"] = w["indices"]
    sc = snap["scope"]
    s["counts"] = {"listed": sc["universe"], "quoted": wb["observed"], "realtime": rt["observed"],
                   "label": f"상장 보통주 {sc['universe']:,} · 오늘 시세 {wb['observed']:,} · 키움 실시간 분봉 {rt['observed']}",
                   "note": "상승 비율·거래대금 대표값은 '오늘 시세' 종목 전체, 1·3·5분 변화와 흐름은 '키움 실시간 분봉' 종목 기준"}
    s["scope"] = {**sc, "label": f"전체 시장 {wb['observed']:,}종목(오늘 시세 있는 보통주 · ETF·우선주·스팩 별도)"}
    s["evidence"] = ev
    mv = MarketView.__new__(MarketView)
    mv.repo, mv.ctx = repo, ctx
    s["commentary"] = mv.commentary(s, ev)
    s["story"] = mv.story(s)
    return s
