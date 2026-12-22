"""지표별 특징값(md_feature_daily 한 행 = 한 관측일). 그 관측일까지의 자료만 쓰므로 분석 기준시각·모드와 무관하게 재사용한다."""

from __future__ import annotations

from datetime import date
from typing import Any, Sequence

from .. import mdcatalog
from . import calc

Z_WINDOW = 250
Z_MIN = 120
STEP_BACK = 20                      # r20·vol20·disp20 이 쓰는 과거 관측 수
LOOKBACK = STEP_BACK + Z_WINDOW     # 값 하나가 바뀌면 그 뒤 이만큼의 행이 영향을 받는다
VALS = ("r1", "r5", "r20", "vol20", "disp20")
COLS = ("value", "avail_at", *VALS, *(f"z_{k}" for k in VALS), "vr20", "src_revision", "src_state")


def kind_of(series_id: str) -> str | None:
    """price(변화율) · rate(bp) · flow(누적). 일별 지표만."""
    s = mdcatalog.SERIES_BY_ID.get(series_id)
    if s is None or s.frequency != "D" or s.store_kind == "economic":
        return None
    return {"RATE": "rate", "FLOW": "flow"}.get(s.category, "price")


def usable(series_id: str, v: float | None) -> bool:
    """값 자체가 계산에 쓸 수 있는지. 음수가 있을 수 없는 지표의 0 이하 값은 오류로 보고 뺀다(값을 고치지 않음)."""
    if v is None:
        return False
    s = mdcatalog.SERIES_BY_ID[series_id]
    return v > 0 or s.negative_allowed or s.category == "RATE"


def compute(kind: str, dates: Sequence[str], v: Sequence[float], volume: Sequence[float | None] | None = None,
            lo: int = 0, hi: int | None = None) -> list[dict[str, Any]]:
    """[lo, hi) 관측의 특징값. 표준화는 직전 250관측(현재 제외, 최소 120)의 중앙값·MAD."""
    n = len(v)
    hi = n if hi is None else min(hi, n)
    ords = [date.fromisoformat(d).toordinal() for d in dates]
    rob = {k: calc.RollingRobust(Z_WINDOW, Z_MIN) for k in VALS}
    out = []
    for i in range(max(0, lo - Z_WINDOW), hi):
        f = {"r1": calc.change(kind, v, ords, i, 1)[0], "r5": calc.change(kind, v, ords, i, 5)[0], "r20": calc.change(kind, v, ords, i, 20)[0],
             "vol20": calc.realized_vol(kind, v, ords, i)[0], "disp20": calc.disparity(kind, v, ords, i)[0]}
        z = {f"z_{k}": rob[k].push(f[k]) for k in VALS}
        if i < lo:
            continue
        vr = None
        if volume is not None and i >= 20 and volume[i] is not None:
            w = [x for x in volume[i - 20:i] if x is not None and x > 0]
            if len(w) >= 15 and volume[i] > 0:  # type: ignore[operator]
                vr = volume[i] / (sum(w) / len(w))  # type: ignore[operator]
        out.append({"obs_date": dates[i], "value": v[i], **f, **z, "vr20": vr})
    return out


def dirty_ranges(dates: Sequence[str], changed: Sequence[str]) -> list[tuple[int, int]]:
    """바뀐 원본 날짜 → 다시 계산할 행 범위(합친 것). 앞쪽 8행은 '다음 관측일 = 공개일'로 정하는 이용 가능 시각 때문."""
    from bisect import bisect_left

    out: list[list[int]] = []
    for i in sorted({bisect_left(dates, c) for c in changed}):
        a, b = max(0, i - 8), min(len(dates), i + LOOKBACK + 1)
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out if a < b]
