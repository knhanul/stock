"""순수 계산. 값은 날짜순 목록이고, 계산할 수 없으면 (None, 이유)를 돌려준다. 결측을 0 으로 채우지 않는다."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right, insort
from typing import Any, Iterable, Sequence

R_SHORT = "자료 부족(기간만큼의 과거 자료 없음)"
R_GAP = "중간 자료 공백이 길어 기간 비교 불가"
R_NONPOS = "0 이하 가격이 있어 변화율 계산 부적절"
R_ZERO_VAR = "비교 기간의 값 변동이 없어 표준화 불가"
R_FEW = "비교 표본 부족"
R_UNIT = "금액 단위 미확인 — 단위가 필요한 계산에서 제외"

MAD_K = 1.4826          # 정규분포에서 MAD × 1.4826 = 표준편차
NEAR_ZERO = 1e-9


def median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def quantile(xs: Sequence[float], q: float) -> float:
    """선형 보간 분위수."""
    s = sorted(xs)
    p = (len(s) - 1) * q
    i = int(p)
    return s[i] if i + 1 >= len(s) else s[i] + (s[i + 1] - s[i]) * (p - i)


def stdev(xs: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def gap_ok(ords: Sequence[int], i: int, n: int) -> bool:
    """n 관측 전과의 달력 간격이 정상인지(연휴는 허용, 몇 주 빠진 자료는 불허)."""
    return ords[i] - ords[i - n] <= n * 1.6 + 12


def change(kind: str, v: Sequence[float], ords: Sequence[int], i: int, n: int) -> tuple[float | None, str | None]:
    """i 번째 관측의 n 관측 전 대비 변화. price: %, rate: bp, flow: n 일 누적 합."""
    if kind == "flow":
        if i - n + 1 < 0:
            return None, R_SHORT
        if n > 1 and not gap_ok(ords, i, n - 1):
            return None, R_GAP
        return math.fsum(v[i - n + 1:i + 1]), None
    if i - n < 0:
        return None, R_SHORT
    if not gap_ok(ords, i, n):
        return None, R_GAP
    a, b = v[i - n], v[i]
    if kind == "rate":
        return (b - a) * 100.0, None
    if a <= NEAR_ZERO or b <= NEAR_ZERO:
        return None, R_NONPOS
    return (b / a - 1.0) * 100.0, None


def realized_vol(kind: str, v: Sequence[float], ords: Sequence[int], i: int, n: int = 20) -> tuple[float | None, str | None]:
    """가격: 일간 로그수익률 표준편차 연율(%). 금리: 일간 bp 변화 표준편차(bp/일)."""
    if kind == "flow":
        return None, "수급에는 변동성을 계산하지 않음"
    if i - n < 0:
        return None, R_SHORT
    if not gap_ok(ords, i, n):
        return None, R_GAP
    w = v[i - n:i + 1]
    if kind == "rate":
        return stdev([(b - a) * 100.0 for a, b in zip(w, w[1:])]), None
    if min(w) <= NEAR_ZERO:
        return None, R_NONPOS
    return stdev([math.log(b / a) for a, b in zip(w, w[1:])]) * math.sqrt(252) * 100.0, None  # type: ignore[operator]


def disparity(kind: str, v: Sequence[float], ords: Sequence[int], i: int, n: int = 20) -> tuple[float | None, str | None]:
    """이동평균과의 거리. 가격: 이격도(%), 금리: 평균과의 차이(bp)."""
    if kind == "flow":
        return None, "수급에는 이동평균 이격을 쓰지 않음"
    if i - n + 1 < 0:
        return None, R_SHORT
    if not gap_ok(ords, i, n - 1):
        return None, R_GAP
    w = v[i - n + 1:i + 1]
    ma = math.fsum(w) / n
    if kind == "rate":
        return (v[i] - ma) * 100.0, None
    if min(w) <= NEAR_ZERO:
        return None, R_NONPOS
    return (v[i] / ma - 1.0) * 100.0, None


def extremes(kind: str, v: Sequence[float], i: int, n: int) -> dict[str, Any]:
    """최근 n 관측 고점·저점 대비. 금리는 bp, 가격은 %. 고점 대비는 0 이하, 저점 대비는 0 이상."""
    w = v[max(0, i - n + 1):i + 1]
    if kind == "flow" or len(w) < min(n, 20):
        return {"from_high": None, "from_low": None, "reason": R_SHORT if kind != "flow" else "수급에는 쓰지 않음"}
    hi, lo = max(w), min(w)
    if kind == "rate":
        return {"from_high": (v[i] - hi) * 100, "from_low": (v[i] - lo) * 100}
    if lo <= NEAR_ZERO:
        return {"from_high": None, "from_low": None, "reason": R_NONPOS}
    return {"from_high": (v[i] / hi - 1) * 100, "from_low": (v[i] / lo - 1) * 100}


def streak(kind: str, v: Sequence[float], i: int) -> int:
    """연속 상승(+)·하락(−) 일수. 수급은 연속 순매수(+)·순매도(−) 일수. 보합이면 0."""
    def sgn(k: int) -> int:
        d = v[k] if kind == "flow" else (v[k] - v[k - 1] if k > 0 else 0.0)
        return (d > 0) - (d < 0)
    s = sgn(i)
    if s == 0:
        return 0
    n, k = 0, i
    while k >= (0 if kind == "flow" else 1) and sgn(k) == s:
        n += 1
        k -= 1
    return n * s


def anomaly(cur: float | None, hist: Iterable[float | None], min_n: int) -> dict[str, Any]:
    """현재 값이 과거 분포(현재 제외, 그 시점 이전만)에서 어디쯤인지. 표본 부족·분산 0 이면 만들지 않는다."""
    if cur is None:
        return {"n": 0, "reason": "현재 값 없음"}
    h = [x for x in hist if x is not None]
    if len(h) < min_n:
        return {"n": len(h), "reason": f"{R_FEW}({len(h)}/{min_n})"}
    m, sd, md = sum(h) / len(h), stdev(h), median(h)
    mad = median([abs(x - md) for x in h])
    s = sorted(h)
    out: dict[str, Any] = {"n": len(h), "mean": m, "std": sd, "median": md, "mad": mad, "z": None, "rz": None,
                           "pct": (bisect_left(s, cur) + bisect_right(s, cur)) / 2 / len(s) * 100}
    if sd is not None and sd > NEAR_ZERO:
        out["z"] = (cur - m) / sd
    if mad > NEAR_ZERO:
        out["rz"] = (cur - md) / (MAD_K * mad)
    if out["z"] is None and out["rz"] is None:
        out["reason"] = R_ZERO_VAR
    return out


class RollingRobust:
    """직전 window 개 값(현재 제외)의 중앙값·MAD 로 현재 값을 표준화. add 순서대로만 쓰므로 미래 값이 섞일 수 없다."""

    def __init__(self, window: int = 250, min_n: int = 120) -> None:
        self.window, self.min_n = window, min_n
        self.q: list[float | None] = []
        self.s: list[float] = []

    def push(self, x: float | None) -> float | None:
        z = None
        if x is not None and len(self.s) >= self.min_n:
            s = self.s
            n = len(s)
            md = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
            mad = median([abs(y - md) for y in s])
            if mad > NEAR_ZERO:
                z = (x - md) / (MAD_K * mad)
        self.q.append(x)
        if x is not None:
            insort(self.s, x)
        if len(self.q) > self.window:
            old = self.q.pop(0)
            if old is not None:
                del self.s[bisect_left(self.s, old)]
        return z


def corr(a: Sequence[float], b: Sequence[float]) -> float | None:
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    sa, sb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    if sa <= NEAR_ZERO ** 2 or sb <= NEAR_ZERO ** 2:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(sa * sb)


def economic_changes(unit_kind: str, freq: str, rows: Sequence[tuple[str, float | None]]) -> dict[str, Any]:
    """rows = [(기준기간 시작일, 그 시점 최신 발표판 값)] 날짜순. index·level: 변화율, percent(이미 비율): %p 차이만.
    기준기간이 정확히 이어질 때만 계산한다(빠진 달을 건너뛰어 '전월'이라 하지 않음)."""
    by = {d[:7]: x for d, x in rows if x is not None}
    if not by:
        return {"reason": "발표 값 없음"}
    last = max(by)
    y, m = int(last[:4]), int(last[5:7])

    def back(k: int) -> float | None:
        t = y * 12 + (m - 1) - k
        return by.get(f"{t // 12:04d}-{t % 12 + 1:02d}")

    def diff(old: float | None) -> float | None:
        if old is None:
            return None
        if unit_kind == "percent":
            return by[last] - old
        return None if old <= NEAR_ZERO else (by[last] / old - 1) * 100
    out: dict[str, Any] = {"period": last, "value": by[last], "unit": "%p" if unit_kind == "percent" else "%"}
    if freq == "M":
        out.update(mom=diff(back(1)), yoy=diff(back(12)))
        tr = [back(k) for k in (3, 2, 1, 0)]
    elif freq == "Q":
        out.update(qoq=diff(back(3)), yoy=diff(back(12)))
        tr = [back(k) for k in (9, 6, 3, 0)]
    else:       # 주별: 직전 발표 대비와 4주 평균만
        vals = [x for _, x in rows if x is not None]
        out["value"] = vals[-1]
        out["period"] = [d for d, x in rows if x is not None][-1]
        out["wow"] = None if len(vals) < 2 or vals[-2] <= 0 else (vals[-1] / vals[-2] - 1) * 100
        out["avg4"] = sum(vals[-4:]) / 4 if len(vals) >= 4 else None
        return out
    if all(t is not None for t in tr):
        up = sum(b > a for a, b in zip(tr, tr[1:]))   # type: ignore[operator]
        out["trend"] = "상승" if up == 3 else "하락" if sum(b < a for a, b in zip(tr, tr[1:])) == 3 else "혼조"  # type: ignore[operator]
    return out
