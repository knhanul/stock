"""토스 1분봉 하루치를 OVH(toss.db)와 NAS(toss_bars_1m)에서 자세히 대조한다. 읽기 전용.

1단계: 종목별 집계(건수·고유 분·시각/가격/거래량 합·빈 값 수)를 300종목씩 양쪽에서 비교 — 건수와 합 두 개만 보는 기존 대조보다 촘촘하다.
2단계: 집계가 다른 종목만 행 단위로 읽어 원인을 나눈다.
"""

from __future__ import annotations

import sqlite3
from datetime import date as _date, timedelta
from typing import Any, Callable

from ..mdnas import timed_query

TABLE = "toss_bars_1m"
VAL = ("o", "h", "l", "c", "volume", "value", "session")
COLS = ("symbol", "t", *VAL, "avail")
CHUNK, DETAIL_CHUNK = 300, 20
SAMPLES = 12
KIND_KO = {
    "missing": "NAS 에 없는 행", "extra": "NAS 에만 있는 행", "duplicate": "고유키 중복", "value": "값 차이(NAS 가 더 최근)", "revised": "수정된 값(OVH 가 더 최근)",
    "avail": "수신 시각만 다름", "null_zero": "빈 값과 0 차이", "time_shift": "시각 어긋남", "date_shift": "날짜 어긋남", "changing": "검증 중 OVH 자료 변경"}
FIXABLE = ("missing", "value", "revised", "avail", "null_zero")   # 다시 보내면 맞춰지는 차이
_AGG = ("COUNT(*), COUNT(DISTINCT t), SUM(t), SUM(o), SUM(h), SUM(l), SUM(c), SUM(volume), SUM(value), SUM(avail), SUM(c*t), SUM(volume*t), "
        "SUM(CASE WHEN session='krx' THEN 1 ELSE 0 END), SUM(CASE WHEN o IS NULL OR h IS NULL OR l IS NULL OR c IS NULL OR volume IS NULL OR value IS NULL THEN 1 ELSE 0 END)")

Q = Callable[[str, tuple], list[tuple]]


def nas_q(nas: Any, limit_s: float, killer: Any) -> Q:
    return lambda sql, p: timed_query(nas, sql, p, limit_s=limit_s, killer=killer)


def local_q(con: sqlite3.Connection) -> Q:
    return lambda sql, p: con.execute(sql.replace("%s", "?"), p).fetchall()


def aggregates(q: Q, day: str, syms: list[str]) -> dict[str, tuple[int, ...]]:
    if not syms:
        return {}
    ph = ", ".join(["%s"] * len(syms))
    return {str(r[0]): tuple(int(x or 0) for x in r[1:])
            for r in q(f"SELECT symbol, {_AGG} FROM {TABLE} WHERE date=%s AND symbol IN ({ph}) GROUP BY symbol", (day, *syms))}


def symbols(q: Q, day: str) -> list[str]:
    return sorted(str(r[0]) for r in q(f"SELECT DISTINCT symbol FROM {TABLE} WHERE date=%s", (day,)))


def _num(v: Any) -> Any:
    return v if v is None or isinstance(v, str) else int(v)


def _detail(q: Q, day: str, syms: list[str]) -> dict[str, dict[int, tuple]]:
    ph = ", ".join(["%s"] * len(syms))
    out: dict[str, dict[int, tuple]] = {s: {} for s in syms}
    for r in q(f"SELECT {', '.join(COLS)} FROM {TABLE} WHERE date=%s AND symbol IN ({ph})", (day, *syms)):
        out[str(r[0])][int(r[1])] = tuple(_num(x) for x in r[2:])
    return out


def _shift(loc: dict[int, tuple], nas: dict[int, tuple]) -> tuple[int, int]:
    """NAS 쪽 시각이 통째로 같은 간격만큼 밀려 있는지: (간격 분, 맞는 행 수). 제자리에서 절반 이상 맞으면 어긋남으로 보지 않는다."""
    if len(loc) < 5 or 2 * sum(1 for t, v in loc.items() if t in nas and nas[t][:6] == v[:6]) >= len(loc):
        return 0, 0
    best = (0, 0)
    for first in sorted(loc)[:3]:
        for t2, v in nas.items():
            k = t2 - first
            if k == 0 or v[:6] != loc[first][:6]:
                continue
            n = sum(1 for t, x in loc.items() if (t + k) in nas and nas[t + k][:6] == x[:6])
            if n > best[1]:
                best = (k, n)
    return best if best[1] >= 0.8 * len(loc) else (0, 0)


def classify_symbol(sym: str, loc: dict[int, tuple], nas: dict[int, tuple]) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """한 종목의 행 단위 차이 → 유형별 건수와 표본."""
    c = dict.fromkeys(KIND_KO, 0)
    ex: list[dict[str, Any]] = []
    k, n = _shift(loc, nas)
    if n:
        c["time_shift"] = n
        return c, [{"kind": "time_shift", "symbol": sym, "t": min(loc), "note": f"NAS 쪽이 {k:+d}분 어긋남({n}행)"}]
    miss = {t: v for t, v in loc.items() if t not in nas}
    extra = {t: v for t, v in nas.items() if t not in loc}
    for kind, rows in (("missing", miss), ("extra", extra)):
        c[kind] = len(rows)
        if rows:
            ex.append({"kind": kind, "symbol": sym, "t": min(rows), "note": f"{len(rows)}행"})
    for t in loc.keys() & nas.keys():
        a, b = loc[t], nas[t]
        if a == b:
            continue
        diff = [i for i in range(len(VAL)) if a[i] != b[i]]
        if not diff:
            kind = "avail"
        elif all({a[i], b[i]} == {None, 0} for i in diff):
            kind = "null_zero"
        else:
            kind = "revised" if (a[-1] or 0) > (b[-1] or 0) else "value"
        if c[kind] == 0:
            i = diff[0] if diff else len(VAL)
            ex.append({"kind": kind, "symbol": sym, "t": t, "column": (*VAL, "avail")[i], "ovh": a[i], "nas": b[i]})
        c[kind] += 1
    return c, ex


def compare_day(lq: Q, nq: Q, day: str, *, only: list[str] | None = None, on_step: Callable[[int, int], None] | None = None,
                expect: dict[str, tuple] | None = None) -> dict[str, Any]:
    """하루 대조. only 가 있으면 그 종목만. expect 를 넘기면 일치한 종목의 OVH 집계를 담아 준다(삭제 직전 재확인용)."""
    counts = dict.fromkeys(KIND_KO, 0)
    samples: list[dict[str, Any]] = []
    bad: dict[str, list[str]] = {}
    ln = nn = 0
    syms = sorted(only) if only is not None else sorted(set(symbols(lq, day)) | set(symbols(nq, day)))
    for i in range(0, len(syms), CHUNK):
        part = syms[i:i + CHUNK]
        a, b = aggregates(lq, day, part), aggregates(nq, day, part)
        diff = [s for s in part if a.get(s) != b.get(s)]
        for x in a.values():
            counts["duplicate"] += x[0] - x[1]
            ln += x[0]
        for x in b.values():
            counts["duplicate"] += x[0] - x[1]
            nn += x[0]
        for j in range(0, len(diff), DETAIL_CHUNK):
            ds = diff[j:j + DETAIL_CHUNK]
            la, na = _detail(lq, day, ds), _detail(nq, day, ds)
            for s in ds:
                c, ex = classify_symbol(s, la[s], na[s])
                if not na[s] and la[s]:       # 이 날에는 하나도 없음: 앞뒤 날짜로 잘못 들어갔는지
                    for k in (-1, 1):
                        od = (_date.fromisoformat(day) + timedelta(days=k)).isoformat()
                        o = aggregates(nq, od, [s]).get(s)
                        if o and o == a.get(s):
                            c["date_shift"], c["missing"] = len(la[s]), 0
                            ex = [{"kind": "date_shift", "symbol": s, "t": None, "note": f"NAS {od} 에 같은 자료 {len(la[s])}행"}]
                            break
                if not any(c.values()):       # 집계 뒤 행이 바뀌어 지금은 같음
                    c["changing"] = 1
                bad[s] = [k for k, v in c.items() if v]
                for k, v in c.items():
                    counts[k] += v
                samples += ex[:max(0, SAMPLES - len(samples))]
        # 검증하는 동안 OVH 가 바뀌었는지: 이 묶음의 집계를 다시 본다
        a2 = aggregates(lq, day, part)
        for s in part:
            if a2.get(s) != a.get(s):
                counts["changing"] += 1
                bad[s] = sorted({*bad.get(s, []), "changing"})
            elif expect is not None and s not in bad and s in a:
                expect[s] = a[s]
        if on_step:
            on_step(min(i + CHUNK, len(syms)), len(syms))
    kinds = {k for k, v in counts.items() if v}
    if ln == 0:
        state = "empty_local"
    elif not kinds:
        state = "ok"
    elif "changing" in kinds:
        state = "changing"
    elif kinds <= set(FIXABLE):
        state = "fixable"
    else:
        state = "mismatch"
    return {"date": day, "state": state, "local_rows": ln, "nas_rows": nn, "symbols": len(syms), "counts": counts, "samples": samples,
            "resend": sorted(s for s, k in bad.items() if set(k) & set(FIXABLE)), "bad_symbols": len(bad)}
