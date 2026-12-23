"""보유 분봉(토스 NAS toss_index_1m · 키움 index_1m) → 일별 집계값 md_daily (STOCK-FIX-02).

- 분석과 시장 이야기는 저장하지 않아도 이 집계를 읽을 때 쓴다(analysis.legacy). 저장은 공급처 기본 이용 정책이 '장기 데이터 저장'을 허용할 때만 한다.
- 미리보기·대기열 만들기는 NAS 에 쓰지 않는다. 쓰기는 수집 워커(md-backfill worker / md-auto worker)만 한다.
- 원본 분봉은 복사하지 않고 하루 한 행만 쓴다. 장 마감 봉이 없는 날은 쓰지 않는다. 공식 일봉과는 공급처가 달라 서로 덮지 않는다.
- 같은 자료로 다시 실행하면 값이 같은 행은 건너뛴다(멱등). 야후 자료는 기존 이관 기능(yahoo-preview·enqueue)을 쓴다.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from .. import mdcatalog, mdnas
from ..analysis import legacy, store as an_store
from . import store as S
from .policy import collect_permission
from .standardize import expected_hash

ITEMS: tuple[tuple[str, str], ...] = (("IDX.KR.KOSPI", "toss"), ("IDX.KR.KOSDAQ", "toss"), ("IDX.KR.KOSPI", "kiwoom"))
SOURCE = {"toss": "NAS toss_index_1m", "kiwoom": "NAS·운영 DB index_1m"}
OVERLAP = 7            # 이어서 변환할 때 마지막 저장일보다 며칠 앞부터(뒤늦게 채워진 봉 반영)
TASK_MODE = {"full": "full", "new": "missing_only"}      # 수집 워커가 처리하는 task 방식 이름
MODES = {"full": "고른 기간 전체", "new": "마지막 저장일 뒤만 이어서"}
ROW_BYTES = 190
KINDS = "convert"

Q = Callable[..., list[tuple]]


def is_convert(t: dict[str, Any]) -> bool:
    return (t["series_id"], t["provider_id"]) in ITEMS


def md_row(sid: str, pid: str, v: dict[str, Any], now: int) -> dict[str, Any]:
    return {"series_id": sid, "provider_id": pid, "trade_date": v["date"], "adjust": "none", **{k: v[k] for k in ("o", "h", "l", "c")}, "volume": None, "is_final": 1,
            "quality": "ok" if v["state"] == "final" else "gaps", "source_basis": legacy.basis_text(v)[:100], "avail_at": None, "fetched_at": v.get("fetched_at") or now}


def days_of(q: Q, db: Any, cal: Any, pid: str, a: str, b: str, now: int, code: str) -> dict[str, dict[str, dict[str, Any]]]:
    """{지표: {날짜: 일별 값 후보}} — 끝난 거래일만."""
    if pid == "toss":
        got = legacy.toss_days(q, cal, a, b)
    elif str(code) != legacy.KIWOOM_CODE:
        raise ValueError(f"키움 수집기 지수 코드가 {code} 라 코스피로 연결하지 않음")
    else:
        got = {legacy.KIWOOM_SERIES: legacy.kiwoom_days(q, lambda sql, p=(): db.rows(sql, p), cal, a, b)}
    return {s: {d: v for d, v in days.items() if legacy.ended(cal, d, now)} for s, days in got.items()}


def source_range(q: Q, db: Any, pid: str) -> tuple[str, str] | None:
    if pid == "toss":
        return legacy.toss_range(q)
    xs = [r[0] for r in (q("SELECT MIN(date), MAX(date) FROM index_1m"), db.rows("SELECT MIN(date), MAX(date) FROM index_1m")) if r and r[0][0]]
    return (min(str(mdnas._norm(x[0]))[:10] for x in xs), max(str(mdnas._norm(x[1]))[:10] for x in xs)) if xs else None


def _stored(q: Q, sid: str, a: str, b: str) -> dict[str, dict[str, tuple[Any, Any]]]:
    out: dict[str, dict[str, tuple[Any, Any]]] = {}
    for pid, d, c, h in q("SELECT provider_id, trade_date, c, row_hash FROM md_daily WHERE series_id=%s AND adjust='none' AND trade_date BETWEEN %s AND %s", (sid, a, b)):
        out.setdefault(str(pid), {})[str(mdnas._norm(d))[:10]] = (c, h)
    return out


def _official(have: dict[str, dict[str, tuple[Any, Any]]], pid: str, days: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """같은 기간에 저장된 공식·공급처 일봉과의 차이(산출 기준이 달라 차이를 오류로 판정하지 않음)."""
    out = []
    for p, rows in sorted(have.items()):
        if p in (pid, "toss", "kiwoom"):
            continue
        diff = [(abs(v["c"] / float(rows[d][0]) - 1) * 100, d) for d, v in days.items() if d in rows and rows[d][0] and v["state"] != "partial"]
        out.append({"provider_id": p, "rows": len(rows), "last": max(rows), "compared": len(diff), "mean_diff_pct": round(sum(x for x, _ in diff) / len(diff), 4) if diff else None,
                    "max_diff_pct": round(max(diff)[0], 4) if diff else None, "max_diff_date": max(diff)[1] if diff else None})
    return out


def pick_range(rng: tuple[str, str], mode: str, last: str | None, start: str | None, end: str | None) -> tuple[str, str]:
    a, b = max(rng[0], start or rng[0]), min(rng[1], end or rng[1])
    if mode == "new" and last:
        a = max(a, (date.fromisoformat(last) - timedelta(days=OVERLAP)).isoformat())
    return a, b


def check_request(req: dict[str, Any]) -> dict[str, Any]:
    mode = str(req.get("mode") or "new")
    if mode not in MODES:
        raise ValueError("변환 방식은 " + "·".join(MODES))
    out: dict[str, Any] = {"mode": mode}
    for k in ("start", "end"):
        v = req.get(k) or None
        out[k] = date.fromisoformat(str(v)).isoformat() if v else None
    if out["start"] and out["end"] and out["start"] > out["end"]:
        raise ValueError("시작일이 종료일보다 늦습니다")
    links = [tuple(str(x).split("@")) for x in req.get("links") or []] or list(ITEMS)
    if bad := [x for x in links if x not in ITEMS]:
        raise ValueError(f"변환 대상이 아닌 항목: {bad}. 가능: {[f'{s}@{p}' for s, p in ITEMS]}")
    return {**out, "links": links}


def preview(q: Q, *, db: Any, hub: Any, now: int, code: str, req: dict[str, Any]) -> dict[str, Any]:
    """변환 미리보기(읽기만). 저장이 막힌 공급처도 분석에서 쓰는 집계 상태를 그대로 보여 준다."""
    r = check_request(req)
    cal = an_store.load_calendar(q)
    memo: dict[tuple[str, str, str], Any] = {}
    items = []
    for sid, pid in r["links"]:
        perm = collect_permission(hub, sid, pid, need_collect=False)
        base = {"series_id": sid, "name": mdcatalog.SERIES_BY_ID[sid].name_ko, "provider_id": pid, "source": SOURCE[pid], "method": legacy.METHOD["minute"], "storage_ok": perm["ok"],
                "storage_reasons": perm["reasons"]}
        try:
            rng = source_range(q, db, pid)
            if rng is None:
                items.append({**base, "ok": False, "reason": "저장된 분봉 없음"})
                continue
            have = _stored(q, sid, "1900-01-01", "2999-12-31")
            mine = have.get(pid) or {}
            a, b = pick_range(rng, r["mode"], max(mine) if mine else None, r["start"], r["end"])
            k = (pid, a, b)
            if k not in memo:
                memo[k] = days_of(q, db, cal, pid, a, b, now, code) if a <= b else {}
        except (mdnas.NasUnavailable, ValueError):
            raise
        except Exception as e:  # noqa: BLE001
            if (kind := mdnas.classify(e)) not in ("sql", "schema"):
                raise
            items.append({**base, "ok": False, "reason": f"원본 표를 읽지 못함({mdnas.ERROR_KIND_KO.get(kind, kind)})"})
            continue
        days = memo[k].get(sid) or {}
        use = {d: v for d, v in days.items() if v["state"] != "partial"}
        rows = [md_row(sid, pid, v, now) for v in use.values()]
        new = sum(1 for x in rows if x["trade_date"] not in mine)
        same = sum(1 for x in rows if x["trade_date"] in mine and mine[x["trade_date"]][1] == expected_hash("md_daily", x))
        part = sorted(d for d, v in days.items() if v["state"] == "partial")
        items.append({**base, "ok": True, "source_first": rng[0], "source_last": rng[1], "from": a, "to": b, "days": len(days), "final": sum(v["state"] == "final" for v in use.values()),
                      "gaps": sum(v["state"] == "gaps" for v in use.values()), "partial": len(part), "partial_dates": part[-10:], "rows": len(rows), "new": new, "same": same,
                      "changed": len(rows) - new - same, "stored_rows": len(mine), "stored_last": max(mine) if mine else None, "official": _official(have, pid, use),
                      "bytes_est": new * ROW_BYTES, "sample": [{q2: v[q2] for q2 in ("date", "o", "h", "l", "c", "n", "expect", "first_bar", "last_bar", "state")} for v in list(use.values())[-3:]]})
    return {"mode": r["mode"], "mode_label": MODES[r["mode"]], "items": items, "storage_ok": any(x["storage_ok"] and x.get("rows") for x in items), "states": legacy.STATE_KO,
            "note": "장 마감 봉이 없는 날은 일별 값으로 쓰지 않습니다. 공식 일봉과는 산출 기준이 달라 따로 보관하며 섞지 않습니다.",
            "use_note": "저장하지 않아도 시장 분석과 시장 이야기는 이 집계를 읽을 때 계산해 씁니다."}


def enqueue(db: Any, hub: Any, req: dict[str, Any], *, by: str | None, now: int, today: date) -> dict[str, Any]:
    """대기 작업 만들기. 장기 저장이 막힌 항목은 만들지 않고 이유를 돌려준다."""
    r = check_request(req)
    tasks, blocked = [], []
    for sid, pid in r["links"]:
        p = collect_permission(hub, sid, pid, need_collect=False)
        if not p["ok"]:
            blocked.append({"series_id": sid, "provider_id": pid, "reasons": p["reasons"]})
            continue
        tasks.append({"series_id": sid, "provider_id": pid, "store_kind": "daily", "frequency": "D", "target_from": r["start"] or "1990-01-01", "target_to": r["end"] or today.isoformat()})
    if not tasks:
        raise PermissionError("저장할 수 있는 항목이 없습니다: " + " / ".join(sorted({x for b in blocked for x in b["reasons"]}))
                              + " 저장하지 않아도 시장 분석과 시장 이야기는 보유 분봉을 읽을 때 집계해 씁니다.")
    out = S.create_job(db, kind=KINDS, mode=TASK_MODE[r["mode"]], label=f"보유 분봉 일별 변환 · {MODES[r['mode']]}", params={k: r[k] for k in ("mode", "start", "end")}, tasks=tasks, by=by, now=now)
    return {**out, "blocked": blocked, "worker": S.worker_state(db), "after": "끝나면 바뀐 지표만 특징값을 다시 계산합니다: stockapp md-analysis build --yes --series IDX.KR.KOSPI,IDX.KR.KOSDAQ"}


def run_task(w: Any, t: dict[str, Any]) -> None:
    """수집 워커가 부른다: 분봉 집계 → md_daily. 최근 → 과거로 구간마다 저장·검증·기록."""
    from . import plan as P
    from .engine import TaskError

    sid, pid, tid = t["series_id"], t["provider_id"], int(t["id"])
    if w.hub is None:
        raise TaskError("terms", "공급처 이용 정책을 읽을 수 없음", retryable=False)
    p = collect_permission(w.hub, sid, pid, need_collect=False)
    if not p["ok"]:
        raise TaskError("terms", "공급처 이용 정책으로 막힘: " + " / ".join(p["reasons"]), retryable=False)
    code = str(getattr(w, "index_code", legacy.KIWOOM_CODE))
    now = int(w.wall())

    def head(nas: Any) -> tuple[Any, Any, Any]:
        last = nas.query("SELECT MAX(trade_date) FROM md_daily WHERE series_id=%s AND provider_id=%s AND adjust='none'", (sid, pid))[0][0]
        return an_store.load_calendar(nas.query), source_range(nas.query, w.db, pid), str(mdnas._norm(last))[:10] if last else None
    cal, rng, last = w._nas_call(head)
    if rng is None:
        raise TaskError("stored_empty", "저장된 분봉 없음", retryable=False)
    if t.get("run_id"):                       # 이어받기: 처음 정한 구간 그대로
        a, b = t["target_from"], t["target_to"]
    else:
        a, b = pick_range(rng, "new" if t["mode"] == TASK_MODE["new"] else "full", last, t["target_from"], t["target_to"])
        S.update_task(w.db, tid, target_from=a, target_to=b)
    run = w._nas_call(lambda nas: mdnas.start_or_resume(nas, job_kind="minute_agg", provider_id=pid, series_id=sid, target_from=a, target_to=b, now=now))
    S.update_task(w.db, tid, run_id=run["run_id"], attempts=int(t.get("attempts") or 0) + 1)
    cursor = t.get("cursor_from")
    while a <= b:
        w._control(t)
        seg = P.next_segment(a, b, cursor, legacy.CHUNK)
        if seg is None:
            break
        now = int(w.wall())
        try:
            days = w._nas_call(lambda nas: days_of(nas.query, w.db, cal, pid, seg[0], seg[1], now, code)).get(sid) or {}  # noqa: B023
        except ValueError as e:
            raise TaskError("not_supported", str(e), retryable=False) from None
        md = [md_row(sid, pid, v, now) for v in days.values() if v["state"] != "partial"]
        res = mdnas.WriteResult()
        if md:
            res = w._nas_call(lambda nas: mdnas.upsert_daily(nas, md, run_id=run["run_id"], now=now))  # noqa: B023
            w._verify(t, "md_daily", md, seg)
        cursor = seg[0]
        S.update_task(w.db, tid, cursor_from=cursor, last_ok_at=now)
        S.bump_task(w.db, tid, segments_done=1, rows_new=res.new, rows_same=res.same, rows_changed=res.changed, rows_flagged=res.flagged)
        w._nas_call(lambda nas: mdnas.checkpoint(nas, run["run_id"], cursor, {**res.as_dict(), "fail": len(days) - len(md)}, now=now))  # noqa: B023
        S.add_event(w.db, t, "segment", seg=seg, n=len(md), detail={**res.as_dict(), "calls": 0, "source": SOURCE[pid], "partial_days": len(days) - len(md)})
    S.update_task(w.db, tid, state="done", finished_at=int(w.wall()), error_kind=None)
    S.add_event(w.db, t, "done", detail="분봉 → 일별 집계값 저장 완료(원본 분봉은 그대로). 다음: stockapp md-analysis build --yes")
    w._finish_run(S.get_task(w.db, tid) or t, "done")
    w.snapshot_link(sid, pid, "daily")
