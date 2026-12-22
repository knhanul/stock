"""외부 AI 로 내보낼 내용(허용 목록 방식).

research  : 날짜·국가·시장 분류·경제 분야·출처 유형처럼 목록에서 고른 값만. 시세·계산 결과는 자리 자체가 없다.
narrative : 문장마다 붙은 원본(지표·공급처)이 모두 '외부 AI 전송 허용'으로 확인된 것만. 하나라도 미확인이면 문장째 뺀다
            (원본·계산값·파생 문장 모두 같은 규칙 → 다른 형태로 바꿔 제한을 피할 수 없다).
마지막에 비밀값·개인정보 모양이 있으면 보내지 않는다.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Callable

from stockp0.secrets import REDACTOR

from . import config as C


class Refused(ValueError):
    """외부로 보낼 수 없음(사유를 화면에 그대로 보여도 되는 문구)."""


_PRIVATE = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "전자우편 주소"),
    (re.compile(r"\b01[016-9][- ]?\d{3,4}[- ]?\d{4}\b"), "전화번호"),
    (re.compile(r"\b\d{6}[- ][1-4]\d{6}\b"), "주민등록번호"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "회원 ID"),
    (re.compile(r"\b\d{8}-\d{2}\b"), "계좌번호"),
    (re.compile(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b"), "내부 주소"),
    (re.compile(r"\b(?:sk-|gAAAA|eyJ)[\w-]{16,}|\b[A-Za-z0-9+/_-]{40,}\b"), "인증정보로 보이는 긴 문자열"),
)


def guard(text: str) -> str:
    """보내기 직전 마지막 검사. 하나라도 걸리면 통째로 거절한다(가려서 보내지 않음)."""
    if REDACTOR.text(text) != text:
        raise Refused("인증정보가 섞여 있어 보내지 않습니다.")
    for rx, what in _PRIVATE:
        if rx.search(text):
            raise Refused(f"{what}가 섞여 있어 보내지 않습니다.")
    if len(text) > 24000:
        raise Refused("보낼 내용이 너무 깁니다.")
    return text


def _d(v: Any) -> date:
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        raise ValueError("날짜는 YYYY-MM-DD") from None


def _pick(v: Any, allowed: dict[str, str], default: list[str], n: int = 8) -> list[str]:
    if v is None:
        return sorted(default)
    if not isinstance(v, list) or not v or len(v) > n or any(x not in allowed for x in v):
        raise ValueError("목록에 없는 분류입니다")
    return sorted(set(v))


ALL_FIELDS = [k for k in C.CATEGORIES if k != "other"]


def research_params(kind: str, p: dict[str, Any], cfg: dict[str, Any], today: date) -> dict[str, Any]:
    """요청 → 외부로 나가는 값 전부(정규화). 여기 없는 이름은 버려지고 절대 나가지 않는다."""
    d = _d(p.get("date") or today.isoformat())
    base = {"countries": ["US", "KR", "GLOBAL"], "markets": ["us_equity", "kr_equity"], "fields": ALL_FIELDS}
    if kind == "HISTORICAL_EVENT":
        if d >= today:
            raise ValueError("과거 날짜만 조사할 수 있습니다")
        if d.year < 1950:
            raise ValueError("1950년 이후만 조사할 수 있습니다")
        n = p.get("lookback_days") or cfg["lookback_days"]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 7:
            raise ValueError("조사 범위는 직전 1~7일")
        a, z = d - timedelta(days=n), d
    elif kind == "UPCOMING_EVENT":
        if d != today:
            raise ValueError("예정 일정은 오늘 기준으로만 조사합니다")
        a, z = d, d + timedelta(days=cfg["upcoming_days"])
        base["fields"] = ["bok", "central_bank", "earnings", "fed", "indicator", "policy"]
    elif kind in ("DAILY_BRIEF", "OVERNIGHT_US"):
        if d > today:
            raise ValueError("아직 오지 않은 날짜입니다")
        back = 3 if d.weekday() == 0 else 1            # 월요일이면 금요일 밤까지
        a, z = d - timedelta(days=back), d
        if kind == "OVERNIGHT_US":
            base["countries"], base["markets"] = ["GLOBAL", "US"], ["energy", "fx", "gold", "rates", "semis", "us_equity"]
    else:
        raise ValueError(f"조사 작업이 아닙니다: {kind}")
    out = {"kind": kind, "date": d.isoformat(), "date_from": a.isoformat(), "date_to": z.isoformat(),
           "countries": _pick(p.get("countries"), C.COUNTRIES, base["countries"]), "markets": _pick(p.get("markets"), C.MARKETS, base["markets"]),
           "fields": _pick(p.get("fields"), C.CATEGORIES, base["fields"], 16), "source_types": list(C.SOURCE_TYPES), "max_events": C.KINDS[kind]["max_events"]}
    if kind == "DAILY_BRIEF":
        slot = p.get("slot") or "pre"
        if slot not in ("pre", "intraday", "post"):
            raise ValueError("구분은 pre·intraday·post")
        out["slot"] = slot
    return out


def filter_sentences(items: list[dict[str, Any]], permitted: Callable[[str, str], bool]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(보낼 문장, 뺀 문장). items: {id, text, class: raw|calc|derived|event, src: [[지표, 공급처], …]}. 출처를 모르는 문장은 뺀다."""
    keep, held = [], []
    memo: dict[tuple[str, str], bool] = {}
    for x in items:
        if x["class"] == "event":                      # 공개 출처가 확인된 사건(시세 아님)
            keep.append(x)
            continue
        ok = bool(x.get("src"))
        for s in x.get("src") or []:
            k = (str(s[0]), str(s[1]))
            if k not in memo:
                memo[k] = bool(permitted(*k))
            ok = ok and memo[k]
        (keep if ok else held).append(x)
    return keep, held
