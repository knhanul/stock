"""검증 상태 분류(STOCK-05A 3-1절).

STOCK-05 는 추출 검증 결과를 '수신 성공·저장 자료 확인·자료 없음' 밖은 모두 '실패'로 NAS md_series_source.verify_status 에 적었고,
가장 최근 기록 하나로 덮어썼다. 그래서 인증정보 미등록·구현 확인 필요·워커 연동 필요(호출하지 않은 것)가 실패로 보였고,
이전의 실제 수신 성공이 나중의 미실행 결과로 덮어쓰일 수 있었다.

이 모듈은 검증 이력(운영 DB extract_check 또는 NAS md_collection job_kind='extract_check')을 공급처 연결(표준 ID × 공급처)별로 접어
- 마지막 성공(언제·어떤 방식·표본 기간)
- 최근 검증 시도(언제·결과)
- 현재 상태(아래 11가지 중 하나)
를 따로 계산한다. 호출하지 않은 결과(인증정보 미등록 등)는 이전 성공을 덮지 않는다. 실제 호출 실패는 현재 상태로 보여 주되 마지막 성공일도 함께 남긴다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from .model import STATUS

KST = ZoneInfo("Asia/Seoul")

# 현재 상태(화면·보고서 문구, NAS 짧은 문구). 순서는 화면 표시 순서.
STATES: dict[str, tuple[str, str]] = {
    "received": ("실제 수신 성공", "실제수신"),
    "stored": ("기존 자료 보유", "기존자료보유"),
    "no_cred": ("인증정보 미등록", "인증정보미등록"),
    "needs_permission": ("활용 신청 필요", "활용신청필요"),
    "needs_impl": ("구현 확인 필요", "구현확인필요"),
    "worker_needed": ("워커 연동 필요", "워커연동필요"),
    "unconfirmed": ("공급처 미확보", "공급처미확보"),
    "auth_failed": ("인증 실패", "인증실패"),
    "transient_fail": ("일시적 호출 실패", "일시적호출실패"),
    "empty": ("데이터 없음", "데이터없음"),
    "not_checked": ("검증 전", "검증전"),
}
LABEL = {k: v[0] for k, v in STATES.items()}
SHORT_TO_STATE = {v[1]: k for k, v in STATES.items()}

# 추출 결과 status(model.STATUS 키) → 상태
STATUS_TO_STATE = {
    "ok": "received", "stored_ok": "stored", "empty": "empty", "stored_empty": "empty",
    "no_cred": "no_cred", "needs_permission": "needs_permission",
    "needs_check": "needs_impl", "not_supported": "needs_impl", "invalid": "needs_impl", "not_allowed": "needs_impl",
    "worker_needed": "worker_needed", "unconfirmed": "unconfirmed", "auth_failed": "auth_failed",
    "rate_limited": "transient_fail", "network": "transient_fail", "provider_error": "transient_fail",
    "http200_error": "transient_fail", "nas_failed": "transient_fail",
}
SUCCESS = {"ok", "stored_ok"}
# 공급처(또는 저장 DB)에 실제로 요청을 보낸 결과. 그 밖(미등록·미구현·워커 필요·합성 모드 차단·상한·중지)은 '시도 안 함'
ATTEMPTED = {"ok", "stored_ok", "empty", "stored_empty", "needs_permission", "auth_failed", "rate_limited", "network", "provider_error",
             "http200_error", "nas_failed", "invalid"}
# 성공 뒤에 와도 현재 상태로 보여 줄 실제 실패
FAIL_AFTER_SUCCESS = {"transient_fail", "auth_failed", "needs_permission"}
# 기록하지 않는 진행 상태
IGNORE = {"pending", "running", "stopped", "call_limit", "blocked"}

_LABEL_TO_STATUS = {v: k for k, v in STATUS.items()}
# STOCK-05 NAS verify_status 짧은 문구(push_extract_checks 가 쓰던 값)
_OLD_NAS = {"실제 수신": "ok", "저장 자료 확인": "stored_ok", "자료 없음": "empty", "저장 자료 없음": "stored_empty"}


def state_of(status: str) -> str | None:
    if status in IGNORE:
        return None
    return STATUS_TO_STATE.get(status, "transient_fail" if status else None)


def collection_state(status: str) -> str:
    """md_collection.state(VARCHAR 16). STOCK-05 는 성공 밖을 모두 failed 로 적었다."""
    if status in SUCCESS:
        return "done"
    if status in ("empty", "stored_empty"):
        return "empty"
    if status in ATTEMPTED:
        return "failed"
    return "skipped"


def _day(ts: int | None) -> str | None:
    return datetime.fromtimestamp(int(ts), KST).strftime("%y%m%d") if ts else None


def _kst(ts: int | None) -> str | None:
    return datetime.fromtimestamp(int(ts), KST).strftime("%Y-%m-%d %H:%M") if ts else None


def fold(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """한 공급처 연결의 검증 이력 → 마지막 성공·최근 시도·현재 상태.
    record: {"status", "checked_at", "mode"?, "got_from"?, "got_to"?, "n_rows"?, "error_type"?}"""
    recs = sorted((r for r in records if r.get("status") and r.get("checked_at") is not None and r["status"] not in IGNORE),
                  key=lambda r: (int(r["checked_at"]), str(r.get("id") or "")))
    succ = [r for r in recs if r["status"] in SUCCESS]
    real = [r for r in recs if r["status"] in ATTEMPTED]
    last_s = succ[-1] if succ else None
    last_a = recs[-1] if recs else None
    last_r = real[-1] if real else None
    if last_s is not None:
        state = state_of(last_s["status"]) or "received"
        if last_r is not None and int(last_r["checked_at"]) > int(last_s["checked_at"]) and state_of(last_r["status"]) in FAIL_AFTER_SUCCESS:
            state = state_of(last_r["status"]) or state
    elif last_r is not None:
        state = state_of(last_r["status"]) or "not_checked"
    elif last_a is not None:
        state = state_of(last_a["status"]) or "not_checked"
    else:
        state = "not_checked"
    dates_from = [r.get("got_from") for r in succ if r.get("got_from")]
    dates_to = [r.get("got_to") for r in succ if r.get("got_to")]
    preserved = bool(last_s and last_a and last_a is not last_s and last_a["status"] not in SUCCESS)
    out = {
        "state": state, "label": LABEL[state],
        "has_success": last_s is not None,
        "success_kind": ("external" if last_s and last_s["status"] == "ok" else "stored" if last_s else None),
        "last_success_at": int(last_s["checked_at"]) if last_s else None, "last_success_kst": _kst(last_s["checked_at"]) if last_s else None,
        "last_success_mode": last_s.get("mode") if last_s else None,
        "first_success_at": int(succ[0]["checked_at"]) if succ else None, "first_success_kst": _kst(succ[0]["checked_at"]) if succ else None,
        "sample_from": min(dates_from) if dates_from else None, "sample_to": max(dates_to) if dates_to else None,
        "last_attempt_at": int(last_a["checked_at"]) if last_a else None, "last_attempt_kst": _kst(last_a["checked_at"]) if last_a else None,
        "last_attempt_status": last_a["status"] if last_a else None,
        "last_attempt_label": STATUS.get(last_a["status"], last_a["status"]) if last_a else None,
        "last_attempt_state": state_of(last_a["status"]) if last_a else None,
        "last_attempt_error": last_a.get("error_type") if last_a else None,
        "attempts": len(recs), "successes": len(succ),
        "success_preserved": preserved,
    }
    out["nas_text"] = nas_text(out)
    out["summary"] = summary_text(out)
    return out


def nas_text(f: dict[str, Any]) -> str:
    """md_series_source.verify_status(VARCHAR 32) 값. '검증:' 접두는 seed 가 덮어쓰지 않는다(mdnas.VERIFIED_PREFIX).
    예: '검증:실제수신 성공261221' · '검증:일시적호출실패 성공261221 시도261222' · '검증:인증정보미등록 시도261221'"""
    s = "검증:" + STATES[f["state"]][1]
    if f.get("last_success_at"):
        s += " 성공" + _day(f["last_success_at"])
    if f.get("last_attempt_at") and f.get("last_attempt_at") != f.get("last_success_at"):
        s += " 시도" + _day(f["last_attempt_at"])
    return s[:32]


def summary_text(f: dict[str, Any]) -> str:
    parts = [f["label"]]
    if f.get("last_success_kst"):
        parts.append(f"마지막 성공 {f['last_success_kst']}")
    if f.get("last_attempt_kst") and f.get("last_attempt_at") != f.get("last_success_at"):
        parts.append(f"최근 시도 {f['last_attempt_kst']} {f.get('last_attempt_label') or ''}".strip())
    return " · ".join(parts)


def parse_nas_text(v: str | None) -> dict[str, Any]:
    """NAS verify_status 값 읽기(STOCK-05 옛 형식·05A 새 형식 모두)."""
    t = str(v or "")
    if not t.startswith("검증:"):
        return {"verified": False, "state": None, "raw": t}
    body = t[3:].strip()
    head = body.split(" ")[0]
    if head in SHORT_TO_STATE:
        return {"verified": True, "state": SHORT_TO_STATE[head], "raw": t, "format": "05A"}
    for old, st in _OLD_NAS.items():
        if body.startswith(old):
            return {"verified": True, "state": state_of(st), "raw": t, "format": "05"}
    return {"verified": True, "state": "transient_fail" if body.startswith("실패") else None, "raw": t, "format": "05",
            "note": "STOCK-05 형식 '실패'는 미등록·미구현·워커 필요까지 포함했음(원본 이력으로 재구성 필요)"}


def record_from_collection(row: dict[str, Any]) -> dict[str, Any] | None:
    """NAS md_collection(job_kind='extract_check') 행 → 검증 기록. STOCK-05 push 형식:
    error_summary = '<상태 이름>[ · <오류 분류>][ · 품질 …]', cursor_pos = 조회 방식, started_at = 검증 시각, n_ok = 건수."""
    summ = str(row.get("error_summary") or "")
    head = summ.split(" · ")[0].strip()
    status = _LABEL_TO_STATUS.get(head)
    if status is None:
        st = str(row.get("state") or "")
        status = "ok" if st == "done" else None
        if status is None:
            return None
    return {"id": row.get("run_id"), "status": status, "checked_at": int(row.get("started_at") or 0), "mode": row.get("cursor_pos"),
            "got_from": str(row["target_from"])[:10] if row.get("target_from") else None,
            "got_to": str(row["target_to"])[:10] if row.get("target_to") else None, "n_rows": row.get("n_ok"),
            "error_type": (summ.split(" · ")[1] if " · " in summ else None)}


def tally(folds: Iterable[dict[str, Any]]) -> dict[str, int]:
    out = {k: 0 for k in STATES}
    for f in folds:
        out[f["state"]] = out.get(f["state"], 0) + 1
    return out
