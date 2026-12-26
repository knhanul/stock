"""상품 규칙으로 일정 계산(순수 함수). 외부 호출·DB 접근 없음.

근거(확인일 2026-12-26): KRX 코스피200옵션 상품 안내 — 월물 최종거래일 둘째 목요일(휴일이면 앞당김), 위클리 월요일(휴일이면 뒤로)·목요일(휴일이면 앞으로, 둘째 목요일 제외),
월물 만기와 겹치는 위클리는 상장하지 않음, 최종거래일은 정규장이 마감 10분 전(보통 15:20)에 끝남. 선물은 3·6·9·12월 둘째 목요일.
순서: 조회 범위 밖까지 명목 날짜를 만든 뒤 → 휴장일로 옮기고 → 범위로 자른다(경계에서 옮겨 온 일정이 빠지지 않게).
확인되지 않은 평일이 계산 길에 있으면 sure=False → '확인 중'으로 표시하고 만기일 통계에서 뺀다.
"""

from __future__ import annotations

import calendar as pycal
from datetime import date, datetime, time as dtime, timedelta
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from ..autocollect.markets import KST, MARKET_BY_ID, Calendar
from . import RULE_VER

START = date(2016, 8, 1)                 # 정규장이 15:30 까지로 바뀐 뒤이면서 휴장일 목록을 확인한 범위. 그 앞은 계산하지 않는다
WEEKLY_THU, WEEKLY_MON = date(2019, 10, 3), date(2023, 8, 7)     # 위클리 상장(2019-09-23·2023-07-31) 뒤 첫 만기가 확실한 주부터
QUARTER = (3, 6, 9, 12)
KNOWN_BEFORE = 370                       # 상품 규칙은 한 해 전부터 알려져 있다고 본다(일)
MARGIN = 45


class Days:
    """as_of 시점에 알려져 있던 거래일. look → (여는 날인가, 확인된 날인가)."""

    def __init__(self, cal: Calendar, as_of: date | None = None) -> None:
        self.cal, self.as_of = cal, as_of

    def look(self, m: str, d: date) -> tuple[bool, bool]:
        r = self.cal.row(m, d)
        if r is None or r.get("o") is None:
            return (False, True) if d.weekday() >= 5 else (True, False)
        if not int(r["o"]) and self.as_of is not None and r.get("an") and r["an"] > self.as_of.isoformat():
            return True, True                                                # 임시공휴일 발표 전
        return bool(int(r["o"])), r.get("lv") != "law"

    def shift(self, m: str, d: date, step: int) -> tuple[date, bool, str | None]:
        """여는 날이 나올 때까지 step 방향으로. (날짜, 확인됨, 길에서 만난 임시공휴일 발표일)."""
        sure, an = True, None
        for _ in range(20):
            o, s = self.look(m, d)
            sure = sure and s
            if o:
                return d, sure, an
            r = self.cal.row(m, d) or {}
            an = max(filter(None, (an, r.get("an"))), default=None)
            d += timedelta(days=step)
        return d, False, an

    def next(self, m: str, d: date) -> tuple[date, bool]:
        x, s, _ = self.shift(m, d + timedelta(days=1), 1)
        return x, s

    def prev(self, m: str, d: date) -> tuple[date, bool]:
        x, s, _ = self.shift(m, d - timedelta(days=1), -1)
        return x, s


def nth(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))


def months(a: date, b: date) -> Iterator[tuple[int, int]]:
    y, m = a.year, a.month
    while (y, m) <= (b.year, b.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def at(d: date, hm: str, tz: str) -> int:
    h, mi = map(int, hm.split(":"))
    return int(datetime.combine(d, dtime(h, mi), ZoneInfo(tz)).timestamp())


def _ts(d: date) -> int:
    return int(datetime.combine(d, dtime(0, 0), KST).timestamp())


def make(sid: str, type_: str, d: date, nominal: date, sure: bool, *, ann: str | None = None, **kw: Any) -> dict[str, Any]:
    known = _ts(nominal - timedelta(days=KNOWN_BEFORE))
    return {"sid": sid, "type": type_, "nominal_date": nominal.isoformat(), "local_date": d.isoformat(), "end_date": None, "scheduled_at": None, "time_precision": "date", "status": "scheduled",
            "components": [], "title": None, "note": None, "confidence": "rule" if sure else "estimated", "rule_version": RULE_VER, "source": "rule", "source_url": None,
            "known_at": max(known, _ts(date.fromisoformat(ann))) if ann else known, "fetched_at": None, "symbol": None, **kw}


def expiries(days: Days, a: date, b: date) -> list[dict[str, Any]]:
    """코스피200 파생상품 만기. 선물과 옵션이 겹치는 날은 하나로 합친다."""
    lo, hi = max(START, a - timedelta(days=MARGIN)), b + timedelta(days=MARGIN)
    out, monthly = [], {}

    def close(d: date) -> dict[str, Any]:
        c = days.cal.close_ts("KRX", d) - 600
        return {"scheduled_at": c, "time_precision": "minute"}

    def moved(n: date, d: date) -> str | None:
        return None if n == d else f"원래 {n.month}월 {n.day}일이지만 쉬는 날이라 {d.month}월 {d.day}일로 {'당겨' if d < n else '미뤄'}집니다."

    for y, m in months(lo, hi):
        n = nth(y, m, 3, 2)
        if n < START:
            continue
        d, sure, an = days.shift("KRX", n, -1)
        joint = m in QUARTER
        monthly[d] = True
        out.append(make(f"KRX-EXP-M-{y}-{m:02d}", "expiry_joint" if joint else "expiry_monthly", d, n, sure, ann=an, note=moved(n, d), **close(d),
                        components=["코스피200 선물", "코스피200 월물 옵션"] if joint else ["코스피200 월물 옵션"]))
    x = lo
    while x <= hi:
        for wd, since, step, key, ko in ((0, WEEKLY_MON, 1, "MON", "월요일"), (3, WEEKLY_THU, -1, "THU", "목요일")):
            if x.weekday() != wd or x < since or (wd == 3 and x == nth(x.year, x.month, 3, 2)):
                continue
            d, sure, an = days.shift("KRX", x, step)
            if d not in monthly:                                             # 월물 만기와 같은 날이면 위클리는 상장하지 않는다
                out.append(make(f"KRX-EXP-W{key}-{x:%Y%m%d}", f"expiry_weekly_{key.lower()}", d, x, sure, ann=an, note=moved(x, d), **close(d), components=[f"코스피200 {ko} 위클리 옵션"]))
        x += timedelta(days=1)
    return out


def session_marks(days: Days, a: date, b: date) -> list[dict[str, Any]]:
    """월말·분기말·연말 마지막 거래일(대표 카드 하나) + 국내·미국 휴장과 조기 폐장."""
    lo, hi = max(START, a - timedelta(days=MARGIN)), b + timedelta(days=MARGIN)
    out = []
    for y, m in months(lo, hi):
        e = date(y, m, pycal.monthrange(y, m)[1])
        d, sure, an = days.shift("KRX", e, -1)
        comp = ["월말"] + (["분기말"] if m in QUARTER else []) + (["연말"] if m == 12 else [])
        out.append(make(f"KRX-END-{y}-{m:02d}", "period_end", d, e, sure, ann=an, components=comp, title={1: "월말 마지막 거래일", 2: "분기말 마지막 거래일", 3: "올해 마지막 거래일"}[len(comp)]))
    for mk, typ in (("KRX", "closed_kr"), ("NYSE", "closed_us")):
        d = lo
        while d <= hi:
            r = days.cal.row(mk, d)
            if r is not None and r.get("o") is not None and not int(r["o"]) and d.weekday() < 5 and not days.look(mk, d)[0]:
                x, why, sure, ann = d, [], True, None
                last = d
                while not days.look(mk, x)[0]:
                    q = days.cal.row(mk, x) or {}
                    if x.weekday() < 5:
                        last, sure = x, sure and days.look(mk, x)[1]
                        ann = max(filter(None, (ann, q.get("an"))), default=None)
                        if q.get("why") and q["why"] not in why:
                            why.append(q["why"])
                    x += timedelta(days=1)
                p, nx = days.prev(mk, d)[0], x
                n = (nx - p).days - 1
                out.append(make(f"{mk}-CLOSED-{d:%Y%m%d}", typ, d, d, sure, ann=ann, end_date=None if last == d else last.isoformat(), components=[*why, *(["연휴"] if n >= 3 else [])],
                                note=f"직전 거래일은 {p.month}월 {p.day}일, 다음 거래일은 {nx.month}월 {nx.day}일입니다(쉬는 날 {n}일)."))
                d = x
                continue
            if r is not None and r.get("o") and (r.get("op") or r.get("c")) and r.get("lv") == "official" and r.get("why"):
                early = mk == "NYSE"
                cl, op = r.get("c") or MARKET_BY_ID[mk].close_local, r.get("op") or MARKET_BY_ID[mk].open_local
                if (op, cl) != (MARKET_BY_ID[mk].open_local, MARKET_BY_ID[mk].close_local) and not (mk == "KRX" and op == "09:00"):
                    out.append(make(f"{mk}-HOURS-{d:%Y%m%d}", "early_us" if early else "late_kr", d, d, True, components=[r["why"]], scheduled_at=at(d, cl if early else op, MARKET_BY_ID[mk].tz),
                                    time_precision="minute", note=f"현지 시각 {op}에 열고 {cl}에 닫습니다."))
            d += timedelta(days=1)
    return out


def index_changes(days: Days, a: date, b: date) -> list[dict[str, Any]]:
    """코스피200·코스닥150 정기 변경(6·12월 동시만기 다음 거래일 적용)과 FTSE 글로벌지수(3·6·9·12월 셋째 금요일 뒤 월요일 적용), 미국 월물 옵션 만기."""
    lo, hi = max(START, a - timedelta(days=MARGIN)), b + timedelta(days=MARGIN)
    out = []
    for y, m in months(lo, hi):
        n = nth(y, m, 4, 3)
        d, sure, an = days.shift("NYSE", n, -1)
        quad = m in QUARTER
        out.append(make(f"US-EXP-{y}-{m:02d}", "us_expiry_quad" if quad else "us_expiry", d, n, sure, ann=an, components=["S&P500 월물 옵션", *(["미국 주가지수 선물"] if quad else [])],
                        note=None if d == n else "셋째 금요일이 휴장일이라 하루 앞당겨집니다."))
        if m not in QUARTER:
            continue
        eff = n + timedelta(days=3)
        k, ks = days.shift("KRX", n, -1)[:2]
        out.append(make(f"FTSE-{y}-{m:02d}", "ftse", eff, eff, ks, components=["전체 변경" if m in (3, 9) else "분기 변경"], note=f"국내 주식은 직전 거래일인 {k.month}월 {k.day}일 장 마감 무렵에 매매가 몰릴 수 있습니다."))
        if m in (6, 12):
            e, s1, an = days.shift("KRX", nth(y, m, 3, 2), -1)
            x, s2 = days.next("KRX", e)
            out.append(make(f"KRX-INDEX-{y}-{m:02d}", "krx_index", x, x, s1 and s2, ann=an, components=["코스피200", "코스닥150", "KRX300"],
                            note=f"구성 종목 매매는 하루 앞인 {e.month}월 {e.day}일(동시만기일) 장 마감 무렵에 몰릴 수 있습니다."))
    return out


def generate(cal: Calendar, a: date, b: date, *, as_of: date | None = None) -> list[dict[str, Any]]:
    """[a, b](현지 날짜, 휴장은 구간이 걸치면 포함)의 규칙 일정. as_of 를 주면 그날까지 발표된 휴장만 반영한다."""
    days = Days(cal, as_of)
    lo, hi = a.isoformat(), b.isoformat()
    return [x for x in (*expiries(days, a, b), *session_marks(days, a, b), *index_changes(days, a, b)) if x["local_date"] <= hi and (x["end_date"] or x["local_date"]) >= lo]


TAGS = {"expiry_joint": "동시만기", "expiry_monthly": "월물 만기", "expiry_weekly_mon": "월요일 위클리", "expiry_weekly_thu": "목요일 위클리"}


def tags(cal: Calendar, d: date, *, as_of: date | None = None) -> list[dict[str, Any]]:
    """그날의 일정 이름표(과거 유사 시장·만기 통계). 확인되지 않은 날짜는 sure=False."""
    days = Days(cal, as_of)
    if not days.look("KRX", d)[0]:
        return []
    out = [{"key": x["type"], "label": TAGS[x["type"]], "sure": x["confidence"] != "estimated"} for x in expiries(days, d, d) if x["local_date"] == d.isoformat()]
    nx, s1 = days.next("KRX", d)
    pv, s2 = days.prev("KRX", d)
    if nx.month != d.month:
        k = "연말" if d.month == 12 else "분기말" if d.month in QUARTER else "월말"
        out.append({"key": "period_end", "label": k, "sure": s1})

    def long(x: date, y: date) -> bool:                                       # 주말만으로 된 이틀은 연휴로 보지 않는다
        return (y - x).days >= 4 or ((y - x).days == 3 and any((x + timedelta(days=i)).weekday() < 5 for i in (1, 2)))
    if long(d, nx):
        out.append({"key": "pre_holiday", "label": "연휴 전", "sure": s1})
    if long(pv, d):
        out.append({"key": "post_holiday", "label": "연휴 뒤", "sure": s2})
    return out
