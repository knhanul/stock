"""보유 집계(운영 DB dc_*)와 연도·월·일 판정.

집계는 관리자 버튼·CLI·NAS 상태 확인 뒤에만 실행하고 NAS 는 읽기만 한다. 화면은 dc_* 만 읽는다.
수억 행 표(분봉)는 세지 않는다: 날짜 색인을 다음 날짜로 건너뛰며(MIN(date) WHERE date>?) '자료가 있는 날'만 찾는다.
"""

from __future__ import annotations

import calendar as _cal
import os
import sqlite3
import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Iterable

from .. import mdcatalog
from ..mdnas import list_tables, md_holdings, timed_query
from . import items as I

CAL = "~CAL"
MD_DATE = {t: d for t, d in I.MD_TABLE.values()}
# 날짜 색인을 건너뛰며 읽는 표(기본키 첫 열이 date 이거나 date 색인이 있음)와 작은 표(날짜별로 셈)
HOP_TABLES = ("toss_bars_1m", "toss_bars_1d", "toss_index_1m", "trade_side_1m", "index_1m", "trend_market", "trend_market_hist")
SMALL_TABLES = {"md_event": "occurred_date", "md_ai_result": "date_from", "md_story": "story_date"}
LOCAL_TS = {"an_result": "created_at", "job_runs": "started_at"}
LOCAL_SMALL = {"st_event": "occurred_date", "st_ai_result": "date_from", "st_story": "story_date", "trading_days": "date"}
LOCAL_HOP = ("bars_1m", "index_1m", "trade_side_1m")
Months = dict[str, tuple[int | None, int]]      # 월 → (건수, 보유 날짜 표시)


def bit(d: str) -> int:
    return 1 << (int(d[8:10]) - 1)


def fold(days: Iterable[tuple[str, int | None]]) -> Months:
    n: dict[str, int | None] = {}
    m: dict[str, int] = defaultdict(int)
    for d, c in days:
        k = d[:7]
        m[k] |= bit(d)
        n[k] = None if c is None or n.get(k, 0) is None else int(n.get(k) or 0) + int(c)
    return {k: (n[k], m[k]) for k in m}


def mask_days(month: str, mask: int) -> list[str]:
    return [f"{month}-{i + 1:02d}" for i in range(31) if mask >> i & 1]


def bounds(ms: Months) -> tuple[str | None, str | None]:
    ks = sorted(k for k, v in ms.items() if v[1])
    return (mask_days(ks[0], ms[ks[0]][1])[0], mask_days(ks[-1], ms[ks[-1]][1])[-1]) if ks else (None, None)


# ====================================================================== 집계(쓰기는 운영 DB dc_* 만)
class Builder:
    def __init__(self, db: Any, *, now: int, full: bool = False, progress: Callable[[str], None] | None = None) -> None:
        self.db, self.now, self.full, self.say = db, now, full, progress or (lambda _m: None)
        self.changed = 0

    def prev(self, key: tuple[str, str, str]) -> tuple[dict[str, Any] | None, Months]:
        st = self.db.query("SELECT * FROM dc_state WHERE item_id=? AND provider_id=? AND store=?", key)
        ms = {r["month"]: (r["rows_n"], int(r["days_mask"])) for r in
              self.db.query("SELECT month, rows_n, days_mask FROM dc_coverage WHERE item_id=? AND provider_id=? AND store=?", key)}
        return (st[0] if st else None), ms

    def save(self, key: tuple[str, str, str], ms: Months, *, rows: int | None, basis: str) -> None:
        old, before = self.prev(key)
        first, last = bounds(ms)
        same = before == ms and old is not None and old["rows_n"] == rows
        with self.db.tx():
            if before != ms:
                for m in set(before) - set(ms):
                    self.db.execute("DELETE FROM dc_coverage WHERE item_id=? AND provider_id=? AND store=? AND month=?", (*key, m))
                self.db.upsert("dc_coverage", ["item_id", "provider_id", "store", "month", "rows_n", "days_mask"], ["item_id", "provider_id", "store", "month"],
                               [(*key, m, *v) for m, v in ms.items() if before.get(m) != v])
            self.db.upsert("dc_state", ["item_id", "provider_id", "store", "rows_n", "first_date", "last_date", "changed_at", "checked_at", "basis"],
                           ["item_id", "provider_id", "store"], [(*key, rows, first, last, old["changed_at"] if same and old else self.now, self.now, basis)])
        self.changed += not same

    def drop_missing(self, store: str, seen: set[tuple[str, str]], ids: set[str]) -> None:
        """이번에 읽을 수 있었는데 없어진 항목의 집계 행 정리(집계 요약일 뿐 원본 자료가 아님)."""
        for r in self.db.query("SELECT item_id, provider_id FROM dc_state WHERE store=?", (store,)):
            if r["item_id"] in ids and (r["item_id"], r["provider_id"]) not in seen:
                for t in ("dc_coverage", "dc_state"):
                    self.db.execute(f"DELETE FROM {t} WHERE item_id=? AND provider_id=? AND store=?", (r["item_id"], r["provider_id"], store))

    def hop(self, key: tuple[str, str, str], q: Callable[[str, tuple], list[tuple]], table: str, *, rows: int | None, basis: str) -> None:
        """날짜 색인을 건너뛰며 보유 날짜만 찾는다. 두 번째부터는 마지막으로 저장한 달부터만."""
        st, ms = self.prev(key)
        r = q(f"SELECT MIN(date), MAX(date) FROM {table}", ())
        if not r or r[0][0] is None:
            return self.save(key, {}, rows=0, basis=basis)
        first = str(r[0][0])[:10]
        inc = not self.full and st is not None and st["last_date"] and st["first_date"] == first and str(r[0][1])[:10] >= st["last_date"]
        d = f"{st['last_date'][:7]}-01" if inc and st else first
        d = str(q(f"SELECT MIN(date) FROM {table} WHERE date>=?", (d,))[0][0])[:10]
        days = []
        while d and d != "None":
            days.append((d, None))
            d = str(q(f"SELECT MIN(date) FROM {table} WHERE date>?", (d,))[0][0])[:10]
        new = fold(days)
        self.save(key, {**{k: v for k, v in ms.items() if inc and k < min(new)}, **new}, rows=rows, basis=basis)

    # ------------------------------------------------------------ NAS
    def nas(self, nas: Any, limit_s: float, killer: Any) -> dict[str, Any]:
        def q(sql: str, p: tuple = ()) -> list[tuple]:
            return timed_query(nas, sql.replace("?", "%s"), p, limit_s=limit_s, killer=killer)

        def qf(sql: str, p: tuple = ()) -> list[tuple]:      # 색인 한 번 찾기(제한시간 감시를 매번 붙이지 않음)
            return nas.query(sql.replace("?", "%s"), p)
        tables = list_tables(nas)
        errors: dict[str, str] = {}
        seen: set[tuple[str, str]] = set()
        ids: set[str] = set()

        def step(name: str, fn: Callable[[], None]) -> None:
            self.say(name)
            try:
                fn()
            except Exception as e:  # noqa: BLE001 — 한 표의 실패가 다른 표의 집계를 막지 않게. 이전 집계는 그대로 둔다
                from ..mdnas import safe_error

                errors[name] = safe_error(e)[:200]

        def series() -> None:
            for h in md_holdings(nas, limit_s=limit_s, killer=killer):
                seen.add((h["series_id"], h["provider_id"]))
                self.link(q, h)
            ids.update(mdcatalog.SERIES_BY_ID)      # 끝까지 읽었을 때만 없어진 연결을 정리
        if all(t in tables for t in MD_DATE):
            step("지표별 일별·경제통계", series)
        if "md_market_calendar" in tables:
            step("거래일 달력", lambda: self.calendar(q, "trading_days" in tables))
        for d in I.DATASETS:
            t = d.nas[0] if d.nas else None
            if t not in tables or d.id == "DS.CALENDAR":
                continue
            key = (d.id, d.providers[0], "nas")
            est = tables[t].get("rows") if nas.dialect == "mysql" else None
            if t in HOP_TABLES:
                step(d.name, lambda k=key, t=t, n=est: self.hop(k, qf, t, rows=n, basis="날짜 색인 확인, 건수는 추정치"))
            elif t == "bars_1m" and "archive_log" in tables:
                step(d.name, lambda k=key, n=est: self.save(k, fold((str(r[0])[:10], int(r[1] or 0)) for r in q(
                    "SELECT date, bars FROM archive_log WHERE bars>0 AND status='verified' ORDER BY date")), rows=n, basis="이관·대조 기록, 건수는 추정치"))
            elif t in SMALL_TABLES:
                step(d.name, lambda k=key, t=t: self.small(k, q, t, SMALL_TABLES[t]))
            elif t == "archive_table_log":
                step(d.name, lambda k=key: self.small(k, q, "archive_table_log", "date"))
            elif t == "md_feature_daily" and "md_feature_state" in tables:
                step(d.name, lambda k=key: self.feature(k, q))
        self.drop_missing("nas", seen, ids)
        return {"errors": errors, "tables": len(tables)}

    def link(self, q: Callable[..., list[tuple]], h: dict[str, Any]) -> None:
        key = (h["series_id"], h["provider_id"], "nas")
        t, dcol = h["table"], MD_DATE[h["table"]]
        st, ms = self.prev(key)
        basis = f"{t} 실제 건수"
        if not self.full and st and st["rows_n"] == h["rows"] and (st["first_date"], st["last_date"]) == (h["first"], h["last"]):
            return self.save(key, ms, rows=h["rows"], basis=basis)

        def read(frm: str) -> Months:
            return fold((str(d)[:10], n) for d, n in q(
                f"SELECT {dcol}, COUNT(*) FROM {t} WHERE series_id=? AND provider_id=? AND {dcol}>=? GROUP BY {dcol}", (h["series_id"], h["provider_id"], frm)))
        if not self.full and st and st["first_date"] == h["first"] and h["last"] >= st["last_date"]:
            m0 = st["last_date"][:7]
            keep = {k: v for k, v in ms.items() if k < m0}
            tail = read(m0 + "-01")
            if sum(v[0] or 0 for v in keep.values()) + sum(v[0] or 0 for v in tail.values()) == h["rows"]:      # 앞쪽 달이 그대로일 때만 증분
                return self.save(key, {**keep, **tail}, rows=h["rows"], basis=basis)
        self.save(key, read(h["first"]), rows=h["rows"], basis=basis)

    def small(self, key: tuple[str, str, str], q: Callable[..., list[tuple]], table: str, dcol: str) -> None:
        r = q(f"SELECT {dcol}, COUNT(*) FROM {table} GROUP BY {dcol}")
        self.save(key, fold((str(d)[:10], n) for d, n in r if d), rows=sum(int(x[1]) for x in r), basis="실제 건수")

    def feature(self, key: tuple[str, str, str], q: Callable[..., list[tuple]]) -> None:
        """특징값은 지표마다 기간이 달라 월별 판정 없이 최초·최종일만 둔다(원본 지표의 보유 현황을 볼 것)."""
        n, a, b = q("SELECT SUM(n_rows), MIN(first_date), MAX(last_date) FROM md_feature_state")[0]
        self.save(key, fold((str(x)[:10], None) for x in (a, b) if x), rows=int(n or 0), basis="계산 상태표(최초·최종일만)")

    def calendar(self, q: Callable[..., list[tuple]], with_trading_days: bool) -> None:
        opened: dict[str, set[str]] = defaultdict(set)
        closed: dict[str, set[str]] = defaultdict(set)
        n = 0
        for m, d, o in q("SELECT market_id, trade_date, is_open FROM md_market_calendar WHERE is_open IS NOT NULL"):
            n += 1
            (opened if int(o) == 1 else closed)[m].add(str(d)[:10])
        if with_trading_days:
            opened["KRX"] |= {str(r[0])[:10] for r in q("SELECT date FROM trading_days")} - closed["KRX"]
        for store, src in (("open", opened), ("closed", closed)):
            for m, days in src.items():
                self.save((CAL, m, store), fold((d, 1) for d in days), rows=len(days), basis="거래일 달력")
        self.save(("DS.CALENDAR", "internal", "nas"), fold((d, 1) for d in opened["KRX"] | closed["KRX"]), rows=n + (0 if n else len(opened["KRX"])),
                  basis="거래일 달력(보유 날짜는 한국거래소 기준)")

    # ------------------------------------------------------------ OVH
    def local(self, paths: dict[str, str | None]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        seen: set[tuple[str, str]] = set()
        ids = {d.id for d in I.DATASETS} | set(mdcatalog.SERIES_BY_ID)
        for d in I.DATASETS:
            for loc in d.ovh[:1]:
                f, t = loc.split(":")
                key = (d.id, d.providers[0], "ovh")
                seen.add(key[:2])
                self.say(f"{d.name}(OVH)")
                try:
                    if f == "stockapp.db":
                        self._main(key, t)
                    else:
                        con = self._ro(paths.get(f[:-3]))
                        if con is None:
                            self.save(key, {}, rows=0, basis="파일 없음")
                            continue
                        try:
                            self.hop(key, lambda s, p, c=con: c.execute(s, p).fetchall(), t, rows=None, basis="날짜 색인 확인(건수는 세지 않음)")
                        finally:
                            con.close()
                except Exception as e:  # noqa: BLE001
                    errors[d.name] = type(e).__name__
        con = self._ro(paths.get("yahoo"))
        if con is not None:
            try:
                for m in mdcatalog.series_sources():
                    if m["provider_id"] == "yahoo" and m["provider_code"]:
                        seen.add((m["series_id"], "yahoo"))
                        r = con.execute("SELECT trade_date, 1 FROM yahoo_daily WHERE symbol=?", (m["provider_code"],)).fetchall()
                        self.save((m["series_id"], "yahoo", "ovh"), fold((str(a)[:10], b) for a, b in r), rows=len(r), basis="yahoo.db 실제 건수")
            except sqlite3.Error as e:
                errors["야후 원자재"] = type(e).__name__
            finally:
                con.close()
        if not errors:
            self.drop_missing("ovh", seen, ids)
        return {"errors": errors}

    @staticmethod
    def _ro(p: str | None) -> sqlite3.Connection | None:
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10.0) if p and os.path.exists(p) else None

    def _main(self, key: tuple[str, str, str], t: str) -> None:
        if t in LOCAL_TS:
            from ..sysdiag import kst

            by: dict[str, int] = defaultdict(int)
            for (ts,) in self.db.rows(f"SELECT {LOCAL_TS[t]} FROM {t}"):
                by[str(kst(int(ts)))[:10]] += 1
            self.save(key, fold(by.items()), rows=sum(by.values()), basis="실제 건수")
        elif t in LOCAL_SMALL:
            self.small(key, lambda s: self.db.rows(s), t, LOCAL_SMALL[t])
        elif t in LOCAL_HOP:
            self.hop(key, lambda s, p: self.db.rows(s, p), t, rows=int(self.db.scalar(f"SELECT COUNT(*) FROM {t}") or 0), basis="실제 건수")


# ====================================================================== 판정(화면): dc_* 만 읽음
STATUS = {"ok": ("정상 보유", "●"), "partial": ("일부 보유", "½"), "missing": ("누락 존재", "▲"), "none": ("미보유", "○"),
          "before": ("공급처 제공 이전", "–"), "unknown": ("확인 불가", "?")}
EXP_NOTE = {"calendar": "거래일 달력", "inferred": "같은 시장의 다른 자료가 있는 날", "period": "발표 주기", "none": "거래일을 확인할 수 없음", "event": "발생할 때만 생기는 자료"}
LAG = {"D": 1, "W": 14, "M": 62, "Q": 125, "1m": 1}       # 아직 나오지 않은 자료를 누락으로 세지 않기 위한 여유(일). 수집 일정의 예정일이 있으면 그 값을 우선


def month_iter(a: str, b: str) -> list[str]:
    y, m = int(a[:4]), int(a[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= b[:7]:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def weekday_mask(month: str) -> int:
    y, m = int(month[:4]), int(month[5:7])
    return sum(1 << (d - 1) for d in range(1, _cal.monthrange(y, m)[1] + 1) if date(y, m, d).weekday() < 5)


def range_mask(month: str, a: str | None, b: str | None) -> int:
    """그 달에서 [a, b] 안의 날짜 표시."""
    n = _cal.monthrange(int(month[:4]), int(month[5:7]))[1]
    lo = 1 if not a or a[:7] < month else (n + 1 if a[:7] > month else int(a[8:10]))
    hi = n if not b or b[:7] > month else (0 if b[:7] < month else int(b[8:10]))
    return sum(1 << (d - 1) for d in range(lo, hi + 1))


def clean_start(v: Any) -> str | None:
    """'1998-11-13'·'1965-01' 만 날짜로 쓴다('최근 3년' 같은 설명은 판정에 쓰지 않음)."""
    s = str(v or "")
    try:
        return date.fromisoformat(s if len(s) == 10 else s + "-01").isoformat()
    except ValueError:
        return None


class Coverage:
    """dc_* 를 한 번 읽어 여러 항목을 판정한다."""

    def __init__(self, db: Any) -> None:
        self.state = db.query("SELECT * FROM dc_state")
        self.have: dict[str, dict[tuple[str, str], Months]] = defaultdict(lambda: defaultdict(dict))
        for r in db.query("SELECT item_id, provider_id, store, month, rows_n, days_mask FROM dc_coverage"):
            self.have[r["item_id"]][(r["provider_id"], r["store"])][r["month"]] = (r["rows_n"], int(r["days_mask"]))
        cal = self.have.pop(CAL, {})
        self.open = {m: ms for (m, s), ms in cal.items() if s == "open"}
        self.closed = {m: ms for (m, s), ms in cal.items() if s == "closed"}
        self.states: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in self.state:
            if r["item_id"] != CAL:
                self.states[r["item_id"]].append(r)
        self._union: dict[str, dict[str, int]] = {}
        self.peers: dict[str, list[str]] = defaultdict(list)       # 시장 → 날마다 생기는 항목
        self._inf: dict[tuple[str, str], dict[str, int]] = {}

    def union(self, item: str) -> dict[str, int]:
        """공급처·저장 위치를 합친 보유 날짜(같은 날은 한 번만)."""
        if item not in self._union:
            out: dict[str, int] = defaultdict(int)
            for ms in self.have.get(item, {}).values():
                for m, (_n, k) in ms.items():
                    out[m] |= k
            self._union[item] = dict(out)
        return self._union[item]

    def expected(self, item: str, market: str | None, freq: str, month: str) -> tuple[int | None, str]:
        if freq == "E" or market is None and freq in ("D", "1m"):
            return None, "event" if freq == "E" else "none"
        if freq == "M":
            return 1, "period"
        if freq == "Q":
            return (1 if int(month[5:7]) in (1, 4, 7, 10) else 0), "period"
        if freq == "W":
            return None, "period"       # 주 단위는 month_status 에서 주마다 확인
        o, c = self.open.get(market or "", {}).get(month, (0, 0))[1], self.closed.get(market or "", {}).get(month, (0, 0))[1]
        wd = weekday_mask(month)
        if o and (o | c) & wd == wd or o and market == "KRX" and self._krx_known(month):
            return o, "calendar"
        # 달력이 비어 있으면: 같은 시장의 다른 항목 절반 이상이 자료를 가진 날을 거래일로 본다
        others = [self.union(p).get(month, 0) for p in self.peers.get(market or "", []) if p != item]
        others = [x for x in others if x]
        if len(others) >= 2:
            need = (len(others) + 1) // 2
            inf = sum(1 << i for i in range(31) if sum(x >> i & 1 for x in others) >= need)
            return (inf | o) & ~c, "inferred"
        return None, "none"

    def _krx_known(self, month: str) -> bool:
        """trading_days 는 개장일만 적는다. 기록 기간 안쪽의 달은 적히지 않은 날을 휴장으로 본다."""
        ks = self.open.get("KRX", {})
        return bool(ks) and min(ks) < month < max(ks)

    def month_status(self, item: str, month: str, *, market: str | None, freq: str, start: str | None, upto: str, excused: Iterable[tuple[str, str]] = ()) -> dict[str, Any]:
        """upto = 지금 있어야 할 마지막 날짜. 이 날짜 뒤는 판정하지 않는다."""
        have = self.union(item).get(month, 0)
        first, last = self._range(item)
        rng = range_mask(month, start, upto)
        exp, basis = self.expected(item, market, freq, month)
        ex = 0
        for a, b in excused:
            ex |= range_mask(month, a, b)
        out = {"month": month, "days": bin(have).count("1"), "basis": basis, "expected": None, "missing": []}
        end = f"{month}-{_cal.monthrange(int(month[:4]), int(month[5:7]))[1]:02d}"
        if start and end < start:
            return {**out, "status": "before"}
        if month > upto[:7] and not have:
            return {**out, "status": None}
        if freq == "W":
            miss, n = self._weeks(item, month, rng & ~ex)
        else:
            miss, n = (mask_days(month, exp & rng & ~ex & ~have), bin(exp & rng).count("1")) if exp is not None else (None, None)
        out.update(expected=n, missing=miss or [])
        if not have:
            if exp == 0 or n == 0 or not rng:
                return {**out, "status": None}       # 이 달에 나올 자료가 없음(분기 자료의 중간 달 등)
            if freq == "E":
                return {**out, "status": "none" if not first else None}
            return {**out, "status": "missing" if first and last and first < f"{month}-01" and end < last else "none"}
        if miss is None:
            full = weekday_mask(month) & rng
            return {**out, "status": "ok" if freq != "E" and full and full & ~have == 0 else "unknown"}
        if not miss:
            return {**out, "status": "ok"}
        inner = [d for d in miss if first and last and first < d < last]
        return {**out, "status": "missing" if inner else "partial"}

    def _range(self, item: str) -> tuple[str | None, str | None]:
        return bounds({k: (None, v) for k, v in self.union(item).items()})

    def _weeks(self, item: str, month: str, rng: int) -> tuple[list[str], int]:
        """그 달에 끝나는 주(토요일 기준)마다 자료가 하나라도 있는지."""
        u = self.union(item)
        miss, n = [], 0
        for d in mask_days(month, rng):
            x = date.fromisoformat(d)
            if x.weekday() != 5:
                continue
            n += 1
            wk = [(x - timedelta(days=i)).isoformat() for i in range(7)]
            if not any(u.get(y[:7], 0) & bit(y) for y in wk):
                miss.append(d)
        return miss, n

    def year_status(self, item: str, year: int, **kw: Any) -> dict[str, Any]:
        ms = [self.month_status(item, f"{year}-{m:02d}", **kw) for m in range(1, 13)]
        ss = {m["status"] for m in ms if m["status"]}
        if not ss:
            st = None
        elif ss == {"before"} or ss == {"none"} or ss == {"before", "none"}:
            st = "none" if "none" in ss else "before"
        elif "missing" in ss:
            st = "missing"
        elif ss & {"partial", "none"}:
            st = "partial"
        elif "unknown" in ss:
            st = "unknown"
        else:
            st = "ok"
        return {"year": year, "status": st, "days": sum(m["days"] for m in ms), "missing": sum(len(m["missing"]) for m in ms),
                "basis": sorted({m["basis"] for m in ms if m["status"] and m["status"] != "before"}), "months": ms}
