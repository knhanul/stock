"""AI 응답 검증(서버). 형식이 어긋난 응답은 버리고, 사건 하나만 잘못됐으면 그 사건만 뺀다(이유 기록).

근거 수준은 여기서 정하지 않는다(events.evidence: 서버가 아는 공식 주소 + 실제로 열린 주소만으로 계산).
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from ..ai import CAUSAL, _numbers
from . import config as C

MAX_BYTES = 400_000
ADVICE = ("매수하", "매도하", "사야", "팔아야", "담아야", "추천", "확실히", "반드시 오", "반드시 내", "오를 것", "내릴 것", "오를 확률", "내릴 확률", "상승할 확률", "하락할 확률", "수익을 보장")
COUNTRY_TZ = {"US": "America/New_York", "KR": "Asia/Seoul", "JP": "Asia/Tokyo", "CN": "Asia/Shanghai", "HK": "Asia/Hong_Kong", "TW": "Asia/Taipei", "GB": "Europe/London", "DE": "Europe/Berlin",
              "FR": "Europe/Paris", "EU": "Europe/Brussels"}


class BadResult(ValueError):
    """응답 전체를 쓸 수 없음. kind: bad_json(형식) · rejected(내용)"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def parse(text: Any) -> dict[str, Any]:
    """AI 글 → JSON 객체. 코드 블록 표시나 앞뒤 설명은 벗기지만 내용은 고치지 않는다."""
    if not isinstance(text, str) or not text.strip():
        raise BadResult("bad_json", "빈 응답")
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise BadResult("bad_json", "응답이 너무 큼")
    s = text.strip()
    a, z = s.find("{"), s.rfind("}")
    if a < 0 or z <= a:
        raise BadResult("bad_json", "JSON 객체 없음")

    def no_const(x: str) -> Any:
        raise ValueError(x)
    for cand in (s, s[a:z + 1]):
        try:
            o = json.loads(cand, parse_constant=no_const)
        except (ValueError, RecursionError):
            continue
        if isinstance(o, dict):
            return o
    raise BadResult("bad_json", "JSON 해석 실패")


_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_TAG = re.compile(r"<[^<>]{1,200}>")


def _text(v: Any, n: int, *, need: bool = False, name: str = "") -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if need:
            raise ValueError(f"{name} 없음")
        return None
    if not isinstance(v, str):
        raise ValueError(f"{name} 형식 오류")
    s = re.sub(r"[ \t]+", " ", _TAG.sub("", _CTRL.sub("", v))).strip()
    if need and not s:
        raise ValueError(f"{name} 없음")
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _date(v: Any, name: str) -> date:
    try:
        return date.fromisoformat(str(v)[:10] if isinstance(v, str) else "")
    except ValueError:
        raise ValueError(f"{name} 형식 오류") from None


def clean_url(v: Any) -> str | None:
    """http(s) 주소만. 계정 정보·조각(#)·추적 꼬리표는 뗀다. 이상하면 None."""
    if not isinstance(v, str) or len(v) > 1000 or re.search(r"[\s<>\"'\\]", v.strip()):
        return None
    try:
        u = urlsplit(v.strip())
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or u.username or u.password or port not in (None, 80, 443):
        return None
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+", host) or host.endswith((".local", ".internal", ".localhost", ".example", ".invalid", ".test")):
        return None
    q = "&".join(x for x in u.query.split("&") if x and not x.lower().startswith(("utm_", "fbclid", "gclid")))
    return urlunsplit((u.scheme, host, u.path or "/", q, ""))


def _list(v: Any, allowed: dict[str, str], name: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError(f"{name} 형식 오류")
    out = sorted({x for x in v if x in allowed})
    if not out:
        raise ValueError(f"{name} 분류 없음")
    return out[:8]


def tz_name(countries: list[str]) -> str:
    """시간대를 모를 때: 가장 늦게 하루가 끝나는 미국 동부 기준(당시 알 수 있던 시각을 이르게 잡지 않게)."""
    return COUNTRY_TZ.get(countries[0], "America/New_York") if len(countries) == 1 else "America/New_York"


def event(raw: Any, *, lo: date, hi: date, now: int, scheduled: bool) -> dict[str, Any]:
    """사건 하나 검증 → 저장 형태. 잘못이면 ValueError(이유)."""
    if not isinstance(raw, dict):
        raise ValueError("사건 형식 오류")
    title = _text(raw.get("title"), 200, need=True, name="제목")
    d = _date(raw.get("occurred_date"), "발생 날짜")
    if not lo <= d <= hi:
        raise ValueError(f"발생 날짜 {d} 가 조사 범위 밖")
    cs = _list(raw.get("countries"), C.COUNTRIES, "국가")
    ms = _list(raw.get("markets"), C.MARKETS, "시장")
    cat = raw.get("category")
    if cat not in C.CATEGORIES:
        raise ValueError("사건 분류 오류")
    imp = raw.get("importance")
    if isinstance(imp, bool) or not isinstance(imp, int) or not 1 <= imp <= 5:
        raise ValueError("중요도는 1~5")
    tz, t = None, None
    if raw.get("timezone"):
        try:
            ZoneInfo(str(raw["timezone"]))
            tz = str(raw["timezone"])[:48]
        except (KeyError, ValueError, OSError):
            tz = None
    if isinstance(raw.get("occurred_time"), str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", raw["occurred_time"]):
        t = raw["occurred_time"]
    at = int(datetime.fromisoformat(f"{d}T{t}:00").replace(tzinfo=ZoneInfo(tz)).timestamp()) if t and tz else None
    if not scheduled and at is not None and at > now:
        raise ValueError("아직 오지 않은 시각의 사건")
    pub = None
    if isinstance(raw.get("published_at"), str):
        try:
            p = datetime.fromisoformat(raw["published_at"].replace("Z", "+00:00"))
            pub = int(p.timestamp()) if p.tzinfo is not None else None      # 시간대가 없으면 쓰지 않음(추측하지 않음)
        except (ValueError, OverflowError):
            pub = None
    if pub is not None and (pub > now or (not scheduled and pub < int(datetime(d.year, d.month, d.day, tzinfo=ZoneInfo("UTC")).timestamp()) - 14 * 3600)):
        pub = None                                                          # 일어나기 전 날짜나 미래의 공개시각은 믿지 않음
    after = []
    for x in raw.get("aftermath") or [] if isinstance(raw.get("aftermath"), (list, type(None))) else []:
        try:
            ad, tx = _date(x.get("date"), "날짜"), _text(x.get("text"), 400, need=True, name="내용")
            if d <= ad and int(datetime(ad.year, ad.month, ad.day, tzinfo=ZoneInfo("UTC")).timestamp()) <= now:
                after.append({"date": ad.isoformat(), "text": tx})
        except (ValueError, AttributeError):
            continue
    srcs, seen = [], set()
    for x in (raw.get("sources") if isinstance(raw.get("sources"), list) else [])[:10]:
        u = clean_url(x.get("url")) if isinstance(x, dict) else None
        if u is None or u in seen:
            continue
        seen.add(u)
        try:
            pd = _date(x.get("published_date"), "게시일").isoformat() if x.get("published_date") else None
        except ValueError:
            pd = None
        srcs.append({"url": u, "title": _text(x["title"], 300) if isinstance(x.get("title"), str) else None,
                     "publisher": _text(x["publisher"], 150) if isinstance(x.get("publisher"), str) else None, "published_date": pd})
    out = {"title": title, "occurred_date": d.isoformat(), "occurred_time": t, "tz": tz, "occurred_at": at, "published_at": pub, "countries": cs, "markets": ms, "category": cat,
           "importance": imp, "status": "scheduled" if scheduled else "occurred", "facts": _text(raw.get("facts"), 900, need=True, name="사실 요약"),
           "background": _text(raw.get("background"), 700), "market_link": _text(raw.get("market_link"), 500), "interpretation": _text(raw.get("interpretation"), 500),
           "uncertain": _text(raw.get("uncertain"), 500), "aftermath": after[:6], "sources": srcs}
    for k in ("title", "facts", "background", "market_link", "interpretation", "uncertain"):
        if out[k] and any(w in out[k] for w in ADVICE):
            raise ValueError("투자 권유·단정 전망 표현")
    return out


def research(o: dict[str, Any], params: dict[str, Any], now: int) -> dict[str, Any]:
    """{events, dropped:[이유], no_clear_cause}. 전체 형식이 틀리면 BadResult."""
    if o.get("schema") != "event-research-v1" or not isinstance(o.get("events"), list):
        raise BadResult("bad_json", "schema·events 필드 오류")
    scheduled = params["kind"] == "UPCOMING_EVENT"
    lo, hi = date.fromisoformat(params["date_from"]), date.fromisoformat(params["date_to"])
    ev, dropped = [], []
    for x in o["events"][:params["max_events"] * 2]:
        try:
            ev.append(event(x, lo=lo if scheduled else lo - timedelta(days=1), hi=hi, now=now, scheduled=scheduled))
        except ValueError as e:
            dropped.append(str(e)[:120])
    if o["events"] and not ev:
        raise BadResult("rejected", f"쓸 수 있는 사건 없음: {dropped[0]}")
    ev.sort(key=lambda e: -e["importance"])
    return {"schema": "event-research-v1", "no_clear_cause": o.get("no_clear_cause") is True or not ev, "events": ev[:params["max_events"]], "dropped": dropped}


def narrative(o: dict[str, Any], sentences: list[dict[str, Any]]) -> dict[str, Any]:
    """시장 이야기 요약: 근거에 없는 숫자·원인·권유가 있으면 통째로 버린다(규칙 문장이 그대로 남음)."""
    if o.get("schema") != "story-summary-v1" or not isinstance(o.get("lines"), list) or not 3 <= len(o["lines"]) <= 5:
        raise BadResult("bad_json", "schema·lines(3~5개) 필드 오류")
    try:
        title = _text(o.get("title"), 80, need=True, name="제목")
        lines = [_text(x, 300, need=True, name="문장") for x in o["lines"]]
    except ValueError as e:
        raise BadResult("bad_json", str(e)) from None
    text, base = " ".join([title, *lines]), " ".join(x["text"] for x in sentences)          # type: ignore[list-item]
    extra = _numbers(text) - _numbers(base) - {n.lstrip("-") for n in _numbers(base)}
    if extra:
        raise BadResult("rejected", f"근거에 없는 숫자 {sorted(extra)[:3]}")
    if w := next((w for w in ADVICE if w in text), None) or next((w for w in CAUSAL if w in text and w not in base), None):
        raise BadResult("rejected", f"근거에 없는 원인·권유 표현({w})")
    ids = {x["id"] for x in sentences}
    return {"schema": "story-summary-v1", "title": title, "lines": lines, "refs": [r for r in o.get("refs") or [] if r in ids][:30] if isinstance(o.get("refs"), list) else []}
