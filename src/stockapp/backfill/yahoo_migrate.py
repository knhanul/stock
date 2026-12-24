"""기존 Yahoo 저장 자료(OVH yahoo.db, 원자재 9종) → NAS md_daily 이관(STOCK-06 10절).

- yahoo.db 는 읽기 전용으로만 연다(`file:...?mode=ro`). 지우거나 고치지 않는다. 이 모듈은 야후에 새로 요청하지 않는다
  (매일 자동 수집은 autocollect.yahoo_daily 가 먼저 받아 yahoo.db 에 넣고, 여기의 run_task 로 NAS 에 적재한다).
- 미리보기: 종목별 원본 건수·기간·NULL·날짜 오류, NAS 기존 건수, 새로 들어갈 건수·같은 값·다른 값·예상 용량(읽기만).
- 실행: 관리자가 명시적으로 작업을 만들고(이용조건 '장기 데이터 저장'이 허용·조건부 허용일 때만) 수집 워커가 연 단위 구간으로 적재.
  같은 값은 쓰지 않고, 다른 값은 md_value_revision 에 이전 값을 남긴다(mdnas.upsert_daily).
- 검증: 종목별 건수·시작일·종료일·중복·NULL·날짜별 값 비교(원본 vs NAS).
- 야후 원본은 외부 공개·외부 AI 전송 금지(D-029) — 이관해도 이 금지는 그대로다(provider_id='yahoo' 로 구분 저장).
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date
from typing import Any

from .. import mdnas
from ..extract.sources import registered
from .standardize import expected_hash, to_md

PID = "yahoo"
CHUNK_DAYS = 366


def symbol_map() -> dict[str, str]:
    """야후 심볼 → 표준 지표(series_id). 지표 사전(extract/sources) 한 곳에서."""
    return {s.params["symbol"]: s.series_id for s in registered() if s.provider_id == PID and s.params.get("symbol")}


class YahooRO:
    """yahoo.db 읽기 전용 연결. 파일이 없으면 만들지 않고 오류."""

    def __init__(self, path: str) -> None:
        if not path or not os.path.exists(path):
            raise FileNotFoundError("yahoo.db 없음(이 서버에 파일이 없음)")
        self.path = path
        self.c = sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True, timeout=30.0)
        self.c.row_factory = sqlite3.Row

    def close(self) -> None:
        self.c.close()

    def q(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.c.execute(sql, args).fetchall()]

    def summary(self) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.q("SELECT symbol, COUNT(*) AS n, COUNT(DISTINCT trade_date) AS nd, MIN(trade_date) AS a, MAX(trade_date) AS b, "
                        "SUM(CASE WHEN close IS NULL THEN 1 ELSE 0 END) AS null_close, "
                        "SUM(CASE WHEN length(trade_date) <> 10 OR trade_date NOT LIKE '____-__-__' THEN 1 ELSE 0 END) AS bad_date "
                        "FROM yahoo_daily GROUP BY symbol"):
            out[r["symbol"]] = r
        return out

    def rows(self, symbol: str, a: str, b: str) -> list[dict[str, Any]]:
        return self.q("SELECT trade_date AS date, open, high, low, close AS value, volume FROM yahoo_daily WHERE symbol=? AND trade_date BETWEEN ? AND ? "
                      "ORDER BY trade_date", (symbol, a, b))


def _valid_day(d: Any) -> bool:
    try:
        date.fromisoformat(str(d))
        return len(str(d)) == 10
    except ValueError:
        return False


def _nas_daily(nas: Any, sid: str, a: str | None = None, b: str | None = None) -> dict[str, tuple[Any, ...]]:
    q = "SELECT trade_date, o, h, l, c, volume, row_hash FROM md_daily WHERE series_id=%s AND provider_id=%s AND adjust='none'"
    args: list[Any] = [sid, PID]
    if a and b:
        q += " AND trade_date BETWEEN %s AND %s"
        args += [a, b]
    return {str(mdnas._norm(r[0]))[:10]: tuple(r[1:]) for r in nas.query(q, tuple(args))}


def _md_rows(sid: str, rows: list[dict[str, Any]], now: int, today: date) -> list[dict[str, Any]]:
    good = [r for r in rows if _valid_day(r["date"])]
    _, md, _ = to_md(sid, PID, good, fetched_at=now, today=today)
    for r in md:
        r["source_basis"] = "yahoo.db 이관"
    return md


def preview(path: str, nas: Any | None, *, now: int, today: date) -> dict[str, Any]:
    """종목별 이관 미리보기(읽기만). nas=None 이면 NAS 기존 건수는 '확인 전'."""
    ro = YahooRO(path)
    try:
        summ = ro.summary()
        out = []
        tot = {"source": 0, "nas": 0, "new": 0, "same": 0, "changed": 0, "errors": 0, "bytes_est": 0}
        for sym, sid in sorted(symbol_map().items(), key=lambda x: x[1]):
            s = summ.get(sym) or {"n": 0, "nd": 0, "a": None, "b": None, "null_close": 0, "bad_date": 0}
            item: dict[str, Any] = {"symbol": sym, "series_id": sid, "source_rows": int(s["n"] or 0), "source_first": s["a"], "source_last": s["b"],
                                    "source_dup": int(s["n"] or 0) - int(s["nd"] or 0), "null_close": int(s["null_close"] or 0),
                                    "bad_date": int(s["bad_date"] or 0)}
            item["errors"] = item["null_close"] + item["bad_date"] + item["source_dup"]
            if nas is not None and s["n"]:
                have = _nas_daily(nas, sid)
                md = _md_rows(sid, ro.rows(sym, "0000-01-01", "9999-12-31"), now, today)
                new = sum(1 for r in md if r["trade_date"] not in have)
                same = sum(1 for r in md if r["trade_date"] in have and have[r["trade_date"]][-1] == expected_hash("md_daily", r))
                item.update(nas_rows=len(have), new=new, same=same, changed=len(md) - new - same,
                            nas_first=min(have) if have else None, nas_last=max(have) if have else None)
            elif nas is None:
                item.update(nas_rows=None, new=None, same=None, changed=None)
            else:
                item.update(nas_rows=0, new=0, same=0, changed=0)
            item["bytes_est"] = 190 * int(item["new"] if item.get("new") is not None else item["source_rows"])
            for k, src in (("source", "source_rows"), ("nas", "nas_rows"), ("new", "new"), ("same", "same"), ("changed", "changed"),
                           ("errors", "errors"), ("bytes_est", "bytes_est")):
                tot[k] += int(item.get(src) or 0)
            out.append(item)
        return {"symbols": out, "total": tot, "nas_checked": nas is not None, "source": "OVH yahoo.db(읽기 전용)",
                "note": "같은 날짜·같은 값은 다시 쓰지 않음, 다른 값은 수정 이력(md_value_revision)에 이전 값을 남기고 갱신. yahoo.db 는 지우지 않음."}
    finally:
        ro.close()


def verify(path: str, nas: Any, *, symbols: list[str] | None = None, now: int, today: date, max_examples: int = 20) -> dict[str, Any]:
    """이관 검증: 건수·시작일·종료일·중복·NULL·날짜별 값(row_hash) 비교."""
    ro = YahooRO(path)
    try:
        summ = ro.summary()
        res = []
        ok_all = True
        for sym, sid in sorted(symbol_map().items(), key=lambda x: x[1]):
            if symbols and sym not in symbols and sid not in symbols:
                continue
            md = _md_rows(sid, ro.rows(sym, "0000-01-01", "9999-12-31"), now, today)
            have = _nas_daily(nas, sid)
            src_keys = {r["trade_date"] for r in md}
            missing = sorted(src_keys - set(have))
            extra = sorted(set(have) - src_keys)
            diff = [r["trade_date"] for r in md if r["trade_date"] in have and have[r["trade_date"]][-1] != expected_hash("md_daily", r)]
            null_c = sum(1 for v in have.values() if v[3] is None)
            s = summ.get(sym) or {}
            item = {"symbol": sym, "series_id": sid, "source_rows": int(s.get("n") or 0), "nas_rows": len(have),
                    "source_first": s.get("a"), "source_last": s.get("b"), "nas_first": min(have) if have else None, "nas_last": max(have) if have else None,
                    "source_dup": int(s.get("n") or 0) - int(s.get("nd") or 0), "nas_dup": 0, "nas_null_close": null_c,
                    "missing_in_nas": len(missing), "extra_in_nas": len(extra), "value_diff": len(diff),
                    "examples": {"missing": missing[:max_examples], "extra": extra[:max_examples], "diff": diff[:max_examples]}}
            item["ok"] = (not missing and not diff and item["source_first"] == item["nas_first"] and item["source_last"] == item["nas_last"]
                          and item["source_rows"] - item["source_dup"] == len(src_keys) == len(have) - len(extra))
            item["note"] = ("NAS 에만 있는 날짜는 다른 경로(이후 수집)로 들어온 값일 수 있음 — 오류 아님" if extra else "")
            ok_all = ok_all and item["ok"]
            res.append(item)
        return {"ok": ok_all, "symbols": res, "basis": "원본 날짜별 표준 행의 row_hash 와 NAS row_hash 비교(시가·고가·저가·종가·거래량·확정 여부)"}
    finally:
        ro.close()


def run_task(w: Any, t: dict[str, Any]) -> None:
    """수집 워커가 부른다: yahoo.db → NAS, 연 단위 구간(최근 → 과거), 구간마다 저장·검증·기록."""
    from . import store as S
    from .engine import TaskError

    if w.hub is None:
        raise TaskError("terms", "공급처 이용 정책을 읽을 수 없음", retryable=False)
    from .policy import collect_permission

    p = collect_permission(w.hub, t["series_id"], PID, need_collect=False)
    if not p["ok"]:
        raise TaskError("terms", "공급처 이용 정책으로 막힘: " + " / ".join(p["reasons"]), retryable=False)
    path = getattr(w.yahoo, "path", None) if w.yahoo is not None else None
    sym = {v: k for k, v in symbol_map().items()}.get(t["series_id"])
    if not sym:
        raise TaskError("not_supported", "야후 이관 대상 지표가 아님", retryable=False)
    try:
        ro = YahooRO(path or "")
    except FileNotFoundError as e:
        raise TaskError("stored_empty", str(e), retryable=False) from None
    tid = int(t["id"])
    try:
        run = w._nas_call(lambda nas: mdnas.start_or_resume(nas, job_kind="yahoo_migrate" if t.get("mode") == "full" else w._job_kind(t), provider_id=PID, series_id=t["series_id"],
                                                             target_from=t["target_from"], target_to=t["target_to"], now=int(w.wall())))
        cursor = t.get("cursor_from")
        if run.get("cursor_pos") and (cursor is None or str(run["cursor_pos"]) < cursor):
            cursor = str(run["cursor_pos"])
        S.update_task(w.db, tid, run_id=run["run_id"], cursor_from=cursor, attempts=int(t.get("attempts") or 0) + 1)
        from . import plan as P

        while True:
            w._control(t)
            seg = P.next_segment(t["target_from"], t["target_to"], cursor, CHUNK_DAYS)
            if seg is None:
                break
            rows = ro.rows(sym, seg[0], seg[1])
            now = int(w.wall())
            md = _md_rows(t["series_id"], rows, now, w.today())
            bad = len(rows) - len(md)
            res = mdnas.WriteResult()
            if md:
                res = w._nas_call(lambda nas: mdnas.upsert_daily(nas, md, run_id=run["run_id"], now=now))
                w._verify(t, "md_daily", md, seg)
            cursor = seg[0]
            got = [r["trade_date"] for r in md]
            cur = S.get_task(w.db, tid) or {}
            upd: dict[str, Any] = {"cursor_from": cursor, "last_ok_at": now}
            if got and (not cur.get("got_from") or min(got) < cur["got_from"]):
                upd["got_from"] = min(got)
            if got and (not cur.get("got_to") or max(got) > cur["got_to"]):
                upd["got_to"] = max(got)
            S.update_task(w.db, tid, **upd)
            S.bump_task(w.db, tid, segments_done=1, rows_new=res.new, rows_same=res.same, rows_changed=res.changed, rows_flagged=res.flagged)
            w._nas_call(lambda nas: mdnas.checkpoint(nas, run["run_id"], cursor, {**res.as_dict(), "fail": bad}, now=now))
            S.add_event(w.db, t, "segment", seg=seg, n=len(md), detail={**res.as_dict(), "calls": 0, "source": "yahoo.db(읽기 전용)",
                                                                       "warn": [f"날짜 형식 오류 {bad}건 제외"] if bad else []})
    finally:
        ro.close()
    now = int(w.wall())
    S.update_task(w.db, tid, state="done", finished_at=now, error_kind=None)
    S.add_event(w.db, t, "done", detail="yahoo.db → NAS 이관 완료(원본 yahoo.db 는 그대로). 검증: stockapp md-backfill yahoo-verify")
    w._finish_run(S.get_task(w.db, tid) or t, "done")
    w.snapshot_link(t["series_id"], PID, "daily")
