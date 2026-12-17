"""요약 통계. 유효 표본이 없으면 0이 아니라 '미측정'과 사유를 남긴다."""

from __future__ import annotations

import math
from typing import Any, Iterable

UNMEASURED = "미측정"


def percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("empty")
    # nearest-rank 방식
    k = max(1, math.ceil(q / 100.0 * len(sorted_vals)))
    return sorted_vals[k - 1]


def summarize(values: Iterable[float | None], *, unit: str, reason_if_empty: str) -> dict[str, Any]:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return {"status": UNMEASURED, "reason": reason_if_empty, "unit": unit, "n": 0}
    n = len(vals)
    med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    return {
        "status": "measured",
        "unit": unit,
        "n": n,
        "median": round(med, 3),
        "p95": round(percentile(vals, 95), 3),
        "max": round(vals[-1], 3),
        "min": round(vals[0], 3),
    }


def gaps(mono_ns: list[int]) -> list[float]:
    s = sorted(mono_ns)
    return [(b - a) / 1e9 for a, b in zip(s, s[1:])]
