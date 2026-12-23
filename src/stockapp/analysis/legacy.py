"""기존 보유 자료(토스 지수 1분봉·키움 지수 1분봉·yahoo.db)를 분석용 일별 값으로 읽는다(STOCK-FIX-02, D-141).

- 원본을 복사해 다시 저장하지 않는다. 읽을 때 거래일별로 집계하고 특징값은 메모리에서만 계산한다(외부 호출·NAS 쓰기 없음).
- 공식 일봉과 섞지 않는다: 공급처마다 별도 열(Track)이고 산출 방식(METHOD)을 결과에 남긴다.
- 장 마감 시각의 봉이 없는 날(장중에 끊긴 날)은 종가를 확정하지 않는다 → 계산에서 뺀다.
- 개별 종목 일봉(toss_bars_1d)을 더해 지수로 만들지 않는다.
"""

from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .. import mdnas
from ..autocollect.markets import Calendar
from . import asof, features
from .config import digest

log = logging.getLogger("stockapp.analysis")
KST = ZoneInfo("Asia/Seoul")
AGG_VER = "v1"
TOSS = {"KOSPI": "IDX.KR.KOSPI", "KOSDAQ": "IDX.KR.KOSDAQ"}      # toss_index_1m.code → 표준 지표(지표 사전의 저장 코드와 같음)
KIWOOM_CODE, KIWOOM_SERIES = "001", "IDX.KR.KOSPI"               # 수집기 설정(live_index_code)이 001 일 때만 코스피
OPEN_M, CLOSE_M, LATE_OPEN_M, LATE_CLOSE_M = 540, 930, 600, 990  # 자정부터 분. 정규장 09:00~15:30, 늦게 여는 날(수능) 10:00~16:30
FULL, USABLE = 0.95, 0.80                                         # 봉 충족률: 확정 일별 값 / 종가만 사용
CHUNK = 120                                                       # 한 번에 읽는 달력일(NAS 제한시간 안)
TAIL = 14
CROSS_PCT = 1.0                                                   # 키움·토스 같은 날 종가가 이만큼(%) 넘게 다르면 키움을 쓰지 않음
METHOD = {"official": "공식 일봉", "provider": "공급처 일봉", "minute": "분봉 집계", "stored": "저장된 일별 값"}
STATE_KO = {"final": "확정(장 마감 봉까지 있음)", "gaps": "종가만 사용(중간 봉 부족)", "partial": "일부만 있음(일별 확정 값 아님)"}

Q = Callable[..., list[tuple]]


def method_of(series_id: str, provider_id: str) -> str:
    """이 공급처 값의 산출 방식. 국내 지수에서 토스·키움은 분봉뿐이라 저장된 행도 분봉 집계다."""
    if series_id.startswith("IDX.KR.") and provider_id in ("toss", "kiwoom"):
        return "minute"
    return "official" if provider_id in ("datago", "ecos", "fred") else "provider"


def _hm(t: str | None) -> int | None:
    return None if not t else int(t[:2]) * 60 + int(t[3:5])


def day_value(d: str, bars: dict[str, Any], *, close_m: int | None = None) -> dict[str, Any]:
    """하루 집계 → 일별 값 후보. bars: n, a(첫 봉 끝 분), z(마지막 봉 끝 분), o, h, l, c. 시각은 자정부터 분(봉이 끝나는 시각)."""
    late = close_m == LATE_CLOSE_M or (close_m in (None, CLOSE_M) and bars["z"] == LATE_CLOSE_M and bars["a"] > LATE_OPEN_M)
    open_m, end = (LATE_OPEN_M, LATE_CLOSE_M) if late else (OPEN_M, close_m or CLOSE_M)
    expect = end - open_m
    cov = min(1.0, bars["n"] / expect)
    st = "partial" if bars["z"] < end or cov < USABLE else "final" if cov >= FULL else "gaps"
    out = {"date": d, "n": int(bars["n"]), "expect": expect, "coverage": round(cov * 100, 1), "first_bar": f"{(bars['a'] - 1) // 60:02d}:{(bars['a'] - 1) % 60:02d}",
           "last_bar": f"{bars['z'] // 60:02d}:{bars['z'] % 60:02d}", "state": st, "c": float(bars["c"]), "close_m": end}
    full = st == "final"
    return {**out, "o": float(bars["o"]) if full and bars["a"] <= open_m + 1 and bars.get("o") else None,
            "h": float(bars["h"]) if full and bars.get("h") else None, "l": float(bars["l"]) if full and bars.get("l") else None}


def basis_text(v: dict[str, Any]) -> str:
    return f"minute_agg:{AGG_VER} n={v['n']}/{v['expect']} {v['first_bar']}-{v['last_bar']}"


# ====================================================================== 토스 지수 1분봉(NAS)
def toss_range(q: Q) -> tuple[str, str] | None:
    r = q("SELECT MIN(date), MAX(date) FROM toss_index_1m")
    return None if not r or r[0][0] is None else (str(mdnas._norm(r[0][0]))[:10], str(mdnas._norm(r[0][1]))[:10])


def _toss_part(q: Q, a: str, b: str, hi: int) -> dict[tuple[str, str], dict[str, Any]]:
    """[a, b] 의 (날짜, 코드)별 집계. 값이 없거나 0 이하인 봉은 세지 않는다. hi = 볼 마지막 분."""
    w = "date BETWEEN %s AND %s AND t BETWEEN %s AND %s AND c > 0"
    p = (a, b, OPEN_M + 1, hi)
    agg = q(f"SELECT date, code, COUNT(*), MIN(t), MAX(t), MAX(h), MIN(l) FROM toss_index_1m WHERE {w} GROUP BY date, code", p)
    out = {(str(mdnas._norm(r[0]))[:10], str(r[1])): {"n": int(r[2]), "a": int(r[3]), "z": int(r[4]), "h": r[5], "l": r[6], "o": None, "c": None} for r in agg}
    for d, code, t, o, c in q("SELECT i.date, i.code, i.t, i.o, i.c FROM toss_index_1m i JOIN (SELECT date, code, MIN(t) AS a, MAX(t) AS z FROM toss_index_1m "
                              f"WHERE {w} GROUP BY date, code) x ON x.date=i.date AND x.code=i.code WHERE i.date BETWEEN %s AND %s AND (i.t=x.a OR i.t=x.z)", (*p, a, b)):
        x = out.get((str(mdnas._norm(d))[:10], str(code)))
        if x is not None:
            if int(t) == x["a"]:
                x["o"] = o
            if int(t) == x["z"]:
                x["c"] = c
    return out


def toss_days(q: Q, cal: Calendar, a: str, b: str) -> dict[str, dict[str, dict[str, Any]]]:
    """{지표: {날짜: 일별 값 후보}}."""
    out: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in TOSS.values()}
    x, end = date.fromisoformat(a), date.fromisoformat(b)
    while x <= end:
        y = min(end, x + timedelta(days=CHUNK - 1))
        part = _toss_part(q, x.isoformat(), y.isoformat(), CLOSE_M)
        # 15:30 뒤 봉: 늦게 여는 날이면 16:30 까지, 아니면 정규장 밖이라 쓰지 않는다
        more = {str(mdnas._norm(r[0]))[:10] for r in q("SELECT DISTINCT date FROM toss_index_1m WHERE date BETWEEN %s AND %s AND t BETWEEN %s AND %s", (x.isoformat(), y.isoformat(), CLOSE_M + 1, LATE_CLOSE_M))}
        for (d, code), v in sorted(part.items()):
            sid = TOSS.get(code)
            if sid is None:
                continue
            cm = _hm((cal.row("KRX", date.fromisoformat(d)) or {}).get("c"))
            if d in more and (cm == LATE_CLOSE_M or v["a"] > LATE_OPEN_M):
                w = _toss_part(q, d, d, LATE_CLOSE_M).get((d, code))
                if w is not None and w["z"] == LATE_CLOSE_M:
                    v = w
            if v["c"] is not None:
                out[sid][d] = day_value(d, v, close_m=cm)
        x = y + timedelta(days=1)
    return out


# ====================================================================== 키움 지수 1분봉(NAS index_1m + 운영 DB index_1m)
def _kiwoom_rows(rows: list[tuple]) -> dict[str, dict[str, Any]]:
    days: dict[str, list[tuple[int, float, int]]] = {}
    for d, m, val, av in rows:
        if val is not None and float(val) > 0 and 0 <= int(m) < LATE_CLOSE_M - OPEN_M:
            days.setdefault(str(mdnas._norm(d))[:10], []).append((int(m) + OPEN_M + 1, float(val), int(av)))
    out = {}
    for d, xs in days.items():
        xs.sort()
        # 분 안의 고가·저가는 없으므로 시가·고가·저가는 만들지 않는다(1분 값만으로 고가를 단정하지 않음)
        out[d] = {"n": len(xs), "a": xs[0][0], "z": xs[-1][0], "o": None, "h": None, "l": None, "c": xs[-1][1], "avail": xs[-1][2], "xs": xs}
    return out


def kiwoom_days(q: Q | None, local: Callable[[str, tuple], list[tuple]] | None, cal: Calendar, a: str, b: str) -> dict[str, dict[str, Any]]:
    got: dict[str, dict[str, Any]] = {}
    for read, mark in ((q, "%s"), (local, "?")):
        if read is None:
            continue
        for d, v in _kiwoom_rows(read(f"SELECT date, m, value, avail FROM index_1m WHERE date BETWEEN {mark} AND {mark}", (a, b))).items():
            if d not in got or v["n"] > got[d]["n"]:
                got[d] = v
    out = {}
    for d, v in sorted(got.items()):
        cm = _hm((cal.row("KRX", date.fromisoformat(d)) or {}).get("c"))
        if cm != LATE_CLOSE_M and v["a"] <= LATE_OPEN_M:
            xs = [x for x in v["xs"] if x[0] <= CLOSE_M]
            if not xs:
                continue
            v = {**v, "n": len(xs), "z": xs[-1][0], "c": xs[-1][1], "avail": xs[-1][2]}
        out[d] = {**day_value(d, v, close_m=cm), "fetched_at": v["avail"]}
    return out


def ended(cal: Calendar, d: str, now: int) -> bool:
    """그날 정규장이 끝났는지(끝나기 전 분봉은 일별 값이 아님)."""
    return asof.close_ts(cal, KIWOOM_SERIES, d) <= now


# ====================================================================== 분석에 붙이기
class LegacySource:
    """AnalysisService 가 특징값 묶음에 덧붙이는 열. 이용 정책(내부 통계 계산)이 막힌 공급처는 읽지 않는다."""

    def __init__(self, *, db: Any, yahoo_path: str | None, allowed: Callable[[str, str], bool], kiwoom_code: str = KIWOOM_CODE) -> None:
        self.db, self.yahoo_path, self.allowed, self.kiwoom_code = db, yahoo_path, allowed, str(kiwoom_code)

    def _local(self, sql: str, p: tuple = ()) -> list[tuple]:
        return [tuple(r) for r in self.db.rows(sql, p)]

    def _on(self, sid: str, pid: str) -> bool:
        try:
            return bool(self.allowed(sid, pid))
        except (KeyError, ValueError):
            return False

    # ---- 바뀌었는지(가벼운 조회)
    def signature(self, q: Q, now: int) -> str:
        """시작·끝 날짜와 최근 날짜의 봉 수. 가운데가 나중에 채워지는 경우를 위해 하루 한 번은 새로 읽는다."""
        day = datetime.fromtimestamp(now, KST).date()
        tail = (day - timedelta(days=TAIL)).isoformat()
        sig: list[Any] = [AGG_VER, day.isoformat()]
        for name, fn in (("toss", lambda: [toss_range(q), q("SELECT date, code, COUNT(*) FROM toss_index_1m WHERE date >= %s GROUP BY date, code", (tail,))]),
                         ("kiwoom", lambda: self._local("SELECT date, COUNT(*) FROM index_1m WHERE date < ? OR ? >= ? GROUP BY date",
                                                        (day.isoformat(), datetime.fromtimestamp(now, KST).strftime("%H:%M"), "15:35"))),
                         ("yahoo", self._yahoo_sig)):
            try:
                sig.append(sorted(map(str, fn() or [])))
            except Exception as e:  # noqa: BLE001 - 표·파일이 없는 환경(아래 load 가 이유를 남긴다)
                if isinstance(e, mdnas.NasUnavailable) and e.kind != "timeout":
                    raise
                sig.append(f"{name}:{type(e).__name__}")
        return digest(sig)

    def _yahoo_sig(self) -> list[Any]:
        from ..backfill.yahoo_migrate import YahooRO

        if not self.yahoo_path or not os.path.exists(self.yahoo_path):
            return []
        ro = YahooRO(self.yahoo_path)
        try:
            return [(r["symbol"], r["n"], r["b"], r["f"]) for r in ro.q("SELECT symbol, COUNT(*) AS n, MAX(trade_date) AS b, MAX(fetched_at) AS f FROM yahoo_daily GROUP BY symbol")]
        finally:
            ro.close()

    # ---- 읽기
    def load(self, q: Q, cal: Calendar, now: int, *, margin_min: int, receipt_h: float) -> tuple[list[Any], dict[tuple[str, str], dict[str, tuple]], list[dict[str, Any]]]:
        """(Track 목록, 국내 지수 시가·고가·저가, 공급처별 요약). 한 공급처를 못 읽어도 나머지는 쓴다(이유는 요약과 기록에 남김)."""
        tracks: list[Any] = []
        ohlc: dict[tuple[str, str], dict[str, tuple]] = {}
        info: list[dict[str, Any]] = []

        def part(pid: str, sids: list[str], fn: Callable[[], dict[str, dict[str, dict[str, Any]]]]) -> dict[str, dict[str, dict[str, Any]]]:
            on = [s for s in sids if self._on(s, pid)]
            info.extend({"series_id": s, "provider_id": pid, "ok": False, "reason": "이용 정책에서 내부 통계 계산이 막혀 있음"} for s in sids if s not in on)
            if not on:
                return {}
            try:
                return {s: v for s, v in fn().items() if s in on}
            except mdnas.NasUnavailable as e:
                if e.kind != "timeout":
                    raise
                why = "NAS 조회 제한시간 초과"
            except Exception as e:  # noqa: BLE001 - 표가 없거나(sql·schema) 파일을 못 읽는 경우만 '없음'으로 본다
                kind = mdnas.classify(e)
                if kind not in ("sql", "schema") and not isinstance(e, OSError):
                    raise
                why = f"읽지 못함({mdnas.ERROR_KIND_KO.get(kind, kind)})"
                log.warning("기존 자료 %s 읽기 실패: %s", pid, type(e).__name__)
            info.extend({"series_id": s, "provider_id": pid, "ok": False, "reason": why} for s in on)
            return {}

        def toss() -> dict[str, dict[str, dict[str, Any]]]:
            r = toss_range(q)
            return {} if r is None else toss_days(q, cal, *r)

        def kiwoom() -> dict[str, dict[str, dict[str, Any]]]:
            try:
                return {KIWOOM_SERIES: kiwoom_days(q, self._local, cal, "1990-01-01", "2999-12-31")}
            except Exception as e:  # noqa: BLE001 - NAS 에 index_1m 이 없으면 운영 DB 것만
                if isinstance(e, mdnas.NasUnavailable) or mdnas.classify(e) not in ("sql", "schema"):
                    raise
                return {KIWOOM_SERIES: kiwoom_days(None, self._local, cal, "1990-01-01", "2999-12-31")}
        tdays = part("toss", list(TOSS.values()), toss)
        for sid, days in tdays.items():
            self._add(tracks, ohlc, info, cal, sid, "toss", days, now, margin_min, receipt_h)
        if self.kiwoom_code == KIWOOM_CODE:
            for sid, days in part("kiwoom", [KIWOOM_SERIES], kiwoom).items():
                t = tdays.get(sid) or {}
                off = [d for d, v in days.items() if d in t and v["state"] != "partial" and t[d]["state"] != "partial" and abs(v["c"] / t[d]["c"] - 1) * 100 > CROSS_PCT]
                if off:
                    info.append({"series_id": sid, "provider_id": "kiwoom", "ok": False, "reason": f"토스 분봉과 같은 날 값이 {CROSS_PCT:g}% 넘게 달라 쓰지 않음({off[-1]} 등 {len(off)}일)"})
                    continue
                self._add(tracks, ohlc, info, cal, sid, "kiwoom", days, now, margin_min, receipt_h)
        else:
            info.append({"series_id": KIWOOM_SERIES, "provider_id": "kiwoom", "ok": False, "reason": f"수집기 지수 코드가 {self.kiwoom_code} 라 코스피로 연결하지 않음"})
        self._yahoo(tracks, info, cal, now, margin_min, receipt_h, part)
        return tracks, ohlc, info

    def _add(self, tracks: list[Any], ohlc: dict[Any, Any], info: list[dict[str, Any]], cal: Calendar, sid: str, pid: str, days: dict[str, dict[str, Any]], now: int, margin_min: int,
             receipt_h: float) -> None:
        use = [v for d, v in sorted(days.items()) if v["state"] != "partial" and ended(cal, d, now)]
        bad = [d for d, v in sorted(days.items()) if v["state"] == "partial"]
        info.append({"series_id": sid, "provider_id": pid, "ok": bool(use), "method": "minute", "days": len(use), "gaps": sum(v["state"] == "gaps" for v in use), "partial": len(bad),
                     "partial_last": bad[-3:], "first": use[0]["date"] if use else None, "last": use[-1]["date"] if use else None,
                     **({} if use else {"reason": "장 마감까지 채워진 날이 없음" if days else "저장된 분봉 없음"})})
        if use:
            tracks.append(make_track(cal, sid, pid, [(v["date"], v["c"], None, v.get("fetched_at"), "ok" if v["state"] == "final" else "gaps") for v in use], margin_min, receipt_h))
            ohlc[(sid, pid)] = {v["date"]: (v["o"], v["h"], v["l"]) for v in use}

    def _yahoo(self, tracks: list[Any], info: list[dict[str, Any]], cal: Calendar, now: int, margin_min: int, receipt_h: float, part: Callable[..., Any]) -> None:
        from ..backfill.yahoo_migrate import YahooRO, _valid_day, symbol_map

        syms = {sid: sym for sym, sid in symbol_map().items()}

        def read() -> dict[str, dict[str, dict[str, Any]]]:
            if not self.yahoo_path or not os.path.exists(self.yahoo_path):
                return {}
            ro = YahooRO(self.yahoo_path)
            try:
                return {sid: {r["trade_date"]: r for r in ro.q("SELECT trade_date, close, volume, fetched_at FROM yahoo_daily WHERE symbol=? ORDER BY trade_date", (sym,)) if _valid_day(r["trade_date"])}
                        for sid, sym in syms.items()}
            finally:
                ro.close()
        got = part("yahoo", list(syms), read)
        for sid, days in got.items():
            rows = [(d, float(r["close"]), r["volume"], r["fetched_at"], "ok") for d, r in days.items()
                    if features.usable(sid, r["close"]) and not asof.provisional(cal, sid, d, r["fetched_at"]) and asof.close_ts(cal, sid, d) <= now]
            info.append({"series_id": sid, "provider_id": "yahoo", "ok": bool(rows), "method": "provider", "days": len(rows), "first": rows[0][0] if rows else None,
                         "last": rows[-1][0] if rows else None, **({} if rows else {"reason": "yahoo.db 에 이 지표 자료 없음"})})
            if rows:
                tracks.append(make_track(cal, sid, "yahoo", rows, margin_min, receipt_h))


def make_track(cal: Calendar, sid: str, pid: str, rows: list[tuple[str, float, Any, Any, str]], margin_min: int, receipt_h: float) -> Any:
    """(날짜, 값, 거래량, 수신 시각, 상태) → 특징값 열. 저장된 특징값과 같은 계산식(features.compute)을 쓴다."""
    from . import store

    dates, vals = [r[0] for r in rows], [r[1] for r in rows]
    vol = [None if r[2] is None else float(r[2]) for r in rows]
    t = store.Track(sid, pid, features.kind_of(sid) or "price")
    t.read_time = True
    for i, f in enumerate(features.compute(t.kind, dates, vals, vol if any(v is not None for v in vol) else None)):
        t.add(dates[i], asof.known_ts(cal, sid, pid, dates, i, margin_min, rows[i][3], receipt_h), rows[i][4], [f.get(c) for c in store.FLOATS])
    return t
