"""로컬 보관 기간을 지난 날의 키움 분봉·지수를 NAS 에서 읽어 기존 화면(재생·시각 고정·종목 실험·일괄 검증)에 이어 준다(STOCK-08).

- 실시간 화면은 이 모듈을 거치지 않는다. 사용자가 로컬에 없는 과거 날짜를 고를 때만 NAS 에 읽기 전용으로 접속한다(제한시간·쉬는 시간은 MdNasService).
- 어떤 날이 NAS 에 있는지는 마지막 NAS 확인 결과(운영 DB meta)로 안다. 목록을 보여 줄 때는 NAS 에 묻지 않는다.
- 읽지 못하면 PastUnavailable: '자료 없음'이 아니라 '지금 읽지 못함'으로 알린다.
- 화면 잠금(st.lock)을 잡은 채 NAS 를 기다리지 않도록 호출하는 쪽이 먼저 preload 하고, 실패는 잠시 기억해 바로 거절한다.
"""

from __future__ import annotations

import json
import threading
import time
from array import array
from collections import OrderedDict
from typing import Any, Callable, Iterable, Iterator

from .mdnas import NasUnavailable, timed_query

META_DAYS = "archive.days"
CACHE_DAYS = 26                # 메모리에 두는 과거 날 수(하루 약 11만 봉 ≈ 5MB)
MAX_RANGE_DAYS = 20            # 한 번의 실험·일괄 검증에서 NAS 로 읽는 최대 거래일(기준 5일 포함해도 캐시 안)
FAIL_TTL_S = 60


class PastUnavailable(Exception):
    """NAS 에 있는 날이지만 지금 읽지 못함."""


def _i(v: Any) -> int:
    return int(v) if v is not None else 0


class PastDay:
    """하루치. 분봉은 열별 정수 배열로 줄여 담는다."""

    def __init__(self) -> None:
        self._sym: list[tuple[str, int]] = []      # (종목, 시작 위치)
        self._c = [array("q") for _ in range(8)]   # m, o, h, l, c, volume, value, avail
        self.index: list[tuple[int, float, int]] = []
        self.prev_close: dict[str, int] = {}
        self.gaps: list[dict[str, Any]] = []
        self.strength: list[tuple[str, int, float]] = []

    def fill(self, rows: Iterable[tuple]) -> None:
        for r in rows:
            if not self._sym or self._sym[-1][0] != r[0]:
                self._sym.append((r[0], len(self._c[0])))
            for a, v in zip(self._c, r[1:]):
                a.append(_i(v))

    @property
    def n_bars(self) -> int:
        return len(self._c[0])

    @property
    def bars(self) -> Iterator[tuple]:
        """(symbol, m, o, h, l, c, volume, value, avail) — 로컬 조회와 같은 모양·순서."""
        for k, (s, a) in enumerate(self._sym):
            b = self._sym[k + 1][1] if k + 1 < len(self._sym) else self.n_bars
            for i in range(a, b):
                yield (s, *(c[i] for c in self._c))


def read_day(nas: Any, limit_s: float, killer: Any, d: str) -> PastDay:
    def q(sql: str) -> list[tuple]:
        return timed_query(nas, sql, (d,), limit_s=limit_s, killer=killer)

    p = PastDay()
    p.fill(sorted(q("SELECT symbol, m, o, h, l, c, volume, value, avail FROM bars_1m WHERE date=%s"), key=lambda r: (r[0], r[1])))
    p.index = [(int(r[0]), float(r[1]), int(r[2])) for r in q("SELECT m, value, avail FROM index_1m WHERE date=%s ORDER BY m")]
    p.prev_close = {r[0]: int(r[1]) for r in q("SELECT symbol, close FROM prev_close WHERE date=%s") if r[1] is not None}
    p.gaps = [{"date": d, "symbol": r[0] or None, "start_m": int(r[1]), "end_m": int(r[2]), "kind": r[3], "note": r[4]}
              for r in q("SELECT symbol, start_m, end_m, kind, note FROM feed_gaps WHERE date=%s ORDER BY start_m")]
    p.strength = [(r[0], int(r[1]), float(r[2])) for r in
                  q("SELECT symbol, m, strength FROM trade_side_1m WHERE date=%s AND strength IS NOT NULL ORDER BY symbol, m")]
    return p


class PastDays:
    def __init__(self, db: Any, read: Callable[[Callable[..., Any]], Any], *, wall: Callable[[], float] = time.monotonic) -> None:
        self.db, self.read, self.wall = db, read, wall
        self._cache: OrderedDict[str, PastDay] = OrderedDict()
        self._failed: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()        # 캐시(짧게)
        self._net = threading.Lock()         # NAS 읽기(한 번에 하나)

    def dates(self) -> list[str]:
        v = self.db.scalar("SELECT v FROM meta WHERE k=?", (META_DAYS,))
        try:
            return sorted(json.loads(v)) if v else []
        except ValueError:
            return []

    def remember(self, dates: Iterable[str]) -> None:
        """NAS 확인 결과에서 알게 된 '대조까지 끝난 날'을 더한다."""
        have, new = set(self.dates()), set(dates)
        if new - have:
            self.db.upsert("meta", ["k", "v"], ["k"], [(META_DAYS, json.dumps(sorted(have | new)))])

    def _hit(self, d: str) -> PastDay | None:
        with self._lock:
            if d in self._cache:
                self._cache.move_to_end(d)
                return self._cache[d]
            f = self._failed.get(d)
            if f and self.wall() - f[0] < FAIL_TTL_S:
                raise PastUnavailable(f[1])
            return None

    def load(self, d: str) -> PastDay:
        p = self._hit(d)
        if p is not None:
            return p
        with self._net:
            p = self._hit(d)
            if p is not None:
                return p
            msg = None
            try:
                p = self.read(lambda nas, limit_s, killer: read_day(nas, limit_s, killer, d))
                if not p.n_bars and not p.index:
                    msg = f"{d}: NAS 이관 기록은 있으나 분봉을 찾지 못했습니다. 저장공간 관리에서 이관 상태를 확인하세요."
            except NasUnavailable as e:
                msg = f"{d} 자료는 NAS 에 보관되어 있지만 지금 읽지 못했습니다({e}). 자료가 없는 것이 아닙니다."
            with self._lock:
                if msg:
                    self._failed[d] = (self.wall(), msg)
                    raise PastUnavailable(msg)
                self._failed.pop(d, None)
                self._cache[d] = p
                while len(self._cache) > CACHE_DAYS:
                    self._cache.popitem(last=False)
            return p
