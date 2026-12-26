"""시장 일정 조회. 운영 DB 와 규칙 파일만 읽는다: NAS·외부 호출 없음, 조회가 수집을 부르지 않는다.

- as_of(시각 고정·재생)를 주면 그 시각까지 알려진 일정만, 그때의 마지막 개정판으로 보인다. 지나간 일정의 결과·나중 취소·나중 통계는 넣지 않는다.
- as_of 가 없으면 지금 아는 것을 모두 보이되, 나중에 옮겨 적은 과거 일정에는 '사후 복원'을 붙인다.
- 날짜 칸은 한국 날짜 기준이다(시각을 아는 해외 발표는 한국 시각으로 바꾼 날짜, 시각을 모르면 현지 날짜).
- 미국 증시 조기 폐장은 미국 휴장과 같이 미국 거래일에 표시하고, 실제 마감 시각은 한국 시각으로 함께 보인다.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable

from ..autocollect.markets import KST, MARKET_BY_ID, Calendar
from . import rules, stats, store
from .kinds import CONFIDENCE, GROUPS, KINDS

MAX_DAYS = 62
STALE_S = 36 * 3600
STORY_DAYS = 14
NEXT_DAYS = 60
STATUS_KO = {"scheduled": "예정", "postponed": "연기", "cancelled": "취소"}
SRC_KO = {"seed": "공식 발표 자료(확인 2026-12-26)", "manual": "관리자가 확인해 넣음", "kis": "한국투자증권 조회(예탁결제원 자료)", "rule": "규칙 계산"}
GROUP_KO = {"today": "오늘", "next": "다음 국내 거래일 전까지", "later": "그 이후"}
# 사건 기록(AI 조사)의 예정 사건이 공식 일정과 같은 것인지: 종류를 가리키는 말 + 같은 날짜가 모두 맞을 때만 하나로 본다
EVENT_LIKE = {"fomc": r"FOMC|연준.*(금리|통화)|연방공개시장", "us_cpi": r"(미국|CPI).*(소비자물가|CPI)|CPI", "us_jobs": r"고용보고서|비농업|미국.*고용", "us_pce": r"PCE|개인소비지출", "us_ppi": r"PPI|생산자물가", "us_gdp": r"미국.*(GDP|국내총생산)",
              "bok": r"금통위|금융통화위원회|한국은행.*금리|한은.*금리", "boj": r"일본은행|BOJ", "msci_effective": r"MSCI", "expiry_joint": r"동시만기", "expiry_monthly": r"옵션.*만기"}
META_STATUS = "mc.status"


def kst(ts: int, f: str = "%Y-%m-%d") -> str:
    return datetime.fromtimestamp(ts, KST).strftime(f)


class CalendarService:
    def __init__(self, *, db: Any, cal: Callable[[], Calendar], now: Callable[[], float], events: Any | None = None) -> None:
        self.db, self.cal, self.now_fn, self.events = db, cal, now, events

    def now(self) -> int:
        return int(self.now_fn())

    # ------------------------------------------------------------ 한 건 꾸미기
    def _shape(self, x: dict[str, Any], cal: Calendar, *, at: int, as_of: int | None) -> dict[str, Any]:
        k = KINDS[x["type"]]
        t = x["scheduled_at"]
        early = x["type"] == "early_us"
        day = kst(t) if t is not None and not early else x["local_date"]
        d = date.fromisoformat(day)
        today = date.fromisoformat(kst(at))
        done = (t <= at) if t is not None else (x["end_date"] or day) < today.isoformat()
        rule = x["source"] == "rule"
        state = x["status"] if x["status"] in ("cancelled", "postponed") else ("done" if rule or k.group in ("session", "index", "corp") else "passed") if done else "today" if day <= today.isoformat() else "upcoming"
        known = x["known_at"]
        back = not rule and known is None and x["local_date"] < kst(x["fetched_at"])
        shaped = {"sid": x["sid"], "kind": k.group, "kind_ko": GROUPS[k.group], "type": x["type"], "title": x["title"] or k.title, "components": x["components"], "market": x.get("country") or k.country, "importance": k.importance,
                "minor": k.minor, "symbol": x["symbol"], "local_date": x["local_date"], "end_date": x["end_date"], "nominal_date": x["nominal_date"], "tz": x.get("tz") or ("America/New_York" if k.country == "US" else "Asia/Seoul"),
                "date": day, "scheduled_at": t, "time_precision": x["time_precision"], "time_kst": None if t is None else kst(t, "%H:%M"), "dday": (d - today).days, "known_at": known,
                "restored": back, "confidence": x["confidence"], "confidence_ko": CONFIDENCE[x["confidence"]], "status": x["status"],
                "state": state, "state_ko": {"done": "지난 일정", "passed": "예정 시각 지남 · 결과 미확인", "today": "오늘", "upcoming": "예정", "cancelled": "취소", "postponed": "연기"}[state],
                "note": x["note"], "line": k.line, "concept_key": k.concept, "source": x["source"], "source_name": k.source, "source_url": x["source_url"] or k.source_url, "event_id": x.get("event_id")}
        if early and t is not None:
            shaped["date_kst"] = kst(t)                 # 실제 마감의 한국 날짜(달력 표시 날짜와 구분)
        return shaped

    def _raw(self, a: date, b: date, as_of: int | None, cal: Calendar) -> list[dict[str, Any]]:
        """[a, b](한국 날짜)를 덮는 일정. 시차로 날짜가 바뀌는 것까지 하루 넓게 읽는다."""
        x, y = a - timedelta(days=1), b + timedelta(days=1)
        asd = None if as_of is None else date.fromisoformat(kst(as_of))
        out = [r for r in rules.generate(cal, x, y, as_of=asd) if as_of is None or r["known_at"] <= as_of]
        if store.has_tables(self.db):
            out += store.pick(self.db, x.isoformat(), y.isoformat(), as_of=as_of)
        return out

    def _events(self, a: date, b: date, at: int, have: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """사건 기록의 예정 사건. 같은 종류·같은 날의 공식 일정이 있으면 그 일정에 사건을 잇고 따로 보이지 않는다."""
        if self.events is None:
            return []
        out = []
        for e in self.events.between(a.isoformat(), b.isoformat(), as_of=at, known_only=True, confirmed_only=True, status="scheduled"):
            d = str(e["occurred_date"])[:10]
            m = next((x for x in have if x["local_date"] == d and re.search(EVENT_LIKE.get(x["type"], r"(?!)"), e["title"])), None)
            if m is not None:
                m["event_id"] = m.get("event_id") or e["event_id"]
                continue
            hm, tz = e.get("occurred_time"), e.get("tz") or "Asia/Seoul"
            c = e.get("countries") or []
            us = "US" in c
            out.append({"sid": f"EVENT-{e['event_id']}", "type": "event", "title": e["title"], "components": [], "symbol": None, "local_date": d, "end_date": None, "nominal_date": None, "tz": tz,
                        "scheduled_at": rules.at(date.fromisoformat(d), hm, tz) if hm else None, "time_precision": "minute" if hm else "date", "known_at": e["known_at"], "fetched_at": e["known_at"], "status": "scheduled",
                        "confidence": "official", "source": "event", "source_url": None, "note": None, "event_id": e["event_id"], "country": "US" if us else "KR"})
        return out

    def items(self, a: date, b: date, *, as_of: int | None = None) -> list[dict[str, Any]]:
        cal, at = self.cal(), self.now() if as_of is None else as_of
        raw = self._raw(a, b, as_of, cal)
        raw += self._events(a, b, at, raw)
        lo, hi = a.isoformat(), b.isoformat()
        out = [s for x in raw if (s := self._shape(x, cal, at=at, as_of=as_of))["date"] <= hi and (s["end_date"] or s["date"]) >= lo]
        return sorted(out, key=lambda s: (s["date"], -s["importance"], s["scheduled_at"] or 1 << 40, s["sid"]))

    # ------------------------------------------------------------ 목록
    def _limit(self, d: str | None, t: str | None) -> int | None:
        if not d or not t:
            return None
        try:
            hh, mm = map(int, t.split(":")[:2])
            x = date.fromisoformat(d)
            return min(self.now(), int(datetime(x.year, x.month, x.day, hh, mm, tzinfo=KST).timestamp()))
        except ValueError:
            raise ValueError("날짜는 YYYY-MM-DD, 시각은 HH:MM") from None

    def listing(self, start: str, end: str, *, d: str | None = None, t: str | None = None) -> dict[str, Any]:
        try:
            a, b = date.fromisoformat(start), date.fromisoformat(end)
        except (TypeError, ValueError):
            raise ValueError("시작일과 끝일은 YYYY-MM-DD") from None
        if b < a or (b - a).days >= MAX_DAYS:
            raise ValueError(f"한 번에 볼 수 있는 기간은 {MAX_DAYS}일까지입니다.")
        as_of = self._limit(d, t)
        at = self.now() if as_of is None else as_of
        its = self.items(a, b, as_of=as_of)
        days = rules.Days(self.cal(), None if as_of is None else date.fromisoformat(kst(at)))
        grid, x = [], a
        while x <= b:
            o, sure = days.look("KRX", x)
            grid.append({"date": x.isoformat(), "weekday": x.weekday(), "session": ("open" if o else "closed") if sure or not o else "unknown", "sure": sure})
            x += timedelta(days=1)
        f = self.freshness()
        unknown = [g["date"] for g in grid if g["session"] == "unknown" or not g["sure"]]
        return {"start": start, "end": end, "today": kst(at), "as_of_kst": kst(at, "%Y-%m-%d %H:%M"), "fixed": as_of is not None, "days": grid, "items": its, "calendar_unknown": unknown, "freshness": f, "groups": GROUPS,
                "next": None if its else self._nearest(b, at, as_of), "note": "만기와 휴장은 규칙으로 계산하고, 경제 발표는 공식 일정에서 옮깁니다. 일정만으로 오르내림을 알 수는 없습니다."}

    def _nearest(self, b: date, at: int, as_of: int | None) -> dict[str, Any] | None:
        its = [x for x in self.items(b + timedelta(days=1), b + timedelta(days=60), as_of=as_of) if not x["minor"]]
        return {k: its[0][k] for k in ("sid", "title", "date", "dday")} if its else None

    def freshness(self) -> dict[str, Any]:
        from ..backfill import store as S

        m = S.load_meta(self.db, META_STATUS) or {}
        ok = m.get("last_ok")
        late = sorted({v.get("name") or k for k, v in (m.get("sources") or {}).items() if v.get("error") and not v.get("blocked")})
        st = "never" if not ok else "stale" if self.now() - int(ok) > STALE_S else "ok"
        return {"state": st, "last_ok_kst": kst(ok, "%Y-%m-%d %H:%M") if ok else None, "failed": late,
                "text": {"never": "공식 일정 자동 확인을 아직 하지 않았습니다. 지금 보이는 공식 일정은 확인해 둔 자료입니다.", "stale": "공식 일정 확인이 늦어지고 있습니다. 바뀐 일정이 아직 반영되지 않았을 수 있습니다.", "ok": None}[st]}

    # ------------------------------------------------------------ 자세히
    def find(self, sid: str, as_of: int | None) -> dict[str, Any]:
        """sid → 지금(또는 as_of) 기준 한 건."""
        a = b = None
        m = re.search(r"(\d{4})-?(\d{2})(?:-?(\d{2}))?$", sid)
        if store.has_tables(self.db):
            h = store.history(self.db, sid, as_of=as_of)
            if h:
                a = b = date.fromisoformat(h[-1]["local_date"])
        if a is None and sid.startswith("EVENT-") and self.events is not None:
            a = b = date.fromisoformat(str(self.events.get(sid[6:])["occurred_date"])[:10])
        if a is None and m and 1 <= int(m.group(2)) <= 12:
            a = b = date(int(m.group(1)), int(m.group(2)), min(int(m.group(3) or 15), 28))
        if a is None:
            raise KeyError(sid)
        x = next((x for x in self.items(a - timedelta(days=40), b + timedelta(days=40), as_of=as_of) if x["sid"] == sid), None)
        if x is None:
            raise KeyError(sid)
        return x

    def detail(self, sid: str, *, d: str | None = None, t: str | None = None) -> dict[str, Any]:
        as_of = self._limit(d, t)
        at = self.now() if as_of is None else as_of
        x = self.find(sid, as_of)
        k, cal = KINDS[x["type"]], self.cal()
        day = date.fromisoformat(x["date"])
        days = rules.Days(cal, None if as_of is None else date.fromisoformat(kst(at)))
        hist = [{"revision": h["revision"], "date": h["local_date"], "scheduled_at": h["scheduled_at"], "status_ko": STATUS_KO.get(h["status"], h["status"]), "confidence_ko": CONFIDENCE[h["confidence"]],
                 "known_kst": kst(h["known_at"] or h["fetched_at"], "%Y-%m-%d"), "source": SRC_KO.get(h["source"], k.source)} for h in store.history(self.db, sid, as_of=as_of)] if store.has_tables(self.db) else []
        rel = [r for r in self.items(day - timedelta(days=110), day + timedelta(days=110), as_of=as_of) if r["type"] == x["type"] and r["sid"] != sid]
        prev, nxt = next((r for r in reversed(rel) if r["date"] < x["date"]), None), next((r for r in rel if r["date"] > x["date"]), None)
        td = date.fromisoformat(kst(at))
        gap = None
        if day > td and (day - td).days <= 60:
            gap = sum(1 for i in range(1, (day - td).days + 1) if days.look("KRX", td + timedelta(days=i))[0])
        # 국내 시장 이야기로 이어지는 링크는 실제 마감이 있었던 한국 날짜를 유지한다.
        link_day = date.fromisoformat(x.get("date_kst") or x["date"])
        return {"item": x, "easy": k.easy, "basis": self._basis(x), "history": hist, "kr_session": self._kr_session(x, days), "gap_sessions": gap, "local_time": self._local(x, cal),
                "previous": self._link(prev), "next": self._link(nxt), "stats_type": x["type"] if x["type"].startswith("expiry_") else None,
                "is_session": days.look("KRX", link_day)[0], "past": link_day.isoformat() <= kst(at), "tags": rules.tags(cal, day, as_of=None if as_of is None else td), "fixed": as_of is not None}

    @staticmethod
    def _link(r: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if r is None else {k: r[k] for k in ("sid", "title", "date")}

    @staticmethod
    def _local(x: dict[str, Any], cal: Calendar | None = None) -> str | None:
        if x["scheduled_at"] is None or x["tz"] == "Asia/Seoul":
            return None
        from zoneinfo import ZoneInfo
        loc = datetime.fromtimestamp(x["scheduled_at"], ZoneInfo(x["tz"]))
        dst = " (서머타임)" if loc.dst() else ""
        if x["type"] == "early_us" and cal is not None:
            op = (cal.row("NYSE", loc.date()) or {}).get("op") or MARKET_BY_ID["NYSE"].open_local
            return f"미국 {loc.month}월 {loc.day}일 {op}~{loc:%H:%M}" + dst
        return f"현지 {loc.month}월 {loc.day}일 {loc:%H:%M}" + dst

    @staticmethod
    def _basis(x: dict[str, Any]) -> str:
        if x["confidence"] == "estimated":
            return "휴장일이 아직 공식으로 정해지지 않은 기간이라 날짜가 바뀔 수 있습니다. 달력이 확인되면 자동으로 고칩니다."
        if x["confidence"] == "rule":
            return f"{x['source_name']}에 따라 계산한 날짜입니다."
        return f"{x['source_name']}의 공식 자료에서 확인한 일정입니다." + (" 지난 일정이라 나중에 옮겨 적었습니다(사후 복원)." if x["restored"] else "")

    @staticmethod
    def _kr_session(x: dict[str, Any], days: rules.Days) -> dict[str, Any] | None:
        """이 일정이 국내 장에 처음 반영될 수 있는 거래일."""
        t = x["scheduled_at"]
        d = date.fromisoformat(kst(t) if x["type"] == "early_us" and t is not None else x["date"])
        if t is not None:
            same = days.look("KRX", d)[0] and t < days.cal.close_ts("KRX", d)
        else:
            same = days.look("KRX", d)[0] and x["market"] not in ("US",)
        s, sure = (d, True) if same else days.next("KRX", d)
        return {"date": s.isoformat(), "same_day": same, "sure": sure}

    # ------------------------------------------------------------ 만기일 비교
    def stats(self, type_: str, index: str, years: int, *, day: str | None = None, d: str | None = None, t: str | None = None) -> dict[str, Any]:
        """day: 보고 있는 만기일(과거 묶음에서 뺌). 기준시각이 있으면 그때까지 끝난 거래일만으로 다시 계산한 '당시 기준' 통계다."""
        as_of = self._limit(d, t)
        at = self.now() if as_of is None else as_of
        day = date.fromisoformat(day).isoformat() if day else kst(at)
        if not store.has_tables(self.db) or not self.db.scalar("SELECT COUNT(*) FROM mc_day WHERE avail<=?", (at,)):
            return {"empty": True, "reason": "당시 기준 통계 없음" if as_of is not None else "만기일 비교 자료를 준비하고 있습니다.", "type": type_, "index": index}
        r = stats.compare(self.db, self.cal(), type_=type_, code=index, years=years, as_of=at, day=min(day, kst(at + 86400)))
        near = r.pop("nearest")
        if near:                                                              # 이날 자료가 없을 때 볼 수 있는 가장 가까운 사례(고른 날짜는 바꾸지 않는다)
            nd = date.fromisoformat(near)
            near = self._link(next((x for x in self.items(nd, nd, as_of=as_of) if x["type"] == type_), None))
        return {**r, "nearest": near, "fixed": as_of is not None, "as_of_kst": kst(at, "%Y-%m-%d %H:%M")}

    # ------------------------------------------------------------ 과거 유사 시장의 이름표
    def day_tags(self, dates: list[str]) -> dict[str, Any]:
        """사례 날짜마다 그날 이미 알 수 있던 일정 이름표. 매주 있는 위클리는 뺀다. 점수·순위에는 쓰지 않는다."""
        cal, out = self.cal(), {}
        for s in dates[:60]:
            try:
                d = date.fromisoformat(s)
            except ValueError:
                raise ValueError("날짜는 YYYY-MM-DD") from None
            ok = d >= rules.START
            out[s] = {"known": ok, "tags": [t for t in rules.tags(cal, d, as_of=d) if "weekly" not in t["key"]] if ok else []}
        return {"days": out, "from": rules.START.isoformat()}

    def expiry_note(self, d: str, as_of: int) -> dict[str, Any] | None:
        """장후 이야기의 만기일 줄: 오늘 값 → 평소 → 지난 만기 → 한계."""
        x = next((x for x in self.items(date.fromisoformat(d), date.fromisoformat(d), as_of=as_of) if x["type"] in ("expiry_joint", "expiry_monthly") and x["confidence"] != "estimated"), None)
        if x is None or not store.has_tables(self.db):
            return None
        r = stats.compare(self.db, self.cal(), type_=x["type"], as_of=as_of, day=d)
        return {"sid": x["sid"], "title": x["title"], "lines": r["lines"], "index_name": r["index_name"], "note": r["reference_note"]} if r["today"] else None

    # ------------------------------------------------------------ 시장 이야기용
    def for_story(self, d: str, as_of: int) -> list[dict[str, Any]]:
        """이야기 날짜부터 14일. 자주 있는 위클리와 개별 기업 일정은 뺀다. 조회 시각·남은 초처럼 볼 때마다 달라지는 값은 넣지 않는다(내용이 같으면 새 버전을 만들지 않게)."""
        a = date.fromisoformat(d)
        cal = self.cal()
        days = rules.Days(cal, date.fromisoformat(kst(as_of)))
        nx = days.next("KRX", a)[0]
        nx_open = rules.at(nx, (cal.row("KRX", nx) or {}).get("op") or "09:00", "Asia/Seoul")
        out = []
        for x in self.items(a, a + timedelta(days=STORY_DAYS), as_of=as_of):
            if x["minor"] or x["kind"] == "corp" or x["status"] == "cancelled" or x["date"] < d:
                continue
            g = "today" if x["date"] == d else "next" if (x["scheduled_at"] < nx_open if x["scheduled_at"] is not None else x["date"] < nx.isoformat()) else "later"
            fin = x["scheduled_at"] is not None and x["scheduled_at"] <= as_of or x["state"] in ("done", "passed")
            out.append({"group": g, "group_ko": GROUP_KO[g], **{k: x[k] for k in ("sid", "kind", "type", "title", "components", "market", "importance", "date", "end_date", "time_kst", "confidence", "confidence_ko", "line", "concept_key", "event_id")},
                        "finished": bool(fin), "state_ko": x["state_ko"] if fin else None, **({"date_kst": x["date_kst"]} if "date_kst" in x else {})})
        return sorted(out, key=lambda x: (("today", "next", "later").index(x["group"]), -x["importance"], x["date"], x["time_kst"] or "99", x["sid"]))

    def headline(self, its: Iterable[dict[str, Any]], d: str, as_of: int | None = None) -> dict[str, Any] | None:
        """날짜 바로 아래 한 줄: 오늘의 대표 일정, 없으면 다음 주요 일정과 남은 날."""
        its = [x for x in its if x["importance"] >= 3]
        today = [x for x in its if x["group"] == "today"]
        x = today[0] if today else next((x for x in sorted(its, key=lambda x: (x["date"], -x["importance"])) if x["importance"] >= 4), None)
        if x is None and as_of is not None:                                   # 두 주 안에 없으면 더 뒤의 주요 일정까지 본다
            a = date.fromisoformat(d)
            far = self.items(a + timedelta(days=STORY_DAYS + 1), a + timedelta(days=NEXT_DAYS), as_of=as_of)
            x = next((y for y in far if y["importance"] >= 4 and not y["minor"] and y["kind"] not in ("corp", "session") and y["status"] != "cancelled"), None)
        if x is None:
            return None
        n = (date.fromisoformat(x["date"]) - date.fromisoformat(d)).days
        return {"sid": x["sid"], "title": x["title"], "line": x["line"], "date": x["date"], "today": bool(today), "dday": n, "more": max(0, len(today) - 1), "finished": x.get("finished", False)}
