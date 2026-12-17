"""제품 설정. 실측이 필요한 값과 실제 연동 스위치를 코드에서 분리한다.

우선순위: 기본값 < JSON 파일(STOCKAPP_SETTINGS) < 환경변수(STOCKAPP_<이름 대문자>).
실제 연동(증권사·외부 AI·알림)은 이번 실행에서 항상 차단된다. 스위치를 켜도 권한 확인 전에는 차단 사유를 돌려준다.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class Settings:
    data_dir: str = os.path.join("runs", "stockapp")
    db_backend: str = "sqlite"            # sqlite | postgres
    pg_dsn: str = ""                       # postgres일 때만. 격리된 시험 DB만 사용
    seed: int = 20261217
    host: str = "127.0.0.1"
    port: int = 8765
    # 시계·피드(합성)
    live_date: str = "2026-12-17"          # 합성 '오늘'
    live_start_hhmm: str = "09:00"         # 서버 시작 시 합성 시계 시작 시각
    live_speed: float = 1.0                # 합성 시계 배속
    bar_latency_s: int = 2                 # 분봉 완성 후 이용 가능까지(합성 가정)
    stale_after_s: int = 90                # 마지막 자료가 이보다 오래되면 '지연'
    disconnected_after_s: int = 300        # 이보다 오래되면 '끊김' 후보(연결 상태와 함께 판단)
    observation_scope: str = "full"        # full | top:N (상위 N종목만 관측하는 경우를 흉내)
    # 실측 후 조정할 값(임시)
    rank_refresh_s: int = 10
    theme_refresh_s: int = 30
    market_comment_refresh_s: int = 60
    alert_cooldown_min: int = 30
    measured: bool = False                 # 위 값이 실측 근거로 확정됐는지
    # 실제 연동 스위치(이번 실행은 모두 차단)
    real_provider_enabled: bool = False
    ai_enabled: bool = False
    ai_endpoint: str = ""
    ai_timeout_s: float = 5.0
    ai_ttl_s: int = 120
    notify_enabled: bool = False

    def blocked_features(self) -> list[dict[str, str]]:
        out = []
        out.append({"feature": "실제 증권사 연결", "state": "차단",
                    "reason": "이용 권한(저장·재생·제3자·AI) 미확인, 이번 실행은 합성 전용" + (" (스위치 켜짐이지만 권한 미확인)" if self.real_provider_enabled else "")})
        out.append({"feature": "외부 AI 해설(OpenClaw)", "state": "차단",
                    "reason": "외부 전송 권한 미확인, 이번 실행은 외부 통신 OFF. 기본 해설만 사용" + (" (스위치 켜짐이지만 차단 유지)" if self.ai_enabled else "")})
        out.append({"feature": "실제 알림 발송(Telegram 등)", "state": "차단", "reason": "실제 발송 범위 밖. 로컬 알림 이력만 기록"})
        out.append({"feature": "주문·계좌", "state": "미구현", "reason": "범위 밖(실거래 주문·자동매매 금지)"})
        return out

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["pg_dsn"] = "설정됨" if self.pg_dsn else ""
        return d


def load(path: str | None = None, env: dict[str, str] | None = None, **override: Any) -> Settings:
    env = os.environ if env is None else env
    data: dict[str, Any] = {}
    p = path or env.get("STOCKAPP_SETTINGS")
    if p:
        with open(p, encoding="utf-8") as f:
            data.update(json.load(f))
    names = {f.name for f in fields(Settings)}
    bad = set(data) - names
    if bad:
        raise ValueError(f"알 수 없는 설정: {sorted(bad)}")
    for n in names:
        v = env.get(f"STOCKAPP_{n.upper()}")
        if v is not None:
            data[n] = v
    data.update({k: v for k, v in override.items() if v is not None})
    base = Settings()
    conv: dict[str, Any] = {}
    for k, v in data.items():
        b = getattr(base, k)
        if isinstance(b, bool):
            conv[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
        elif isinstance(b, int):
            conv[k] = int(v)
        elif isinstance(b, float):
            conv[k] = float(v)
        else:
            conv[k] = str(v)
    s = Settings(**conv)
    if s.db_backend not in ("sqlite", "postgres"):
        raise ValueError("db_backend는 sqlite 또는 postgres")
    if not (s.observation_scope == "full" or s.observation_scope.startswith("top:")):
        raise ValueError("observation_scope는 full 또는 top:N")
    return s
