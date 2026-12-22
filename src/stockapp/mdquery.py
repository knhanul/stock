"""로컬(SQLite)과 NAS 를 하나의 연속 시계열로 합치는 통합 조회(STOCK-04).

- 실시간 화면의 핵심 경로는 이 모듈을 쓰지 않는다(로컬만 읽음). 과거 분석 조회에서만 쓴다.
- 같은 자료의 식별키는 자료 유형의 전체 키다(예: 일별 = 지표·공급처·거래일·가격 조정 방식, 분봉 = 거래일·종목·분).
  가격 조정 방식이 다르면 같은 날이라도 다른 행이다(합치지 않음).
- 같은 키가 양쪽에 있으면 정해진 순서로 하나를 고른다: 확정(is_final=1) > 공급처 우선순위 > 수정 버전(revision) 높은 쪽 > 늦게 받은 쪽(fetched_at).
  값이 다르면 덮어쓰지 않고 conflicts 에 양쪽 값과 출처를 남긴다.
- 형성 중인 분봉(로컬 오늘 마지막 분, final=False)과 확정 분봉을 구분한다.
- NAS 가 오프라인이면 로컬로 낼 수 있는 범위와 못 낸 구간(missing)을 함께 돌려준다(오류로 전체를 실패시키지 않음).
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any, Callable, Iterable

from .live import dayprofile

MAX_MINUTE_DAYS = 31
MAX_RANGE_DAYS = 370        # read_minute_range 한 번에(31일씩 나눠 읽음)


def pick(a: dict[str, Any], b: dict[str, Any], provider_rank: dict[str, int] | None = None) -> tuple[dict[str, Any], str]:
    """같은 키의 두 행 중 하나를 고르고 이유를 돌려준다."""
    fa, fb = int(a.get("is_final", 1) or 0), int(b.get("is_final", 1) or 0)
    if fa != fb:
        return (a, "확정 자료 우선") if fa > fb else (b, "확정 자료 우선")
    rk = provider_rank or {}
    ra, rb = rk.get(a.get("provider_id") or a.get("src") or "", 99), rk.get(b.get("provider_id") or b.get("src") or "", 99)
    if ra != rb:
        return (a, "공급처 우선순위") if ra < rb else (b, "공급처 우선순위")
    va, vb = int(a.get("revision") or 0), int(b.get("revision") or 0)
    if va != vb:
        return (a, "수정 버전 높은 쪽") if va > vb else (b, "수정 버전 높은 쪽")
    ta, tb = int(a.get("fetched_at") or 0), int(b.get("fetched_at") or 0)
    if ta != tb:
        return (a, "늦게 받은 쪽") if ta > tb else (b, "늦게 받은 쪽")
    return a, "같은 조건(로컬 우선)"


def merge(local: Iterable[dict[str, Any]], remote: Iterable[dict[str, Any]], key: tuple[str, ...], value_cols: tuple[str, ...], *,
          provider_rank: dict[str, int] | None = None) -> dict[str, Any]:
    """두 저장소 행을 키로 합친다. 반환: rows(키 순서), conflicts(값이 달랐던 키), sources(행마다 출처 local·nas·both)."""
    L = {tuple(r[k] for k in key): r for r in local}
    R = {tuple(r[k] for k in key): r for r in remote}
    rows, conflicts = [], []
    for k in sorted(set(L) | set(R)):
        a, b = L.get(k), R.get(k)
        if a is not None and b is not None:
            chosen, why = pick(a, b, provider_rank)
            if any(a.get(c) != b.get(c) for c in value_cols):
                conflicts.append({"key": dict(zip(key, k)), "local": {c: a.get(c) for c in value_cols}, "nas": {c: b.get(c) for c in value_cols},
                                  "chosen": "local" if chosen is a else "nas", "reason": why})
            rows.append({**chosen, "_src": "both", "_chosen": "local" if chosen is a else "nas"})
        elif a is not None:
            rows.append({**a, "_src": "local"})
        else:
            rows.append({**b, "_src": "nas"})  # type: ignore[dict-item]
    return {"rows": rows, "conflicts": conflicts}


def split_plan(start: str, end: str, local_dates: Iterable[str], *, max_days: int = MAX_MINUTE_DAYS) -> list[dict[str, str]]:
    """기간을 저장소별 구간으로 나눈다: 로컬에 있는 날은 OVH, 나머지 평일은 NAS(한 구간 최대 max_days 일).
    휴장일 여부는 모르므로 로컬에 없는 평일은 모두 NAS 에 물어본다."""
    have, out = set(local_dates), []
    d, last = date.fromisoformat(start), date.fromisoformat(end)
    while d <= last:
        s = d.isoformat()
        store = "local" if s in have else "nas" if d.weekday() < 5 else None
        if store:
            cur = out[-1] if out else None
            if cur and cur["store"] == store and (d - date.fromisoformat(cur["from"])).days < max_days:
                cur["to"] = s
            else:
                out.append({"store": store, "from": s, "to": s})
        d += timedelta(days=1)
    return out


MIN_COLS = ("date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "session", "avail")


def read_minute_bars(symbol: str, start: str, end: str, *, local_path: str | None, nas_query: Callable[[str, tuple], list[tuple]] | None,
                     now_date: str | None = None, forming_t: int | None = None, max_days: int = MAX_MINUTE_DAYS) -> dict[str, Any]:
    """토스 1분봉 통합 조회: 로컬 toss.db 에 있는 날은 로컬, 없는 날은 NAS(toss_bars_1m). 범위는 max_days 일 이하.
    now_date·forming_t: 오늘 아직 형성 중인 분(이 분 이후는 is_final=0 으로 표시)."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b < a or (b - a).days > max_days:
        raise ValueError(f"기간은 {max_days}일 이하로 좁혀 주세요")
    local_rows: list[dict[str, Any]] = []
    local_dates: set[str] = set()
    local_error = None
    if local_path:
        try:
            con = sqlite3.connect(f"file:{local_path}?mode=ro", uri=True, timeout=1.0)
            try:
                gone = set(dayprofile.purged_dates(con))      # 정리한(정리 중인) 날은 로컬에 일부가 남아 있어도 NAS 가 기준
                for r in con.execute(f"SELECT {', '.join(MIN_COLS)} FROM toss_bars_1m WHERE date BETWEEN ? AND ? AND symbol=? ORDER BY date, t",
                                     (start, end, symbol)):
                    d = dict(zip(MIN_COLS, r))
                    if d["date"] in gone:
                        continue
                    d["is_final"] = 0 if (now_date and d["date"] == now_date and forming_t is not None and d["t"] >= forming_t) else 1
                    local_rows.append(d)
                    local_dates.add(d["date"])
            finally:
                con.close()
        except sqlite3.Error as e:
            local_rows, local_dates, local_error = [], set(), f"{type(e).__name__}: {str(e)[:80]}"
    remote_rows: list[dict[str, Any]] = []
    nas_state = "not_used"
    missing: list[tuple[str, str]] = []
    segs = split_plan(start, end, local_dates, max_days=max_days)
    want = [x for x in segs if x["store"] == "nas"]
    if nas_query is not None:
        try:
            # 로컬이 모두 가진 기간이면 NAS 에 묻지 않는다. 로컬에 없는 구간만 나눠 묻는다
            for x in want:
                for r in nas_query("SELECT date, symbol, t, o, h, l, c, volume, value, session, avail FROM toss_bars_1m "
                                   "WHERE symbol=%s AND date BETWEEN %s AND %s ORDER BY date, t", (symbol, x["from"], x["to"])):
                    d = dict(zip(MIN_COLS, r))
                    d["date"] = str(d["date"])[:10]
                    d["is_final"] = 1
                    if d["date"] in local_dates:
                        continue  # 겹치는 날은 로컬이 기준(중복 제거)
                    remote_rows.append(d)
            nas_state = "ok" if want else "not_needed"
        except Exception as e:  # noqa: BLE001 — NAS 오프라인: 로컬 범위만 + 누락 구간
            nas_state, remote_rows = f"offline: {type(e).__name__}", []
    m = merge(local_rows, remote_rows, ("date", "t"), ("o", "h", "l", "c", "volume"))
    have = sorted({r["date"] for r in m["rows"]})
    if nas_state not in ("ok", "not_needed"):
        # 로컬에 없는 평일 구간을 '확인 못 함'으로(휴장일 여부는 모름)
        d, run = a, None
        while d <= b:
            s = d.isoformat()
            if d.weekday() < 5 and s not in local_dates:
                run = [s, s] if run is None else [run[0], s]
            elif run is not None and d.weekday() < 5:
                missing.append((run[0], run[1]))
                run = None
            d += timedelta(days=1)
        if run is not None:
            missing.append((run[0], run[1]))
    return {"symbol": symbol, "start": start, "end": end, "rows": m["rows"], "conflicts": m["conflicts"], "dates": have,
            "local_dates": sorted(local_dates), "nas": nas_state, "missing": missing,
            "segments": segs, "source": "toss", "local_error": local_error,
            "note": "NAS 가 연결되지 않아 로컬 범위만" if nas_state.startswith("offline") else ""}


def read_minute_range(symbol: str, start: str, end: str, **kw: Any) -> dict[str, Any]:
    """긴 기간의 토스 1분봉: 31일씩 나눠 읽어 이어 붙인다. 못 읽은 구간은 missing 에 남긴다(자료 없음으로 보지 않음).
    키움 분봉(stockapp.db·NAS bars_1m)은 산출 기준이 달라 섞지 않는다."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b < a or (b - a).days > MAX_RANGE_DAYS:
        raise ValueError(f"기간은 {MAX_RANGE_DAYS}일 이하로 좁혀 주세요")
    out: dict[str, Any] = {"symbol": symbol, "start": start, "end": end, "rows": [], "conflicts": [], "dates": [], "local_dates": [], "missing": [],
                           "segments": [], "source": "toss", "nas": "not_needed", "local_error": None, "note": ""}
    while a <= b:
        z = min(b, a + timedelta(days=MAX_MINUTE_DAYS - 1))
        r = read_minute_bars(symbol, a.isoformat(), z.isoformat(), **kw)
        for k in ("rows", "conflicts", "dates", "local_dates", "missing", "segments"):
            out[k] += r[k]
        if r["nas"] != "not_needed" and not str(out["nas"]).startswith("offline"):
            out["nas"] = r["nas"]
        out["local_error"] = out["local_error"] or r["local_error"]
        out["note"] = out["note"] or r["note"]
        a = z + timedelta(days=1)
    return out
