"""지표 상세보기의 NAS 읽기(STOCK-06 13절). 관리자가 상세보기를 열 때만, 읽기 전용·제한시간(MdNasService.read) 안에서 돈다.

전체 데이터를 브라우저로 보내지 않는다: 연도별 건수(GROUP BY), 차트는 서버에서 최대 N점으로 줄임(구간 마지막 값),
값 목록은 날짜 기준 페이지(keyset, 한 번 최대 100행). MySQL 5.6 문법만(윈도우 함수·CTE 없음).
"""

from __future__ import annotations

from typing import Any, Callable

from .. import mdcatalog, mdnas

TABLE = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}
MAX_POINTS = 600
PAGE_MAX = 100


def _t(sid: str) -> tuple[str, str, str]:
    s = mdcatalog.SERIES_BY_ID.get(sid)
    if s is None:
        raise ValueError("알 수 없는 지표")
    table, dcol = TABLE[s.store_kind]
    return s.store_kind, table, dcol


def _d(x: Any) -> str | None:
    return None if x is None else str(mdnas._norm(x))[:10]


def _year_expr(nas: Any, dcol: str) -> str:
    return f"YEAR({dcol})" if nas.dialect == "mysql" else f"CAST(substr({dcol},1,4) AS INTEGER)"


def summary(nas: Any, sid: str, pid: str, *, limit_s: float = 10.0, killer: Callable[[], Any] | None = None) -> dict[str, Any]:
    kind, table, dcol = _t(sid)
    q = mdnas.timed_query
    n, a, b = q(nas, f"SELECT COUNT(*), MIN({dcol}), MAX({dcol}) FROM {table} WHERE series_id=%s AND provider_id=%s", (sid, pid),
                limit_s=limit_s, killer=killer)[0]
    years = [{"year": int(y), "rows": int(c)} for y, c in q(
        nas, f"SELECT {_year_expr(nas, dcol)} AS y, COUNT(*) FROM {table} WHERE series_id=%s AND provider_id=%s GROUP BY y ORDER BY y",
        (sid, pid), limit_s=limit_s, killer=killer)]
    gaps = [{"from": _d(r[0]), "to": _d(r[1]), "kind": r[2], "state": r[3], "attempts": int(r[4] or 0), "reason": r[5]} for r in q(
        nas, "SELECT gap_from, gap_to, gap_kind, state, attempts, reason FROM md_gap WHERE series_id=%s AND provider_id=%s "
             "ORDER BY gap_from DESC LIMIT 100", (sid, pid), limit_s=limit_s, killer=killer)]
    runs = [{"run_id": r[0][:8], "job_kind": r[1], "target_from": _d(r[2]), "target_to": _d(r[3]), "started_at": r[4], "finished_at": r[5],
             "n_ok": int(r[6] or 0), "n_dup": int(r[7] or 0), "n_changed": int(r[8] or 0), "n_fail": int(r[9] or 0), "cursor_pos": r[10],
             "state": r[11], "error": r[12]} for r in q(
        nas, "SELECT run_id, job_kind, target_from, target_to, started_at, finished_at, n_ok, n_dup, n_changed, n_fail, cursor_pos, state, error_summary "
             "FROM md_collection WHERE series_id=%s AND provider_id=%s ORDER BY started_at DESC LIMIT 20", (sid, pid), limit_s=limit_s, killer=killer)]
    tgt = {"daily": "daily", "observation": "obs", "economic": "eco"}[kind]
    revs = int(q(nas, "SELECT COUNT(*) FROM md_value_revision WHERE target=%s AND series_id=%s AND provider_id=%s", (tgt, sid, pid),
                 limit_s=limit_s, killer=killer)[0][0] or 0)
    qual = {}
    if kind in ("daily", "observation"):
        qual = {str(k): int(c) for k, c in q(nas, f"SELECT quality, COUNT(*) FROM {table} WHERE series_id=%s AND provider_id=%s GROUP BY quality",
                                             (sid, pid), limit_s=limit_s, killer=killer)}
    return {"table": table, "rows": int(n or 0), "first": _d(a), "last": _d(b), "years": years, "gaps": gaps, "runs": runs, "revisions": revs,
            "quality": qual, "count_method": "exact(지표 하나)"}


def _value_rows(nas: Any, sid: str, pid: str, kind: str, table: str, dcol: str, where: str, args: tuple, order: str, limit: int,
                limit_s: float, killer: Any) -> list[dict[str, Any]]:
    if kind == "daily":
        rows = mdnas.timed_query(nas, f"SELECT trade_date, o, h, l, c, volume, quality, is_final FROM md_daily WHERE series_id=%s AND provider_id=%s "
                                      f"AND adjust='none'{where} ORDER BY trade_date {order} LIMIT {int(limit)}", (sid, pid, *args), limit_s=limit_s, killer=killer)
        return [{"date": _d(r[0]), "open": r[1], "high": r[2], "low": r[3], "value": r[4], "volume": r[5], "quality": r[6], "final": r[7]} for r in rows]
    if kind == "observation":
        rows = mdnas.timed_query(nas, f"SELECT obs_date, value, unit, quality FROM md_observation WHERE series_id=%s AND provider_id=%s{where} "
                                      f"ORDER BY obs_date {order} LIMIT {int(limit)}", (sid, pid, *args), limit_s=limit_s, killer=killer)
        return [{"date": _d(r[0]), "value": r[1], "unit": r[2], "quality": r[3]} for r in rows]
    rows = mdnas.timed_query(nas, f"SELECT period_start, realtime_start, value, release_time_basis, source_vintage, vintage_seq, revision FROM md_economic "
                                  f"WHERE series_id=%s AND provider_id=%s{where} ORDER BY period_start {order}, realtime_start {order} LIMIT {int(limit)}",
                             (sid, pid, *args), limit_s=limit_s, killer=killer)
    return [{"date": _d(r[0]), "vintage": _d(r[1]), "value": r[2], "release_basis": r[3], "source_vintage": r[4], "vintage_seq": r[5], "revision": r[6]}
            for r in rows]


def page(nas: Any, sid: str, pid: str, *, before: str | None = None, after: str | None = None, limit: int = 50, limit_s: float = 10.0,
         killer: Callable[[], Any] | None = None) -> dict[str, Any]:
    """값 목록 한 쪽(최근부터). before=이 날짜보다 과거, after=이 날짜보다 최근(앞 쪽)."""
    kind, table, dcol = _t(sid)
    limit = max(1, min(int(limit), PAGE_MAX))
    if after:
        rows = _value_rows(nas, sid, pid, kind, table, dcol, f" AND {dcol} > %s", (after,), "ASC", limit, limit_s, killer)[::-1]
    elif before:
        rows = _value_rows(nas, sid, pid, kind, table, dcol, f" AND {dcol} < %s", (before,), "DESC", limit, limit_s, killer)
    else:
        rows = _value_rows(nas, sid, pid, kind, table, dcol, "", (), "DESC", limit, limit_s, killer)
    return {"rows": rows, "next_before": rows[-1]["date"] if len(rows) == limit else None, "prev_after": rows[0]["date"] if rows and (before or after) else None,
            "limit": limit}


def chart(nas: Any, sid: str, pid: str, start: str, end: str, *, max_points: int = MAX_POINTS, limit_s: float = 10.0,
          killer: Callable[[], Any] | None = None) -> dict[str, Any]:
    """기간 차트(서버에서 최대 max_points 점으로 줄임 — 각 묶음의 마지막 값). 경제통계는 기준기간마다 최신 발표판 값."""
    kind, table, dcol = _t(sid)
    mdnas._check_range(start, end, mdnas.MAX_RANGE_DAYS)
    vcol = "c" if kind == "daily" else "value"
    extra = " AND adjust='none'" if kind == "daily" else ""
    sel = f"{dcol}, {vcol}" + (", realtime_start" if kind == "economic" else "")
    rows = mdnas.timed_query(nas, f"SELECT {sel} FROM {table} WHERE series_id=%s AND provider_id=%s{extra} AND {dcol} BETWEEN %s AND %s "
                                  f"ORDER BY {dcol}" + (", realtime_start" if kind == "economic" else ""), (sid, pid, start, end),
                             limit_s=limit_s, killer=killer)
    pts: dict[str, Any] = {}
    for r in rows:
        pts[_d(r[0]) or ""] = r[1]      # 경제통계: 같은 기준기간의 마지막(최신) 발표판이 남음
    xs = sorted(pts)
    n = len(xs)
    step = max(1, -(-n // max(10, int(max_points))))
    out = [{"date": xs[min(i + step - 1, n - 1)], "value": pts[xs[min(i + step - 1, n - 1)]]} for i in range(0, n, step)]
    return {"points": out, "source_rows": n, "step": step, "basis": "묶음마다 마지막 값" + ("(기준기간별 최신 발표판)" if kind == "economic" else "")}
