"""비슷했던 날 '이후' 국내 시장의 실제 움직임. 유사도 선정이 끝난 뒤에만 부른다(선정에는 쓰지 않음).

시작점: 장전·장중 = 직전 거래일 종가(1거래일 = 그날 종가까지), 장후 = 그날 종가(1거래일 = 다음 거래일 종가까지).
기준시각에 아직 알 수 없던 결과는 계산 불가로 둔다. 상승 비율은 과거 집계이며 미래 확률이 아니다.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from typing import Any

from . import calc
from .store import Bundle, Track

HORIZONS = (1, 3, 5, 10, 20)
SPAN = 20
MARKETS = ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ")


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or a <= 0 or b <= 0 else (b / a - 1) * 100


def after(b: Bundle, t: Track, d: str, phase: str, as_of: int) -> dict[str, Any] | None:
    """d 거래일 기준 이후 결과. 그날 지수 자료가 없으면 None."""
    p = bisect_left(t.dates, d)
    if p >= len(t.dates) or t.dates[p] != d:
        return None
    last = t.upto(as_of)
    v = t.f["value"]
    ohlc = b.ohlc.get((t.series_id, t.provider_id)) or {}
    o0 = p if phase == "post" else p - 1
    known = p <= last
    out: dict[str, Any] = {"base_date": t.dates[o0] if o0 >= 0 else None, "close": v[p] if known else None,
                           "open_close": _pct((ohlc.get(d) or (None,))[0], v[p]) if known else None, "prev_close": _pct(v[p - 1], v[p]) if known and p else None}
    ok = o0 >= 0
    for n in HORIZONS:
        e = o0 + n
        out[f"d{n}"] = _pct(v[o0], v[e]) if ok and e <= last and calc.gap_ok(t.ords, e, n) else None
    e = o0 + SPAN
    if ok and e <= last and calc.gap_ok(t.ords, e, SPAN) and v[o0] > 0:
        hi, lo, peak, mdd = v[o0], v[o0], v[o0], 0.0
        for k in range(o0 + 1, e + 1):
            _, h, l = ohlc.get(t.dates[k]) or (None, None, None)
            hi, lo = max(hi, v[k], h or 0), min(lo, v[k], l or math.inf)
            peak = max(peak, v[k])
            mdd = min(mdd, v[k] / peak - 1)
        out.update(max_up=(hi / v[o0] - 1) * 100, max_down=(lo / v[o0] - 1) * 100, mdd=mdd * 100)
    else:
        out.update(max_up=None, max_down=None, mdd=None)
    return out


def summarize(xs: list[float | None], flat: float, small: int) -> dict[str, Any]:
    v = [x for x in xs if x is not None]
    out: dict[str, Any] = {"n": len(xs), "valid": len(v), "small_sample": len(v) < small}
    if not v:
        return out
    up, down = sum(x > flat for x in v), sum(x < -flat for x in v)
    return {**out, "up": up, "down": down, "flat": len(v) - up - down, "up_ratio": up / len(v) * 100, "mean": sum(v) / len(v), "median": calc.median(v), "max": max(v),
            "min": min(v), "std": calc.stdev(v), "q10": calc.quantile(v, .1), "q25": calc.quantile(v, .25), "q75": calc.quantile(v, .75), "q90": calc.quantile(v, .9)}


KEYS = ("open_close", "prev_close", *(f"d{n}" for n in HORIZONS))


def table(rows: list[dict[str, Any] | None], flat: float, small: int) -> dict[str, Any]:
    return {k: summarize([None if r is None else r[k] for r in rows], flat, small) for k in KEYS}


# ====================================================================== 비교 그래프(이전 20일 + 과거 사례만 이후 20일)
def path(t: Track, i: int, fwd: int) -> dict[str, Any] | None:
    """i = 0일. 가격은 0일 = 100, 금리·0 이하 값이 낀 구간은 0일 대비 변화. fwd = 이후 몇 칸까지 보일지(현재는 0)."""
    a, z = max(0, i - SPAN), min(len(t.dates) - 1, i + fwd)
    if i - a < 5:
        return None
    w = t.f["value"][a:z + 1]
    base = t.f["value"][i]
    if t.kind == "flow":
        return None
    if t.kind == "price" and min(w) > 0:
        mode, y = "index", [x / base * 100 for x in w]
    else:
        mode, y = ("bp" if t.kind == "rate" else "diff"), [(x - base) * (100 if t.kind == "rate" else 1) for x in w]
    return {"mode": mode, "from": a - i, "y": [round(x, 2) for x in y], "date0": t.dates[i]}
