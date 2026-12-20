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

# 연결 확인 결과(macro.OUTCOME_LABEL 의 키) → 대시보드 상태
_OUTCOME = {"ok": S_OK, "no_data": S_OK, "auth_failed": S_FAIL, "permission": S_FAIL, "rate_limited": S_FAIL,
            "network": S_FAIL, "provider_error": S_FAIL, "no_key": S_UNREG, "blocked": S_UNKNOWN, "wait": S_UNKNOWN}

TIME_PARAMS = ("mode", "date", "t")


def provider_rows(keys_status: dict[str, Any]) -> list[dict[str, Any]]:
    """기존 공급처 키 상태(provider_keys.status_all) → 비밀값 없는 요약 행."""
    out = []
    for p in keys_status.get("providers", []):
        src = p.get("source")
        cred = S_UNREG if src == "none" else S_REG
        chk = p.get("last_check") or None
        if src == "none":
            conn, note = S_UNSET, "키가 없어 연결을 확인하지 않습니다"
        elif not chk:
            conn, note = S_UNKNOWN, "저장된 연결 확인 결과가 없습니다. 데이터 공급처 화면의 '연결 확인'으로 확인하세요"
        else:
            conn = _OUTCOME.get(str(chk.get("outcome")), S_UNKNOWN)
            note = chk.get("outcome_label") or ""
            if chk.get("stale"):
                conn, note = S_UNKNOWN, "키를 바꾼 뒤 아직 다시 확인하지 않았습니다(이전 결과: " + (chk.get("outcome_label") or "—") + ")"
        out.append({"id": p.get("id"), "name": p.get("name"),
                    "credential": cred, "credential_source": p.get("source_label"),
                    "connection": conn, "connection_note": note,
                    "checked_at": chk.get("checked_at") if chk else None,
                    "checked_kst": kst(int(chk["checked_at"])) if chk and chk.get("checked_at") else None,
                    "updated_kst": kst(int(p["updated_at"])) if p.get("updated_at") else None})
    return out


def yahoo_row(commodities: list[dict[str, Any]]) -> dict[str, Any]:
    """야후 파이낸스(키 없음): 저장 건수와 마지막 저장 결과만. 연결 상태는 마지막 저장 결과로 판정."""
    stored = sum(int(c.get("stored_rows") or 0) for c in commodities)
    last = max((c for c in commodities if c.get("last_synced_at")), key=lambda c: c["last_synced_at"], default=None)
    failed = [c["name"] for c in commodities if c.get("last_status") == "실패"]
    if not any(c.get("last_status") for c in commodities):
        conn, note = S_UNKNOWN, "아직 조회·저장한 적이 없습니다"
    elif failed:
        conn, note = S_FAIL, "마지막 저장 실패: " + ", ".join(failed[:5])
    else:
        conn, note = S_OK, "마지막 저장 성공"
    return {"id": "yahoo", "name": "야후 파이낸스(원자재)", "credential": "키 필요 없음", "credential_source": "공개 조회",
            "connection": conn, "connection_note": note,
            "checked_at": last.get("last_synced_at") if last else None, "checked_kst": last.get("last_synced_kst") if last else None,
            "updated_kst": None, "stored_rows": stored, "symbols": len(commodities),
            "symbols_stored": sum(1 for c in commodities if int(c.get("stored_rows") or 0) > 0)}


def toss_row(env: dict[str, Any]) -> dict[str, Any]:
    """토스: 토스 워커(stockapp toss-collect)만 토큰을 발급하므로 웹은 연결하지 않는다. 환경변수 등록 여부만."""
    has = bool(str(env.get("TOSS_CLIENT_ID") or "").strip()) and bool(str(env.get("TOSS_CLIENT_SECRET") or "").strip())
    return {"id": "toss", "name": "토스증권(토스 워커)", "credential": S_REG if has else S_UNREG,
            "credential_source": "서버 환경변수" if has else "미설정",
            "connection": S_UNKNOWN, "connection_note": "웹은 토스에 연결하지 않습니다(토큰은 토스 워커만 발급). 수신 상태는 토스 워커 기록으로 확인",
            "checked_at": None, "checked_kst": None, "updated_kst": None}


def overview(*, mode: str, version: str, started: int, now: Callable[[], float], db_backend: str, db_path: str | None,
             keys_status: dict[str, Any], yahoo_commodities: list[dict[str, Any]], collector: dict[str, Any],
             env: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    t = int(now())
    size = None
    if db_backend == "sqlite" and db_path and os.path.exists(db_path):
        try:
            size = os.path.getsize(db_path)
        except OSError:
            size = None
    provs = provider_rows(keys_status) + [toss_row(env), yahoo_row(yahoo_commodities)]
    counts: dict[str, int] = {}
    for p in provs:
        counts[p["connection"]] = counts.get(p["connection"], 0) + 1
    col_state = collector.get("state")
    return {
        "op_time": {"now": t, "now_kst": kst(t), "basis": "실제 현재 시각(운영 시각). 시장 재생·시각 고정과 관계없음"},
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
        "collector": {"state": col_state,
                      "label": {"synthetic": "합성 모드(수집기 없음)", "not_started": "수집 기록 없음"}.get(str(col_state), str(col_state)),
                      "alive": collector.get("alive"), "heartbeat_age_s": collector.get("heartbeat_age_s"), "date": collector.get("date"),
                      "note": collector.get("note")},
        "access": policy,
    }
