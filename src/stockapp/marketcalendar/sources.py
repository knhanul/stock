"""공식 일정 페이지 읽기(수집 워커만, 하루 한 번). 주소는 코드에 고정하고 허용 목록(extract.allowlist)을 거친다.

- 태그 모양이 아니라 글자 순서로 읽는다(페이지 꾸밈이 바뀌어도 견디게). 기대한 만큼 나오지 않으면 '모양이 바뀜' 오류로 끝내고 저장된 일정은 건드리지 않는다.
- 미국 노동통계국(BLS)은 자동 접속을 막고, 한국은행은 회의표를 페이지에서 읽을 수 없다 → 확인한 공식 발표 자료(data/official.json)와 관리자가 넣는 파일로만 갱신한다.
"""

from __future__ import annotations

import csv
import html
import io
import re
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .store import item

UA = {"User-Agent": "Mozilla/5.0 (compatible; market-calendar/1.0)", "Accept": "text/html,text/csv,*/*"}
MONTHS = {m: i for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}
MON = "|".join(MONTHS) + "|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec"
TIMEOUT_S = 20


class SourceError(Exception):
    """받지 못했거나 읽을 수 없음. 저장된 일정은 그대로 둔다."""


def mon(s: str) -> int:
    return next(i for m, i in MONTHS.items() if m.startswith(s.rstrip(".")[:3]))


def lines(raw: str) -> list[str]:
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    t = html.unescape(re.sub(r"(?s)<[^>]+>", "\n", t)).replace("\xa0", " ")
    return [x for x in (re.sub(r"\s+", " ", y).strip() for y in t.split("\n")) if x]


def fetch(tr: Any, url: str) -> str:
    r = tr.request("GET", url, dict(UA), None, TIMEOUT_S)
    if r.status != 200 or not isinstance(r.body, str) or len(r.body) < 200:
        raise SourceError(f"응답 {r.status}" if r.status != 200 else "내용이 비어 있음")
    return r.body


def _ymd(y: int, m: int, d: int) -> str:
    return date(y, m, d).isoformat()


def need(items: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    if len(items) < n:
        raise SourceError(f"페이지 모양이 바뀐 것으로 보입니다(읽은 일정 {len(items)}개, 적어도 {n}개여야 함)")
    return items


# ------------------------------------------------------------------ 미국 연준
def parse_fed(raw: str, now: int) -> list[dict[str, Any]]:
    out, year, month, last = [], None, None, None
    for x in lines(raw):
        if m := re.fullmatch(r"(20\d\d) FOMC Meetings", x):
            year, month, last = int(m[1]), None, None
        elif year is None:
            continue
        elif m := re.fullmatch(rf"({MON})\.?(?:/({MON})\.?)?", x):
            month = (mon(m[1]), mon(m[2] or m[1]))
        elif month and (m := re.fullmatch(r"(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?(\*)?\s*(?:\((.+)\))?", x)):
            note = (m[4] or "").lower()
            if note and "cancel" not in note:                     # 예정 없던 회의·서면 의결은 일정으로 보지 않음
                last = None
                continue
            d = _ymd(year, month[1], int(m[2] or m[1]))
            last = d[:7]
            out.append(item("fomc", last, d, source="fed", fetched_at=now, status="cancelled" if note else "scheduled", components=["경제 전망 함께 발표"] if m[3] else []))
        elif last and (m := re.search(rf"Released ({MON})\.? (\d{{1,2}}), (20\d\d)", x)):
            out.append(item("fomc_minutes", last, _ymd(int(m[3]), mon(m[1]), int(m[2])), source="fed", fetched_at=now, title=f"FOMC {int(last[5:])}월 회의록 공개"))
            last = None
    return need(out, 12)


# ------------------------------------------------------------------ 미국 경제분석국
_Q = {"1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "first": 1, "second": 2, "third": 3, "fourth": 4}
_STAGE = (("advance", 1), ("initial", 1), ("second", 2), ("third", 3), ("updated", 3))


def _after(ref_end: date, m: int, d: int) -> str | None:
    """발표 월·일의 연도: 다루는 기간이 끝난 뒤 200일 안."""
    for y in (ref_end.year, ref_end.year + 1):
        x = date(y, m, d)
        if ref_end < x <= ref_end + timedelta(days=200):
            return x.isoformat()
    return None


def _month_end(y: int, m: int) -> date:
    return date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)


def parse_bea(raw: str, now: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    md = hm = None
    for x in lines(raw):
        if m := re.fullmatch(rf"({MON})\.? (\d{{1,2}})(?:, 20\d\d)?", x):
            md, hm = (mon(m[1]), int(m[2])), None
        elif m := re.fullmatch(r"(\d{1,2}):(\d\d) ?([AP])\.?M\.?.*", x, re.I):
            hm = f"{int(m[1]) % 12 + (12 if m[3].upper() == 'P' else 0):02d}:{m[2]}"
        elif md and re.search(r"Personal Income and Outlays", x):
            for m in re.finditer(rf"({'|'.join(MONTHS)})(?: and ({'|'.join(MONTHS)}))?,? (20\d\d)", x):
                y, mm = int(m[3]), mon(m[2] or m[1])
                if d := _after(_month_end(y, mm), *md):
                    out.append(item("us_pce", f"{y}-{mm:02d}", d, source="bea", fetched_at=now, time=hm, components=[f"{mm}월분"]))
        if md and re.search(r"\bGDP\b|Gross Domestic Product", x) and not re.search(r"by (State|County|Metro)|Samoa|Guam|Mariana|Virgin|Puerto|Territor|Satellite", x):
            q = re.search(r"\b(1st|2nd|3rd|4th|First|Second|Third|Fourth) Quarter(?: and (?:Annual|Year))?,? ?(20\d\d)", x, re.I)
            st = re.search(r"\b(Advance|Initial|Second|Third|Updated) Estimate", x, re.I)
            if q and st:
                n, y = _Q[q[1].lower()], int(q[2])
                k = dict(_STAGE)[st[1].lower()]
                if d := _after(_month_end(y, n * 3), *md):
                    out.append(item("us_gdp", f"{y}Q{n}-{k}", d, source="bea", fetched_at=now, time=hm, components=[f"{y}년 {n}분기", ("속보치", "잠정치", "확정치")[k - 1]]))
    return list({x["sid"]: x for x in out}.values())


# ------------------------------------------------------------------ 일본은행
def parse_boj(raw: str, now: int) -> list[dict[str, Any]]:
    t = re.sub(r"\s+", " ", re.sub(r"[\u200b\u200c\u200d\u2060\ufeff]", "", " ".join(lines(raw))))     # 숫자와 요일 사이의 줄바꿈·보이지 않는 글자
    out = {}
    marks = [(m.start(), int(m[1])) for m in re.finditer(r"\b(20\d\d)\b(?! ?\[| ?\()", t)]
    day = r"(\d{1,2}) ?\( ?(?:Mon|Tues?|Wed|Thurs?|Fri)[a-z]*\.? ?\)"
    # 두 날 사이의 쉼표가 있어야 한다: 앞줄 끝의 의사록 공개일과 다음 줄의 회의 첫날을 한 쌍으로 잡지 않게
    for m in re.finditer(rf"\b({MON})\.? ?{day} ?(?:, ?(?:and )?|and |[-–] ?)(?:({MON})\.? ?)?{day}", t):
        a, b = mon(m[1]), mon(m[3] or m[1])
        d1, d2 = int(m[2]), int(m[4])
        for y in dict.fromkeys(y for p, y in reversed(marks) if p < m.start()):        # 가장 가까운 앞쪽 연도부터, 요일이 맞는 해만
            try:
                x, z = date(y, a, d1), date(y, b, d2)
            except ValueError:
                continue
            wd = re.search(r"\( ?(\w{3})", m[0][m.start(4) - m.start():])
            if (z - x).days == 1 and wd and z.strftime("%a") == wd[1]:
                out[f"{y}-{b:02d}"] = item("boj", f"{y}-{b:02d}", z.isoformat(), source="boj", fetched_at=now)
                break
    return need(list(out.values()), 6)


# ------------------------------------------------------------------ MSCI
def _any_date(s: str) -> date | None:
    s = s.strip().strip('"')
    for f in ("%Y-%m-%d", "%Y%m%d", "%m/%d/%Y", "%m-%d-%Y", "%d-%b-%Y", "%d-%b-%y", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%Y/%m/%d", "%d-%B-%Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def parse_msci(raw: str, now: int) -> list[dict[str, Any]]:
    """행마다(칸 안을 | 로 나눈 형식 포함) 날짜 두 개(발표, 적용)를 찾는다. 발표월이 2·5·8·11월이고 적용이 발표 뒤 40일 안인 것만."""
    out = {}
    for row in csv.reader(io.StringIO(raw)):
        ds = sorted({d for c in row for p in c.split("|") if (d := _any_date(p))})
        if len(ds) < 2:
            continue
        a, e = ds[0], ds[1]
        if a.month in (2, 5, 8, 11) and 5 < (e - a).days <= 40:
            k = f"{a:%Y-%m}"
            out[k + "a"] = item("msci_announce", k, a.isoformat(), source="msci", fetched_at=now)
            out[k + "e"] = item("msci_effective", k, e.isoformat(), source="msci", fetched_at=now, components=[f"{a.month}월 정기 변경"])
    return need(list(out.values()), 4)


# ------------------------------------------------------------------ 한국투자증권(앞으로의 개장일·관심 종목 배당 기준일)
def _kis(client: Any, tr_id: str, path: str, q: dict[str, str], cont: str = "") -> tuple[dict[str, Any], str]:
    for attempt in (1, 2):
        h = {**client._headers(tr_id), **({"tr_cont": cont} if cont else {})}
        r = client.exec.call("GET", f"{client.base_url}{path}?{urllib.parse.urlencode(q)}", h, None)
        b = r.body if isinstance(r.body, dict) else {}
        if str(b.get("msg_cd", "")) in ("EGW00123", "EGW00121") and attempt == 1:
            client._token = None
            continue
        break
    if r.status != 200 or str(b.get("rt_cd", "")) != "0":
        raise SourceError(f"{tr_id} 응답 {r.status} {b.get('msg_cd') or ''}")
    return b, str({k.lower(): v for k, v in (r.headers or {}).items()}.get("tr_cont") or "")


def kis_open_days(client: Any, today: date, *, pages: int = 4) -> dict[str, int]:
    """앞으로의 개장일 여부. 하루 한 번만 부른다(공식 안내: 가급적 1일 1회)."""
    out: dict[str, int] = {}
    fk = nk = cont = ""
    for _ in range(pages):
        b, c = _kis(client, "CTCA0903R", "/uapi/domestic-stock/v1/quotations/chk-holiday", {"BASS_DT": f"{today:%Y%m%d}", "CTX_AREA_FK": fk, "CTX_AREA_NK": nk}, cont)
        rows = b.get("output") or []
        for r in rows if isinstance(rows, list) else [rows]:
            s, o = str(r.get("bass_dt") or ""), str(r.get("opnd_yn") or "")
            if re.fullmatch(r"20\d{6}", s) and o in ("Y", "N"):
                out[f"{s[:4]}-{s[4:6]}-{s[6:]}"] = int(o == "Y")
        fk, nk = str(b.get("ctx_area_fk") or "").strip(), str(b.get("ctx_area_nk") or "").strip()
        if c not in ("M", "F") or not nk:
            break
        cont = "N"
    if not out:
        raise SourceError("휴장일 조회 결과가 비어 있음")
    return out


def kis_dividends(client: Any, symbols: dict[str, str], a: date, b: date, now: int) -> list[dict[str, Any]]:
    """관심 종목의 배당 기준일. 이름은 우리 종목 표의 것을 쓴다. 운영 DB 에만 둔다(장기 저장 조건 확인 전)."""
    out = []
    for s, name in symbols.items():
        body, _ = _kis(client, "HHKDB669102C0", "/uapi/domestic-stock/v1/ksdinfo/dividend", {"CTS": "", "GB1": "0", "F_DT": f"{a:%Y%m%d}", "T_DT": f"{b:%Y%m%d}", "SHT_CD": s, "HIGH_GB": ""})
        rows = body.get("output1") or []
        for r in rows if isinstance(rows, list) else [rows]:
            d = re.sub(r"\D", "", str(r.get("record_date") or ""))
            if str(r.get("sht_cd") or "").strip() == s and re.fullmatch(r"20\d{6}", d):
                iso = f"{d[:4]}-{d[4:6]}-{d[6:]}"
                out.append(item("exdiv", f"{s}-{d}", iso, source="kis", fetched_at=now, title=f"{name} 배당 기준일", symbol=s, components=[str(r.get("divi_kind") or "").strip()] if r.get("divi_kind") else []))
    return list({x["sid"]: x for x in out}.values())


# 이름, 다루는 종류, 읽는 함수. 하나가 실패해도 나머지는 계속한다
Fn = Callable[[Any, int], list[dict[str, Any]]]
PAGES: dict[str, tuple[str, tuple[str, ...], Fn]] = {
    "fed": ("미국 연방준비제도", ("fomc", "fomc_minutes"), lambda tr, now: parse_fed(fetch(tr, "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"), now)),
    "bea": ("미국 경제분석국", ("us_gdp", "us_pce"), lambda tr, now: need(list({x["sid"]: x for u in ("https://www.bea.gov/news/schedule", "https://www.bea.gov/news/schedule/next-year")
                                                                              for x in parse_bea(fetch(tr, u), now)}.values()), 4)),
    "boj": ("일본은행", ("boj",), lambda tr, now: parse_boj(fetch(tr, "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"), now)),
    "msci": ("MSCI", ("msci_announce", "msci_effective"), lambda tr, now: parse_msci(fetch(tr, "https://app2.msci.com/eqb/pressreleases/archive/ir_dates.csv"), now)),
}
FILE_ONLY = {"bls": ("미국 노동통계국", ("us_cpi", "us_jobs", "us_ppi"), "공식 사이트가 자동 접속을 막아 확인한 발표 자료로 등록합니다"), "bok": ("한국은행", ("bok",), "회의 일정표를 자동으로 읽을 수 없어 확인한 발표 자료로 등록합니다")}
