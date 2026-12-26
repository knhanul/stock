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
    # 마감 뒤 이 시간(시간) 안에 실제로 받은 기록이 있으면 추정(마감+여유) 대신 그 수신 시각을 쓴다. 0 이면 늘 추정
    "receipt_window_h": 12,
    # 기준 시각에서 이만큼(달력일)보다 오래된 자료는 현재 값으로 쓰지 않는다
    "stale_days": 12,
    "stale_days_by_series": {"FX.USD_BROAD": 21},
    # 공급처 우선순위(앞이 먼저): 확정 공식 일봉 → 검증된 공급처 일봉 → 분봉 집계. 장중 실시간 값은 여기 넣지 않는다(장중 숫자로만 따로 표시).
    # 최근 자료가 있고 관측이 min_history 이상인 공급처 중에서만 고른다(이력이 짧으면 표준화·유사도 비교를 못 하므로). 목록에 없는 지표는 이력이 가장 긴 공급처
    "source_priority": {"IDX.KR.KOSPI": ["datago", "kis", "toss", "kiwoom"], "IDX.KR.KOSDAQ": ["datago", "kis", "toss", "kiwoom"]},
    "min_history": 270,
    # 시장 이야기에서 '최근 값'으로 볼 수 있는 한도(그 시장 거래일 수). 넘으면 이야기 문장에서 빼고 오래된 자료로만 알린다
    "story_max_sessions": {"IDX": 5, "CMD": 5, "FX": 5, "RATE": 5, "FLOW": 3},
    "windows": [1, 3, 5, 10, 20, 60, 120, 250],
    "anomaly_windows": {"20": 15, "60": 40, "250": 120, "750": 400},     # 비교 기간(거래일) → 최소 표본
    "corr_window": 60,
    "corr_min": 40,
    # 상태 축 임계값(표준화 점수: 최근 250거래일 대비 중앙값·MAD). 초기 분석 가정
    "state_z": {"mild": 0.7, "strong": 1.5, "extreme": 2.5},
    "vol_pct": {"high": 80.0, "very_high": 95.0, "low": 20.0},
    # 금리 급변 하한: 미국 10년 금리가 5거래일에 이만큼(bp) 넘게 움직이면 표준화 점수와 상관없이 금리 축을 최소 1단계로 본다.
    # 최근 1년 변동이 커서 표준화 점수가 낮게 나와도 '금리 큰 방향 없음'이라고 쓰지 않게 하는 초기 가정(UX 검토 2026-12-27)
    "rate_jump_bp": 15.0,
    "coupling": {"sync": 0.5, "decouple": 0.1, "gap_z": 1.0},
    # ---- 과거 유사 시장(STOCK-11). 아래 가중치·규칙은 성과로 검증된 값이 아니다
    # 그룹 안 비중: 미국 지수가 여러 개여도 그룹 비중을 나눠 가질 뿐이다. '#level'·'#vol20' 은 변화가 아니라 변동성 수준을 비교
    "groups": {
        "us": {"IDX.US.SPX": 0.40, "IDX.US.COMP": 0.20, "IDX.US.SOX": 0.20, "IDX.US.DJI": 0.10, "IDX.US.NDX": 0.10},
        "kr": {"IDX.KR.KOSPI": 0.65, "IDX.KR.KOSDAQ": 0.35},
        "rate": {"RATE.US.UST10Y": 0.35, "RATE.US.UST2Y": 0.25, "RATE.KR.KTB3Y": 0.25, "RATE.KR.KTB10Y": 0.15},
        "fx": {"FX.USDKRW": 0.45, "FX.DXY": 0.30, "FX.USDJPY": 0.15, "FX.USDCNY": 0.10},
        "cmd": {"CMD.WTI": 0.35, "CMD.GOLD": 0.30, "CMD.COPPER": 0.25, "CMD.NATGAS": 0.10},
        "vol": {"IDX.US.VIX#level": 0.60, "IDX.KR.KOSPI#vol20": 0.40},
        "flow": {"FLOW.KR.KOSPI.FOREIGN_NET": 0.60, "FLOW.KR.KOSPI.INSTITUTION_NET": 0.25, "FLOW.KR.KOSPI.PENSION_NET": 0.15},
    },
    "types": {                                  # 유형별 그룹 비중(%). 합이 100 이 아니어도 비율로 쓴다
        "all": {"us": 25, "kr": 15, "rate": 15, "fx": 15, "cmd": 15, "vol": 10, "flow": 5},
        "us": {"us": 60, "vol": 15, "rate": 15, "fx": 10},
        "kr": {"kr": 50, "flow": 15, "fx": 20, "vol": 15},
        "cmd": {"cmd": 80, "fx": 20},
        "rate_fx": {"rate": 50, "fx": 50},
        "risk": {"vol": 40, "us": 20, "fx": 15, "rate": 10, "cmd": 15},
    },
    "core": ["IDX.US.SPX", "IDX.KR.KOSPI", "RATE.US.UST10Y", "FX.USDKRW", "CMD.WTI", "IDX.US.VIX#level"],
    "substitutes": {"FX.USDKRW": "FX.USDKRW.BOK_BASE", "FX.DXY": "FX.USD_BROAD"},      # 앞 지표를 못 쓸 때만. 현재·과거 모두 같은 지표로 비교
    "similar": {
        "min_coverage": 70.0,                   # 원래 비중 기준 충족률(%)
        "min_comparable": 0.85,                 # 현재 쓸 수 있는 지표 중 그 과거 날에도 있던 비중
        "exclude_recent": 20, "min_gap": 20, "cluster_drop": 10.0, "max_cases": 30, "small_sample": 10,
        "half_distance": 1.5,                   # 표준화 거리 1.5 = 50점
        "w_distance": 0.65, "w_direction": 0.20, "w_path": 0.15,
        "features": {"z_r1": 0.10, "z_r5": 0.20, "z_r20": 0.25, "z_vol20": 0.15, "z_disp20": 0.10, "r20": 0.20},
        "percentile_min": 250,                  # 비교 대상이 이보다 적으면 백분위를 믿을 만한 값으로 보여 주지 않음
        "r20_scale": {"IDX": 6.0, "CMD": 10.0, "FX": 3.0, "RATE": 30.0},     # 20일 변화 크기 차이 1단위(%·bp)
        "level_scale": 0.35,                    # 변동성 수준 로그 차이 1단위
        "z_clip": 5.0, "diff_cap": 4.0, "neutral_z": 0.3, "flat_pct": 0.05,
    },
}


def _merge(base: dict[str, Any], over: dict[str, Any], path: str = "") -> dict[str, Any]:
    free = {"stale_days_by_series", "anomaly_windows", "groups", "types", "substitutes", "source_priority"}      # 키를 자유롭게 늘릴 수 있는 항목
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
