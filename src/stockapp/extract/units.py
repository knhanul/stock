"""단위·자료 정의 정규화(STOCK-05A 3-3절).

문자열 비교(소문자 변환)로 단위를 맞추면 'USD'(달러)와 'USd'(센트)가 같아지고, '원'과 '원(1달러당)'은 달라진다.
여기서는 단위를 뜻 단위(통화·센트·%·bp·지수 기준시점·물량 단위·배수·환율 방향)로 풀어서 비교한다.
- 대소문자는 바꾸지 않는다(USD ≠ USd). '센트'·'¢'·'USd' 는 센트, '달러'·'USD'·'Dollars' 는 달러.
- 괄호 안 설명('(센트)'·'(1달러당)')은 같은 뜻을 다시 적은 것이면 차이로 보지 않는다.
- 지표 정의(시장환율·매매기준율, 현물·선물, 국채 가격·수익률)는 단위가 아니라 정의 차이다 → definition_tags 로 따로 본다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

SAME, DIFF, UNKNOWN = "same", "different", "unknown"

_CUR = [  # (패턴, 통화) — 순서 중요: 센트를 달러보다 먼저
    (re.compile(r"USd|센트|¢|[Cc]ents?\b"), "USd"),
    (re.compile(r"USD|US\$|달러|(?<=[천만억])불|[Dd]ollars?\b"), "USD"),
    (re.compile(r"KRW|원(?!자재)"), "KRW"),
    (re.compile(r"JPY|엔"), "JPY"),
    (re.compile(r"CNY|위안"), "CNY"),
    (re.compile(r"EUR|유로"), "EUR"),
]
_PER = [("배럴", re.compile(r"배럴|[Bb]arrel")), ("부셸", re.compile(r"부셸|[Bb]ushel")), ("트로이온스", re.compile(r"트로이\s*온스|[Tt]roy")),
        ("파운드", re.compile(r"파운드|\b[Ll]b\b|[Pp]ound")), ("MMBtu", re.compile(r"MMBtu")), ("톤", re.compile(r"톤|[Tt]onne"))]
_MULT = [(re.compile(r"십억|[Bb]illions? of"), 1e9), (re.compile(r"백만|[Mm]illions? of"), 1e6), (re.compile(r"천(?!연)|[Tt]housands? of"), 1e3)]
_FXCUR = {"원": "KRW", "엔": "JPY", "위안": "CNY", "달러": "USD", "유로": "EUR"}


@dataclass
class Unit:
    raw: str
    currency: str | None = None        # KRW·USD·USd(센트)·JPY…
    scale: str | None = None           # percent·bp·index·points·count
    per: str | None = None             # 물량 단위(배럴·부셸…)
    mult: float | None = None          # 천·백만·십억
    base: str | None = None            # 지수 기준시점(2020=100 등)
    fx: tuple[str, str] | None = None  # (호가 통화, 기준 통화) — 원(1달러당) = ("KRW","USD")
    real: bool = False                 # 실질(연쇄 가중 달러 등)
    notes: list[str] = field(default_factory=list)

    def known(self) -> bool:
        return any((self.currency, self.scale, self.per, self.mult, self.base, self.fx))


def parse(u: str | None, *, context: dict[str, Any] | None = None) -> Unit:
    """단위 문자열 → 뜻 단위. context: {"fx": ("KRW","USD")} 처럼 지표 정의(환율 방향 등)."""
    raw = (u or "").strip()
    x = Unit(raw)
    if not raw:
        return x
    t = raw
    m = re.search(r"(원|엔|위안|유로)\s*\(\s*1\s*달러\s*당\s*\)", t) or re.search(r"(원|엔|위안|유로)\s*/\s*(?:1\s*)?달러", t)
    if m:
        x.fx = (_FXCUR[m.group(1)], "USD")
    m2 = re.search(r"달러\s*/\s*(원|엔|위안)", t)
    if m2:
        x.fx = ("USD", _FXCUR[m2.group(1)])
    if re.search(r"\bbp\b|basis\s*points?|베이시스", t, re.I):
        x.scale = "bp"
    elif re.search(r"%|퍼센트|[Pp]ercent", t):
        x.scale = "percent"
    mb = re.search(r"(\d{4}(?:[-.]\d{2})?(?:\s*-\s*\d{2,4})?)\s*=\s*100", t)
    if mb:
        x.base = re.sub(r"\s+", "", mb.group(1))
        x.scale = x.scale or "index"
    elif re.search(r"지수|[Ii]ndex", t):
        x.scale = x.scale or "index"
    if re.search(r"포인트|\bpt\b|[Pp]oints?", t) and x.scale is None:
        x.scale = "points"
    if re.search(r"[Pp]ersons|[Nn]umber\b|명|건", t):
        x.scale = x.scale or "count"
    if re.search(r"[Cc]hained|실질", t):
        x.real = True
    for pat, k in _MULT:
        if pat.search(t):
            x.mult = k
            break
    for name, pat in _PER:
        if pat.search(t):
            x.per = name
            break
    if x.fx is None:
        for pat, cur in _CUR:
            if pat.search(t):
                x.currency = cur
                break
    ctx = context or {}
    # 환율 지표에서 '원'만 적힌 경우: 지표 정의의 방향(1달러당 원)으로 읽는다
    if x.fx is None and ctx.get("fx") and x.currency == ctx["fx"][0] and not x.per and x.scale is None:
        x.fx, x.currency = tuple(ctx["fx"]), None
        x.notes.append("지표 정의로 환율 방향 보충")
    return x


def compare(a: str | None, b: str | None, *, context: dict[str, Any] | None = None) -> tuple[str, str]:
    """두 단위 문자열이 같은 뜻인지. (same|different|unknown, 설명)."""
    if not a or not b:
        return UNKNOWN, "단위가 한쪽에 없음"
    if a.strip() == b.strip():
        return SAME, "문자열 일치"
    ua, ub = parse(a, context=context), parse(b, context=context)
    if not ua.known() or not ub.known():
        return UNKNOWN, f"해석하지 못한 단위('{a}' · '{b}')"
    diffs = []
    for f, name in (("currency", "통화(USD·USd 구분)"), ("scale", "%·bp·지수 구분"), ("per", "물량 단위"), ("mult", "배수"),
                    ("fx", "환율 방향")):
        va, vb = getattr(ua, f), getattr(ub, f)
        if va is not None and vb is not None and va != vb:
            diffs.append(name)
    if ua.base and ub.base and ua.base.replace(".", "-") != ub.base.replace(".", "-"):
        diffs.append("지수 기준시점")
    if ua.real != ub.real and (ua.currency or ub.currency):
        diffs.append("명목·실질")
    if diffs:
        return DIFF, "다른 점: " + ", ".join(diffs)
    return SAME, "같은 뜻(표기 차이만)"


# ------------------------------------------------------------------ 지표 정의(단위가 아닌 정의 차이)
def definition_tags(series_id: str | None, basis: dict[str, Any] | None = None) -> dict[str, str]:
    """정의 꼬리표. 같은 표준 ID 라도 공급처 산출 기준이 다르면 꼬리표가 다르다."""
    b = basis or {}
    sid = series_id or ""
    pb = str(b.get("price_basis") or "")
    inst = str(b.get("instrument") or "")
    tags: dict[str, str] = {}
    if sid.startswith("FX.USDKRW"):
        tags["fx_rate"] = "base_rate" if (sid.endswith("BOK_BASE") or "매매기준율" in pb) else "market"
    if inst in ("future_cont", "future") or "선물" in pb:
        tags["contract"] = "future"
    elif inst == "spot" or "현물" in pb:
        tags["contract"] = "spot"
    if sid.startswith("RATE.") or b.get("kind") in ("rate", "unknown"):
        if b.get("kind") == "bond_price" or "채권 가격" in pb:
            tags["bond"] = "price"
        elif b.get("unconfirmed") or b.get("kind") == "unknown":
            tags["bond"] = "unconfirmed"
        else:
            tags["bond"] = "yield"
        if "CMT" in pb or "만기 고정" in pb:
            tags["yield_def"] = "constant_maturity"
        elif "시장 수익률" in pb:
            tags["yield_def"] = "market_quote"
        if "실효" in pb or sid == "RATE.US.EFFR":
            tags["policy"] = "effective"
        elif "목표" in pb or "TARGET" in sid:
            tags["policy"] = "target"
    return tags


def definition_conflict(sa: str | None, ba: dict[str, Any] | None, sb: str | None, bb: dict[str, Any] | None) -> list[str]:
    """두 결과의 정의가 다른 점(같은 시계열로 비교·병합하면 안 되는 이유)."""
    ta, tb = definition_tags(sa, ba), definition_tags(sb, bb)
    names = {"fx_rate": "시장환율·매매기준율", "contract": "현물·선물", "bond": "국채 가격·수익률(또는 미확인)", "yield_def": "수익률 산출 방식",
             "policy": "실효 금리·정책 목표"}
    out = []
    for k, n in names.items():
        if k in ta and k in tb and ta[k] != tb[k]:
            out.append(n)
        elif k == "bond" and "unconfirmed" in (ta.get(k), tb.get(k)):
            out.append(n)
    return out


def unit_context(series_id: str | None) -> dict[str, Any]:
    sid = series_id or ""
    m = re.match(r"FX\.USD(KRW|JPY|CNY)", sid)
    if m:
        return {"fx": (m.group(1), "USD")}
    return {}
