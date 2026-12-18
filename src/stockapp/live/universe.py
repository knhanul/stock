"""키움 실시간 구독 종목 고르기(4단계) — 고정 + 거래대금 상위 + 전 종목 추세 몫 + 예비.

세션당 200종목 한도를 다음처럼 나눈다(설정으로 바꿈).
  - 고정: 관찰 목록(watchlist active). 절대 빼지 않는다.
  - 거래대금 상위 live_universe_top_n(100): 지금 방식(키움 순위, ETF·ETN 제외).
  - 추세 몫 live_universe_trend_n(60): 토스 워커의 전 종목 추세 후보 점수 순(유동성 통과·30분 상승 양수, 보통·우선주).
  - 예비 live_universe_spare(20): 비워 둔다(교체 여유).
교체는 live_universe_rebalance_s(600초)마다, 한 번에 넣기·빼기 각각 최대 live_universe_swap_max(20)종목.
빼는 조건: 구독한 지 live_universe_min_hold_s(30분) 넘었고, 목표 밖이 2바퀴 연속일 때만.
이미 추세 몫인 종목은 유동성 통과 종목 점수 순위가 몫의 2배(120위) 안이면(30분 상승이 잠깐 음수여도) 목표에 남긴다(잦은 교체 방지).
안전장치: 추세 표(quotes.db trend_last)가 오늘 것이 아니거나 live_universe_trend_stale_s(30분) 넘게 낡으면
예전 방식(거래대금 순위로 넓히기만, 빼지 않음)으로 돌아간다.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from .quotes import quotes_db_path

OUT_ROUNDS = 2
KEEP_BAND = 2


def read_trend_picks(settings, date: str, now: float, *, exclude_kinds: set[str], kinds: dict[str, str]) -> tuple["TrendPicks | None", str]:
    """추세 후보(점수 순). 쓸 수 없으면 (None, 이유)."""
    path = quotes_db_path(settings)
    if not os.path.exists(path):
        return None, "추세 표 없음"
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
        try:
            r = con.execute("SELECT v FROM quotes_meta WHERE k='trend_last'").fetchone()
            last = json.loads(r[0]) if r else {}
            if last.get("date") != date:
                return None, "오늘 추세 없음"
            age = now - int(last.get("at") or 0)
            if age > settings.live_universe_trend_stale_s:
                return None, f"추세가 {int(age // 60)}분 낡음"
            if last.get("bars_lag") is not None and last["bars_lag"] > 30:
                return None, f"분봉이 {last['bars_lag']}분 늦음"
            rows = con.execute("SELECT symbol, ret30 FROM trend_now WHERE date=? AND liquid=1 AND score IS NOT NULL "
                               "ORDER BY score DESC, symbol", (date,)).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, ValueError) as e:
        return None, f"추세 표 읽기 실패: {type(e).__name__}"
    rows = [(s, r) for s, r in rows if kinds.get(s) not in exclude_kinds]
    return TrendPicks([s for s, r in rows if r is not None and r > 0], [s for s, _ in rows]), "ok"


class TrendPicks(list):
    """새로 넣을 후보(30분 상승 양수, 점수 순). .band = 유동성 통과 전체 점수 순(이미 추세 몫인 종목 남기기용)."""

    def __init__(self, picks: list[str], band: list[str] | None = None) -> None:
        super().__init__(picks)
        self.band = band if band is not None else list(picks)


@dataclass
class Plan:
    add: list[str]
    remove: list[str]
    target: dict[str, str]                      # 종목 → 몫(fixed/value/trend)
    info: dict[str, Any] = field(default_factory=dict)


class UniversePlanner:
    def __init__(self, settings, limit: int) -> None:
        self.s, self.limit = settings, limit
        self.since: dict[str, float] = {}      # 구독 시작 시각
        self.out: dict[str, int] = {}          # 목표 밖 연속 바퀴
        self.role: dict[str, str] = {}

    @property
    def capacity(self) -> int:
        return max(1, self.limit - self.s.live_universe_spare)

    def target(self, fixed: list[str], value: list[str], trend: list[str]) -> dict[str, str]:
        t: dict[str, str] = {}
        for s in fixed:
            t.setdefault(s, "fixed")
        for s in value[: self.s.live_universe_top_n]:
            t.setdefault(s, "value")
        n = 0
        # 이미 추세 몫인 종목은 후보 순위 KEEP_BAND×몫 안이면 남긴다(잦은 교체 방지), 그다음 새 후보를 점수 순으로
        band = getattr(trend, "band", trend)[: KEEP_BAND * self.s.live_universe_trend_n]
        keep = [s for s in band if self.role.get(s) == "trend" and s in self.since]
        for s in keep + trend:
            if n >= self.s.live_universe_trend_n or len(t) >= self.capacity:
                break
            if s not in t:
                t[s] = "trend"
                n += 1
        return t

    def initial(self, fixed: list[str], value: list[str], trend: list[str] | None, now: float) -> list[str]:
        t = self.target(fixed, value, trend or [])
        syms = list(t)[: self.limit]
        for s in syms:
            self.since[s], self.role[s], self.out[s] = now, t[s], 0
        return syms

    def plan(self, current: list[str], fixed: list[str], value: list[str], trend: list[str], now: float) -> Plan:
        t = self.target(fixed, value, trend)
        cur = set(current)
        for s in current:
            self.since.setdefault(s, now)
            self.out[s] = 0 if s in t else self.out.get(s, 0) + 1
            if s in t:
                self.role[s] = t[s]
        fx = set(fixed)
        removable = [s for s in current if s not in t and s not in fx and self.out.get(s, 0) >= OUT_ROUNDS
                     and now - self.since.get(s, now) >= self.s.live_universe_min_hold_s]
        # 오래 밖에 있던 종목부터
        removable.sort(key=lambda s: (-self.out.get(s, 0), self.since.get(s, now), s))
        k = self.s.live_universe_swap_max
        remove = removable[:k]
        room = self.capacity - (len(current) - len(remove))
        adds = [s for s in t if s not in cur]                   # 고정 → 거래대금 순위 → 추세 순위
        must = [s for s in adds if t[s] == "fixed"]
        add = (must + [s for s in adds if t[s] != "fixed"][: max(0, min(k, room) - len(must))])
        add = add[: max(len(must), self.limit - (len(current) - len(remove)))]
        for s in remove:
            self.since.pop(s, None), self.out.pop(s, None), self.role.pop(s, None)
        for s in add:
            self.since[s], self.out[s], self.role[s] = now, 0, t[s]
        waiting = [s for s in current if s not in t and s not in remove]
        return Plan(add, remove, t, {"target": len(t), "waiting_out": len(waiting),
                                     "pending_in": len(adds) - len(add)})

    def composition(self, current: list[str]) -> dict[str, int]:
        c: dict[str, int] = {}
        for s in current:
            r = "leaving" if self.out.get(s, 0) > 0 else self.role.get(s, "value")
            c[r] = c.get(r, 0) + 1
        return c
