"""기준시점 시장 요약(STOCK-10): 지표별 변화·특이성, 상대 움직임·동행성, 상태 축 12개, 사실 문장.

여기 나오는 문장은 계산값을 옮긴 것이다. 원인·전망을 만들지 않는다. 임계값은 초기 분석 가정(config.state_z 등)이다.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .. import mdcatalog
from ..autocollect.markets import local_day
from . import asof, calc, legacy
from .store import Bundle, Track

KST = ZoneInfo("Asia/Seoul")
PHASE_KO = {"pre": "장전", "intraday": "장중", "post": "장후"}
UNIT = {"price": "%", "rate": "bp", "flow": "원값(단위 미확인)"}
GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("kr", "국내 시장", ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ", "IDX.KR.KOSPI200")),
    ("us", "미국 시장", ("IDX.US.DJI", "IDX.US.SPX", "IDX.US.COMP", "IDX.US.NDX", "IDX.US.SOX", "IDX.US.VIX")),
    ("world", "해외 시장", ("IDX.JP.N225", "IDX.CN.SHCOMP", "IDX.HK.HSI", "IDX.TW.TAIEX", "IDX.DE.DAX", "IDX.GB.FTSE")),
    ("cmd", "원자재", ("CMD.WTI", "CMD.BRENT", "CMD.NATGAS", "CMD.GOLD", "CMD.SILVER", "CMD.COPPER", "CMD.CORN", "CMD.SOYBEAN", "CMD.WHEAT")),
    ("fx", "환율", ("FX.USDKRW", "FX.USDKRW.BOK_BASE", "FX.USDJPY", "FX.USDCNY", "FX.DXY", "FX.USD_BROAD")),
    ("rate", "금리", ("RATE.US.UST2Y", "RATE.US.UST10Y", "RATE.US.UST30Y", "RATE.US.T10Y2Y", "RATE.US.EFFR", "RATE.KR.KTB3Y", "RATE.KR.KTB10Y",
                    "RATE.KR.BASE")),
    ("flow", "국내 수급", ("FLOW.KR.KOSPI.FOREIGN_NET", "FLOW.KR.KOSPI.INSTITUTION_NET", "FLOW.KR.KOSPI.INDIVIDUAL_NET", "FLOW.KR.KOSPI.PENSION_NET")),
)
ECO: tuple[tuple[str, str], ...] = (       # (지표, index=변화율 계산 | percent=이미 비율이라 %p 차이만)
    ("ECO.KR.CPI", "index"), ("ECO.KR.PPI", "index"), ("ECO.KR.EXPORT", "index"), ("ECO.KR.IMPORT", "index"), ("ECO.KR.M2_AVG", "index"),
    ("ECO.US.CPI", "index"), ("ECO.US.CORE_PCEPI", "index"), ("ECO.US.UNRATE", "percent"), ("ECO.US.PAYEMS", "index"), ("ECO.US.GDPC1", "index"),
    ("ECO.US.M2", "index"), ("ECO.US.ICSA", "index"),
)
NOT_AVAILABLE = [
    {"what": "국내 거래대금", "reason": "지수 일별 저장 자료에 거래대금 열이 없음(거래량만 있음) — 거래대금 대비 순매수 비율도 계산하지 않음"},
    {"what": "주요 업종지수", "reason": "공급처 업종코드 확인 전이라 저장된 업종지수 없음"},
]
LIM_FUT = "연속 근월물 선물이라 월물이 바뀌는 날 가격이 튈 수 있음"
LIM_CROSS = "한국은 그날, 상대 시장은 그 전에 끝난 마지막 거래일 값으로 맞춤"


def name(sid: str) -> str:
    s = mdcatalog.SERIES_BY_ID.get(sid)
    return s.name_ko if s else sid


# ====================================================================== 기준 시각
def resolve_time(cfg: dict[str, Any], now: int, *, phase: str | None = None, day: str | None = None, t: str | None = None) -> dict[str, Any]:
    """(장전·장중·장후, 날짜, 시각) → 기준 시각. 미래는 거절. 시각을 직접 주면 구분은 시각으로 정한다(서버 날짜를 임의로 쓰지 않음)."""
    if phase not in (None, "", "auto", *PHASE_KO):
        raise ValueError("구분은 auto·pre·intraday·post")
    today = local_day(now, "Asia/Seoul")
    try:
        d = date.fromisoformat(day) if day else today
        if t:
            hh, mm = map(int, t.split(":")[:2])
        elif phase in PHASE_KO:
            hh, mm = map(int, cfg["phase_time"][phase].split(":"))
        elif d == today:
            n = datetime.fromtimestamp(now, KST)
            hh, mm = n.hour, n.minute
        else:
            hh, mm = map(int, cfg["phase_time"]["post"].split(":"))
        ts = int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=KST).timestamp())
    except ValueError:
        raise ValueError("날짜는 YYYY-MM-DD, 시각은 HH:MM") from None
    note = None
    if ts > now:
        if d != today or t:
            raise ValueError("기준 시각이 현재보다 뒤입니다. 아직 오지 않은 시점은 분석할 수 없습니다.")
        ts, note = now - now % 60, "고른 시각이 아직 오지 않아 지금 시각을 기준으로 계산"
    local = datetime.fromtimestamp(ts, KST)
    m = local.hour * 60 + local.minute
    ph = "pre" if m < 540 else "intraday" if m < 930 else "post"
    return {"as_of": ts, "as_of_kst": local.strftime("%Y-%m-%d %H:%M"), "date": local.date().isoformat(), "time": local.strftime("%H:%M"), "phase": ph,
            "phase_ko": PHASE_KO[ph], "past": now - ts > 86400, "note": note}


def stale_limit(cfg: dict[str, Any], sid: str) -> int:
    return int(cfg["stale_days_by_series"].get(sid, cfg["stale_days"]))


class View:
    """기준시각에서 본 자료 묶음. 같은 지표는 한 번만 고른다."""

    def __init__(self, b: Bundle, as_of: int, cfg: dict[str, Any]) -> None:
        self.b, self.as_of, self.cfg = b, as_of, cfg
        self._c: dict[str, tuple[Track | None, int, str | None]] = {}

    def get(self, sid: str) -> tuple[Track | None, int, str | None]:
        if sid not in self._c:
            self._c[sid] = self.b.pick(sid, self.as_of, stale_limit(self.cfg, sid))
        return self._c[sid]

    def val(self, sid: str, col: str) -> float | None:
        t, i, _ = self.get(sid)
        return None if t is None else t.at(col, i)


# ====================================================================== 지표별 상세
def indicator(v: View, sid: str) -> dict[str, Any]:
    t, i, why = v.get(sid)
    base = {"series_id": sid, "name": name(sid)}
    if t is None:
        return {**base, "ok": False, "reason": why}
    s = mdcatalog.SERIES_BY_ID[sid]
    val = t.f["value"]
    ch, reasons = {}, {}
    for n in v.cfg["windows"]:
        x, r = calc.change(t.kind, val, t.ords, i, int(n))
        ch[str(n)] = x
        if r:
            reasons[str(n)] = r
    out: dict[str, Any] = {**base, "ok": True, "kind": t.kind, "unit": s.unit, "change_unit": UNIT[t.kind], "provider_id": t.provider_id, "obs_date": t.dates[i],
                           "value": val[i], "prev": val[i - 1] if i else None, "changes": ch, "reasons": reasons, "streak": calc.streak(t.kind, val, i),
                           "known_at_kst": datetime.fromtimestamp(t.avail[i], KST).strftime("%Y-%m-%d %H:%M"), "source_revised": i in t.revised,
                           "known_basis": (kb := asof.basis(v.b.cal, sid, t.dates[i], t.avail[i], int(v.cfg["market_margin_min"]))), "known_estimated": kb != "received",
                           "suspect": i in t.suspect, "method": (m := legacy.method_of(sid, t.provider_id)), "method_ko": legacy.METHOD[m], "read_time": t.read_time,
                           "fresh": (fr := asof.freshness(v.b.cal, sid, t.provider_id, t.dates[i], v.as_of, int(v.cfg["market_margin_min"])))
                           | {"old": fr["sessions"] > int(v.cfg["story_max_sessions"].get(s.category, 5))}}
    lim = []
    if t.kind == "flow":
        w = [val[k] for k in range(max(0, i - 4), i + 1)]
        out["turned"] = len(w) >= 2 and w[-1] * w[-2] < 0
        out["unit_checked"] = False
        lim.append(calc.R_UNIT)
    else:
        out["ma"] = {str(n): (sum(val[i - n + 1:i + 1]) / n if i - n + 1 >= 0 else None) for n in (5, 20, 60, 120)}
        out["disparity"] = {str(n): calc.disparity(t.kind, val, t.ords, i, n)[0] for n in (5, 20, 60, 120)}
        out["extremes"] = {str(n): calc.extremes(t.kind, val, i, n) for n in (20, 60, 250)}
        v20, v60 = calc.realized_vol(t.kind, val, t.ords, i, 20), calc.realized_vol(t.kind, val, t.ords, i, 60)
        out["vol"] = {"20": v20[0], "60": v60[0], "unit": "bp/일" if t.kind == "rate" else "% (연율)", **({"reason": v20[1]} if v20[1] else {})}
        m20, m60 = out["ma"]["20"], out["ma"]["60"]
        out["trend"] = None if m20 is None or m60 is None else "상승 추세" if val[i] > m20 > m60 else "하락 추세" if val[i] < m20 < m60 else "뚜렷한 추세 없음"
    if s.instrument == "future_cont":
        lim.append(LIM_FUT)
    out["volume_ratio20"] = t.at("vr20", i)
    out["anomaly"] = {}
    for col in ("r1", "r5", "r20"):
        cur = t.at(col, i)
        out["anomaly"][col] = {str(n): calc.anomaly(cur, (t.at(col, k) for k in range(max(0, i - int(n)), i)), int(m))
                               for n, m in v.cfg["anomaly_windows"].items()}
    out["limits"] = lim
    return out


# ====================================================================== 두 지표 맞추기
def aligned(a: Track, ia: int, b: Track, ib: int, n: int) -> list[tuple[int, int]]:
    """a 의 최근 n 관측마다 맞는 b 관측. 같은 나라·같은 시장권은 같은 날짜만, 한국–해외는 한국 날짜 전에 끝난 마지막 해외 거래일."""
    ca, cb = (mdcatalog.SERIES_BY_ID[x.series_id].country for x in (a, b))
    cross = (ca == "KR") != (cb == "KR")
    out = []
    for i in range(max(0, ia - n + 1), ia + 1):
        d = a.dates[i]
        if cross and ca == "KR":
            j = bisect_left(b.dates, d) - 1
        elif cross:
            j = bisect_right(b.dates, d)            # 해외 d 다음의 첫 한국 거래일
            j = j if j < len(b.dates) else -1
        else:
            j = bisect_left(b.dates, d)
            j = j if j < len(b.dates) and b.dates[j] == d else -1
        if 0 <= j <= ib and abs(b.ords[j] - a.ords[i]) <= 12:
            out.append((i, j))
    return out


def relative(v: View, sa: str, sb: str, label: str) -> dict[str, Any]:
    """기간별 상대 수익률(a − b, %p)과 최근 1년 대비 특이성."""
    (a, ia, wa), (b, ib, wb) = v.get(sa), v.get(sb)
    base = {"id": f"{sa}|{sb}", "label": label, "a": name(sa), "b": name(sb), "kind": "relative", "unit": "%p"}
    if a is None or b is None:
        return {**base, "ok": False, "reason": f"{name(sa) if a is None else name(sb)}: {wa or wb}"}
    pr = aligned(a, ia, b, ib, 251)
    if not pr or pr[-1][0] != ia:
        return {**base, "ok": False, "reason": "같은 날짜로 맞는 자료 없음"}
    j = pr[-1][1]
    diff = {}
    for n in (1, 5, 20, 60):
        x, y = calc.change(a.kind, a.f["value"], a.ords, ia, n)[0], calc.change(b.kind, b.f["value"], b.ords, j, n)[0]
        diff[str(n)] = None if x is None or y is None else x - y
    an = {}
    for col in ("r5", "r20"):
        h = [None if (x := a.at(col, p)) is None or (y := b.at(col, q)) is None else x - y for p, q in pr[:-1]]
        an[col] = calc.anomaly(diff[col[1:]], h, int(v.cfg["anomaly_windows"]["250"]))
    cross = (sa.split(".")[1] == "KR") != (sb.split(".")[1] == "KR")
    return {**base, "ok": True, "diff": diff, "anomaly": an, "a_date": a.dates[ia], "b_date": b.dates[j], "providers": [a.provider_id, b.provider_id],
            "limits": [LIM_CROSS] if cross else []}


def spread(v: View, sa: str, sb: str, label: str, *, same_provider: bool = True) -> dict[str, Any]:
    """금리차(a − b): 수준 %p, 변화 bp, 확대·축소."""
    (a, ia, wa), (b, ib, wb) = v.get(sa), v.get(sb)
    base = {"id": f"{sa}|{sb}", "label": label, "a": name(sa), "b": name(sb), "kind": "spread", "unit": "bp"}
    if a is None or b is None:
        return {**base, "ok": False, "reason": f"{name(sa) if a is None else name(sb)}: {wa or wb}"}
    if same_provider and a.provider_id != b.provider_id:
        return {**base, "ok": False, "reason": "두 금리의 공급처 산출 기준이 달라 차이를 계산하지 않음"}
    pr = aligned(a, ia, b, ib, 61)
    if not pr or ia - pr[-1][0] > 3:
        return {**base, "ok": False, "reason": "같은 날짜로 맞는 자료 없음"}
    s = [a.f["value"][p] - b.f["value"][q] for p, q in pr]
    ch = {str(n): ((s[-1] - s[-1 - n]) * 100 if len(s) > n else None) for n in (1, 5, 20, 60)}
    c20 = ch["20"]
    return {**base, "ok": True, "level": s[-1], "diff": ch, "a_date": a.dates[pr[-1][0]], "b_date": b.dates[pr[-1][1]], "providers": [a.provider_id, b.provider_id],
            "direction": None if c20 is None else "확대" if c20 > 0 else "축소" if c20 < 0 else "변화 없음", "inverted": s[-1] < 0,
            "limits": [] if same_provider else [LIM_CROSS, "두 나라 금리는 공급처·산출 기준이 다름"]}


def comovement(v: View, sa: str, sb: str, label: str) -> dict[str, Any]:
    """일간 변화의 이동 상관(최근 60거래일, 그 전 60거래일과 비교). 상관은 함께 움직인 정도일 뿐 원인이 아니다."""
    (a, ia, wa), (b, ib, wb) = v.get(sa), v.get(sb)
    base = {"id": f"{sa}~{sb}", "label": label, "a": name(sa), "b": name(sb), "kind": "corr"}
    if a is None or b is None:
        return {**base, "ok": False, "reason": f"{name(sa) if a is None else name(sb)}: {wa or wb}"}
    n = int(v.cfg["corr_window"])
    p = [(x, y) for i, j in aligned(a, ia, b, ib, 2 * n) if (x := a.at("r1", i)) is not None and (y := b.at("r1", j)) is not None]
    cur, old = p[-n:], p[:-n]
    if len(cur) < int(v.cfg["corr_min"]):
        return {**base, "ok": False, "reason": f"함께 비교할 날이 부족({len(cur)}일)"}
    c = calc.corr([x for x, _ in cur], [y for _, y in cur])
    if c is None:
        return {**base, "ok": False, "reason": calc.R_ZERO_VAR}
    return {**base, "ok": True, "corr": c, "n": len(cur), "prev_corr": calc.corr(*map(list, zip(*old))) if len(old) >= int(v.cfg["corr_min"]) else None,
            "limits": ["상관관계는 원인을 뜻하지 않음"]}


def relations(v: View) -> dict[str, Any]:
    r, s, c = (lambda *x: relative(v, *x)), (lambda *x, **k: spread(v, *x, **k)), (lambda *x: comovement(v, *x))
    return {
        "equity": [r("IDX.KR.KOSDAQ", "IDX.KR.KOSPI", "코스피 대비 코스닥"), r("IDX.KR.KOSPI", "IDX.US.SPX", "S&P500 대비 코스피"),
                   r("IDX.US.SOX", "IDX.US.COMP", "나스닥 대비 반도체지수"), r("IDX.US.COMP", "IDX.US.DJI", "다우존스 대비 나스닥"),
                   {"id": "sector", "label": "코스피 대비 주요 업종", "ok": False, "kind": "relative", "reason": NOT_AVAILABLE[1]["reason"]}],
        "commodity": [r("CMD.GOLD", "CMD.COPPER", "구리 대비 금"), r("CMD.GOLD", "CMD.SILVER", "은 대비 금"), r("CMD.WTI", "CMD.BRENT", "브렌트유 대비 WTI")],
        "rate": [s("RATE.US.UST10Y", "RATE.US.UST2Y", "미국 장단기 금리차(10년-2년)"), s("RATE.KR.KTB10Y", "RATE.KR.KTB3Y", "한국 장단기 금리차(10년-3년)"),
                 s("RATE.KR.KTB10Y", "RATE.US.UST10Y", "한미 10년 금리차(한국-미국)", same_provider=False)],
        "comovement": [c("IDX.US.SPX", "CMD.GOLD", "미국 주식과 금"), c("IDX.US.SPX", "CMD.WTI", "미국 주식과 유가"), c("IDX.KR.KOSPI", "FX.USDKRW", "코스피와 원·달러 환율"),
                       c("IDX.US.SPX", "RATE.US.UST10Y", "미국 주식과 10년 금리"), c("IDX.US.SPX", "IDX.US.VIX", "미국 주식과 변동성지수"),
                       c("IDX.KR.KOSPI", "IDX.US.SPX", "코스피와 미국 주식(전일 밤)")],
    }


# ====================================================================== 상태 축
def _lvl(cfg: dict[str, Any], z: float) -> int:
    t, a = cfg["state_z"], abs(z)
    n = 3 if a >= t["extreme"] else 2 if a >= t["strong"] else 1 if a >= t["mild"] else 0
    return n if z >= 0 else -n


def _clip(z: float) -> float:
    return max(-5.0, min(5.0, z))


def _trend_axis(v: View, key: str, title: str, parts: list[tuple[str, float]], words: dict[int, str], *, limits: list[str] | None = None) -> dict[str, Any]:
    """5·20거래일 변화의 표준화 점수 평균(가중). 이름은 실제 변화 방향이 같을 때만 붙인다(평소보다 덜 오른 것을 '하락'이라 하지 않음)."""
    tot = sum(abs(w) for _, w in parts)
    got, used, num, raw = 0.0, [], 0.0, 0.0
    lim = list(limits or [])
    for sid, w in parts:
        t, i, why = v.get(sid)
        zs = [] if t is None else [z for z in (t.at("z_r5", i), t.at("z_r20", i)) if z is not None]
        if not zs:
            lim.append(f"{name(sid)} 제외: {why or '표준화할 과거 자료 부족'}")
            continue
        z = sum(map(_clip, zs)) / len(zs)
        got += abs(w)
        num += w * z
        r5, r20 = t.at("r5", i), t.at("r20", i)  # type: ignore[union-attr]
        raw += w * sum((x > 0) - (x < 0) for x in (r5, r20) if x is not None)
        used.append({"series_id": sid, "name": name(sid), "provider_id": t.provider_id, "obs_date": t.dates[i], "r5": r5, "r20": r20, "z": z,  # type: ignore[union-attr]
                     "unit": UNIT[t.kind]})  # type: ignore[union-attr]
    base = {"axis": key, "title": title, "period": "최근 5·20거래일(최근 250거래일과 비교)", "coverage": round(got / tot * 100), "inputs": used, "limits": lim,
            "obs_date": max((u["obs_date"] for u in used), default=None)}
    if not used:
        return {**base, "code": "unknown", "label": "자료 부족", "level": None, "score": None, "basis": "계산할 자료가 없습니다."}
    score = num / got
    n = _lvl(v.cfg, score)
    if n and (raw == 0 or (raw > 0) != (n > 0)):
        n = 0
    basis = ", ".join(f"{u['name']} 5일 {fmt(u['r5'], u['unit'])}·20일 {fmt(u['r20'], u['unit'])}" for u in used[:3])
    return {**base, "code": f"{key}:{n:+d}" if n else f"{key}:0", "label": words[n], "level": n, "score": round(score, 2), "basis": basis}


def _rate_jump(v: View, a: dict[str, Any]) -> dict[str, Any]:
    """미국 10년 금리가 5거래일에 cfg['rate_jump_bp'] 이상 움직였는데 표준화 점수로는 '큰 방향 없음'(또는 반대)이면 최소 1단계로 올린다.
    최근 1년 금리 변동이 컸던 때에도 하루 18bp 같은 급변을 '부담 조건 없음'으로 쓰지 않기 위해서다. 그 밖의 축 계산은 그대로."""
    lim = float(v.cfg.get("rate_jump_bp") or 0)
    if not lim or a.get("level") is None:
        return a
    t, i, _ = v.get("RATE.US.UST10Y")
    r5 = None if t is None else t.at("r5", i)
    if r5 is None or abs(r5) < lim:
        return a
    n = 1 if r5 > 0 else -1
    if (a["level"] or 0) * n > 0:              # 이미 같은 방향으로 1단계 이상
        return a
    words = _w("금리 상승 압력", "금리 하락", "금리 큰 방향 없음", "금리 빠른 상승", "금리 빠른 하락")
    return {**a, "code": f"rates:{n:+d}", "level": n, "label": words[n], "jump": {"series_id": "RATE.US.UST10Y", "r5": r5, "limit": lim},
            "basis": f"{a['basis']} · 미국 10년 금리가 5거래일에 {fmt(r5, 'bp')} 움직여 급변 기준(±{lim:.0f}bp)을 넘음"}


def fmt(x: float | None, unit: str) -> str:
    if x is None:
        return "계산 불가"
    if unit == "bp":
        return f"{x:+.0f}bp"
    return f"{x:+.1f}{unit}"


def _w(up: str, down: str, flat: str, strong_up: str | None = None, strong_down: str | None = None, x_up: str | None = None, x_down: str | None = None) -> dict[int, str]:
    su, sd = strong_up or f"{up} 뚜렷", strong_down or f"{down} 뚜렷"
    return {0: flat, 1: up, 2: su, 3: x_up or su, -1: down, -2: sd, -3: x_down or sd}


def axes(v: View, rel: dict[str, Any]) -> list[dict[str, Any]]:
    cfg = v.cfg
    out = [_trend_axis(v, "equity", "주식시장", [("IDX.US.SPX", .4), ("IDX.KR.KOSPI", .4), ("IDX.JP.N225", .1), ("IDX.DE.DAX", .1)],
                       _w("주식시장 상승", "주식시장 하락", "주식시장 큰 방향 없음", "주식시장 강한 상승", "주식시장 강한 하락"))]
    # 변동성: VIX 수준과 코스피 실현 변동성의 최근 250거래일 백분위
    used, lim, num, got = [], [], 0.0, 0.0
    for sid, col, w, nm in (("IDX.US.VIX", "value", .6, "VIX"), ("IDX.KR.KOSPI", "vol20", .4, "코스피 20일 변동성")):
        t, i, why = v.get(sid)
        a = calc.anomaly(None if t is None else t.at(col, i), [] if t is None else (t.at(col, k) for k in range(max(0, i - 250), i)), 120)
        if "pct" not in a:
            lim.append(f"{nm} 제외: {why or a['reason']}")
            continue
        num += w * a["pct"]
        got += w
        used.append({"series_id": sid, "name": nm, "provider_id": t.provider_id, "obs_date": t.dates[i], "value": t.at(col, i), "pct": a["pct"]})  # type: ignore[union-attr]
    p = cfg["vol_pct"]
    pct = num / got if got else None
    n = None if pct is None else 2 if pct >= p["very_high"] else 1 if pct >= p["high"] else -1 if pct <= p["low"] else 0
    zv = v.val("IDX.US.VIX", "z_r5")
    grow = zv is not None and zv >= cfg["state_z"]["strong"] and (v.val("IDX.US.VIX", "r5") or 0) > 0
    lab = {None: "자료 부족", 2: "시장 변동성 매우 높음", 1: "시장 변동성 높음", 0: "시장 변동성 보통", -1: "시장 변동성 낮음"}[n]
    if grow and n is not None:
        lab, n = "시장 변동성 확대", max(n, 1)
    out.append({"axis": "volatility", "title": "시장 변동성", "code": "unknown" if n is None else f"volatility:{n:+d}" if n else "volatility:0", "label": lab, "level": n,
                "score": None if pct is None else round(pct, 1), "period": "현재 수준(최근 250거래일 중 순위)", "coverage": round(got * 100), "inputs": used, "limits": lim,
                "obs_date": max((u["obs_date"] for u in used), default=None),
                "basis": ", ".join(f"{u['name']} {u['value']:.1f}(최근 1년 중 상위 {max(1, round(100 - u['pct']))}%)" for u in used) or "계산할 자료가 없습니다."})
    out.append(_trend_axis(v, "us_tech", "미국 기술주", [("IDX.US.COMP", .5), ("IDX.US.NDX", .5)],
                           _w("미국 기술주 강세", "미국 기술주 약세", "미국 기술주 큰 방향 없음", "미국 기술주 급등", "미국 기술주 급락")))
    semi = rel["equity"][2]
    base = {"axis": "semis", "title": "반도체 상대강도", "period": "최근 5·20거래일(나스닥 종합 대비)", "inputs": [], "limits": semi.get("limits", [])}
    zs = [x for c in ("r5", "r20") if semi.get("ok") and (x := semi["anomaly"][c].get("rz")) is not None]
    if zs:
        z = sum(map(_clip, zs)) / len(zs)
        n = _lvl(cfg, z)
        d = [semi["diff"]["5"] or 0, semi["diff"]["20"] or 0]
        if n and not any((x > 0) == (n > 0) and x for x in d):
            n = 0
        out.append({**base, "code": f"semis:{n:+d}" if n else "semis:0", "label": _w("반도체 상대적 강세", "반도체 상대적 약세", "반도체·나스닥 비슷")[n], "level": n, "score": round(z, 2),
                    "coverage": 100, "obs_date": semi["a_date"], "basis": f"반도체지수가 나스닥보다 5일 {fmt(semi['diff']['5'], '%p')}, 20일 {fmt(semi['diff']['20'], '%p')}",
                    "inputs": [{"series_id": s, "name": name(s), "provider_id": q, "obs_date": semi["a_date"]} for s, q in zip(("IDX.US.SOX", "IDX.US.COMP"), semi["providers"])]})
    else:
        out.append({**base, "code": "unknown", "label": "자료 부족", "level": None, "score": None, "coverage": 0, "obs_date": None, "basis": semi.get("reason") or "표준화할 과거 자료 부족"})
    out.append(_trend_axis(v, "usd", "달러", [("FX.DXY", .5), ("FX.USD_BROAD", .5)], _w("달러 강세", "달러 약세", "달러 큰 방향 없음")))
    krw = "FX.USDKRW" if v.get("FX.USDKRW")[0] is not None else "FX.USDKRW.BOK_BASE"
    out.append(_trend_axis(v, "krw", "원화", [(krw, 1.0)], _w("원화 약세", "원화 강세", "원화 큰 방향 없음", "원화 급격한 약세", "원화 급격한 강세"),
                           limits=["한국은행 매매기준율 기준(시장 환율 자료 없음)"] if krw.endswith("BOK_BASE") else None))
    out.append(_rate_jump(v, _trend_axis(v, "rates", "금리", [("RATE.US.UST10Y", .35), ("RATE.US.UST2Y", .25), ("RATE.KR.KTB3Y", .25), ("RATE.KR.KTB10Y", .15)],
                                         _w("금리 상승 압력", "금리 하락", "금리 큰 방향 없음", "금리 빠른 상승", "금리 빠른 하락"))))
    out.append(_trend_axis(v, "energy", "에너지 가격", [("CMD.WTI", .4), ("CMD.BRENT", .3), ("CMD.NATGAS", .3)],
                           _w("에너지 가격 상승", "에너지 가격 하락", "에너지 가격 큰 방향 없음", "국제유가·에너지 급등", "국제유가·에너지 급락"), limits=[LIM_FUT]))
    out.append(_trend_axis(v, "metals", "산업금속", [("CMD.COPPER", 1.0)], _w("구리 가격 상승", "구리 가격 하락", "구리 가격 큰 방향 없음", "구리 가격 급등", "구리 가격 급락"),
                           limits=[LIM_FUT]))
    out.append(_trend_axis(v, "haven", "안전자산", [("CMD.GOLD", .5), ("RATE.US.UST10Y", -.25), ("FX.USDJPY", -.25)],
                           _w("안전자산 선호", "안전자산 선호 약화", "안전자산 움직임 보통"), limits=["금 상승·미국 금리 하락·엔화 강세를 함께 본 값"]))
    fl = _trend_axis(v, "flow", "국내 투자자 수급", [("FLOW.KR.KOSPI.FOREIGN_NET", 1.0)],
                     _w("외국인 매수 우위", "외국인 매도 우위", "외국인 수급 뚜렷하지 않음", "외국인 강한 매수 우위", "외국인 강한 매도 우위"), limits=[calc.R_UNIT])
    if fl["level"] is not None:
        t, i, _ = v.get("FLOW.KR.KOSPI.FOREIGN_NET")
        k = calc.streak("flow", t.f["value"], i)  # type: ignore[union-attr]
        s5 = t.at("r5", i)  # type: ignore[union-attr]
        fl["basis"] = f"외국인 최근 5거래일 합계 {'순매수' if (s5 or 0) > 0 else '순매도'}, {abs(k)}거래일 연속 {'순매수' if k > 0 else '순매도'}" if k else "외국인 순매수 0"
        fl["inputs"] = [{**u, "r5": None, "r20": None, "unit": UNIT["flow"]} for u in fl["inputs"]]
    out.append(fl)
    cp, ks = rel["comovement"][5], rel["equity"][1]
    c = cfg["coupling"]
    b2 = {"axis": "coupling", "title": "국내외 동조", "period": f"최근 {cfg['corr_window']}거래일 상관, 20거래일 상대 수익률", "inputs": [], "limits": [LIM_CROSS, "상관관계는 원인을 뜻하지 않음"]}
    if cp.get("ok") and ks.get("ok"):
        g = ks["anomaly"]["r20"].get("rz")
        gap = g if g is not None and abs(g) >= c["gap_z"] else None
        if gap is not None:
            n, lb = (1, "국내 시장 상대적 강세") if (ks["diff"]["20"] or 0) > 0 and gap > 0 else (-1, "국내 시장 상대적 약세") if (ks["diff"]["20"] or 0) < 0 and gap < 0 else (0, "국내외 비슷한 흐름")
        else:
            n, lb = 0, "국내외 동조" if cp["corr"] >= c["sync"] else "국내외 따로 움직임" if cp["corr"] <= c["decouple"] else "국내외 약한 동조"
        out.append({**b2, "code": f"coupling:{n:+d}" if n else "coupling:0", "label": lb, "level": n, "score": round(cp["corr"], 2), "coverage": 100, "obs_date": ks["a_date"],
                    "inputs": [{"series_id": x, "name": name(x), "provider_id": q, "obs_date": d} for x, q, d in
                               zip(("IDX.KR.KOSPI", "IDX.US.SPX"), ks["providers"], (ks["a_date"], ks["b_date"]))],
                    "basis": f"코스피와 S&P500 상관 {cp['corr']:.2f}, 코스피가 S&P500보다 20일 {fmt(ks['diff']['20'], '%p')}"})
    else:
        out.append({**b2, "code": "unknown", "label": "자료 부족", "level": None, "score": None, "coverage": 0, "obs_date": None, "basis": cp.get("reason") or ks.get("reason") or ""})
    return out


# ====================================================================== 사실 문장
def _pos(pct: float) -> str:
    return f"최근 1년 중 상위 {max(1, round(100 - pct))}%" if pct >= 50 else f"최근 1년 중 하위 {max(1, round(pct))}%"


def sentences(ax: list[dict[str, Any]], inds: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    """뚜렷한 상태 축 → 문장, 이어서 평소와 다른 지표. 모두 계산값에서 만든다."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in sorted((a for a in ax if a["level"]), key=lambda a: (-abs(a["level"]), a["axis"])):
        ids = [u["series_id"] for u in a["inputs"]]
        out.append({"title": a["label"], "text": f"{a['basis']}.", "axis": a["axis"], "level": a["level"], "series": ids, "obs_date": a["obs_date"]})
        seen.update(ids)
    odd = []
    for x in inds:
        if not x.get("ok") or x["series_id"] in seen or x["kind"] == "flow":
            continue
        a = x["anomaly"]["r5"]["250"]
        if a.get("rz") is not None and abs(a["rz"]) >= 2.0 and x["changes"].get("5"):
            odd.append((abs(a["rz"]), x, a))
    for _, x, a in sorted(odd, key=lambda t: (-t[0], t[1]["series_id"])):
        r5 = x["changes"]["5"]
        out.append({"title": f"{x['name']} 평소보다 큰 {'상승' if r5 > 0 else '하락'}", "axis": None, "level": 1 if r5 > 0 else -1, "series": [x["series_id"]], "obs_date": x["obs_date"],
                    "text": f"{x['name']} 최근 5거래일 {fmt(r5, x['change_unit'])}({_pos(a['pct'])} 수준)."})
    return out[:limit]


def economics(read_as_of: Callable[[str, str], dict[str, Any]] | None, as_of: int) -> list[dict[str, Any]]:
    """그 시점까지 발표된 발표판만. 발표일을 모르는 통계(ECOS)는 수신일 뒤에만 보인다."""
    if read_as_of is None:
        return []
    day = datetime.fromtimestamp(as_of, KST).date()
    start = (day - timedelta(days=800)).replace(day=1).isoformat()
    out = []
    for sid, uk in ECO:
        s = mdcatalog.SERIES_BY_ID[sid]
        r = read_as_of(sid, start)
        by: dict[str, list[dict[str, Any]]] = {}
        for x in r["rows"]:
            by.setdefault(str(x["provider_id"]), []).append(x)
        base = {"series_id": sid, "name": s.name_ko, "unit": s.unit, "frequency": s.frequency}
        if not by:
            out.append({**base, "ok": False, "reason": "이 시점까지 발표가 확인된 자료 없음"})
            continue
        pid = sorted(by, key=lambda p: (-len(by[p]), p))[0]
        rows = by[pid]
        c = calc.economic_changes(uk, s.frequency, [(str(x["period_start"]), x["value"]) for x in rows])
        last = rows[-1]
        out.append({**base, "ok": "value" in c, "provider_id": pid, "change_unit": c.pop("unit", None), **c, "release_date": last.get("release_date"),
                    "revised_release": int(last.get("vintage_seq") or 1) > 1,
                    "limits": [] if last.get("release_date") else ["발표일 미상 — 수신한 날부터 알 수 있던 값으로 봄"]})
    return out


def newer_index(v: View) -> list[dict[str, Any]]:
    """국내 지수에서 고른 공급처보다 더 최근 거래일이 있는 다른 공급처의 값(그 공급처 안에서만 계산, 이어 붙이지 않음)."""
    out = []
    for sid in ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ"):
        t, i, _ = v.get(sid)
        if t is None or (n := v.b.newer(sid, v.as_of, t.dates[i])) is None:
            continue
        one = View(v.b, v.as_of, v.cfg)
        one._c[sid] = (*n, None)
        out.append(indicator(one, sid))
    return out


def snapshot(b: Bundle, when: dict[str, Any], cfg: dict[str, Any], *, eco: list[dict[str, Any]] | None = None, intraday: dict[str, Any] | None = None) -> dict[str, Any]:
    v = View(b, when["as_of"], cfg)
    groups, inds = [], []
    for key, title, ids in GROUPS:
        items = [indicator(v, s) for s in ids]
        inds += items
        groups.append({"key": key, "title": title, "items": items})
    rel = relations(v)
    ax = axes(v, rel)
    ok = [x for x in inds if x["ok"]]
    return {"when": when, "sentences": sentences(ax, inds), "axes": ax, "groups": groups, "relations": rel, "economics": eco or [], "intraday": intraday, "newer": newer_index(v),
            "coverage": {"ok": len(ok), "total": len(inds), "pct": round(len(ok) / len(inds) * 100)},
            "excluded": [{"series_id": x["series_id"], "name": x["name"], "reason": x["reason"]} for x in inds if not x["ok"]],
            "not_available": NOT_AVAILABLE,
            "sources": sorted({x["provider_id"] for x in ok}),
            "timing": {"margin_min": int(cfg["market_margin_min"]), "receipt_window_h": cfg["receipt_window_h"],
                       "counts": {k: sum(x["known_basis"] == k for x in ok) for k in asof.BASIS_KO}, "labels": asof.BASIS_KO,
                       "note": "알 수 있게 된 시각은 실제 수신 기록이 있으면 그 시각, 없으면 추정입니다(휴장·조기 폐장은 거래일 달력 기준)."},
            "revised": [x["name"] for x in ok if x["source_revised"]],
            "notes": ["임계값·가중치는 초기 분석 가정이며 투자 성과로 검증된 규칙이 아닙니다.",
                      *(["나중에 고쳐진 원본 값이 들어 있을 수 있습니다(수정 전 값으로 되돌려 계산하지 않음)."] if when["past"] else [])]}
