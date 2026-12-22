"""시장 분석 서비스. 화면 열기(GET)는 운영 DB 캐시만 읽고, '분석 실행'만 NAS 를 읽는다(쓰기 없음, 제한시간·쉬는 시간은 MdNasService.read).

같은 기준시각·자료 버전·설정·알고리즘이면 저장된 결과를 그대로 돌려준다. NAS 가 끊기면 메모리에 남은 자료로 계산하거나 마지막 결과를 보여 준다.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable

from .. import mdnas
from . import CALC_VER, state, store
from .config import digest

KST = store.KST


class NotReady(Exception):
    """분석할 자료가 없음(사유 포함) — 빈 상태로 보여 준다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class AnalysisService:
    def __init__(self, *, db: Any, md: Any, cfg: dict[str, Any], now: Callable[[], float], intraday: Callable[[int], dict[str, Any] | None] | None = None,
                 cache_keep: int = 60) -> None:
        self.db, self.md, self.cfg, self.now = db, md, cfg, now
        self.intraday_fn = intraday
        self.cache = store.ResultCache(db, cache_keep)
        self.bundle: store.Bundle | None = None
        self._lock = threading.Lock()      # 자료 읽기·계산은 한 번에 하나(4 vCPU 서버에서 실시간 화면을 막지 않게)

    # ---------------------------------------------------------------- 자료
    def _read(self, fn: Callable[[Callable[..., list[tuple]], Any], Any]) -> Any:
        return self.md.read(lambda nas, limit, killer: fn(lambda sql, p=(): mdnas.timed_query(nas, sql, p, limit_s=limit, killer=killer), nas))

    def ensure(self) -> tuple[store.Bundle, str | None]:
        """최신 자료 묶음과 경고. 자료 버전만 확인해 같으면 메모리 것을 쓴다."""
        now = int(self.now())
        try:
            def go(q: Callable[..., list[tuple]], _nas: Any) -> store.Bundle:
                b = self.bundle
                if b is not None and store.data_version(q)[0] == b.version:
                    b.checked_at = now
                    return b
                return store.load_bundle(q, now)
            self.bundle = self._read(go)
        except mdnas.NasUnavailable as e:
            if self.bundle is not None:
                return self.bundle, f"NAS 에 연결하지 못해({mdnas.ERROR_KIND_KO.get(e.kind, e.kind)}) 메모리에 남은 자료로 계산했습니다."
            if e.kind == "schema":
                raise NotReady("schema", "NAS 에 분석 특징값 표가 없습니다. 운영자가 `stockapp nas-md apply --yes` 로 적용해야 합니다.") from None
            raise NotReady(e.kind, f"NAS 자료를 읽지 못했습니다: {mdnas.ERROR_KIND_KO.get(e.kind, e.kind)}") from None
        if not self.bundle.tracks:
            raise NotReady("not_built", "계산된 특징값이 없습니다. 운영자가 `stockapp md-analysis build --yes` 를 실행해야 합니다.")
        return self.bundle, None

    def _economics(self, as_of: int) -> list[dict[str, Any]]:
        try:
            return self._read(lambda _q, nas: state.economics(lambda sid, start: mdnas.economic_as_of(nas, sid, as_of, start=start), as_of))
        except mdnas.NasUnavailable:
            return []

    def _cached(self, kind: str, when: dict[str, Any], params: dict[str, Any], b: store.Bundle, fn: Callable[[], dict[str, Any]], warning: str | None) -> dict[str, Any]:
        key = digest([kind, CALC_VER, b.version, when["as_of"], self.cfg, params])
        hit = self.cache.get(key)
        if hit is not None and warning is None:
            return hit
        out = {**fn(), "data_version": b.version, "calc_ver": CALC_VER, "config_hash": digest(self.cfg), "warning": warning,
               "data_checked_kst": datetime.fromtimestamp(b.checked_at, KST).strftime("%Y-%m-%d %H:%M")}
        now = int(self.now())
        full = {**params, "phase": when["phase"], "date": when["date"], "time": when["time"]}
        if warning is None:
            self.cache.put(key, kind, when["as_of"], when["phase"], full, out, now)
        return {**out, "cache": {"key": key, "created_at": now, "params": full}}

    # ---------------------------------------------------------------- 시장 상태(STOCK-10)
    def when(self, req: dict[str, Any]) -> dict[str, Any]:
        return state.resolve_time(self.cfg, int(self.now()), phase=req.get("phase"), day=req.get("date"), t=req.get("time"))

    def _state(self, b: store.Bundle, when: dict[str, Any], warning: str | None) -> dict[str, Any]:
        def go() -> dict[str, Any]:
            intr = self.intraday_fn(when["as_of"]) if self.intraday_fn and when["phase"] == "intraday" else None
            return state.snapshot(b, when, self.cfg, eco=self._economics(when["as_of"]), intraday=intr)
        return self._cached("state", when, {}, b, go, warning)

    def run_state(self, req: dict[str, Any]) -> dict[str, Any]:
        when = self.when(req)
        with self._lock:
            b, warn = self.ensure()
            return self._state(b, when, warn)

    def latest(self, kind: str) -> dict[str, Any] | None:
        return self.cache.latest(kind)
