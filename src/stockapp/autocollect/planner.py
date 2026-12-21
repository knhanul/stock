"""자동 수집 대상·실행 시점 계산(STOCK-07 3·5·6·7절). 순수 계산 — 외부 호출 0, NAS 접속 0.

입력: 연결 목록(STOCK-06 BackfillService.targets: 수집 가능·이용조건·NAS 보유 요약), 연결별 일정 설정, 자동 수집 상태(ac_link),
거래일 달력 요약, 현재 시각. 출력: 연결마다 상태·다음 실행 시각·지금 실행 여부(due)·수집 기간(대략, 정확한 기간은 워커가 NAS 를 보고 다시 계산).
상태 판단은 '마지막 정상 저장 상태'(NAS 최종일)와 '지금 받을 수 있어야 하는 날'의 차이로 한다 — 몇 번의 실행 신호를 놓쳤는지와 무관하게
따라잡는다(서버·n8n·NAS 장애 뒤 자동 보완의 바탕).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, time as dtime
from typing import Any
from zoneinfo import ZoneInfo

from .. import mdcatalog
from . import rules as R
from .markets import KST, MARKET_BY_ID, Calendar, avail_ts, expected_latest, kst_hm, local_day, next_avail_after

STATUS = {
    "unsupported": "자동 수집 대상 아님", "disabled": "꺼짐", "blocked": "수집 불가(조건 미충족)", "paused": "전체 일시정지",
    "queued": "수집 대기", "running": "수집 중", "nas_wait": "NAS 연결 대기", "failed": "실패(관리자 확인 필요)", "retry_wait": "재시도 예정",
    "due": "지금 수집 예정", "up_to_date": "최신 자료 확보", "holiday": "정상 휴장", "waiting_provider": "공급처 발표 대기",
    "delayed": "제공 지연", "no_data": "자료 없음(최초 수집 예정)", "cap": "하루 호출 상한 도달",
}
ACTIVE_STATES = ("queued", "running", "paused", "waiting_nas")


def _d(s: Any) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def fixed_slot(times: list[str], now: float) -> tuple[int | None, int | None]:
    """한국 시각 고정 시각 목록 → (지금 이전 가장 최근 시각, 다음 시각) epoch."""
    if not times:
        return None, None
    k = datetime.fromtimestamp(now, KST)
    cands = []
    for dd in (-1, 0, 1):
        day = (k + timedelta(days=dd)).date()
        for t in times:
            hh, mm = map(int, t.split(":"))
            cands.append(int(datetime.combine(day, dtime(hh, mm), KST).timestamp()))
    past = [c for c in cands if c <= now]
    fut = [c for c in cands if c > now]
    return (max(past) if past else None), (min(fut) if fut else None)


def period_add(freq: str, p: date, n: int) -> date:
    if freq == "W":
        return p + timedelta(days=7 * n)
    step = 3 if freq == "Q" else 1
    m = p.month - 1 + step * n
    return date(p.year + m // 12, m % 12 + 1, 1)


def period_start(freq: str, d: date) -> date:
    if freq == "W":
        return d - timedelta(days=d.weekday())
    if freq == "Q":
        return date(d.year, (d.month - 1) // 3 * 3 + 1, 1)
    return d.replace(day=1)


def latest_released_period(freq: str, today: date, lag_days: int) -> tuple[date, date]:
    """(발표되었어야 하는 가장 최근 기준기간 시작, 그 다음 기간의 예상 발표일)."""
    p = period_start(freq, today)
    for _ in range(40):
        end = period_add(freq, p, 1) - timedelta(days=1)
        if end + timedelta(days=lag_days) <= today:
            nxt = period_add(freq, p, 1)
            return p, period_add(freq, nxt, 1) - timedelta(days=1) + timedelta(days=lag_days)
        p = period_add(freq, p, -1)
    return p, today


def plan_link(row: dict[str, Any], cfg: dict[str, Any], st: dict[str, Any], cal: Calendar, now: float, *, paused: bool = False,
              cap_hit: bool = False, cred_rev: int | None = None) -> dict[str, Any]:
    sid, pid = row["series_id"], row["provider_id"]
    s = mdcatalog.SERIES_BY_ID.get(sid)
    freq = s.frequency if s else "D"
    market = cfg.get("market") or "KRX"
    m = MARKET_BY_ID[market]
    last = max([x for x in (_d(row.get("nas_last")), _d(st.get("last_data_date"))) if x] or [None]) if (row.get("nas_last") or st.get("last_data_date")) else None
    la = int(st.get("last_attempt_at") or 0)
    out: dict[str, Any] = {
        "series_id": sid, "provider_id": pid, "name": row.get("name") or sid, "group": cfg["group"], "group_label": R.GROUPS[cfg["group"]]["label"],
        "category_ko": row.get("category_ko"), "frequency": freq, "frequency_ko": row.get("frequency_ko"), "market": market, "market_tz": m.tz,
        "enabled": bool(cfg.get("enabled")), "kind": cfg["kind"], "customized": cfg.get("customized") or [], "lane": R.lane_of(sid),
        "core": sid in R.STORY_SET, "last_date": last.isoformat() if last else None, "last_ok_at": st.get("last_ok_at"),
        "last_attempt_at": st.get("last_attempt_at"), "last_rows_new": st.get("last_rows_new"), "last_rows_changed": st.get("last_rows_changed"),
        "last_calls": st.get("last_calls"), "consec_fail": int(st.get("consec_fail") or 0), "last_error_class": st.get("last_error_class"),
        "last_error_label": (R.ERROR_CLASSES.get(st.get("last_error_class") or "") or ("", False))[0] or None, "last_error": st.get("last_error"),
        "next_retry_at": st.get("next_retry_at"), "collectable": bool(row.get("collectable")), "blocked": row.get("blocked") or [],
        "gaps_open": row.get("gaps_open"), "due": False, "target_from": None, "target_to": None, "expected_date": None, "pending_date": None,
        "next_run_at": None, "schedule_text": schedule_text(cfg, freq, cal, now),
    }

    def done(status: str, reason: str = "") -> dict[str, Any]:
        out["status"] = status
        out["status_label"] = STATUS[status]
        out["reason"] = reason
        out["next_run_kst"] = kst_hm(out["next_run_at"])
        return out

    # ---- 기대 최신일(달력·공개 지연) — 상태와 무관하게 표시용으로 계산
    if freq == "D":
        kw = {"lag_sessions": int(cfg.get("lag_sessions") or 0), "avail_local": cfg.get("avail_local"), "delay_min": int(cfg.get("delay_min") or 0)}
        exp, pending = expected_latest(cal, market, now, **kw)
        out["expected_date"] = exp.isoformat() if exp else None
        out["pending_date"] = pending.isoformat() if pending else None
        nxt = next_avail_after(cal, market, now, **kw)
    else:
        today = local_day(now, m.tz)
        if cfg.get("release_dates"):
            past = [x for x in cfg["release_dates"] if x <= today.isoformat()]
            fut = [x for x in cfg["release_dates"] if x > today.isoformat()]
            exp_p = period_add(freq, period_start(freq, _d(past[-1]) or today), -1) if past else latest_released_period(freq, today, int(cfg["release_lag_days"]))[0]
            nrel = _d(fut[0]) if fut else None
        else:
            exp_p, nrel = latest_released_period(freq, today, int(cfg["release_lag_days"]))
        exp = exp_p
        pending = None
        out["expected_date"] = exp.isoformat()
        _, slot_n = fixed_slot(cfg.get("fixed_times") or [], now)
        nxt = int(datetime.combine(nrel, dtime(0, 0), ZoneInfo(m.tz)).timestamp()) if nrel else slot_n
        out["next_release"] = nrel.isoformat() if nrel else None

    if row.get("kind") != "collect":
        return done("unsupported", "; ".join(out["blocked"][:2]) or "외부 자동 수집 방식이 아님(기존 자료·다른 수집기 소관)")
    if not out["enabled"]:
        out["next_run_at"] = None
        return done("disabled", "관리자가 자동 수집을 켜지 않음")
    if not row.get("collectable"):
        return done("blocked", "; ".join(out["blocked"][:3]) or "수집 조건 미충족")
    if paused:
        return done("paused", "자동 수집 전체 일시정지 중")
    ts = row.get("state")
    if ts in ACTIVE_STATES and row.get("task_id"):
        return done({"queued": "queued", "running": "running", "paused": "queued", "waiting_nas": "nas_wait"}[ts],
                    f"작업 {row.get('job_id')} 진행 중 — 끝나면 이어서 판단")
    hold = int(st.get("hold_until") or 0)
    cred_changed = bool(hold) and int(st.get("cred_rev") or 0) != int(cred_rev or 0)
    if hold > now and not cred_changed:
        out["next_run_at"] = hold
        return done("failed", st.get("hold_reason") or "자동 재시도하지 않는 오류")
    nr = int(st.get("next_retry_at") or 0)
    if nr > now:
        out["next_run_at"] = nr
        return done("retry_wait", f"{out['consec_fail']}회 연속 실패({out['last_error_label'] or '오류'}) — 다시 시도 예정")
    retry_now = bool(nr) or cred_changed      # 재시도 시각이 지났거나 인증정보가 바뀜 → 일정과 무관하게 다시
    if cap_hit:
        out["next_run_at"] = int(datetime.combine(datetime.fromtimestamp(now, KST).date() + timedelta(days=1), dtime(0, 5), KST).timestamp())
        return done("cap", "오늘 이 공급처 호출 상한에 도달 — 내일 이어서")
    if exp is None:
        out["next_run_at"] = nxt
        return done("waiting_provider", "받을 수 있는 거래일이 아직 없음")

    behind = last is None or last < exp
    slot_p, slot_n = fixed_slot(cfg.get("fixed_times") or [], now)
    reason = ""
    due = False
    if freq == "D":
        av = avail_ts(cal, market, exp, lag_sessions=int(cfg.get("lag_sessions") or 0), avail_local=cfg.get("avail_local"),
                      delay_min=int(cfg.get("delay_min") or 0))
        recheck = int(cfg.get("recheck_min") or 60) * 60
        if cfg["kind"] == "interval":
            due = not la or now - la >= int(cfg["interval_h"]) * 3600
            reason = f"{cfg['interval_h']}시간 간격"
        elif cfg["kind"] == "fixed":
            due = bool(slot_p and la < slot_p)
            reason = "정해진 시각"
        else:
            if behind and la < av:
                due, reason = True, f"새 거래일 {exp.isoformat()} 자료 공개 시각 지남"
            elif behind and now - la >= recheck:
                due, reason = True, "공급처 반영 재확인"
            elif slot_p and la < slot_p and slot_p >= av and cal.is_session(market, datetime.fromtimestamp(slot_p, KST).date()):
                due, reason = True, "정해진 확인 시각(전일 자료 보완, 거래일 아침만)"
        if not due and retry_now:
            due, reason = True, "인증정보 변경 — 다시 시도" if cred_changed else "재시도 시각 지남"
        nexts = [x for x in (nxt, slot_n, (la + recheck) if behind and la else None) if x]
        out["next_run_at"] = min(nexts) if nexts else None
        if not due:
            if behind:
                return done("waiting_provider" if (pending and last and last >= cal.prev_session(market, pending)) or la >= av else "delayed",
                            "공급처 반영 대기 — 다시 확인 예정")
            today_local = local_day(now, m.tz)
            if cal.status(market, today_local) == "closed" or (cal.status(market, today_local - timedelta(days=1)) == "closed"
                                                               and exp < today_local - timedelta(days=1)):
                return done("holiday", f"{m.name} 휴장(달력·주말) — 마지막 거래일 자료 보유")
            if pending:
                return done("waiting_provider", f"{pending.isoformat()} 장 마감 뒤 공급처 반영 대기(예정 {kst_hm(out['next_run_at'])})")
            return done("up_to_date", "최신 자료 보유")
        ov = int(cfg.get("overlap") or 0)
        frm = (last - timedelta(days=ov)) if last else exp - timedelta(days=int(cfg.get("initial_days") or 31))
    else:
        check = int(cfg.get("check_every_h") or 24) * 3600
        if cfg.get("release_dates"):
            today = local_day(now, m.tz).isoformat()
            rel_today = [x for x in cfg["release_dates"] if x <= today]
            due = bool(rel_today) and (not la or la < int(datetime.combine(_d(rel_today[-1]), dtime(0, 0), ZoneInfo(m.tz)).timestamp())) and behind
            reason = "공식 발표일 지남"
        if not due and retry_now and behind:
            due, reason = True, "재시도 시각 지남"
        if not due and behind and (not la or now - la >= check - 600) and (not slot_p or la < slot_p):
            due, reason = True, f"발표 예상 기간({exp.isoformat()}) 자료 확인"
        if not due:
            if behind:
                out["next_run_at"] = min([x for x in (slot_n, la + check if la else None) if x] or [None]) if (slot_n or la) else None
                lagd = (local_day(now, m.tz) - (period_add(freq, exp, 1) - timedelta(days=1))).days - int(cfg["release_lag_days"])
                return done("delayed" if lagd > 14 else "waiting_provider", f"{exp.isoformat()} 기준기간 발표 확인 중(하루 한 번)")
            out["next_run_at"] = nxt
            return done("up_to_date", "최근 발표 기간까지 보유 — 다음 발표 예상일까지 호출하지 않음")
        ov = int(cfg.get("overlap") or 0)
        frm = period_add(freq, period_start(freq, last), -ov) if last else period_add(freq, exp, -max(1, int(cfg.get("initial_days") or 730) // 30))
        exp = local_day(now, m.tz)
    mx = int(cfg.get("max_catchup_days") or 400)
    if (exp - frm).days > mx:
        frm = exp - timedelta(days=mx)
        reason += f" · 긴 공백은 최근 {mx}일만(나머지는 누락 복구·과거 수집)"
    out.update(due=True, target_from=frm.isoformat(), target_to=exp.isoformat())
    out["next_run_at"] = int(now)
    if last is None:
        return done("no_data", reason or "NAS 에 자료 없음 — 최근 구간부터 수집")
    return done("due", reason)


def schedule_text(cfg: dict[str, Any], freq: str, cal: Calendar, now: float) -> str:
    m = MARKET_BY_ID[cfg.get("market") or "KRX"]
    extra = f" · 확인 {', '.join(cfg['fixed_times'])}(한국)" if cfg.get("fixed_times") and cfg["kind"] != "fixed" else ""
    if cfg["kind"] == "interval":
        return f"{cfg['interval_h']}시간마다"
    if cfg["kind"] == "fixed":
        return f"매일 {', '.join(cfg.get('fixed_times') or []) or '시각 미지정'}(한국)"
    if cfg["kind"] == "release" or freq != "D":
        if cfg.get("release_dates"):
            return f"공식 발표일 {len(cfg['release_dates'])}건 등록" + extra
        return f"기준기간 끝 + {cfg['release_lag_days']}일 뒤부터 하루 한 번" + extra
    lag = int(cfg.get("lag_sessions") or 0)
    if lag:
        when = f"{lag}거래일 뒤 {cfg.get('avail_local') or m.close_local}({m.tz.split('/')[-1]})"
    elif cfg.get("avail_local"):
        when = f"당일 {cfg['avail_local']}({m.tz.split('/')[-1]})"
    else:
        when = f"마감 {m.close_local}+{cfg.get('delay_min') or 0}분({m.tz.split('/')[-1]})"
    # 오늘 기준 한국 시각 환산(서머타임 반영)
    d = local_day(now, m.tz)
    try:
        t = avail_ts(cal, m.id, d, lag_sessions=0, avail_local=cfg.get("avail_local"), delay_min=int(cfg.get("delay_min") or 0))
        when += f" ≈ 한국 {datetime.fromtimestamp(t, KST).strftime('%H:%M')}"
    except Exception:  # noqa: BLE001
        pass
    return when + extra
