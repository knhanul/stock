"""수집 설정. 종목 수·주기·큐·배치·지연 허용값을 코드에서 분리한다.

우선순위: 기본값 < 설정 파일(JSON, STOCK_COLLECT_SETTINGS 경로) < 환경변수(STOCK_COLLECT_<이름 대문자>).
기본값은 실측 전 임시값이다(measured=False). 실측 한 번으로 자동 확정하지 않는다.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from typing import Any

from ..phase1a.ingest import IngestConfig


@dataclass
class CollectSettings:
    top_n: int = 3                    # 정밀 관찰 종목 수(0차 상한 5)
    rank_interval_s: float = 10.0     # 종목 순위 조회 주기(목표 5~15초)
    theme_interval_s: float = 30.0    # 테마 순위 조회 주기(목표 10~30초)
    queue_capacity: int = 20_000
    batch_size: int = 500
    flush_interval_s: float = 0.2
    put_timeout_s: float = 2.0
    write_attempts: int = 3
    drain_timeout_s: float = 30.0
    stage_sample_cap: int = 20_000
    latency_budget_ms: float = 1_000.0  # 수신→저장 확정 허용 지연(실측 전 임시값)
    measured: bool = False            # 실측 근거로 확정한 값인지(사람이 바꾼다)

    def validate(self) -> "CollectSettings":
        errs = []
        if not 1 <= self.top_n <= 5:
            errs.append("top_n은 1~5")
        for k in ("rank_interval_s", "theme_interval_s", "flush_interval_s", "put_timeout_s", "drain_timeout_s", "latency_budget_ms"):
            if getattr(self, k) <= 0:
                errs.append(f"{k} > 0")
        for k in ("queue_capacity", "batch_size", "write_attempts", "stage_sample_cap"):
            if getattr(self, k) < 1:
                errs.append(f"{k} ≥ 1")
        if self.batch_size > self.queue_capacity:
            errs.append("batch_size ≤ queue_capacity")
        if errs:
            raise ValueError("수집 설정 오류: " + ", ".join(errs))
        return self

    def ingest_config(self) -> IngestConfig:
        return IngestConfig(queue_capacity=self.queue_capacity, batch_size=self.batch_size, flush_interval_s=self.flush_interval_s,
                            put_timeout_s=self.put_timeout_s, write_attempts=self.write_attempts,
                            drain_timeout_s=self.drain_timeout_s, stage_sample_cap=self.stage_sample_cap)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_settings(path: str | None = None, env: dict[str, str] | None = None) -> CollectSettings:
    env = os.environ if env is None else env
    data: dict[str, Any] = {}
    path = path or env.get("STOCK_COLLECT_SETTINGS")
    if path:
        with open(path, encoding="utf-8") as f:
            data.update(json.load(f))
    types = {f.name: f.type for f in fields(CollectSettings)}
    unknown = set(data) - set(types)
    if unknown:
        raise ValueError(f"알 수 없는 설정: {sorted(unknown)}")
    for name in types:
        v = env.get(f"STOCK_COLLECT_{name.upper()}")
        if v is not None:
            data[name] = v
    conv: dict[str, Any] = {}
    defaults = CollectSettings()
    for k, v in data.items():
        base = getattr(defaults, k)
        if isinstance(base, bool):
            conv[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes")
        elif isinstance(base, int):
            conv[k] = int(v)
        else:
            conv[k] = float(v)
    return CollectSettings(**conv).validate()
