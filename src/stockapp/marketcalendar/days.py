"""지수 하루 요약(운영 DB mc_day). NAS 일봉(md_daily)과 지수 1분봉(toss_index_1m)을 읽어 하루 한 줄로 줄인다. 수집 워커·CLI 만 부른다.

- 분봉 원본을 운영 DB 로 옮기지 않는다. NAS 에서 하루 세 점(마감 30분 전·단일가 직전·종가)과 봉 수만 뽑는다.
- 분봉의 t 는 자정부터 센 분이고 봉이 끝나는 시각이다(15:30 = 930). 마감 시각은 달력의 그날 시각을 쓴다(수능일 16:30).
- 마감 직전 9분은 동시호가라 값이 멈춰 있다 → 단일가 직전 값은 마감 9분 전 봉(15:21)의 종가.
- 자료가 빠지면 값을 비우고 이유를 적는다(0 으로 채우지 않음).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .. import mdnas
from ..autocollect.markets import KST, Calendar
from ..backfill import store as S

log = logging.getLogger("stockapp.marketcalendar")
CALC = "v1"
SERIES = {"KOSPI": "IDX.KR.KOSPI", "KOSDAQ": "IDX.KR.KOSDAQ"}
NAMES = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}
PREFER = ("datago", "kis")              # 공식 일봉 먼저, 아직 안 들어온 최근 날만 한국투자증권 일봉
COLS = ["code", "date", "prev_close", "close", "ret", "rng", "last30", "auction", "open_m", "close_m", "src_day", "src_min", "note", "avail", "calc_ver", "updated_at"]
CHUNK, YEARS, MIN_BARS, MATCH = 120, 10, 29, 0.1     # 한 번에 읽는 달력일 · 최대 보유 연수 · 마지막 30분(31칸) 최소 봉 수 · 일봉과 분봉 종가 허용 차이(%)
META = "mc.days"
Q = Callable[[str, tuple], list[tuple]]


def _d(v: Any) -> str:
    return str(mdnas._norm(v))[:10]


def _pct(a: float, b: float) -> float:
    return round((a / b - 1) * 100, 4)


def hours(cal: Calendar, d: date) -> tuple[int, int]:
    r = cal.row("KRX", d) or {}
    f = lambda t: int(t[:2]) * 60 + int(t[3:5])  # noqa: E731
    return f(r.get("op") or "09:00"), f(cal.close_local("KRX", d))


def _bars(q: Q, a: str, b: str, m: int) -> dict[tuple[str, str], tuple[Any, ...]]:
    """(날짜, 지수) → (마감 30분 전 값, 단일가 직전 값, 종가, 봉 수)."""
    rows = q("SELECT date, code, MAX(CASE WHEN t=%s THEN c END), MAX(CASE WHEN t=%s THEN c END), MAX(CASE WHEN t=%s THEN c END), COUNT(*) FROM toss_index_1m "
             "WHERE date BETWEEN %s AND %s AND t BETWEEN %s AND %s AND c > 0 GROUP BY date, code", (m - 30, m - 9, m, a, b, m - 30, m))
    return {(_d(r[0]), str(r[1])): tuple(None if v is None else float(v) for v in r[2:5]) + (int(r[5]),) for r in rows}


def compute(q: Q, db: Any, cal: Calendar, a: date, b: date) -> list[dict[str, Any]]:
    """[a, b] 의 하루 요약(쓰지 않음)."""
    lo, hi = (a - timedelta(days=15)).isoformat(), b.isoformat()
    ph = ", ".join(["%s"] * len(SERIES))
    daily: dict[str, dict[str, dict[str, tuple]]] = {}
    for s, p, d, h, l, c in q(f"SELECT series_id, provider_id, trade_date, h, l, c FROM md_daily WHERE series_id IN ({ph}) AND trade_date BETWEEN %s AND %s AND adjust='none'", (*SERIES.values(), lo, hi)):  # noqa: E741
        if c is not None and p in PREFER:
            daily.setdefault(str(s), {}).setdefault(_d(d), {})[str(p)] = tuple(None if v is None else float(v) for v in (h, l, c))
    bars = _bars(q, a.isoformat(), hi, 930)
    out = []
    odd = sorted({d for m in daily.values() for d in m if d >= a.isoformat() and hours(cal, date.fromisoformat(d))[1] != 930})
    for d in odd:
        bars = {k: v for k, v in bars.items() if k[0] != d} | _bars(q, d, d, hours(cal, date.fromisoformat(d))[1])
    for code, sid in SERIES.items():
        have = daily.get(sid, {})
        pick = {d: next((p, v[p]) for p in PREFER if p in v) for d, v in have.items()}
        ds = sorted(pick)
        for i, d in enumerate(ds):
            if d < a.isoformat():
                continue
            dd = date.fromisoformat(d)
            om, cm = hours(cal, dd)
            pid, (h, l, c) = pick[d]  # noqa: E741
            notes: list[str] = []
            pv = cal.prev_session("KRX", dd).isoformat()
            prev = pick[pv][1][2] if pv in pick else None
            if prev is None:
                notes.append("앞 거래일 종가 없음")
            row: dict[str, Any] = {"code": code, "date": d, "prev_close": prev, "close": c, "ret": _pct(c, prev) if prev else None, "rng": round((h - l) / prev * 100, 4) if prev and h and l else None,
                                   "last30": None, "auction": None, "open_m": om, "close_m": cm, "src_day": pid, "src_min": None}
            x = bars.get((d, code))
            if x is None and code == "KOSPI" and cm == 930:
                x = _kiwoom(db, d, c)
                row["src_min"] = "kiwoom" if x else None
            elif x is not None:
                row["src_min"] = "toss"
            if x is None:
                notes.append("1분봉 없음")
            else:
                at30, pre, end, n = x
                if end is None or at30 is None or n < MIN_BARS:
                    notes.append("마지막 30분 분봉 부족")
                elif abs(end / c - 1) * 100 > MATCH:
                    notes.append("분봉 종가가 공식 종가와 다름")
                else:
                    row["last30"] = _pct(end, at30)
                    row["auction"] = _pct(end, pre) if pre else None
            row.update(note=" · ".join(notes) or None, avail=cal.close_ts("KRX", dd), calc_ver=CALC)
            out.append(row)
    return out


def _kiwoom(db: Any, d: str, close: float) -> tuple[Any, ...] | None:
    """토스 분봉이 아직 없는 최근 날: 수집기의 코스피 분값. 토스 t = m + 542(2026-12 나흘 380칸 대조). 종가는 공식 종가를 쓴다."""
    r = {int(m): float(v) for m, v in db.rows("SELECT m, value FROM index_1m WHERE date=? AND m BETWEEN 358 AND 379", (d,)) if v}
    return None if 358 not in r or len(r) < 20 else (r[358], r.get(379), close, MIN_BARS)


def save(db: Any, rows: list[dict[str, Any]], now: int) -> int:
    """바뀐 행만 쓴다. 바뀐 수를 돌려준다."""
    if not rows:
        return 0
    key = [c for c in COLS if c != "updated_at"]
    have = {(r["code"], r["date"]): [r[c] for c in key] for r in db.query("SELECT * FROM mc_day WHERE date BETWEEN ? AND ?", (min(r["date"] for r in rows), max(r["date"] for r in rows)))}
    todo = [r for r in rows if have.get((r["code"], r["date"])) != [r[c] for c in key]]
    if todo:
        db.upsert("mc_day", COLS, ["code", "date"], [[*(r[c] for c in key), now] for r in todo])
    return len(todo)


def update(db: Any, read: Callable[[Callable[[Any], Any]], Any], cal: Calendar, now: int, *, chunks: int = 4) -> dict[str, Any]:
    """최근 20일을 다시 계산하고, 과거는 최근부터 120일씩 이어서 채운다(끊겨도 그 자리부터). read(fn) 은 NAS 조회를 돌리는 함수."""
    today = datetime.fromtimestamp(now, KST).date()
    m = S.load_meta(db, META) or {}
    if m.get("calc") != CALC:
        m = {"calc": CALC}
    changed = save(db, read(lambda nas: compute(nas.query, db, cal, today - timedelta(days=20), today)), now)
    end = date.fromisoformat(m["back_to"]) - timedelta(days=1) if m.get("back_to") else today
    first = m.get("first") or read(lambda nas: _d(nas.query("SELECT MIN(trade_date) FROM md_daily WHERE series_id=%s AND provider_id=%s", (SERIES["KOSPI"], PREFER[0]))[0][0]))
    floor = max(today - timedelta(days=366 * YEARS), date.fromisoformat(first) if first and first != "None" else today)
    for _ in range(chunks):
        if m.get("complete") or end < floor:
            m["complete"] = True
            break
        a = max(floor, end - timedelta(days=CHUNK - 1))
        changed += save(db, read(lambda nas, a=a, e=end: compute(nas.query, db, cal, a, e)), now)
        m.update(back_to=a.isoformat(), first=first)
        S.save_meta(db, META, m)
        end = a - timedelta(days=1)
    m["at"] = now
    S.save_meta(db, META, m)
    return {"changed": changed, "back_to": m.get("back_to"), "complete": bool(m.get("complete")), **coverage(db)}


def coverage(db: Any) -> dict[str, Any]:
    out = {}
    for code in SERIES:
        r = db.one("SELECT MIN(date) AS a, MAX(date) AS b, COUNT(*) AS n, COUNT(last30) AS k, MIN(CASE WHEN last30 IS NOT NULL THEN date END) AS ma, MAX(CASE WHEN last30 IS NOT NULL THEN date END) AS mb FROM mc_day WHERE code=?", (code,))
        out[code] = {"from": r["a"], "to": r["b"], "days": int(r["n"]), "minute_days": int(r["k"]), "minute_from": r["ma"], "minute_to": r["mb"]}
    return {"coverage": out}
