"""동반 상승(co-rise) 관측.

검증용 예시 정의(사용자 확정 전): 같은 시장·세션·거래소에서 '전일 종가 대비 등락률' 기준으로,
후보를 제외한 다른 구성 종목 중 등락률이 양수인 종목 수를 센다.
- 관측 시점의 '동시 상승 여부'일 뿐, 같은 순간에 오르기 시작했다는 뜻이 아니다.
- 테마 구성 목록만으로 판정하지 않는다. 종목별 비교 가능한 관측값이 있어야 한다.
- 전체 구성 수를 모르면 null, 일부만 관측되면 '부분 관측', 전부 미관측이면 '판단 불가'.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

DEFINITION = "같은 시장·세션·거래소의 전일 종가 대비 등락률 > 0 인 다른 구성 종목 수 (후보·중복 제외)"


@dataclass
class CoRisePolicy:
    basis: str = "prev_close_change_rate"  # 비교 기준
    exchange: str = "KRX"
    session: str = "regular"
    max_skew_s: float = 30.0   # 후보 기준 시각과 구성 종목 관측 시각의 허용 시차
    max_age_s: float | None = None  # 공급원 시각이 있을 때만 적용. 없으면 데이터 나이 미측정
    flat_epsilon: float = 0.0  # |등락률| ≤ epsilon 이면 보합

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"definition": DEFINITION}


@dataclass
class MemberObs:
    symbol: str
    change_rate: float | None
    observed_mono_ns: int
    basis: str = "prev_close_change_rate"
    exchange: str = "KRX"
    session: str = "regular"
    source_wall_ns: int | None = None  # 공급원 기준 시각(없으면 None)


@dataclass
class CoRiseResult:
    theme_id: str
    candidate: str
    provider_member_count: int | None
    total_other: int | None       # 전체 타 구성 종목 수(모르면 None)
    listed_other: int             # 응답에 나온 타 구성 종목 수(중복 제거)
    duplicates_removed: int
    valid: int = 0
    up: int = 0
    flat: int = 0
    down: int = 0
    unobserved: int = 0
    stale: int = 0
    incomparable: int = 0
    candidate_up: bool | None = None
    coverage: str = "none"        # full | partial | none
    judgeable: bool = False
    judgement: str = "판단 불가"
    query_complete: bool = True
    members: dict[str, str] = field(default_factory=dict)  # 종목 → up/flat/down/stale/unobserved/incomparable
    note: str = "관측 시점의 동시 상승 여부. 같은 순간에 상승을 시작했다는 뜻이 아님"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _classify(o: MemberObs | None, policy: CoRisePolicy, ref_mono_ns: int, now_wall_ns: int | None) -> str:
    if o is None:
        return "unobserved"
    if o.basis != policy.basis or o.exchange != policy.exchange or o.session != policy.session:
        return "incomparable"
    if abs(o.observed_mono_ns - ref_mono_ns) > policy.max_skew_s * 1e9:
        return "stale"
    if policy.max_age_s is not None and o.source_wall_ns is not None and now_wall_ns is not None:
        if now_wall_ns - o.source_wall_ns > policy.max_age_s * 1e9:
            return "stale"
    if o.change_rate is None:
        return "incomparable"
    if o.change_rate > policy.flat_epsilon:
        return "up"
    if o.change_rate < -policy.flat_epsilon:
        return "down"
    return "flat"


def evaluate_corise(theme_id: str, candidate: str, member_symbols: Iterable[str], observations: Iterable[MemberObs],
                    *, provider_member_count: int | None, query_complete: bool, policy: CoRisePolicy,
                    ref_mono_ns: int, candidate_obs: MemberObs | None = None, now_wall_ns: int | None = None) -> CoRiseResult:
    listed: list[str] = []
    dups = 0
    for s in member_symbols:
        if s == candidate:
            continue
        if s in listed:
            dups += 1
            continue
        listed.append(s)
    obs: dict[str, MemberObs] = {}
    for o in observations:
        if o.symbol not in obs or o.observed_mono_ns > obs[o.symbol].observed_mono_ns:
            obs[o.symbol] = o  # 같은 종목 여러 관측이면 최신 1건만
    candidate_in_list = candidate in set(member_symbols) if not isinstance(member_symbols, set) else candidate in member_symbols
    total_other: int | None = None
    if provider_member_count is not None and query_complete:
        total_other = provider_member_count - (1 if candidate_in_list else 0)
    r = CoRiseResult(theme_id, candidate, provider_member_count, total_other, len(listed), dups, query_complete=query_complete)
    for s in listed:
        c = _classify(obs.get(s), policy, ref_mono_ns, now_wall_ns)
        r.members[s] = c
        setattr(r, c, getattr(r, c) + 1)
        if c in ("up", "flat", "down"):
            r.valid += 1
    if candidate_obs is not None:
        cc = _classify(candidate_obs, policy, ref_mono_ns, now_wall_ns)
        r.candidate_up = True if cc == "up" else (False if cc in ("flat", "down") else None)
    if total_other is not None and total_other > len(listed):
        r.unobserved += total_other - len(listed)  # 응답에 없는 구성 종목은 미관측(탈퇴 아님)
    if r.valid == 0:
        r.coverage, r.judgeable, r.judgement = "none", False, "판단 불가(유효 관측 없음)"
    else:
        known_total = total_other if total_other is not None else None
        full = known_total is not None and r.valid == known_total
        r.coverage = "full" if full else "partial"
        r.judgeable = True
        scope = f"{r.valid}/{known_total}" if known_total is not None else f"{r.valid}/전체 수 미상"
        r.judgement = f"관측 범위 {scope} 중 상승 {r.up}, 보합 {r.flat}, 하락 {r.down}" + ("" if full else " (부분 관측)")
    return r


def market_dedup(results: Iterable[CoRiseResult]) -> dict[str, Any]:
    """여러 테마 결과를 시장 단위로 합칠 때 같은 종목은 한 번만 센다.

    결과는 시간순으로 들어온다고 보고 종목마다 마지막 관측 분류를 쓴다(서로 다른 시점의 '상승'을 섞어 부풀리지 않음).
    분류가 시점에 따라 달라진 종목은 conflicting_symbols 에 따로 남긴다.
    """
    last: dict[str, str] = {}
    history: dict[str, set[str]] = {}
    themes_by_symbol: dict[str, set[str]] = {}
    for r in results:
        for s, c in r.members.items():
            themes_by_symbol.setdefault(s, set()).add(r.theme_id)
            history.setdefault(s, set()).add(c)
            last[s] = c
    counts: dict[str, int] = {k: 0 for k in ("up", "down", "flat", "stale", "incomparable", "unobserved")}
    for c in last.values():
        counts[c] += 1
    return {"unique_symbols": len(last), "counts": counts, "rule": "종목별 마지막 관측 분류(시점이 다른 관측을 합산하지 않음)",
            "conflicting_symbols": sorted(s for s, h in history.items() if len(h) > 1),
            "multi_theme_symbols": {s: sorted(t) for s, t in themes_by_symbol.items() if len(t) > 1}}
