"""계산 지표(DAG의 노드). 실시간·재생·실험·일괄 검증이 같은 계산을 공유한다.

규칙
- 노드 식별자(NodeKey) = 지표·대상(종목/테마/시장)·시간 단위·창·단위·비교 집단·산식 버전·완성 봉 여부.
  같은 식별자는 날짜별로 한 번만 계산하고 여러 조건이 참조한다(self.computed로 횟수 확인).
- 모든 시계열은 인과적이다: 값[m]은 m분 봉(완성 봉)까지의 자료만 쓴다. 그래서 기준 시각의 마지막 이용 가능
  인덱스를 읽으면 미래 정보가 섞이지 않는다. 창이 끝나기 전 값(예: 첫 5분 고가)은 None이다.
- 자료 수준: 합성 자료는 1분봉(minute)이다. 체결 틱·호가가 필요한 지표는 '데이터 부재'로 평가하지 않는다.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any, Callable

from ..repo import Repo
from ..timeutil import MINUTES

DATA_LEVEL = "minute"  # 합성 자료 기본. 실제 보유 수준은 repo.data_level(실시세: 'trade')
LEVEL_ORDER = {"daily": 0, "minute": 1, "trade": 2, "tick": 3, "quote": 4}
LEVEL_KO = {"daily": "일봉", "minute": "1분봉", "trade": "실시간 체결 구분(1분 집계)", "tick": "체결 틱", "quote": "호가"}


@dataclass(frozen=True)
class NodeKey:
    ind: str
    target: str            # 종목 코드, 테마 ID, 'MARKET'
    timeframe: str = "1m"
    window: int = 0
    unit: str = ""
    group: str = ""        # 비교 집단(예: 'prev5d_same_minute', 'market', 'theme')
    version: str = "v1"
    completed: bool = True  # 완성 봉만 사용

    def label(self) -> str:
        w = f"({self.window})" if self.window else ""
        return f"{self.ind}{w}[{self.timeframe}]@{self.target}"


@dataclass
class IndDef:
    name: str
    ko: str
    unit: str
    level: str               # 필요한 최소 자료 수준
    scope: str               # symbol | theme | market
    source: str              # 근거 원천(중복 근거 표시용): price | volume | breadth ...
    params: dict[str, Any] = field(default_factory=dict)  # 기본 매개변수(window, timeframe)
    group: str = ""
    note: str = ""


IND: dict[str, IndDef] = {d.name: d for d in [
    IndDef("close", "현재가(완성 봉 종가)", "원", "minute", "symbol", "price"),
    IndDef("change_pct", "전일 대비 등락률", "%", "minute", "symbol", "price", group="prev_close"),
    IndDef("change_1m", "최근 1분 변화율", "%", "minute", "symbol", "price"),
    IndDef("change_3m", "최근 3분 변화율", "%", "minute", "symbol", "price"),
    IndDef("change_5m", "최근 5분 변화율", "%", "minute", "symbol", "price"),
    IndDef("volume_1m", "1분 거래량", "주", "minute", "symbol", "volume"),
    IndDef("value_cum", "누적 거래대금", "원", "minute", "symbol", "volume"),
    IndDef("rel_volume_1m", "동시간 상대 거래량(1분)", "배", "minute", "symbol", "volume", group="prev5d_same_minute"),
    IndDef("rel_volume_cum", "동시간 상대 거래량(누적)", "배", "minute", "symbol", "volume", group="prev5d_same_minute"),
    IndDef("rel_volume_15m", "최근 15분 상대 거래량", "배", "minute", "symbol", "volume", group="prev5d_same_minute"),
    IndDef("or_high", "장 초반 범위 고가", "원", "minute", "symbol", "price", {"window": 5}),
    IndDef("or_low", "장 초반 범위 저가", "원", "minute", "symbol", "price", {"window": 5}),
    IndDef("vwap", "VWAP", "원", "minute", "symbol", "price"),
    IndDef("dist_or_high_pct", "장 초반 범위 고가 대비 거리", "%", "minute", "symbol", "price", {"window": 5}),
    IndDef("dist_vwap_pct", "VWAP 대비 거리", "%", "minute", "symbol", "price"),
    IndDef("rsi", "RSI", "지수", "minute", "symbol", "price", {"window": 14, "timeframe": "1m"}),
    IndDef("atr", "ATR", "원", "minute", "symbol", "price", {"window": 14}),
    IndDef("high_of_day", "당일 고가(현재까지)", "원", "minute", "symbol", "price"),
    IndDef("prev_high", "전일 고가", "원", "daily", "symbol", "price"),
    IndDef("drawdown_pct", "당일 고점 대비 하락률", "%", "minute", "symbol", "price"),
    IndDef("vol_trend", "최근 5분 거래량 ÷ 직전 5분", "배", "minute", "symbol", "volume"),
    IndDef("rel_strength", "시장 대비 상대강도", "%p", "minute", "symbol", "price", group="market"),
    IndDef("value_rank", "누적 거래대금 순위", "위", "minute", "symbol", "volume", group="market"),
    IndDef("exec_strength", "체결강도", "%", "trade", "symbol", "trade_side",
           note="키움 실시간 체결 FID 228(당일 누적 매수÷매도 체결량×100). 실시간 구독 종목·저장 시작일부터만 있음. 분봉으로 만들지 않음"),
    IndDef("bid_ask_imbalance", "호가 불균형", "비율", "quote", "symbol", "quote", note="호가 자료 필요"),
    IndDef("theme_breadth", "테마 상승 종목 비율", "비율", "minute", "theme", "breadth"),
    IndDef("theme_value_ratio", "테마 거래대금 전일 동시간 대비", "배", "minute", "theme", "volume", group="prev_day_same_time"),
    IndDef("theme_rel_strength", "테마 상대강도(평균 등락률-시장)", "%p", "minute", "theme", "price", group="market"),
    IndDef("market_adv_ratio", "시장 상승 종목 비율", "비율", "minute", "market", "breadth"),
    IndDef("market_change_pct", "지수 등락률", "%", "minute", "market", "price"),
]}


def node_key(ind: str, target: str, params: dict[str, Any] | None = None) -> NodeKey:
    d = IND[ind]
    p = {**d.params, **(params or {})}
    return NodeKey(ind, target, p.get("timeframe", "1m"), int(p.get("window", 0)), d.unit, d.group, "v1", True)


class SeriesEngine:
    """하루치 지표 시계열 계산기(날짜별). 같은 NodeKey는 한 번만 계산한다."""

    def __init__(self, repo: Repo, date: str) -> None:
        self.repo, self.date = repo, date
        self.cache: dict[NodeKey, list] = {}
        self.computed: dict[NodeKey, int] = {}
        self._cross: dict[str, Any] = {}

    def series(self, key: NodeKey) -> list:
        s = self.cache.get(key)
        if s is None:
            s = self._compute(key)
            self.cache[key] = s
            self.computed[key] = self.computed.get(key, 0) + 1
        return s

    def value(self, key: NodeKey, idx: int) -> Any:
        if idx < 0:
            return None
        s = self.series(key)
        return s[idx] if idx < len(s) else None

    # ------------------------------------------------------------ 계산
    def _bars(self, sym: str):
        return self.repo.day(self.date).get(sym)

    def _ffill(self, arr: list) -> list:
        out, last = [], None
        for x in arr:
            if x is not None:
                last = x
            out.append(last)
        return out

    def _compute(self, k: NodeKey) -> list:
        d = IND[k.ind]
        if LEVEL_ORDER[d.level] > LEVEL_ORDER[getattr(self.repo, "data_level", DATA_LEVEL)]:
            return [None] * MINUTES  # 데이터 부재: 만들어 내지 않는다
        if d.scope == "theme":
            return self._theme(k)
        if d.scope == "market":
            return self._market(k)
        fn: Callable = getattr(self, f"_s_{k.ind}")
        return fn(k)

    def _s_exec_strength(self, k):
        """m분 값 = m분까지 받은 마지막 체결의 체결강도(당일 누적). 그 전에는 None(자료 없음). 앞 값으로 채우지만 첫 값 이전은 비운다."""
        arr = self.repo.trade_side(self.date).get(k.target)
        return self._ffill(arr) if arr else [None] * MINUTES

    def has_data(self, ind: str, symbol: str) -> bool:
        """이 날짜·종목에 지표 원천 자료가 있는지(체결 구분 지표만 따로 본다)."""
        if IND[ind].level == "trade":
            return symbol in self.repo.trade_side(self.date)
        return True

    def _s_close(self, k):
        b = self._bars(k.target)
        return self._ffill(b.c) if b else [None] * MINUTES

    def _s_change_pct(self, k):
        pc = self.repo.prev_close(k.target, self.date)
        c = self._s_close(k)
        return [None if (x is None or not pc) else round((x / pc - 1) * 100, 3) for x in c]

    def _chg_n(self, k, n):
        c = self._s_close(k)
        return [None if (i < n or c[i] is None or c[i - n] is None) else round((c[i] / c[i - n] - 1) * 100, 3) for i in range(MINUTES)]

    def _s_change_1m(self, k):
        return self._chg_n(k, 1)

    def _s_change_3m(self, k):
        return self._chg_n(k, 3)

    def _s_change_5m(self, k):
        return self._chg_n(k, 5)

    def _s_volume_1m(self, k):
        b = self._bars(k.target)
        return [None if b is None else (b.v[i] if b.v[i] is not None else 0) for i in range(MINUTES)] if b else [None] * MINUTES

    def _cum(self, arr):
        out, s = [], 0
        for x in arr:
            s += x or 0
            out.append(s)
        return out

    def _s_value_cum(self, k):
        b = self._bars(k.target)
        return self._cum(b.val) if b else [None] * MINUTES

    def _hist_vol(self, sym: str, n: int = 5) -> list[list] | None:
        ds = self.repo.prev_days(self.date, n)
        if len(ds) < n:
            return None
        out = []
        for d in ds:
            b = self.repo.day(d).get(sym)
            if b is None:
                return None  # 신규 상장 등: 비교 표본 부족
            out.append([x or 0 for x in b.v])
        return out

    def _s_rel_volume_1m(self, k):
        h = self._hist_vol(k.target)
        b = self._bars(k.target)
        if h is None or b is None:
            return [None] * MINUTES
        out = []
        for i in range(MINUTES):
            avg = sum(x[i] for x in h) / len(h)
            out.append(None if b.v[i] is None or avg <= 0 else round(b.v[i] / avg, 3))
        return out

    def _s_rel_volume_cum(self, k):
        h = self._hist_vol(k.target)
        b = self._bars(k.target)
        if h is None or b is None:
            return [None] * MINUTES
        hc = [self._cum(x) for x in h]
        cur = self._cum(b.v)
        return [round(cur[i] / (sum(x[i] for x in hc) / len(hc)), 3) if sum(x[i] for x in hc) > 0 else None for i in range(MINUTES)]

    def _s_rel_volume_15m(self, k):
        h = self._hist_vol(k.target)
        b = self._bars(k.target)
        if h is None or b is None:
            return [None] * MINUTES
        hc = [self._cum(x) for x in h]
        cur = self._cum(b.v)
        out = []
        for i in range(MINUTES):
            j = i - 15
            base = sum(x[i] - (x[j] if j >= 0 else 0) for x in hc) / len(hc)
            now = cur[i] - (cur[j] if j >= 0 else 0)
            out.append(round(now / base, 3) if base > 0 else None)
        return out

    def _s_or_high(self, k, f=max, arr="h"):
        b = self._bars(k.target)
        n = k.window or 5
        if b is None:
            return [None] * MINUTES
        first = [x for x in getattr(b, arr)[:n] if x is not None]
        val = f(first) if first else None
        return [None if i < n - 1 else val for i in range(MINUTES)]  # 창이 끝나기 전에는 최종값을 쓰지 않는다

    def _s_or_low(self, k):
        return self._s_or_high(k, min, "l")

    def _s_vwap(self, k):
        b = self._bars(k.target)
        if b is None:
            return [None] * MINUTES
        cv, cvol = self._cum(b.val), self._cum(b.v)
        return [round(cv[i] / cvol[i], 2) if cvol[i] else None for i in range(MINUTES)]

    def _s_dist_or_high_pct(self, k):
        c = self._s_close(k)
        oh = self.series(node_key("or_high", k.target, {"window": k.window or 5}))
        return [None if c[i] is None or not oh[i] else round((c[i] / oh[i] - 1) * 100, 3) for i in range(MINUTES)]

    def _s_dist_vwap_pct(self, k):
        c = self._s_close(k)
        vw = self.series(node_key("vwap", k.target))
        return [None if c[i] is None or not vw[i] else round((c[i] / vw[i] - 1) * 100, 3) for i in range(MINUTES)]

    def _s_rsi(self, k):
        c = self._s_close(k)
        n = k.window or 14
        step = 5 if k.timeframe == "5m" else 1
        out: list = [None] * MINUTES
        closes, idxs = [], []
        for i in range(step - 1, MINUTES, step):  # 5분봉은 5번째 1분봉이 완성될 때 확정
            if c[i] is not None:
                closes.append(c[i])
                idxs.append(i)
        ag = al = None
        vals = {}
        for j in range(1, len(closes)):
            ch = closes[j] - closes[j - 1]
            g, l_ = max(ch, 0), max(-ch, 0)
            if j <= n:
                ag = (ag or 0) + g / n
                al = (al or 0) + l_ / n
                if j < n:
                    continue
            else:
                ag = (ag * (n - 1) + g) / n
                al = (al * (n - 1) + l_) / n
            vals[idxs[j]] = 100.0 if al == 0 else round(100 - 100 / (1 + ag / al), 2)
        last = None
        for i in range(MINUTES):
            if i in vals:
                last = vals[i]
            out[i] = last
        return out

    def _s_atr(self, k):
        b = self._bars(k.target)
        n = k.window or 14
        if b is None:
            return [None] * MINUTES
        out, trs, prev_c = [], [], self.repo.prev_close(k.target, self.date)
        for i in range(MINUTES):
            if b.h[i] is None:
                out.append(out[-1] if out else None)
                continue
            tr = max(b.h[i] - b.l[i], abs(b.h[i] - (prev_c or b.c[i])), abs(b.l[i] - (prev_c or b.c[i])))
            trs.append(tr)
            prev_c = b.c[i]
            out.append(round(sum(trs[-n:]) / n, 2) if len(trs) >= n else None)
        return out

    def _s_high_of_day(self, k):
        b = self._bars(k.target)
        if b is None:
            return [None] * MINUTES
        out, mx = [], None
        for x in b.h:
            if x is not None:
                mx = x if mx is None else max(mx, x)
            out.append(mx)
        return out

    def _s_prev_high(self, k):
        pd = self.repo.prev_day(self.date)
        b = self.repo.day(pd).get(k.target) if pd else None
        if b is None:
            return [None] * MINUTES
        v = max(x for x in b.h if x is not None)
        return [v] * MINUTES

    def _s_drawdown_pct(self, k):
        c, hi = self._s_close(k), self._s_high_of_day(k)
        return [None if c[i] is None or not hi[i] else round((c[i] / hi[i] - 1) * 100, 3) for i in range(MINUTES)]

    def _s_vol_trend(self, k):
        v = self._s_volume_1m(k)
        out = []
        for i in range(MINUTES):
            if i < 9 or v[i] is None:
                out.append(None)
                continue
            a, b_ = sum(v[i - 4:i + 1]), sum(v[i - 9:i - 4])
            out.append(round(a / b_, 3) if b_ else None)
        return out

    def _s_rel_strength(self, k):
        ch = self._s_change_pct(k)
        mk = self.series(node_key("market_change_pct", "MARKET"))
        return [None if ch[i] is None or mk[i] is None else round(ch[i] - mk[i], 3) for i in range(MINUTES)]

    def _s_value_rank(self, k):
        tables = self._cross_value_rank()
        return [t.rank(k.target) for t in tables]

    # ------------------------------------------------------------ 횡단면(시장·테마)
    def stock_universe(self) -> list[str]:
        syms = self.repo.symbols()
        return [s for s in self.repo.listed_on(self.date) if syms[s]["kind"] == "stock"]

    def _cross_value_rank(self) -> list["_RankTable"]:
        """분마다 (누적 거래대금 내림차순, 종목코드) 순위. 그날 분봉이 없는 종목은 늘 0이므로 정렬하지 않고
        종목코드 순서로 0 묶음에 끼워 넣는다(전 종목을 매분 정렬하던 것과 같은 결과, 계산은 분봉 있는 종목 수에 비례)."""
        if "rank" in self._cross:
            return self._cross["rank"]
        uni = self.stock_universe()
        day = self.repo.day(self.date)
        act = [s for s in uni if s in day]
        act_set = set(act)
        idle = sorted(s for s in uni if s not in act_set)
        cums = {s: self.series(node_key("value_cum", s)) for s in act}
        out = []
        for i in range(MINUTES):
            pos, zero, neg = [], [], []
            for s in act:
                v = cums[s][i] or 0
                (pos if v > 0 else neg if v < 0 else zero).append((v, s))
            pos.sort(key=lambda x: (-x[0], x[1]))
            neg.sort(key=lambda x: (-x[0], x[1]))
            out.append(_RankTable([s for _, s in pos], sorted(s for _, s in zero), idle, [s for _, s in neg], None))
        self._cross["rank"] = out
        self._cross["rank_universe"] = frozenset(uni)
        for t in out:
            t.universe = self._cross["rank_universe"]
        return out

    def _market(self, k: NodeKey) -> list:
        if k.ind == "market_change_pct":
            pd = self.repo.prev_day(self.date)
            arr = self.repo.index_day(self.date)
            if pd:
                prev = self.repo.index_day(pd)[-1]
                base = prev[0] if prev else None
            else:
                base = arr[0][0] if arr[0] else None
            return [None if a is None or not base else round((a[0] / base - 1) * 100, 3) for a in arr]
        if k.ind == "market_adv_ratio":
            uni = self.stock_universe()
            chs = [self.series(node_key("change_pct", s)) for s in uni]
            out = []
            for i in range(MINUTES):
                vals = [c[i] for c in chs if c[i] is not None]
                out.append(round(sum(1 for v in vals if v > 0) / len(vals), 3) if vals else None)
            return out
        raise KeyError(k.ind)

    def _theme(self, k: NodeKey) -> list:
        from ..timeutil import day_open_ts

        mem = self.repo.members(k.target, self.date, day_open_ts(self.date))
        if not mem:
            return [None] * MINUTES
        if k.ind == "theme_breadth":
            chs = [self.series(node_key("change_pct", s)) for s in mem]
            return [(round(sum(1 for c in chs if c[i] is not None and c[i] > 0) / max(1, sum(1 for c in chs if c[i] is not None)), 3)
                     if any(c[i] is not None for c in chs) else None) for i in range(MINUTES)]
        if k.ind == "theme_value_ratio":
            pd = self.repo.prev_day(self.date)
            if not pd:
                return [None] * MINUTES
            pe = SeriesEngine(self.repo, pd)
            cur = [self.series(node_key("value_cum", s)) for s in mem]
            prev = [pe.series(node_key("value_cum", s)) for s in mem if s in self.repo.day(pd)]
            if len(prev) < len(mem):
                return [None] * MINUTES  # 전일 표본이 모두 없으면 판단 보류
            return [round(sum(c[i] or 0 for c in cur) / s_, 3) if (s_ := sum(p[i] or 0 for p in prev)) else None for i in range(MINUTES)]
        if k.ind == "theme_rel_strength":
            chs = [self.series(node_key("change_pct", s)) for s in mem]
            mk = self.series(node_key("market_change_pct", "MARKET"))
            out = []
            for i in range(MINUTES):
                vals = [c[i] for c in chs if c[i] is not None]
                out.append(None if not vals or mk[i] is None else round(sum(vals) / len(vals) - mk[i], 3))
            return out
        raise KeyError(k.ind)


class _RankTable:
    """한 분의 거래대금 순위. 양수 → 0(분봉 있는 종목·없는 종목을 종목코드 순으로 섞음) → 음수 순."""

    __slots__ = ("pos", "pos_idx", "zero_act", "idle", "neg", "neg_idx", "universe")

    def __init__(self, pos: list[str], zero_act: list[str], idle: list[str], neg: list[str], universe) -> None:
        self.pos, self.zero_act, self.idle, self.neg = pos, zero_act, idle, neg
        self.pos_idx = {s: r for r, s in enumerate(pos)}
        self.neg_idx = {s: r for r, s in enumerate(neg)}
        self.universe = universe

    def rank(self, s: str) -> int | None:
        if self.universe is None or s not in self.universe:
            return None
        r = self.pos_idx.get(s)
        if r is not None:
            return r + 1
        r = self.neg_idx.get(s)
        nz = len(self.zero_act) + len(self.idle)
        if r is not None:
            return len(self.pos) + nz + r + 1
        return len(self.pos) + bisect_left(self.idle, s) + bisect_left(self.zero_act, s) + 1


def fmt_num(v: Any, unit: str) -> str:
    if v is None:
        return "알 수 없음"
    if unit == "원":
        return f"{int(round(v)):,}원"
    if unit == "비율":
        # 화면(JS Math.round)과 같은 반올림(0.5 올림)으로 문장과 숫자 카드가 같은 값을 보이게 한다
        return f"{math.floor(v * 100 + 0.5):.0f}%"
    if unit in ("%", "%p"):
        return f"{v:+.2f}{unit}"
    if unit == "배":
        return f"{v:.2f}배"
    if unit == "위":
        return f"{int(v)}위"
    if isinstance(v, float) and math.isfinite(v):
        return f"{v:,.2f}{unit}"
    return f"{v}{unit}"
