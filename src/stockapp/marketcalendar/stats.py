"""만기일 비교: "만기일에 장 끝의 움직임이 평소보다 컸는가?" 운영 DB 의 하루 요약(mc_day)과 달력 규칙만 쓴다.

- 비교 대상은 같은 요일이면서 거래시간이 같고 월물 만기가 없는 날. 화면에는 실제로 무엇과 견줬는지 이름을 적는다.
- 자료가 빠진 날은 빼고 이유와 개수를 함께 보인다(0 으로 넣지 않음). 어느 한쪽이 10번보다 적으면 크다·작다를 말하지 않는다.
- 기준시각 뒤의 값은 쓰지 않는다: 그날까지 끝난 거래일만으로 그때그때 계산하므로 과거 시점에서는 그때의 통계가 나온다. 보고 있는 날은 과거 묶음에서 뺀다.
- 만기가 원인이라는 말, 오를·내릴 확률은 만들지 않는다.
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from ..autocollect.markets import Calendar
from ..marketstory.words import josa
from . import rules
from .days import NAMES

MIN_N = 10
YEARS = (1, 3, 5, 10)
METRICS = (("last30_abs", "마지막 30분 움직임 크기"), ("last30", "마지막 30분 등락"), ("auction_abs", "마감 단일가 움직임 크기"), ("rng", "하루 가격 폭"), ("ret", "그날 등락"), ("next_ret", "다음 거래일 등락"))
TYPES = {"expiry_joint": ("선물·옵션 동시만기", 3, "월물 만기가 없는 목요일(위클리 만기는 포함)"), "expiry_monthly": ("옵션 월물 만기(동시만기 제외)", 3, "월물 만기가 없는 목요일(위클리 만기는 포함)"),
         "expiry_weekly_thu": ("목요일 위클리 만기", 3, "위클리가 없던 목요일(2019년 9월 이전)"), "expiry_weekly_mon": ("월요일 위클리 만기", 0, "위클리가 없던 월요일(2023년 7월 이전)")}
LIMIT = "만기일과 다른 날을 나란히 놓은 숫자이며, 만기 때문에 움직였다거나 앞으로 오르거나 내린다는 뜻은 아닙니다."


def quant(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


def summary(xs: list[float]) -> dict[str, Any]:
    return {"n": len(xs), **({} if not xs else {"median": round(median(xs), 3), "q25": round(quant(xs, .25), 3), "q75": round(quant(xs, .75), 3)})}


def _rows(db: Any, cal: Calendar, code: str, as_of: int) -> list[dict[str, Any]]:
    rows = db.query("SELECT date, ret, rng, last30, auction, open_m, close_m, note, src_min FROM mc_day WHERE code=? AND avail<=? ORDER BY date", (code, as_of))
    for r, nx in zip(rows, [*rows[1:], None]):
        r["next_ret"] = nx["ret"] if nx is not None and cal.add_sessions("KRX", date.fromisoformat(r["date"]), 1).isoformat() == nx["date"] else None
        r["last30_abs"] = None if r["last30"] is None else abs(r["last30"])
        r["auction_abs"] = None if r["auction"] is None else abs(r["auction"])
    return rows


def compare(db: Any, cal: Calendar, *, type_: str, code: str = "KOSPI", years: int = 5, as_of: int, day: str) -> dict[str, Any]:
    """day 는 보고 있는 날(과거 묶음에서 뺌). 통계는 day 앞의 years 년."""
    if type_ not in TYPES or code not in NAMES or years not in YEARS:
        raise ValueError("종류·지수·기간을 확인해 주세요.")
    name, wd, vs = TYPES[type_]
    d0 = date.fromisoformat(day)
    a = date(d0.year - years, d0.month, min(d0.day, 28))
    allrows = _rows(db, cal, code, as_of)
    now = next((r for r in allrows if r["date"] == day), None)
    past = [r for r in allrows if a.isoformat() <= r["date"] < day]
    kinds: dict[str, set[str]] = {}
    unsure = set()
    for x in rules.expiries(rules.Days(cal), a, d0 + timedelta(days=1)):
        kinds.setdefault(x["local_date"], set()).add(x["type"])
        if x["confidence"] == "estimated":
            unsure.add(x["local_date"])
    hit: list[dict[str, Any]] = []
    base: list[dict[str, Any]] = []
    out: dict[str, int] = {}

    def drop(why: str) -> None:
        out[why] = out.get(why, 0) + 1
    for r in past:
        ks, w = kinds.get(r["date"], set()), date.fromisoformat(r["date"]).weekday()
        target = type_ in ks
        if not target and (w != wd or ks & {"expiry_joint", "expiry_monthly"} or (type_.startswith("expiry_weekly") and ks)):
            continue
        if r["date"] in unsure:
            drop("만기일이 확인되지 않은 날")
        elif r["open_m"] != 540 or r["close_m"] != 930:
            drop("거래시간이 달랐던 날")
        elif target and w != wd:
            drop("휴일로 만기가 다른 요일로 옮겨진 날")
        else:
            (hit if target else base).append(r)
    ms = []
    for k, ko in METRICS:
        x, y = [r[k] for r in hit if r[k] is not None], [r[k] for r in base if r[k] is not None]
        ms.append({"key": k, "name": ko, "unit": "%", "expiry": summary(x), "normal": summary(y), "today": None if now is None else now[k], "enough": len(x) >= MIN_N and len(y) >= MIN_N,
                   "missing": {"expiry": len(hit) - len(x), "normal": len(base) - len(y)}})
    mins = [r["date"] for r in past if r["last30"] is not None]
    r = {"type": type_, "type_name": name, "versus": vs, "index": code, "index_name": NAMES[code], "reference": code == "KOSPI", "years": years, "day": day, "metrics": ms, "excluded": [{"reason": k, "n": v} for k, v in out.items()],
         "range": {"from": past[0]["date"], "to": past[-1]["date"]} if past else None, "minute_range": {"from": mins[0], "to": mins[-1]} if mins else None, "today": now and {k: now[k] for k in ("ret", "rng", "last30", "auction", "note")},
         "min_n": MIN_N, "nearest": None if now is not None and now["last30"] is not None else next((x["date"] for x in reversed(hit) if x["last30"] is not None), None), "limit": LIMIT, "reference_note": "코스피200 자료가 없어 코스피를 참고 지수로 썼습니다." if code == "KOSPI" else "코스닥은 이 만기 상품의 기초지수가 아니라 따로 참고만 하세요."}
    return {**r, "lines": lines(r)}


def _p(v: float) -> str:
    return f"{abs(v):.2f}%"


def lines(r: dict[str, Any]) -> list[str]:
    """오늘 값 → 평소 중간값 → 지난 만기 중간값 → 한계. 모자라면 크다·작다를 말하지 않는다."""
    m = r["metrics"][0]
    e, n, t = m["expiry"], m["normal"], r["today"]
    out = []
    if t is not None and t["last30"] is not None:
        v = t["last30"]
        how = "거의 그대로였습니다" if abs(v) < 0.005 else f"{_p(v)} {'올랐습니다' if v > 0 else '내렸습니다'}"
        out.append(f"{josa(r['index_name'], '은', '는')} 이날 마지막 30분 동안 {how}.")
    elif t is not None:
        out.append("이날의 장 끝 1분 자료가 모자라 마지막 30분 움직임은 계산하지 않았습니다.")
    if not m["enough"]:
        return [*out, f"비교할 자료가 모자랍니다(지난 만기 {e['n']}번, 비교한 날 {n['n']}번). 각각 {MIN_N}번이 넘어야 평소와 견줍니다."]
    out.append(f"{r['versus'].split('(')[0]}의 마지막 30분 움직임은 보통 {_p(n['median'])}였습니다({n['n']}일의 중간값).")
    out.append(f"지난 {r['type_name'].split('(')[0]} {e['n']}번은 보통 {_p(e['median'])}였고, 절반은 {_p(e['q25'])}~{_p(e['q75'])} 사이였습니다.")
    return [*out, LIMIT]
