"""합성 시장 생성기. 실제 종목·가격과 무관한 가상 종목(9xxxxx)과 1분봉을 결정적으로 만든다.

포함한 장면(시험·화면 확인용)
- 오늘(2026-12-17): 조선 테마 확산과 주도주 교체, ORB 사례(900402, 첫 5분 10,000~10,300원 → 9:12 거래 2배·돌파),
  반도체 단일 종목 쏠림(900101), 바이오 눌림목 반등(900301), AI 고점 돌파 실패(900502), 2차전지 거래정지 30분(900203)
- 과거: 날짜별 무작위 테마 점화, 신규 상장(900611, 12-07), 상장폐지(900311, 12-09 이후), 테마 편입 변경(900506 → 조선, 12-10),
  수신 공백(12-10 10:30~10:34, 900401·900402)
- 분봉은 완성 후 bar_latency_s 뒤에 이용 가능(avail). 오늘 자료도 미리 만들지만 시계가 지나기 전에는 보이지 않는다.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .timeutil import KST, MINUTES, day_open_ts

DATA_VERSION = "synth-v1"

THEMES = {
    "T01": "반도체", "T02": "2차전지", "T03": "바이오", "T04": "조선", "T05": "AI소프트웨어", "T06": "방산",
}

# (코드, 이름, 종류, 기준가, 기준 거래량/분, 소속 테마, 상장일, 폐지일)
_U = [
    ("900101", "합성반도체A", "stock", 52000, 9000, ["T01"]), ("900102", "합성반도체B", "stock", 18300, 12000, ["T01"]),
    ("900103", "합성반도체C", "stock", 7400, 15000, ["T01"]), ("900104", "합성반도체D", "stock", 31200, 6000, ["T01"]),
    ("900105", "합성반도체E", "stock", 4150, 20000, ["T01", "T05"]),
    ("900201", "합성배터리A", "stock", 61000, 5000, ["T02"]), ("900202", "합성배터리B", "stock", 23800, 7000, ["T02"]),
    ("900203", "합성배터리C", "stock", 12650, 9000, ["T02"]), ("900204", "합성배터리D", "stock", 8890, 11000, ["T02"]),
    ("900301", "합성바이오A", "stock", 15400, 8000, ["T03"]), ("900302", "합성바이오B", "stock", 33100, 4000, ["T03"]),
    ("900303", "합성바이오C", "stock", 6120, 14000, ["T03"]), ("900304", "합성바이오D", "stock", 2890, 25000, ["T03"]),
    ("900311", "합성바이오폐지", "stock", 3510, 10000, ["T03"]),
    ("900401", "합성조선A", "stock", 24500, 9000, ["T04"]), ("900402", "합성조선B", "stock", 10000, 12000, ["T04"]),
    ("900403", "합성조선C", "stock", 41200, 5000, ["T04"]), ("900404", "합성조선D", "stock", 7650, 13000, ["T04"]),
    ("900405", "합성조선E", "stock", 13900, 8000, ["T04", "T06"]),
    ("900501", "합성AI A", "stock", 27300, 7000, ["T05"]), ("900502", "합성AI B", "stock", 9480, 14000, ["T05"]),
    ("900503", "합성AI C", "stock", 46800, 4000, ["T05"]), ("900504", "합성AI D", "stock", 5230, 18000, ["T05"]),
    ("900506", "합성해양플랜트", "stock", 8150, 9000, ["T06"]),
    ("900601", "합성방산A", "stock", 38900, 5000, ["T06"]), ("900602", "합성방산B", "stock", 16200, 8000, ["T06"]),
    ("900603", "합성방산C", "stock", 6980, 12000, ["T06"]),
    ("900611", "합성AI신규", "stock", 21000, 16000, ["T05"]),
    ("900701", "합성유통A", "stock", 11200, 6000, []), ("900702", "합성식품A", "stock", 19800, 4000, []),
    ("900703", "합성건설A", "stock", 5340, 9000, []), ("900704", "합성금융A", "stock", 8760, 10000, []),
    ("900801", "합성반도체ETF", "etf", 12500, 30000, []), ("900802", "합성레버리지ETF", "etf", 8400, 45000, []),
    ("900901", "합성조선우", "preferred", 9100, 3000, []), ("900951", "합성스팩1호", "spac", 2050, 6000, []),
    ("900990", "합성미분류", "unclassified", 3300, 7000, []),
]
LISTED = {"900611": "2026-12-07"}
DELISTED = {"900311": "2026-12-09"}          # 이 날까지 거래, 다음 날부터 없음
MEMBERSHIP_CHANGE = [("T04", "900506", "2026-12-10")]  # 조선 편입(이전엔 방산만)
GAP = ("2026-12-10", ["900401", "900402"], 90, 94)   # 10:30~10:34 수신 공백
HALT = ("2026-12-17", "900203", 240, 269)             # 13:00~13:29 거래정지(무체결)
TODAY = "2026-12-17"
FIRST_DAY = "2026-11-24"


def trading_days() -> list[str]:
    d = date.fromisoformat(FIRST_DAY)
    out = []
    while d <= date.fromisoformat(TODAY):
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def tick(p: float) -> int:
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return max(t, int(round(p / t)) * t)
    return int(round(p / 1000)) * 1000


def _rng(*parts) -> random.Random:
    h = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))


def _profile(m: int) -> float:
    """장중 거래량 U자형."""
    x = m / (MINUTES - 1)
    return 0.55 + 1.9 * math.exp(-x * 9) + 0.9 * math.exp(-(1 - x) * 12)


@dataclass
class Universe:
    symbols: list[dict]
    membership: list[dict]


def universe() -> Universe:
    syms, mem = [], []
    for code, name, kind, *_rest, themes in [(u[0], u[1], u[2], u[3], u[4], u[5]) for u in _U]:
        syms.append({"symbol": code, "name": name, "kind": kind, "market": "합성KOSPI" if kind != "etf" else "합성ETF",
                     "listed_date": LISTED.get(code, FIRST_DAY), "delisted_date": DELISTED.get(code), "origin": "synthetic"})
        for t in themes:
            mem.append({"theme_id": t, "symbol": code, "valid_from": LISTED.get(code, FIRST_DAY), "valid_to": None})
    for t, s, d in MEMBERSHIP_CHANGE:
        mem.append({"theme_id": t, "symbol": s, "valid_from": d, "valid_to": None})
    return Universe(syms, mem)


def _day_events(d: str, days: list[str]) -> dict:
    """날짜별 장면: {theme: (start_m, strength, leader)}, {symbol: [(start_m, dur, ret, volx)]}."""
    r = _rng("events", d)
    th: dict[str, tuple] = {}
    sym: dict[str, list] = {}
    if d == TODAY:
        th["T04"] = (10, 0.035, "900401", 90, "900403")   # 조선: 9:10 점화, 10:30 주도주 교체
        sym["900101"] = [(20, 25, 0.08, 6.0)]            # 반도체 단일 종목 쏠림
        sym["900301"] = [(15, 45, 0.04, 2.5), (60, 40, -0.018, 0.5), (105, 30, 0.03, 2.0)]  # 눌림목 반등
        sym["900502"] = [(118, 4, 0.03, 3.0), (124, 10, -0.04, 2.0)]  # 고점 돌파 실패
        th["T06"] = (200, 0.012, "900601", None, None)
    else:
        for t in r.sample(sorted(THEMES), 2):
            start = r.choice([5, 12, 30, 60, 120, 200])
            th[t] = (start, r.uniform(-0.01, 0.04), None, None, None)
        for _ in range(3):
            s = r.choice([u[0] for u in _U if u[2] == "stock"])
            sym.setdefault(s, []).append((r.randint(6, 300), r.randint(5, 40), r.uniform(-0.04, 0.06), r.uniform(1.5, 4.0)))
    return {"themes": th, "symbols": sym}


def generate(bar_latency_s: int = 2, seed: int = 20261217):
    """(universe, trading_days, bars rows, prev_close rows, index rows, gaps rows) 생성."""
    days = trading_days()
    uni = universe()
    info = {u[0]: u for u in _U}
    prev_close = {u[0]: float(u[3]) for u in _U}
    bars, pcs, idx, gaps = [], [], [], []
    for di, d in enumerate(days):
        ev = _day_events(d, days)
        rm = _rng(seed, "mkt", d)
        mkt_drift = rm.uniform(-0.012, 0.014) / MINUTES
        mkt = [rm.gauss(mkt_drift, 0.0006) for _ in range(MINUTES)]
        theme_r: dict[str, list[float]] = {}
        for t in THEMES:
            rt = _rng(seed, "theme", t, d)
            series = [rt.gauss(0, 0.0005) for _ in range(MINUTES)]
            if t in ev["themes"]:
                start, strength, *_ = ev["themes"][t]
                for m in range(start, min(MINUTES, start + 40)):
                    series[m] += strength / 40
                for m in range(min(MINUTES, start + 180), min(MINUTES, start + 260)):
                    series[m] -= strength * 0.4 / 80
            theme_r[t] = series
        open_ts = day_open_ts(d)
        index_val = 2500.0 * (1 + 0.0) if di == 0 else idx_last
        idx_rets = [0.0] * MINUTES
        idx_w = [0.0] * MINUTES
        for code, name, kind, base_p, base_v, themes in _U:
            if LISTED.get(code, FIRST_DAY) > d or (code in DELISTED and d > DELISTED[code]):
                continue
            pc = prev_close[code]
            if d == TODAY and code == "900402":
                pc = 9950.0  # 이야기 사례: 전일 종가 9,950원
            pcs.append((code, d, int(pc)))
            rs = _rng(seed, "sym", code, d)
            beta = 0.6 + (int(code[-1]) % 5) * 0.15
            price = pc * (1 + rs.gauss(0, 0.004))
            if d == TODAY and code == "900402":
                price = 10000.0
            sym_ev = ev["symbols"].get(code, [])
            th_ev = [(t, ev["themes"][t]) for t in themes if t in ev["themes"]]
            for m in range(MINUTES):
                r = beta * mkt[m] + sum(theme_r[t][m] for t in themes) / max(1, len(themes)) + rs.gauss(0, 0.0012 if kind != "etf" else 0.0006)
                volx = 1.0
                for (st, dur, ret, vx) in sym_ev:
                    if st <= m < st + dur:
                        r += ret / dur
                        volx *= vx
                for t, (st, strength, leader, switch_m, leader2) in th_ev:
                    if st <= m < st + 60 and strength > 0.02:
                        lead = leader2 if (switch_m and m >= switch_m) else leader
                        if code == lead:
                            r += strength * 0.5 / 60
                            volx *= 2.6
                        else:
                            volx *= 1.5
                    if switch_m and leader2 == code and switch_m <= m < switch_m + 60:
                        r += 0.03 / 60
                        volx *= 2.2
                if kind == "etf" and code == "900801":
                    r = sum(theme_r["T01"][m:m + 1]) * 1.0 + mkt[m]
                o = price
                c = price * (1 + r)
                if d == TODAY and code == "900402":
                    c = _orb_close(m, o, rs)
                hi = max(o, c) * (1 + abs(rs.gauss(0, 0.0012)))
                lo = min(o, c) * (1 - abs(rs.gauss(0, 0.0012)))
                if d == TODAY and code == "900402" and m < 5:
                    hi, lo = min(max(o, c) * 1.001, 10300), max(min(o, c) * 0.999, 10000)
                    if m == 3:
                        hi = 10300
                    if m == 0:
                        lo = 10000
                vol = max(1, int(base_v * _profile(m) * volx * rs.uniform(0.7, 1.3)))
                if d == TODAY and code == "900402":
                    vol = int(base_v * _profile(m) * (2.4 if 12 <= m < 20 else 1.0) * rs.uniform(0.9, 1.1))
                ot, ct, ht, lt = tick(o), tick(c), tick(hi), tick(lo)
                ht, lt = max(ht, ot, ct), min(lt, ot, ct)
                price = c
                halted = d == HALT[0] and code == HALT[1] and HALT[2] <= m <= HALT[3]
                in_gap = d == GAP[0] and code in GAP[1] and GAP[2] <= m <= GAP[3]
                if halted:
                    continue
                ts = open_ts + 60 * m
                avail = ts + 60 + bar_latency_s
                if not in_gap:
                    bars.append((code, d, m, ts, ot, ht, lt, ct, vol, ct * vol, avail))
                if kind == "stock":
                    w = pc * base_v
                    idx_rets[m] += w * r
                    idx_w[m] += w
            prev_close[code] = price
        for m in range(MINUTES):
            index_val *= 1 + (idx_rets[m] / idx_w[m] if idx_w[m] else 0)
            idx.append((d, m, open_ts + 60 * m, round(index_val, 2), open_ts + 60 * m + 60 + bar_latency_s))
        idx_last = index_val
        if d == GAP[0]:
            for s in GAP[1]:
                gaps.append((d, s, GAP[2], GAP[3], "subscription_gap", "수신 공백(복구하지 않음): 이 구간 분봉 없음"))
        if d == HALT[0]:
            gaps.append((d, HALT[1], HALT[2], HALT[3], "halt", "거래정지(무체결): 다른 종목은 정상 수신"))
    return uni, days, bars, pcs, idx, gaps


def _orb_close(m: int, o: float, rs) -> float:
    """ORB 사례 종목: 첫 5분 10,000~10,300 → 9:12 돌파(거래 2배) → 9:30까지 10,300 위 유지 → 완만한 흐름."""
    path = {0: 10080, 1: 10150, 2: 10220, 3: 10260, 4: 10180}
    if m in path:
        return path[m]
    if m < 12:
        return 10150 + (m % 3) * 30
    if m == 12:
        return 10380
    if m < 30:
        return 10380 + (m - 12) * 12 + rs.uniform(-20, 20)
    return o * (1 + rs.gauss(0.00005, 0.0012))
