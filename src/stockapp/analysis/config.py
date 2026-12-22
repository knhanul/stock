"""분석 가정(초기값). 투자 성과로 검증된 값이 아니라 설정으로 바꿀 수 있는 출발점이다.

STOCKAPP_MD_ANALYSIS_CONFIG=<JSON 파일> 로 같은 이름의 항목만 덮어쓴다(중첩 dict 는 합침). 모르는 이름·형식 오류는 거절한다.
결과에는 config_hash 가 남아 같은 자료·같은 설정이면 같은 결과인지 확인할 수 있다.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

DEFAULTS: dict[str, Any] = {
    # 기준 시각(한국 시각). 장전·장후를 고르고 시각을 주지 않았을 때 쓴다. 장후는 국채·수급 반영 뒤
    "phase_time": {"pre": "08:30", "intraday": "10:30", "post": "18:30"},
    # 장이 끝난 뒤 종가를 '알 수 있는 값'으로 보기까지 여유(분)
    "market_margin_min": 30,
    # 기준 시각에서 이만큼(달력일)보다 오래된 자료는 현재 값으로 쓰지 않는다
    "stale_days": 12,
    "stale_days_by_series": {"FX.USD_BROAD": 21},
    "windows": [1, 3, 5, 10, 20, 60, 120, 250],
    "anomaly_windows": {"20": 15, "60": 40, "250": 120, "750": 400},     # 비교 기간(거래일) → 최소 표본
    "corr_window": 60,
    "corr_min": 40,
    # 상태 축 임계값(표준화 점수: 최근 250거래일 대비 중앙값·MAD). 초기 분석 가정
    "state_z": {"mild": 0.7, "strong": 1.5, "extreme": 2.5},
    "vol_pct": {"high": 80.0, "very_high": 95.0, "low": 20.0},
    "coupling": {"sync": 0.5, "decouple": 0.1, "gap_z": 1.0},
}


def _merge(base: dict[str, Any], over: dict[str, Any], path: str = "") -> dict[str, Any]:
    free = {"stale_days_by_series", "anomaly_windows", "groups", "types"}      # 키를 자유롭게 늘릴 수 있는 항목
    for k, v in over.items():
        p = f"{path}{k}"
        if k not in base and path.rstrip(".").split(".")[0] not in free:
            raise ValueError(f"알 수 없는 분석 설정: {p}")
        if isinstance(base.get(k), dict):
            if not isinstance(v, dict):
                raise ValueError(f"분석 설정 {p} 은 묶음(dict)이어야 함")
            _merge(base[k], v, f"{p}.")
        elif k in base and isinstance(base[k], (int, float)) and not isinstance(v, (int, float)):
            raise ValueError(f"분석 설정 {p} 은 숫자여야 함")
        else:
            base[k] = v
    return base


def load(path: str | None = None, override: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = deepcopy(DEFAULTS)
    if path:
        with open(path, encoding="utf-8") as f:
            _merge(cfg, json.load(f))
    if override:
        _merge(cfg, override)
    return cfg


def digest(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
