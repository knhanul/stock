"""웹 밖(수집 워커·CLI)에서 시장 이야기 서비스를 만든다. 웹과 같은 이용조건 판정·설정을 쓴다."""

from __future__ import annotations

import time
from typing import Any

from ..aistory.service import AiStoryService
from ..analysis import config
from ..analysis.service import AnalysisService
from ..autocollect.markets import Calendar
from ..autocollect.state import calendar_cache
from ..backfill.policy import link_datasets
from .service import MarketStoryService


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
                         events=ai.case_events if ai else None)
    return MarketStoryService(db=db, analysis=an, ai=ai, cal=lambda: Calendar(calendar_cache(db)), now=time.time)
