"""자동 수집 뒤 특징값 증분 재계산(STOCK-12). 수집 워커(md-auto)가 할 일이 없어진 때 한 번 부른다. 기본 꺼짐(STOCKAPP_MD_ANALYSIS_AUTO).

처음 전체 계산은 오래 걸리므로 여기서 하지 않는다: 운영자가 `stockapp md-analysis build --yes` 를 한 번 실행한 뒤부터 바뀐 지표만 이어서 계산한다.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from .. import mdnas
from . import CALC_VER, config, store

META = "an.auto"


def after_collect(*, db: Any, connect_nas: Callable[[], Any] | None, cfg: dict[str, Any], then: Callable[[Any, dict[str, Any]], Any] | None = None, now: int | None = None) -> dict[str, Any]:
    """then(nas, 결과): 계산이 끝난 뒤 이어서 할 일(시장 이야기 갱신·NAS 보관). 실패해도 예외를 내지 않고 상태만 남긴다."""
    at = int(now or time.time())
    out: dict[str, Any] = {"at": at, "ok": False}
    try:
        if connect_nas is None:
            raise mdnas.NasUnavailable("not_configured", "NAS 접속 정보 미설정")
        nas = connect_nas()
        try:
            if not nas.query("SELECT 1 FROM md_feature_state WHERE calc_ver=%s LIMIT 1", (CALC_VER,)):
                out.update(state="not_built", note="처음 계산 전(운영자 명령 md-analysis build --yes 필요)")
            else:
                r = store.build(nas, margin_min=int(cfg["market_margin_min"]), receipt_h=float(cfg["receipt_window_h"]), dry_run=False, now=at)
                out.update(ok=True, state="done", written=r["written"], counts=r["counts"])
                if then is not None:
                    out["then"] = then(nas, out)
        finally:
            nas.close()
    except Exception as e:  # noqa: BLE001 - 분석 실패가 수집을 멈추지 않게
        out.update(ok=False, state="error", error_kind=e.kind if isinstance(e, mdnas.NasUnavailable) else mdnas.classify(e), error=type(e).__name__)
    db.upsert("meta", ["k", "v"], ["k"], [(META, json.dumps(out, ensure_ascii=False, default=str))])
    return out


def load_cfg(settings: Any) -> dict[str, Any]:
    return config.load(settings.md_analysis_config or None)
