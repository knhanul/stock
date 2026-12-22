"""과거 유사 시장 탐색(STOCK-11). 지수의 절대 수준은 비교하지 않는다.

주 방식: 지표별로 1·5·20일 변화·변동성·이동평균 이격의 표준화 점수와 20일 변화 크기의 차이 → 거리 → 0~100 점(+ 방향 일치도).
보조 방식: 최근 네 주(5거래일씩)의 경로 유사도. 지표 → 그룹 → 전체는 가중 평균이라 어떤 지표가 점수를 올리고 내렸는지 그대로 보인다.
점수는 두 시점의 값만으로 정해져 후보 수나 다른 후보와 무관하다. 확률·적중률이 아니다.
이 모듈은 이후 수익률을 모른다(outcomes 를 가져오지 않음).
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from typing import Any

from .. import mdcatalog
from .calc import quantile
from .state import KST, View, name, stale_limit
from .store import Bundle, Track

SIM_VER = "sim-v1.1"      # 점수 계산은 v1 과 같고 백분위만 더함
GROUP_KO = {"us": "미국 시장", "kr": "국내 시장", "rate": "금리", "fx": "환율", "cmd": "원자재", "vol": "변동성", "flow": "국내 수급", "world": "해외 시장"}
TYPE_KO = {"all": "종합 시장", "us": "미국 증시 중심", "kr": "국내 증시 중심", "cmd": "원자재 중심", "rate_fx": "금리·환율 중심", "risk": "위험 확대", "custom": "직접 고르기"}
NEUTRAL = 50.0


def split(item: str) -> tuple[str, str]:
    sid, _, mode = item.partition("#")
    return sid, mode or "move"


def item_name(item: str) -> str:
    sid, mode = split(item)
    return name(sid) + {"level": " 수준", "vol20": " 20일 변동성"}.get(mode, "")


def group_of(sid: str) -> str:
    s = mdcatalog.SERIES_BY_ID[sid]
    if sid == "IDX.US.VIX":
        return "vol"
    return {"IDX": {"KR": "kr", "US": "us"}.get(s.country or "", "world"), "CMD": "cmd", "FX": "fx", "RATE": "rate", "FLOW": "flow"}[s.category]


def weights_for(cfg: dict[str, Any], typ: str, custom: dict[str, float] | None = None, group_weights: dict[str, float] | None = None) -> dict[str, dict[str, float]]:
    """{그룹: {지표: 전체에서의 비중(합 1)}}. 직접 고르기는 지표 중요도 비율 그대로."""
    if typ == "custom":
        got: dict[str, dict[str, float]] = {}
        for k, w in (custom or {}).items():
            sid, mode = split(k)
            s = mdcatalog.SERIES_BY_ID.get(sid)
            if s is None or s.frequency != "D" or s.store_kind == "economic" or mode not in ("move", "level", "vol20"):
                raise ValueError(f"비교할 수 없는 지표: {k[:64]}")
            if not isinstance(w, (int, float)) or not 0 < w <= 100:
                raise ValueError("지표 중요도는 0보다 크고 100 이하")
            got.setdefault(group_of(sid), {})[k] = float(w)
        if not got:
            raise ValueError("직접 고르기는 지표를 하나 이상 골라야 합니다")
        t = sum(sum(g.values()) for g in got.values())
        return {g: {k: w / t for k, w in v.items()} for g, v in got.items()}
    if typ not in cfg["types"]:
        raise ValueError(f"유형은 {', '.join([*cfg['types'], 'custom'])}")
    gw = dict(cfg["types"][typ])
    for g, w in (group_weights or {}).items():
        if g not in cfg["groups"] or not isinstance(w, (int, float)) or not 0 <= w <= 100:
            raise ValueError("그룹 비중은 0~100")
        gw[g] = w
    t = sum(gw.values())
    if t <= 0:
        raise ValueError("그룹 비중 합이 0")
    return {g: {k: w / t * x / sum(cfg["groups"][g].values()) for k, x in cfg["groups"][g].items()} for g, w in gw.items() if w > 0}


class Item:
    """한 지표의 비교 준비. 현재에 고른 공급처 자료를 과거에도 그대로 쓴다(공급처·산출 기준을 섞지 않음)."""

    def __init__(self, key: str, sid: str, mode: str, group: str, w: float, t: Track, i: int, stale: int, sc: dict[str, Any]) -> None:
        self.key, self.sid, self.mode, self.group, self.w, self.t, self.i, self.stale = key, sid, mode, group, w, t, i, stale
        self.cap, self.clip, self.flat = sc["diff_cap"], sc["z_clip"], sc["neutral_z"]
        self.k = math.log(2) / sc["half_distance"] ** 2
        self.wd, self.wr, self.wp = sc["w_distance"], sc["w_direction"], sc["w_path"]
        cat = mdcatalog.SERIES_BY_ID[sid].category
        f = sc["features"]
        if mode == "vol20":
            self.terms = [("vol20", 0.6, "log", sc["level_scale"]), ("z_vol20", 0.4, "z", 1.0)]
        elif mode == "level":
            self.terms = [("value", 0.5, "log", sc["level_scale"]), ("z_r5", 0.2, "z", 1.0), ("z_r20", 0.2, "z", 1.0), ("z_disp20", 0.1, "z", 1.0)]
        else:
            self.terms = [(c, w_, "z", 1.0) for c, w_ in f.items() if c != "r20" and not (cat == "FLOW" and c in ("z_vol20", "z_disp20"))]
            if cat != "FLOW":                   # 수급은 금액 단위 미확인 → 크기를 비교하지 않음
                self.terms.append(("r20", f["r20"], "abs", sc["r20_scale"][cat]))
        self.tw = sum(x[1] for x in self.terms)
        self.q = self.vec(i)

    def vec(self, i: int) -> list[Any] | None:
        """[특징값들, 방향 z(1·5·20일), 경로(최근 4주의 5일 변화 표준화)] — 모두 i 관측까지의 자료. 핵심 특징이 없으면 None."""
        f = self.t.f
        a, have = [], 0.0
        for col, w, how, _ in self.terms:
            x = f[col][i]
            if x != x or (how == "log" and x <= 0):
                a.append(None)
                continue
            have += w
            a.append(math.log(x) if how == "log" else max(-self.clip, min(self.clip, x)) if how == "z" else x)
        if have < 0.75 * self.tw:
            return None
        if self.mode == "vol20":
            return [a, None, None]
        z5 = f["z_r5"]
        return [a, (f["z_r1"][i], z5[i], f["z_r20"][i]), [z5[i - k] for k in (0, 5, 10, 15)] if i >= 15 else None]

    def index(self, ts: int, day: int) -> int:
        i = self.t.upto(ts)
        return i if i >= 0 and day - self.t.ords[i] <= self.stale else -1

    def score(self, i: int) -> float | None:
        q, p = self.q, self.vec(i)
        if q is None or p is None:
            return None
        cap = self.cap
        s = tw = 0.0
        for (_, w, _h, sc), a, b in zip(self.terms, q[0], p[0]):
            if a is not None and b is not None:
                d = min(cap, abs(a - b) / sc)
                s += w * d * d
                tw += w
        if tw < 0.6 * self.tw:
            return None
        out, ow = self.wd * math.exp(-self.k * s / tw), self.wd
        if q[1] is not None and p[1] is not None:
            m = n = 0.0
            for w, a, b in zip((0.2, 0.4, 0.4), q[1], p[1]):
                if a == a and b == b:
                    a = 0 if abs(a) < self.flat else 1 if a > 0 else -1
                    b = 0 if abs(b) < self.flat else 1 if b > 0 else -1
                    m += w * (1 - abs(a - b) / 2)
                    n += w
            if n:
                out += self.wr * m / n
                ow += self.wr
        if q[2] is not None and p[2] is not None:
            ds = [min(cap, abs(max(-self.clip, min(self.clip, a)) - max(-self.clip, min(self.clip, b)))) for a, b in zip(q[2], p[2]) if a == a and b == b]
            if len(ds) == 4:
                out += self.wp * math.exp(-self.k * sum(d * d for d in ds) / 4)
                ow += self.wp
        return out / ow * 100


def prepare(b: Bundle, as_of: int, cfg: dict[str, Any], w: dict[str, dict[str, float]]) -> tuple[list[Item], list[dict[str, Any]]]:
    v = View(b, as_of, cfg)
    items, excluded = [], []
    for g, part in w.items():
        for key, x in part.items():
            sid, mode = split(key)
            t, i, why = v.get(sid)
            use = sid
            if t is None and (alt := cfg["substitutes"].get(sid)):
                t, i, _ = v.get(alt)
                use = alt if t is not None else sid
            it = None if t is None else Item(key, use, mode, g, x, t, i, stale_limit(cfg, use), cfg["similar"])
            if it is None or it.q is None:
                excluded.append({"item": key, "name": item_name(key), "group": g, "weight": round(x * 100, 1), "reason": why or "표준화할 과거 자료 부족"})
            else:
                items.append(it)
    return items, excluded


def kst_ts(d: str, hhmm: str) -> int:
    return int(datetime.fromisoformat(f"{d}T{hhmm}:00").replace(tzinfo=KST).timestamp())


def period(when: dict[str, Any], *, years: int | None, start: str | None, end: str | None) -> tuple[str, str]:
    """검색 기간. 끝은 언제나 기준일 이전."""
    d = date.fromisoformat(when["date"])
    if years:
        try:
            a = d.replace(year=d.year - int(years))
        except ValueError:
            a = d.replace(year=d.year - int(years), day=28)
        return a.isoformat(), d.isoformat()
    try:
        a2 = date.fromisoformat(start).isoformat() if start else "1900-01-01"
        b2 = date.fromisoformat(end).isoformat() if end else d.isoformat()
    except ValueError:
        raise ValueError("검색 기간은 YYYY-MM-DD") from None
    if a2 > b2:
        raise ValueError("검색 시작일이 끝일보다 뒤입니다")
    return a2, min(b2, d.isoformat())


def search(b: Bundle, when: dict[str, Any], cfg: dict[str, Any], *, weights: dict[str, dict[str, float]], days: list[str], start: str, end: str,
           exclude_recent: int, min_gap: int, min_coverage: float) -> dict[str, Any]:
    """days = 국내 거래일(기준일 전). 후보마다 '그날 같은 시각'에 알 수 있던 자료만으로 비교한다."""
    sc = cfg["similar"]
    items, excluded = prepare(b, when["as_of"], cfg, weights)
    have = sum(x.w for x in items)
    core = [x for x in items if x.key in cfg["core"]]
    core_missing = [x["name"] for x in excluded if x["item"] in cfg["core"]]
    lo, hi = bisect_left(days, start), min(len(days) - exclude_recent, bisect_left(days, (date.fromisoformat(end) + timedelta(days=1)).isoformat()))
    pool = range(lo, max(lo, hi))
    full, limited, few = [], [], 0
    for p in pool:
        d = days[p]
        ts, day = kst_ts(d, when["time"]), date.fromisoformat(d).toordinal()
        num = got = 0.0
        det: list[tuple[Item, int, float]] = []
        for x in items:
            i = x.index(ts, day)
            if i < 0 or (s := x.score(i)) is None:
                continue
            det.append((x, i, s))
            num += x.w * s
            got += x.w
        if got < 0.3:                              # 비교라 부를 수 없는 날
            few += 1
            continue
        comp = got / have
        raw = num / got
        rec = {"pos": p, "date": d, "raw": raw, "score": NEUTRAL + (raw - NEUTRAL) * min(1.0, comp), "coverage": got * 100, "comparable": comp, "det": det}
        miss = [x.key for x in core if all(y[0] is not x for y in det)]
        why = ([f"충족률 {got * 100:.0f}%로 기준 {min_coverage:.0f}%보다 낮음"] if got * 100 < min_coverage - 1e-6 else []) + (
            [f"현재 쓰는 지표의 {comp * 100:.0f}%만 있음"] if comp < sc["min_comparable"] else []) + ([f"핵심 지표 없음: {', '.join(map(item_name, miss))}"] if miss else [])
        rec["limited"] = why
        (limited if why else full).append(rec)
    n = int(sc["max_cases"])
    # 백분위 모집단 = 묶기(중복 제거) 전의 적격 비교일 전체. 같은 점수는 절반으로 센다
    order, m = sorted(x["score"] for x in full), len(full)
    for x in full:
        a, z = bisect_left(order, x["score"]), bisect_right(order, x["score"])
        x["percentile"] = {"value": (a + z) / 2 / m * 100, "n": m, "reliable": m >= int(sc["percentile_min"])}
    return {"items": items, "excluded": excluded, "query_coverage": have * 100, "core_missing": core_missing,
            "population": {"n": m, "min": int(sc["percentile_min"]), "reliable": m >= int(sc["percentile_min"]),
                           "text": f"검색 기간에서 비교 조건을 채운 거래일 {m:,}일(가까운 날짜를 묶기 전)"},
            "counts": {"range_days": len(pool), "scored": len(full), "limited": len(limited), "too_few": few},
            "typical": {"median": quantile(sc_all, .5), "q90": quantile(sc_all, .9)} if (sc_all := [x["score"] for x in full]) else None,
            "first": days[pool[0]] if len(pool) else None, "last": days[pool[-1]] if len(pool) else None, "pool": pool,
            "cases": dedupe(full, days, min_gap, n, sc["cluster_drop"]), "limited": dedupe(limited, days, min_gap, 5, sc["cluster_drop"])}


def dedupe(recs: list[dict[str, Any]], days: list[str], gap: int, n: int, drop: float) -> list[dict[str, Any]]:
    """점수 높은 순으로 고르되 이미 고른 날과 gap 거래일 이내면 같은 사건으로 묶는다. 대표는 그중 가장 높은 점수 → 순위와 점수가 어긋나지 않는다."""
    order = sorted(recs, key=lambda r: (-r["score"], r["date"]))
    out: list[dict[str, Any]] = []
    for r in order:
        if len(out) >= n:
            break
        if gap and any(abs(r["pos"] - o["pos"]) <= gap for o in out):
            continue
        out.append(r)
    for r in out:
        near = [r["pos"]]
        if gap:
            near += [x["pos"] for x in recs if x["score"] >= r["score"] - drop and abs(x["pos"] - r["pos"]) <= gap
                     and min(out, key=lambda o: (abs(o["pos"] - x["pos"]), o["date"])) is r]
        r["span"] = {"from": days[min(near)], "to": days[max(near)], "days": len(set(near))}
    return out


def explain(r: dict[str, Any], rank: int, excluded: list[dict[str, Any]], items: list[Item]) -> dict[str, Any]:
    """점수 근거: 그룹별 점수, 가장 비슷한·다른 요소, 지표별 현재 대 당시."""
    groups: dict[str, list[tuple[Item, int, float]]] = {}
    for d in r["det"]:
        groups.setdefault(d[0].group, []).append(d)
    det = sorted(r["det"], key=lambda d: (-d[0].w * (d[2] - NEUTRAL), d[0].key))
    used = {d[0].key for d in r["det"]}
    rows = []
    for x, i, s in r["det"]:
        col = {"vol20": "vol20", "level": "value"}.get(x.mode)
        now = {c: x.t.at(c, x.i) for c in ("r5", "r20")}
        then = {c: x.t.at(c, i) for c in ("r5", "r20")}
        if x.t.kind == "flow":                    # 원값은 단위를 몰라 내보내지 않음
            now, then = ({"r5": None, "r20": None} for v in (now, then))
        rows.append({"item": x.key, "series_id": x.sid, "name": item_name(x.key) if x.sid == split(x.key)[0] else name(x.sid), "group": x.group, "kind": x.t.kind, "mode": x.mode,
                     "score": s, "weight": x.w * 100, "now": now, "then": then, "level_now": x.t.at(col, x.i) if col else None, "level_then": x.t.at(col, i) if col else None,
                     "now_date": x.t.dates[x.i], "then_date": x.t.dates[i], "provider_id": x.t.provider_id})
    brief = lambda d: {"item": d[0].key, "name": item_name(d[0].key), "score": d[2]}  # noqa: E731
    return {"rank": rank, "date": r["date"], "score": r["score"], "percentile": r.get("percentile"), "raw_score": r["raw"], "coverage": r["coverage"], "comparable": r["comparable"] * 100, "n_items": len(rows),
            "span": r["span"], "limited": r["limited"],
            "groups": [{"group": g, "name": GROUP_KO[g], "score": sum(d[0].w * d[2] for d in v) / sum(d[0].w for d in v), "weight": sum(d[0].w for d in v) * 100}
                       for g, v in groups.items()],
            "alike": [brief(d) for d in det[:3] if d[2] > NEUTRAL], "unlike": [brief(d) for d in det[::-1][:3] if d[2] < NEUTRAL], "items": rows,
            "missing": [{"name": item_name(x.key), "reason": "그날 자료 없음"} for x in items if x.key not in used] + [{"name": e["name"], "reason": e["reason"]} for e in excluded]}
