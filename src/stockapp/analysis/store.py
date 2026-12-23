"""특징값 저장·읽기.

- build(NAS 쓰기)는 CLI `stockapp md-analysis build --yes` 에서만 부른다. 웹은 load_bundle(읽기 전용)만 쓴다.
- 원본의 행 수·마지막 갱신 시각이 지난 계산 때와 같으면 건너뛰고, 다르면 바뀐 날짜가 영향을 주는 행만 다시 계산한다.
- 공급처가 여럿이면 공급처마다 따로 계산하고 섞지 않는다. 어느 공급처를 쓸지는 기준시점에서 하나 고른다(Bundle.pick).
"""

from __future__ import annotations

import json
import math
import time
from array import array
from bisect import bisect_right
from datetime import date, datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .. import mdcatalog, mdnas
from ..autocollect.markets import MARKETS, Calendar, calendar_rows_to_cache
from . import CALC_VER, asof, features
from .config import digest

KST = ZoneInfo("Asia/Seoul")
NAN = float("nan")
FCOLS = ["series_id", "provider_id", "calc_ver", "obs_date", *features.COLS, "built_at"]
SCOLS = ["series_id", "provider_id", "calc_ver", "kind", "src_rows", "src_updated_at", "first_date", "last_date", "n_rows", "build_no", "built_at"]
FLOATS = ("value", *features.VALS, *(f"z_{k}" for k in features.VALS), "vr20")


def analysis_series() -> list[str]:
    return [s.series_id for s in mdcatalog.SERIES if features.kind_of(s.series_id)]


def _src(sid: str) -> tuple[str, str]:
    return ("md_daily", "trade_date") if mdcatalog.SERIES_BY_ID[sid].store_kind == "daily" else ("md_observation", "obs_date")


def _d(x: Any) -> str:
    return str(mdnas._norm(x))[:10]


OBSERVED = "실거래 기록(달력 미반영)"


def load_calendar(q: Callable[..., list[tuple]]) -> Calendar:
    """거래일 달력. md_market_calendar 에 아직 없는 국내 거래일은 trading_days(실거래 기록)로 채워 본다(쓰지 않음, 공식 휴장 표시는 덮지 않음)."""
    ids = [m.id for m in MARKETS]
    rows = q(f"SELECT market_id, trade_date, is_open, close_local, early_close, verify_status FROM md_market_calendar WHERE market_id IN ({', '.join(['%s'] * len(ids))})",
             tuple(ids))
    data = calendar_rows_to_cache(rows)
    krx = data.setdefault("KRX", {})
    try:
        extra = q("SELECT date FROM trading_days")
    except Exception as e:  # noqa: BLE001 - 표가 없는 NAS(시험·새 환경)면 공식 달력만
        if mdnas.classify(e) not in ("sql", "schema"):
            raise
        extra = []
    for (d,) in extra:
        krx.setdefault(_d(d), {"o": 1, "c": None, "v": OBSERVED})
    return Calendar(data)


def sync_calendar(nas: Any, now: int) -> int:
    """trading_days 에만 있는 거래일을 달력 표에 이어 붙인다(이미 있는 행은 그대로). 오늘 이후로 미리 등록된 날은 아직 실제 거래일이 아니므로 뺀다."""
    if not {"trading_days", "md_market_calendar"} <= set(mdnas.list_tables(nas)):
        return 0
    return int(mdnas.seed_krx_calendar(nas, dry_run=False, now=now, before=datetime.fromtimestamp(now, KST).date().isoformat())["insert"])


# ====================================================================== 계산·적재(CLI)
def plan(nas: Any, series: list[str] | None = None) -> list[dict[str, Any]]:
    """지표·공급처별 원본 변경 여부(쓰기 없음)."""
    prev = {(r[0], r[1]): r for r in nas.query("SELECT series_id, provider_id, src_rows, src_updated_at, n_rows, build_no FROM md_feature_state WHERE calc_ver=%s",
                                              (CALC_VER,))}
    want = set(series or analysis_series())
    out = []
    for table, extra in (("md_daily", " WHERE adjust='none'"), ("md_observation", "")):
        for sid, pid, n, up in nas.query(f"SELECT series_id, provider_id, COUNT(*), MAX(updated_at) FROM {table}{extra} GROUP BY series_id, provider_id"):
            if sid not in want or features.kind_of(sid) is None or _src(sid)[0] != table:
                continue
            p = prev.get((sid, pid))
            act = "new" if p is None else "same" if (int(p[2]), int(p[3])) == (int(n), int(up)) else "full" if int(n) < int(p[2]) else "changed"
            out.append({"series_id": sid, "provider_id": pid, "action": act, "src_rows": int(n), "src_updated_at": int(up),
                        "since": int(p[3]) if p else None, "build_no": int(p[5]) if p else 0, "n_rows": int(p[4]) if p else 0})
    return sorted(out, key=lambda r: (r["series_id"], r["provider_id"]))


def build(nas: Any, *, margin_min: int, receipt_h: float = 12, series: list[str] | None = None, dry_run: bool = True, full: bool = False, now: int | None = None,
          say: Callable[[str], None] | None = None) -> dict[str, Any]:
    now = int(now or time.time())
    items = plan(nas, series)
    if dry_run:
        return {"dry_run": True, "items": items}
    mdnas.strict_session(nas)
    synced = sync_calendar(nas, now)
    cal = load_calendar(nas.query)
    done = {"new": 0, "changed": 0, "full": 0, "same": 0}
    written = 0
    for it in items:
        act = "full" if full and it["action"] != "new" else it["action"]
        done[act] += 1
        if act != "same":
            n = _build_one(nas, cal, it, act, margin_min, now, receipt_h)
            written += n
            if say:
                say(f"{it['series_id']}@{it['provider_id']}: {act} {n}행")
    return {"dry_run": False, "calc_ver": CALC_VER, "counts": done, "written": written, "items": len(items), "calendar_added": synced}


def _build_one(nas: Any, cal: Calendar, it: dict[str, Any], act: str, margin_min: int, now: int, receipt_h: float = 12) -> int:
    sid, pid = it["series_id"], it["provider_id"]
    kind = features.kind_of(sid) or "price"
    table, dcol = _src(sid)
    daily = table == "md_daily"
    adj = " AND adjust='none'" if daily else ""
    changed: list[str] = []
    start = "1900-01-01"
    if act == "changed":
        # 지난 계산과 같은 초에 저장된 행은 이미 반영됐을 수 있으므로 값·정정 횟수를 저장된 특징값과 비교해 거른다(한꺼번에 적재한 이력을 통째로 다시 계산하지 않게)
        cand = nas.query(f"SELECT {dcol}, updated_at, {'c' if daily else 'value'}, revision FROM {table} WHERE series_id=%s AND provider_id=%s{adj} "
                         f"AND updated_at >= %s ORDER BY {dcol}", (sid, pid, it["since"]))
        old = {_d(r[0]): (r[1], int(r[2])) for r in nas.query(
            "SELECT obs_date, value, src_revision FROM md_feature_daily WHERE series_id=%s AND provider_id=%s AND calc_ver=%s AND src_state <> 'removed'",
            (sid, pid, CALC_VER))} if any(int(r[1]) == it["since"] for r in cand) else {}

        def same(r: tuple) -> bool:
            o = old.get(_d(r[0]))
            return (int(r[1]) == it["since"] and o is not None and o[0] is not None and r[2] is not None and o[1] == int(r[3] or 0)
                    and math.isclose(float(o[0]), float(r[2]), rel_tol=1e-12))
        changed = [_d(r[0]) for r in cand if not same(r)]
        # 다시 계산할 첫 행이 필요로 하는 과거까지만 읽는다(표준화 250 + 변화 20 + 여유)
        r = nas.query(f"SELECT {dcol} FROM {table} WHERE series_id=%s AND provider_id=%s{adj} AND {dcol} < %s ORDER BY {dcol} DESC LIMIT 1 OFFSET 320",
                      (sid, pid, changed[0] if changed else "9999-12-31"))
        start = _d(r[0][0]) if r else start
    cols = "c, volume" if daily else "value, NULL"
    raw = nas.query(f"SELECT {dcol}, {cols}, quality, revision, fetched_at{', is_final' if daily else ', 1'} FROM {table} WHERE series_id=%s AND provider_id=%s{adj} AND {dcol} >= %s ORDER BY {dcol}",
                    (sid, pid, start))
    src = [(_d(r[0]), r[1], r[2], str(r[3] or ""), int(r[4] or 0), r[5]) for r in raw
           if features.usable(sid, r[1]) and str(r[3] or "") != "partial" and (r[6] is None or int(r[6])) and not asof.provisional(cal, sid, _d(r[0]), r[5])]
    dates = [r[0] for r in src]
    rng = features.dirty_ranges(dates, changed) if act == "changed" else [(0, len(dates))]
    rows: dict[str, dict[str, Any]] = {}
    vals = [float(r[1]) for r in src]
    vol = [None if r[2] is None else float(r[2]) for r in src] if daily else None
    for a, b in rng:
        for k, f in enumerate(features.compute(kind, dates, vals, vol, a, b), start=a):
            rows[f["obs_date"]] = {**f, "avail_at": asof.known_ts(cal, sid, pid, dates, k, margin_min, src[k][5], receipt_h), "src_revision": src[k][4],
                                   "src_state": "revised" if src[k][4] else ("ok" if src[k][3] in ("ok", "") else src[k][3][:16])}
    # 원본에서 빠지거나 못 쓰게 된 날: 지우지 않고 값 없음(removed)으로 표시 → 읽을 때 제외
    if act != "new":
        keep = set(dates)
        have = [_d(r[0]) for r in nas.query("SELECT obs_date FROM md_feature_daily WHERE series_id=%s AND provider_id=%s AND calc_ver=%s AND obs_date >= %s "
                                            "AND src_state <> 'removed'", (sid, pid, CALC_VER, start))]
        for d in have:
            if d not in keep:
                rows[d] = {c: None for c in features.COLS} | {"obs_date": d, "src_revision": 0, "src_state": "removed"}
    data = [tuple({**r, "series_id": sid, "provider_id": pid, "calc_ver": CALC_VER, "built_at": now}[c] for c in FCOLS) for _, r in sorted(rows.items())]
    if data:
        mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, "md_feature_daily", FCOLS, FCOLS[:4], FCOLS[4:]), data)
    n, a, b = nas.query("SELECT COUNT(*), MIN(obs_date), MAX(obs_date) FROM md_feature_daily WHERE series_id=%s AND provider_id=%s AND calc_ver=%s "
                        "AND src_state <> 'removed'", (sid, pid, CALC_VER))[0]
    st = (sid, pid, CALC_VER, kind, it["src_rows"], it["src_updated_at"], _d(a) if a else None, _d(b) if b else None, int(n), it["build_no"] + 1, now)
    mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, "md_feature_state", SCOLS, SCOLS[:3], SCOLS[3:]), [st])
    nas.commit()
    return len(data)


# ====================================================================== 읽기 묶음(메모리)
class Track:
    """한 지표·한 공급처의 특징값 열. 결측은 NaN(0 아님)."""

    __slots__ = ("series_id", "provider_id", "kind", "dates", "ords", "avail", "f", "revised", "suspect", "read_time")

    def __init__(self, sid: str, pid: str, kind: str) -> None:
        self.series_id, self.provider_id, self.kind = sid, pid, kind
        self.dates: list[str] = []
        self.ords: list[int] = []
        self.avail = array("q")
        self.f = {c: array("d") for c in FLOATS}
        self.revised: set[int] = set()
        self.suspect: set[int] = set()
        self.read_time = False                # True = 저장된 특징값이 아니라 보유 원본을 읽을 때 계산한 열(legacy)

    def add(self, d: str, avail: int, state: str, vals: list[Any]) -> None:
        i = len(self.dates)
        self.dates.append(d)
        self.ords.append(date.fromisoformat(d).toordinal())
        self.avail.append(max(int(avail), self.avail[-1] if self.avail else 0))   # 시각이 뒤로 가지 않게
        for c, x in zip(FLOATS, vals):
            self.f[c].append(NAN if x is None else float(x))
        if state == "revised":
            self.revised.add(i)
        elif state != "ok":
            self.suspect.add(i)

    def upto(self, ts: int) -> int:
        """ts 에 알 수 있던 마지막 관측의 위치(없으면 -1)."""
        return bisect_right(self.avail, ts) - 1

    def at(self, col: str, i: int) -> float | None:
        x = self.f[col][i]
        return None if math.isnan(x) else x


class Bundle:
    """분석에 쓰는 전 지표 특징값 + 국내 지수 시가·고가·저가. 자료 버전이 같으면 다시 읽지 않는다."""

    def __init__(self, version: str, cal: Calendar, loaded_at: int) -> None:
        self.version, self.cal, self.loaded_at = version, cal, loaded_at
        self.stored_version = version                    # 저장된 특징값만의 버전(다시 읽을지 판단용). version 은 보유 원본까지 포함
        self.tracks: dict[str, list[Track]] = {}
        self.ohlc: dict[tuple[str, str], dict[str, tuple[Any, Any, Any]]] = {}      # (지표, 공급처) → 날짜 → (시가, 고가, 저가)
        self.checked_at = loaded_at
        self.priority: dict[str, list[str]] = {}        # 지표 → 공급처 우선순위(config.source_priority). 없는 지표는 이력이 긴 쪽
        self.min_history = 0
        self.legacy: list[dict[str, Any]] = []          # 기존 보유 자료를 붙인 결과(진단용)
        self.signature: str | None = None

    def add(self, t: Track) -> None:
        self.tracks.setdefault(t.series_id, []).append(t)

    def pick(self, sid: str, as_of: int, stale_days: int) -> tuple[Track | None, int, str | None]:
        """기준시각에 쓸 공급처 하나. 공급처를 이어 붙이지 않는다.
        우선순위가 정해진 지표(국내 지수): 최근 자료가 있고 이력이 min_history 이상인 것 중 앞선 공급처(공식 일봉 → 공급처 일봉 → 분봉 집계).
        이력이 충분한 것이 없거나 우선순위가 없으면 이력이 가장 긴 것(같으면 이름순)."""
        ts = self.tracks.get(sid) or []
        if not ts:
            return None, -1, "저장된 자료 없음"
        day = datetime.fromtimestamp(as_of, KST).date().toordinal()
        c = [(t, i) for t in ts if (i := t.upto(as_of)) >= 0]
        if not c:
            return None, -1, "기준시각에 알 수 있던 자료 없음"
        fresh = [(t, i) for t, i in c if day - t.ords[i] <= stale_days]
        if not fresh:
            return None, -1, f"최근 자료 없음(마지막 {max(t.dates[i] for t, i in c)})"
        rank = self.priority.get(sid)
        if rank and (deep := [(t, i) for t, i in fresh if i + 1 >= self.min_history and t.provider_id in rank]):
            t, i = min(deep, key=lambda x: rank.index(x[0].provider_id))
        else:
            t, i = min(fresh, key=lambda x: (x[0].dates[0], x[0].provider_id))
        return t, i, None

    def newer(self, sid: str, as_of: int, obs: str) -> tuple[Track, int] | None:
        """고른 공급처보다 더 최근 관측이 있는 다른 공급처(가장 최근, 같으면 우선순위 순). 이어 붙이지 않고 따로 보여 줄 때만 쓴다."""
        rank = self.priority.get(sid) or []
        c = [(t, i) for t in self.tracks.get(sid) or [] if (i := t.upto(as_of)) >= 0 and t.dates[i] > obs]
        return max(c, key=lambda x: (x[0].dates[x[1]], -(rank.index(x[0].provider_id) if x[0].provider_id in rank else 99))) if c else None

    def overlay(self, tracks: list[Track], ohlc: dict[tuple[str, str], dict[str, tuple]], info: list[dict[str, Any]]) -> None:
        """보유 원본으로 계산한 열을 붙인다. 같은 공급처의 저장된 특징값이 있으면 더 최근이고 이력도 덮는 경우에만 바꾼다."""
        self.legacy = info
        used = []
        for t in tracks:
            key = (t.series_id, t.provider_id)
            old = next((x for x in self.tracks.get(t.series_id, []) if x.provider_id == t.provider_id), None)
            if old is not None:
                if t.dates[-1] <= old.dates[-1] or t.dates[0] > old.dates[0]:
                    continue
                self.tracks[t.series_id].remove(old)
            self.add(t)
            if key in ohlc:
                self.ohlc[key] = ohlc[key]
            used.append([*key, len(t.dates), t.dates[0], t.dates[-1], round(sum(t.f["value"]), 6)])
        if used:
            self.version = digest([self.stored_version, used])


def data_version(q: Callable[..., list[tuple]]) -> tuple[str, list[tuple]]:
    st = q("SELECT series_id, provider_id, kind, n_rows, build_no, built_at FROM md_feature_state WHERE calc_ver=%s ORDER BY series_id, provider_id", (CALC_VER,))
    return digest([CALC_VER, [[str(x) for x in r] for r in st]]), st


KR_INDEX = ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ", "IDX.KR.KOSPI200", "IDX.KR.KOSDAQ150")


def load_bundle(q: Callable[..., list[tuple]], now: int) -> Bundle:
    """특징값 전체를 지표 묶음 단위로 읽는다(읽기 전용)."""
    for _ in range(2):
        ver, st = data_version(q)
        b = Bundle(ver, load_calendar(q), now)
        tr = {(r[0], r[1]): Track(r[0], r[1], r[2]) for r in st if int(r[3]) and features.kind_of(r[0])}
        ids = sorted({k[0] for k in tr})
        for n in range(0, len(ids), 6):
            part = ids[n:n + 6]
            for r in q(f"SELECT series_id, provider_id, obs_date, avail_at, src_state, {', '.join(FLOATS)} FROM md_feature_daily "
                       f"WHERE series_id IN ({', '.join(['%s'] * len(part))}) AND calc_ver=%s AND src_state <> 'removed' ORDER BY series_id, provider_id, obs_date",
                       (*part, CALC_VER)):
                t = tr.get((r[0], r[1]))
                if t is not None:
                    t.add(_d(r[2]), r[3], r[4], list(r[5:]))
        for t in tr.values():
            if t.dates:
                b.add(t)
        for sid in KR_INDEX:
            for t in b.tracks.get(sid, []):
                b.ohlc[(sid, t.provider_id)] = {_d(r[0]): (r[1], r[2], r[3]) for r in q(
                    "SELECT trade_date, o, h, l FROM md_daily WHERE series_id=%s AND provider_id=%s AND adjust='none' ORDER BY trade_date", (sid, t.provider_id))}
        if data_version(q)[0] == ver:       # 읽는 사이 다시 계산됐으면 한 번 더
            return b
    return b


# ====================================================================== 결과 캐시(OVH 운영 DB an_result)
class ResultCache:
    def __init__(self, db: Any, keep: int = 60) -> None:
        self.db, self.keep = db, keep

    @staticmethod
    def _row(r: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if r is None else {**json.loads(r["payload_json"]), "cache": {"key": r["cache_key"], "created_at": int(r["created_at"]),
                                                                              "params": json.loads(r["params_json"])}}

    def get(self, key: str) -> dict[str, Any] | None:
        return self._row(self.db.one("SELECT * FROM an_result WHERE cache_key=?", (key,)))

    def latest(self, kind: str) -> dict[str, Any] | None:
        return self._row(self.db.one("SELECT * FROM an_result WHERE kind=? ORDER BY created_at DESC, cache_key LIMIT 1", (kind,)))

    def put(self, key: str, kind: str, as_of: int, phase: str, params: dict[str, Any], payload: dict[str, Any], now: int) -> None:
        cols = ["cache_key", "kind", "as_of", "phase", "created_at", "params_json", "payload_json"]
        self.db.upsert("an_result", cols, ["cache_key"], [(key, kind, int(as_of), phase, int(now), json.dumps(params, ensure_ascii=False),
                                                           json.dumps(payload, ensure_ascii=False))])
        self.db.execute("DELETE FROM an_result WHERE kind=? AND cache_key NOT IN (SELECT cache_key FROM an_result WHERE kind=? "
                        "ORDER BY created_at DESC, cache_key LIMIT ?)", (kind, kind, self.keep))
