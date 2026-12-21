"""어댑터 표준 행 → NAS md_* 행 + 구간 품질 판정(STOCK-06 7·8·12절). 값을 고치거나 만들지 않는다.

- 일별 시세(md_daily): c = 종가(어댑터 value), o·h·l·volume 은 있을 때만(없으면 NULL). adjust='none'(원가격).
- 단일 관측값(md_observation): value 그대로, unit = 등록 단위(단위 변환 없음 — 한투 투자자 순매수 등 단위 미확정 자료를 백만원으로 바꾸지 않음).
- 경제통계(md_economic): 발표판 구분.
  · FRED(ALFRED 발표판): realtime_start = 그 값이 최신 발표값이 된 날(발표일), release_date 같은 날, source_vintage='alfred'.
  · ECOS 등 발표일을 모르는 스냅샷: realtime_start = 수신일(UTC), release 미상(release_time_basis='unknown') → 과거 시점 분석에서 제외(snapshot_guard).
- avail_at(그 값을 알 수 있게 된 시각): 일별 자료는 발표 시각을 따로 받지 않으므로 '거래일 다음 날 0시(지표 현지 시간대)'로 보수적으로 둔다
  (추정 — 실제보다 늦게 잡아 미래 정보가 섞이지 않게). 경제통계는 발표판 날짜 다음 날 0시(UTC)로 mdnas.economic_as_of 가 판단.
- 품질: 같은 날 중복·요청 기간 밖·날짜 형식은 저장 전에 걸러 내고 기록, OHLC 관계 오류·큰 변동(이상치 후보)은 값은 그대로 두고
  quality 표시만('suspect'·'outlier'). WTI 음수처럼 실제 가능한 값은 지표 정의(negative_allowed)로 정상 처리.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .. import mdcatalog
from ..mdnas import DAILY_VALS, row_hash

OUTLIER_PCT = {"index": 25.0, "price": 40.0, "fx": 15.0}   # 하루 변동이 이보다 크면 이상치 후보(값은 그대로, 표시만)


def avail_daily(d: str, tz: str | None) -> int:
    z = ZoneInfo(tz or "UTC")
    x = date.fromisoformat(d) + timedelta(days=1)
    return int(datetime(x.year, x.month, x.day, tzinfo=z).timestamp())


def utc_day(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), ZoneInfo("UTC")).date().isoformat()


def response_sig(rows: list[dict[str, Any]]) -> str | None:
    if not rows:
        return None
    return hashlib.sha1(json.dumps([(r.get("date"), r.get("value"), r.get("realtime_start")) for r in rows], default=str).encode()).hexdigest()


def clean(rows: list[dict[str, Any]], a: str, b: str, *, vintage: bool = False) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """요청 구간 밖·날짜 없음·같은 키 중복을 걸러 낸다(마지막 값 유지는 어댑터와 같은 규칙). 개수는 기록용."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    c = {"outside": 0, "no_date": 0, "dup": 0}
    for r in rows:
        d = r.get("date")
        if not d:
            c["no_date"] += 1
            continue
        if not (a <= d <= b):
            c["outside"] += 1
            continue
        k = (d, str(r.get("realtime_start") or "") if vintage else "")
        if k in out:
            c["dup"] += 1
        out[k] = r
    return [out[k] for k in sorted(out)], c


def _ohlc_bad(r: dict[str, Any]) -> bool:
    o, h, l, c = r.get("open"), r.get("high"), r.get("low"), r.get("value")
    vs = [v for v in (o, c, l) if v is not None]
    if h is not None and vs and h + 1e-9 < max(vs):
        return True
    ws = [v for v in (o, c, h) if v is not None]
    return l is not None and bool(ws) and l - 1e-9 > min(ws)


def _vol_bad(r: dict[str, Any]) -> bool:
    v = r.get("volume")
    return v is not None and (v < 0 or abs(v - round(v)) > 1e-9)


def to_md(series_id: str, provider_id: str, rows: list[dict[str, Any]], *, fetched_at: int, today: date, prev_close: float | None = None,
          vintage: bool = False, unit: str | None = None) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """(대상 표, md 행, 품질 요약). rows 는 clean 을 거친 날짜순 표준 행."""
    s = mdcatalog.SERIES_BY_ID[series_id]
    sk = s.store_kind
    q = {"ohlc_bad": [], "vol_bad": [], "outlier": [], "missing_value": 0, "negative": 0}
    out: list[dict[str, Any]] = []
    if sk == "daily":
        prev = prev_close
        kind = s.instrument if s.instrument in OUTLIER_PCT else ("index" if s.category == "IDX" else "fx" if s.category == "FX" else "price")
        for r in rows:
            qual = "ok"
            if _ohlc_bad(r):
                qual = "suspect"
                q["ohlc_bad"].append(r["date"])
            if _vol_bad(r):
                qual = "suspect"
                q["vol_bad"].append(r["date"])
            c = r.get("value")
            if c is None:
                q["missing_value"] += 1
            elif c < 0:
                q["negative"] += 1
            if c is not None and prev not in (None, 0) and qual == "ok":
                pct = abs(c - prev) / abs(prev) * 100
                if pct > OUTLIER_PCT.get(kind, 40.0):
                    qual = "outlier"
                    q["outlier"].append(r["date"])
            if c is not None:
                prev = c
            out.append({"series_id": series_id, "provider_id": provider_id, "trade_date": r["date"], "adjust": "none", "o": r.get("open"),
                        "h": r.get("high"), "l": r.get("low"), "c": c, "volume": r.get("volume"), "source_basis": None, "quality": qual,
                        "is_final": 0 if r["date"] >= today.isoformat() else 1, "avail_at": avail_daily(r["date"], s.tz), "fetched_at": fetched_at})
        return "md_daily", out, q
    if sk == "observation":
        for r in rows:
            v = r.get("value")
            if v is None:
                q["missing_value"] += 1
            out.append({"series_id": series_id, "provider_id": provider_id, "obs_date": r["date"], "value": v, "unit": (unit or s.unit or "")[:64] or None,
                        "quality": "missing" if v is None else "ok", "avail_at": avail_daily(r["date"], s.tz), "fetched_at": fetched_at})
        return "md_observation", out, q
    # economic
    got = utc_day(fetched_at)
    for r in rows:
        v = r.get("value")
        if v is None:
            q["missing_value"] += 1
        if vintage and r.get("realtime_start"):
            rs = str(r["realtime_start"])[:10]
            re_ = str(r.get("realtime_end") or "")[:10]
            out.append({"series_id": series_id, "provider_id": provider_id, "period_start": r["date"], "realtime_start": rs,
                        "realtime_end": None if re_.startswith("9999") or not re_ else re_, "period_label": r.get("period"), "value": v,
                        "release_date": rs, "release_time_basis": "date_only", "source_vintage": "alfred", "fetched_at": fetched_at})
        else:
            out.append({"series_id": series_id, "provider_id": provider_id, "period_start": r["date"], "realtime_start": got, "period_label": r.get("period"),
                        "value": v, "release_time_basis": "unknown", "source_vintage": "snapshot", "fetched_at": fetched_at})
    return "md_economic", out, q


def expected_hash(table: str, r: dict[str, Any]) -> str:
    """NAS 에 저장된 row_hash 와 같은 계산(mdnas.upsert_* 와 같은 규칙) — 저장 결과 검증용."""
    if table == "md_daily":
        vals = [None if r.get(k) is None else float(r[k]) for k in DAILY_VALS]
        return row_hash([*vals, int(r.get("is_final", 1))])
    v = r.get("value")
    return row_hash([None if v is None else float(v)])


def key_of(table: str, r: dict[str, Any]) -> tuple[str, ...]:
    if table == "md_daily":
        return (str(r["trade_date"])[:10],)
    if table == "md_observation":
        return (str(r["obs_date"])[:10],)
    return (str(r["period_start"])[:10], str(r["realtime_start"])[:10])
