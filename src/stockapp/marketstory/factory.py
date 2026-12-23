"""웹 밖(수집 워커·CLI)에서 시장 이야기 서비스를 만든다. 웹과 같은 이용조건 판정·설정을 쓴다."""

from __future__ import annotations

import time
from typing import Any

from ..aistory.service import AiStoryService
from ..analysis import config
from ..analysis.service import AnalysisService
from ..analysis.legacy import LegacySource
from ..backfill.policy import link_datasets
from . import cal as story_cal
from .service import MarketStoryService


def legacy_source(s: Any, db: Any, hub: Any, yahoo_path: str | None) -> LegacySource | None:
    """기존 보유 자료(토스·키움 분봉, yahoo.db)를 분석에 잇는 원천. 합성 모드의 지수는 실제 시장 분석에 섞지 않는다."""
    if s.mode != "live" or not s.md_analysis_legacy:
        return None
    return LegacySource(db=db, yahoo_path=yahoo_path, kiwoom_code=s.live_index_code,
                        allowed=lambda sid, pid: hub.terms_allow(pid, "internal_stats", link_datasets().get((sid, pid))))


def make(s: Any, db: Any, parts: dict[str, Any]) -> MarketStoryService:
    """parts: backfill.cli 가 만든 부품(hub = 이용조건, md = NAS 읽기)."""
    def permitted(sid: str, pid: str) -> bool:
        ds = link_datasets().get((sid, pid))
        try:
            return ds is not None and parts["hub"].terms_allow(pid, "external_ai", ds)
        except (KeyError, ValueError):
            return False
    ai = AiStoryService(db=db, cfg_path=s.md_ai_config or None, now=time.time, permitted=permitted, agent=s.md_ai_agent) if s.md_ai_enabled else None
    an = AnalysisService(db=db, md=parts["md"], cfg=config.load(s.md_analysis_config or None), now=time.time, permitted=permitted, cache_keep=s.md_analysis_cache_keep,
                         events=ai.case_events if ai else None, legacy=legacy_source(s, db, parts["hub"], parts["yahoo_path"]))
    return MarketStoryService(db=db, analysis=an, ai=ai, cal=lambda: story_cal.load(db), now=time.time)
