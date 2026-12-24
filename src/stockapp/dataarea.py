"""데이터 관리 영역(STOCK-02) — 초기 대시보드 자료 조립.

원칙
- 이미 저장된 상태만 읽는다. 화면을 여는 것만으로 외부 공급처에 연결하지 않는다(연결 확인은 기존 '연결 확인' 버튼으로만).
- 키·시크릿·토큰·DB 경로·접속 문자열·관리자 ID 원문을 싣지 않는다.
- 등록된 키가 있다는 사실만으로 '정상'이라 하지 않는다. 연결 결과가 없으면 '미확인'.
- 데이터 관리는 실제 현재 시각 기준(운영 시각). 시장 기준 시각(mode/date/t)은 받지 않는다(D-011).
"""

from __future__ import annotations

import os
from typing import Any, Callable

from .timeutil import kst

# 상태 이름(화면 문구와 같음). 색만으로 구분하지 않도록 이름을 늘 함께 보낸다.
S_OK, S_REG, S_UNREG, S_UNSET, S_UNKNOWN, S_FAIL, S_PLANNED = "정상", "등록됨", "미등록", "미설정", "미확인", "연결 실패", "구현 예정"

TIME_PARAMS = ("mode", "date", "t")


def legacy_fields(row: dict[str, Any]) -> dict[str, Any]:
    """STOCK-02 대시보드 응답 필드(credential·connection·connection_note)를 STOCK-03 공통 상태(provider_hub.rows)에서 만든다.
    상태 계산은 provider_hub 한 곳이고, 여기서는 이름만 옮긴다(D-038 규칙 유지: 키 있음 ≠ 정상)."""
    cs = row.get("cred_state")
    cred = "키 필요 없음" if cs == "인증키 불필요" else (S_REG if row.get("registered") else S_UNREG)
    v = row.get("verdict")
    if v == "ok":
        conn = S_OK
    elif v == "fail":
        conn = S_FAIL
    elif cs in ("미등록", "일부 설정") and not row.get("outcome"):
        conn = S_UNSET
    else:
        conn = S_UNKNOWN
    return {"credential": cred, "credential_source": row.get("cred_state"), "connection": conn, "connection_note": row.get("note") or ""}


def overview(*, mode: str, version: str, started: int, now: Callable[[], float], db_backend: str, db_path: str | None,
             keys_status: dict[str, Any], provider_rows: list[dict[str, Any]], provider_summary: dict[str, Any],
             collector: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    t = int(now())
    size = None
    if db_backend == "sqlite" and db_path and os.path.exists(db_path):
        try:
            size = os.path.getsize(db_path)
        except OSError:
            size = None
    provs = [{**r, **legacy_fields(r)} for r in provider_rows]
    counts: dict[str, int] = {}
    for p in provs:
        counts[p["connection"]] = counts.get(p["connection"], 0) + 1
    col_state = collector.get("state")
    return {
        "op_time": {"now": t, "now_kst": kst(t), "basis": "실제 현재 시각(서버 시각, 운영 시각). 시장 다시보기·시각 고정과 관계없음"},
        "server": {"mode": mode, "mode_label": "실시세" if mode == "live" else "합성(시험)", "version": version,
                   "started_kst": kst(started), "uptime_s": t - started},
        "storage": {"backend": db_backend, "backend_label": {"sqlite": "SQLite", "postgres": "PostgreSQL"}.get(db_backend, db_backend),
                    "db_file": os.path.basename(db_path) if db_path else None, "db_bytes": size,
                    "new_financial_db": {"state": S_PLANNED, "note": "신규 금융데이터 DB(PostgreSQL)는 아직 만들지 않았습니다"},
                    "nas": {"state": S_UNKNOWN, "note": "NAS 연결 상태 자동 확인은 아직 없습니다. 기존 DB 보기에서 NAS 표를 열어 확인할 수 있습니다"}},
        "crypto": {"ready": bool(keys_status.get("crypto", {}).get("ready")),
                   "state": S_OK if keys_status.get("crypto", {}).get("ready") else S_UNSET,
                   "note": "화면 등록 키 암호화 준비" if keys_status.get("crypto", {}).get("ready") else "서버 암호화 키가 없어 화면에서 키를 등록할 수 없습니다(환경변수 키는 그대로 사용)"},
        "providers": provs,
        "provider_counts": counts,
        "provider_summary": provider_summary,
        "collector": {"state": col_state,
                      "label": {"synthetic": "합성 모드(수집기 없음)", "not_started": "수집 기록 없음"}.get(str(col_state), str(col_state)),
                      "alive": collector.get("alive"), "heartbeat_age_s": collector.get("heartbeat_age_s"), "date": collector.get("date"),
                      "note": collector.get("note")},
        "access": policy,
    }
