"""누락 탐색·상태(STOCK-07 8절) — NAS md_gap 을 그대로 쓴다(스키마 변경 없음, gap_kind·state 는 문자열 값만 늘림).

NAS 를 읽고 쓰는 함수는 수집 워커에서만 부른다(웹은 워커가 남긴 요약 meta ac.gaps 만 읽음).

md_gap 값 ↔ 화면 상태
  gap_kind='missing'          + state='open'             → 확정 누락(공식·실거래 달력의 개장일인데 자료 없음, 또는 발표 주기상 있어야 할 기간)
  gap_kind='calendar_unknown' + state='open'             → 누락 의심(달력 미확인 평일 — 휴장일일 수 있음)
  state='open' + attempts>0                              → 재수집 대기
  state='filled'                                         → 복구 완료
  state='provider_absent'                                → 원천 자료 없음(다시 받아도 공급처 응답에 없음)
  state='limited'                                        → 공급처 조회 제한(호출 상한·한도 — 다음 실행에서 다시)
  state='review'                                         → 관리자 확인 필요(재시도 3회 뒤에도 남음)
  state='ignored'                                        → 관리자가 무시(사유 기록)
  정상 휴장·발표 전·제공 지연은 누락으로 기록하지 않고 탐색 결과 건수로만 보여 준다.
"""

from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any

from .. import mdcatalog, mdnas
from .markets import market_for

GAP_STATES = {
    "missing": "확정 누락", "suspect": "누락 의심", "holiday": "정상 휴장", "before_release": "발표 전", "delayed": "제공 지연",
    "provider_absent": "원천 자료 없음", "limited": "공급처 조회 제한", "retry_wait": "재수집 대기", "filled": "복구 완료",
    "review": "관리자 확인 필요", "ignored": "무시(관리자)",
}
TABLE = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}
MAX_ATTEMPTS = {"missing": 3, "calendar_unknown": 1}


def label(kind: str, state: str, attempts: int) -> tuple[str, str]:
    """(상태 코드, 한국어)."""
    if state == "open":
        if attempts > 0:
            return "retry_wait", GAP_STATES["retry_wait"]
        return ("missing", GAP_STATES["missing"]) if kind == "missing" else ("suspect", GAP_STATES["suspect"])
    return (state, GAP_STATES.get(state, state))


def _s(v: Any) -> str:
    return str(mdnas._norm(v))[:10]


def calendar_map(nas: Any, market: str, a: str, b: str) -> dict[str, int | None]:
    rows = nas.query("SELECT trade_date, is_open FROM md_market_calendar WHERE market_id=%s AND trade_date BETWEEN %s AND %s", (market, a, b))
    return {_s(d): (None if o is None else int(o)) for d, o in rows}


def scan(nas: Any, sid: str, pid: str, a: str, b: str, *, expected_to: str | None = None, now: int | None = None,
         write: bool = True) -> dict[str, Any]:
    """구간 [a, b] 의 누락 탐색. 날짜 최댓값만 보지 않고 기대 시점을 하나씩 대조한다(중간 누락 발견).
    - 자료 시작 이전(제공 시작 전)은 보지 않는다(최초 저장일부터).
    - expected_to 뒤(공급처 반영 시각 전)는 '제공 지연'으로 세고 누락으로 기록하지 않는다.
    - 일별: 달력 개장일(공식·실거래)만 확정 누락, 달력 미확인 평일은 누락 의심, 휴장일·주말은 정상 휴장.
    - 월·분기·주: 발표되었어야 하는 기간까지만 확정 누락, 그 뒤는 발표 전."""
    now = int(now or time.time())
    s = mdcatalog.SERIES_BY_ID[sid]
    table, dcol = TABLE[s.store_kind]
    first = nas.query(f"SELECT MIN({dcol}) FROM {table} WHERE series_id=%s AND provider_id=%s", (sid, pid))[0][0]
    res: dict[str, Any] = {"series_id": sid, "provider_id": pid, "from": a, "to": b, "missing": [], "suspect": [], "holiday_days": 0,
                           "delayed_days": 0, "before_release": 0, "filled": 0, "first": _s(first) if first else None}
    if not first:
        res["note"] = "NAS 에 자료 없음 — 누락이 아니라 미수집(최초 수집 대상)"
        return res
    a = max(a, _s(first))
    hi = min(b, expected_to) if expected_to else b
    if expected_to and expected_to < b:
        da, db_ = date.fromisoformat(max(a, expected_to)), date.fromisoformat(b)
        if s.frequency == "D":
            res["delayed_days"] = sum(1 for i in range(1, (db_ - da).days + 1) if (da + timedelta(days=i)).weekday() < 5)
        else:
            res["before_release"] = 1
    if a > hi:
        return res
    have = [_s(r[0]) for r in nas.query(f"SELECT DISTINCT {dcol} FROM {table} WHERE series_id=%s AND provider_id=%s AND {dcol} BETWEEN %s AND %s",
                                        (sid, pid, a, hi))]
    if s.frequency == "D":
        cal = calendar_map(nas, market_for(sid), a, hi)
        g = mdnas.find_gaps("D", a, hi, have, cal)
        res["holiday_days"] = sum(1 for v in cal.values() if v == 0)
        d0, d1 = date.fromisoformat(a), date.fromisoformat(hi)
        res["holiday_days"] += sum(1 for i in range((d1 - d0).days + 1) if (d0 + timedelta(days=i)).weekday() >= 5
                                   and cal.get((d0 + timedelta(days=i)).isoformat()) is None)
        res["calendar_known_days"] = sum(1 for v in cal.values() if v is not None)
    else:
        freq = s.frequency if s.frequency in ("W", "M", "Q") else "M"
        g = mdnas.find_gaps(freq, a, hi, have, None)
        # 마지막 보유 기간 뒤는 '발표 전·지연'일 수 있어 확정 누락으로 보지 않는다(최근 공백은 증분 수집이 채움)
        lastp = max(have) if have else a
        g["missing"] = [x for x in g["missing"] if x[1] <= lastp]
    res["missing"] = [list(x) for x in g["missing"]]
    res["suspect"] = [list(x) for x in g["calendar_unknown"]]
    res["expected"] = g.get("expected")
    res["have"] = g.get("have")
    if write:
        res["filled"] = record(nas, sid, pid, a, hi, g, now=now)
    return res


def record(nas: Any, sid: str, pid: str, a: str, b: str, g: dict[str, Any], *, now: int) -> int:
    """새 누락 기록(이미 있으면 범위만 갱신, 상태 유지) + 구간 안의 열린 누락 중 이번에 없어진 것은 '복구 완료'."""
    mdnas.record_gaps(nas, sid, pid, g, recollectable="yes", now=now)
    new = {(x[0], "missing") for x in g.get("missing", [])} | {(x[0], "calendar_unknown") for x in g.get("calendar_unknown", [])}
    old = nas.query("SELECT gap_from, gap_kind FROM md_gap WHERE series_id=%s AND provider_id=%s AND state IN ('open','review','limited') "
                    "AND gap_from BETWEEN %s AND %s", (sid, pid, a, b))
    n = 0
    for gf, gk in old:
        k = (_s(gf), gk)
        if k not in new:
            nas.execute("UPDATE md_gap SET state='filled', reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s AND gap_from=%s AND gap_kind=%s",
                        ("자동 복구 완료(다시 탐색했을 때 자료 있음)", now, sid, pid, k[0], gk))
            n += 1
    nas.commit()
    return n


def open_gaps(nas: Any, sid: str, pid: str, a: str, b: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = nas.query("SELECT gap_from, gap_to, gap_kind, attempts FROM md_gap WHERE series_id=%s AND provider_id=%s AND state='open' "
                     "AND gap_to >= %s AND gap_from <= %s ORDER BY gap_from DESC LIMIT " + str(int(limit)), (sid, pid, a, b))
    out = []
    for gf, gt, k, att in rows:
        if int(att or 0) < MAX_ATTEMPTS.get(k, 1):
            out.append({"from": _s(gf), "to": _s(gt), "kind": k, "attempts": int(att or 0)})
    return out


def mark_attempt(nas: Any, sid: str, pid: str, gap: dict[str, Any], *, got: int, now: int, limited: bool = False) -> str:
    """재수집 시도 결과 기록(아직 열려 있는 누락만): 응답 0건 → 원천 자료 없음, 3회째 → 관리자 확인 필요."""
    att = gap["attempts"] + 1
    if limited:
        st, why = "limited", "공급처 조회 제한(호출 상한·한도) — 다음 실행에서 다시"
    elif got == 0:
        st, why = "provider_absent", "다시 받아도 공급처 응답에 자료 없음(휴장·미제공 가능)"
    elif att >= MAX_ATTEMPTS.get(gap["kind"], 1):
        st, why = ("review", "재수집 3회 뒤에도 남음 — 관리자 확인 필요") if gap["kind"] == "missing" else ("provider_absent", "공급처 응답에 해당 날짜 없음(휴장일 가능)")
    else:
        st, why = "open", f"재수집 {att}회 — 다음 실행에서 다시"
    nas.execute("UPDATE md_gap SET attempts=%s, last_attempt_at=%s, state=%s, reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s "
                "AND gap_from=%s AND gap_kind=%s AND state='open'", (att, now, st, why, now, sid, pid, gap["from"], gap["kind"]))
    nas.commit()
    return st


def apply_notes(nas: Any, notes: list[dict[str, Any]], now: int) -> list[int]:
    """관리자 무시·무시 해제 요청을 NAS md_gap 에 반영. 반영한 요청 id 목록."""
    done = []
    for n in notes:
        if n["action"] == "ignore":
            nas.execute("UPDATE md_gap SET state='ignored', reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s AND gap_from=%s AND gap_kind=%s",
                        (("무시: " + (n.get("reason") or ""))[:300], now, n["series_id"], n["provider_id"], n["gap_from"], n["gap_kind"]))
        elif n["action"] == "reset":     # 관리자 재수집 요청: 시도 횟수 제한을 풀어 다시 받을 수 있게(무시 상태는 그대로)
            nas.execute("UPDATE md_gap SET state='open', attempts=0, reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s AND gap_from=%s "
                        "AND gap_kind=%s AND state IN ('open','review','provider_absent','limited')",
                        ("관리자 재수집 요청", now, n["series_id"], n["provider_id"], n["gap_from"], n["gap_kind"]))
        else:
            nas.execute("UPDATE md_gap SET state='open', attempts=0, reason=%s, updated_at=%s WHERE series_id=%s AND provider_id=%s AND gap_from=%s "
                        "AND gap_kind=%s AND state='ignored'", ("무시 해제", now, n["series_id"], n["provider_id"], n["gap_from"], n["gap_kind"]))
        done.append(int(n["id"]))
    nas.commit()
    return done


def link_summary(nas: Any, sid: str, pid: str, limit: int = 60) -> dict[str, Any]:
    """화면용 연결 하나의 누락 요약(최근 limit 건) — 워커가 meta 에 남긴다."""
    rows = nas.query("SELECT gap_from, gap_to, gap_kind, state, attempts, last_attempt_at, detected_at, reason, updated_at FROM md_gap "
                     "WHERE series_id=%s AND provider_id=%s ORDER BY gap_from DESC LIMIT " + str(int(limit)), (sid, pid))
    items = []
    for gf, gt, k, st, att, la, det, why, up in rows:
        code, lab = label(k, st, int(att or 0))
        items.append({"from": _s(gf), "to": _s(gt), "kind": k, "state": st, "code": code, "label": lab, "attempts": int(att or 0),
                      "last_attempt_at": la, "detected_at": det, "reason": why, "updated_at": up,
                      "days": (date.fromisoformat(_s(gt)) - date.fromisoformat(_s(gf))).days + 1})
    cnt = nas.query("SELECT gap_kind, state, COUNT(*) FROM md_gap WHERE series_id=%s AND provider_id=%s GROUP BY gap_kind, state", (sid, pid))
    c: dict[str, int] = {}
    for k, st, n in cnt:
        code, _ = label(k, st, 0)
        c[code] = c.get(code, 0) + int(n)
    return {"items": items, "counts": c, "at": int(time.time())}


def totals(links: dict[str, Any]) -> dict[str, int]:
    out = {"links_with_gaps": 0, "open_missing": 0, "suspect": 0, "retry_wait": 0, "filled": 0, "provider_absent": 0, "review": 0, "ignored": 0,
           "limited": 0}
    for v in links.values():
        c = v.get("counts") or {}
        opn = sum(1 for x in v.get("items") or [] if x["state"] == "open")
        if opn:
            out["links_with_gaps"] += 1
        out["open_missing"] += sum(1 for x in v.get("items") or [] if x["state"] == "open" and x["kind"] == "missing")
        out["suspect"] += sum(1 for x in v.get("items") or [] if x["state"] == "open" and x["kind"] != "missing")
        out["retry_wait"] += sum(1 for x in v.get("items") or [] if x["code"] == "retry_wait")
        for k in ("filled", "provider_absent", "review", "ignored", "limited"):
            out[k] += int(c.get(k, 0))
    return out
