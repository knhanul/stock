"""STOCK-10 시장 분석 엔진: 변화량(수익률·bp)·결측·음수, 기준시점(미래 자료 유입 방지·장전 당일 종가 제외), 재현성, 바뀐 구간만 재계산.
합성 값만 쓴다. NAS 는 sqlite 모의 또는 시험용 MySQL 5.6. 운영 NAS·공급처를 부르지 않는다."""

from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from stockapp import mdcatalog, mdnas
from stockapp.analysis import asof, calc, config, features, state, store
from stockapp.analysis.service import AnalysisService, NotReady
from stockapp.autocollect.markets import Calendar

from test_stock04_md import env  # noqa: F401
from test_stock05_extract import live, make  # noqa: F401

KST = ZoneInfo("Asia/Seoul")
CFG = config.load()
END = date(2026, 12, 18)


def ts(d: str, t: str) -> int:
    return int(datetime.fromisoformat(f"{d}T{t}:00").replace(tzinfo=KST).timestamp())


def weekdays(n: int, end: date = END) -> list[str]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


def walk(sid: str, n: int) -> list[float]:
    """재현되는 임의 보행(가격 양수, 금리 2~6% 근처, 수급 ±)."""
    r = random.Random(sid)
    k = features.kind_of(sid)
    if k == "flow":
        return [r.gauss(0, 1000) for _ in range(n)]
    if k == "rate":
        x, out = 4.0, []
        for _ in range(n):
            x += r.gauss(0, .04) + (4 - x) * .01
            out.append(round(x, 4))
        return out
    x, out = 100.0, []
    for _ in range(n):
        x *= math.exp(r.gauss(0, .012))
        out.append(round(x, 4))
    return out


def fill(nas, n: int = 500, *, only: list[str] | None = None, end: date = END) -> list[str]:
    """지표 사전의 일별 지표 전체를 한 공급처(fred 이름)로 넣는다."""
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False, calendar=False)
    ds = weekdays(n, end)
    late = ts("2026-12-21", "12:00")
    for sid in only or store.analysis_series():
        s = mdcatalog.SERIES_BY_ID[sid]
        v = walk(sid, n)
        base = {"series_id": sid, "provider_id": s.sources[0].provider_id if getattr(s, "sources", None) else "fred", "quality": "ok", "avail_at": None, "fetched_at": late}
        if s.store_kind == "daily":
            mdnas.upsert_daily(nas, [{**base, "trade_date": d, "adjust": "none", "o": x * .998, "h": x * 1.01, "l": x * .99, "c": x, "volume": 1000 + i % 7,
                                      "source_basis": "시험", "is_final": 1} for i, (d, x) in enumerate(zip(ds, v))])
        else:
            mdnas.upsert_observation(nas, [{**base, "obs_date": d, "value": x, "unit": s.unit} for d, x in zip(ds, v)])
    nas.commit()
    return ds


def bundle(nas, now: int = 1) -> store.Bundle:
    return store.load_bundle(nas.query, now)


# ====================================================================== 계산
def test_returns_bp_and_flow_sum():
    o = list(range(6))
    assert calc.change("price", [100, 101, 102, 103, 104, 110], o, 5, 5)[0] == pytest.approx(10.0)
    assert calc.change("rate", [4.0, 4.0, 4.0, 4.0, 4.1, 4.25], o, 5, 5)[0] == pytest.approx(25.0)      # % 수익률이 아니라 bp
    assert calc.change("flow", [1, -2, 3, 4, 5, -6], o, 5, 5)[0] == pytest.approx(4.0)
    assert calc.streak("price", [1, 2, 3, 4, 3, 2], 5) == -2 and calc.streak("flow", [1, 2, 3], 2) == 3


def test_missing_negative_zero_and_gap_are_not_calculated():
    o = [0, 1, 2]
    assert calc.change("price", [20.0, -37.6, 10.0], o, 2, 1) == (None, calc.R_NONPOS)      # WTI 음수 가격
    assert calc.change("price", [0.0, 5.0], o, 1, 1) == (None, calc.R_NONPOS)
    assert calc.change("price", [1.0, 2.0], o, 1, 5) == (None, calc.R_SHORT)
    assert calc.change("price", [1.0, 2.0], [0, 90], 1, 1) == (None, calc.R_GAP)
    assert not features.usable("CMD.GOLD", -1.0) and features.usable("CMD.WTI", -37.6) and not features.usable("CMD.WTI", None)
    a = calc.anomaly(1.0, [1.0] * 30, 15)
    assert a["z"] is None and a["rz"] is None and a["reason"] == calc.R_ZERO_VAR
    assert "z" not in calc.anomaly(1.0, [1.0, None, 2.0], 15) and calc.anomaly(1.0, [1, None, 2], 15)["n"] == 2


def test_economic_changes_no_double_rate_and_no_skipped_month():
    idx = [(f"2025-{m:02d}-01", 100.0 + m) for m in range(1, 13)] + [("2026-01-01", 120.0)]
    r = calc.economic_changes("index", "M", idx)
    assert r["yoy"] == pytest.approx((120 / 101 - 1) * 100) and r["unit"] == "%"
    p = calc.economic_changes("percent", "M", [("2026-01-01", 4.0), ("2026-02-01", 4.3)])
    assert p["mom"] == pytest.approx(0.3) and p["unit"] == "%p"
    assert calc.economic_changes("index", "M", [("2026-01-01", 1.0), ("2026-03-01", 2.0)])["mom"] is None


def test_features_use_only_past():
    ds, v = weekdays(420), walk("IDX.US.SPX", 420)
    full = features.compute("price", ds, v)
    cut = features.compute("price", ds[:330], v[:330])
    assert cut == full[:330]
    changed = v[:]
    changed[400] *= 3                                             # 뒤 값이 바뀌어도 앞 특징은 그대로
    assert features.compute("price", ds, changed)[:400] == full[:400]


# ====================================================================== 기준시점
def test_known_time_rules():
    cal = Calendar({})
    ds = ["2026-12-16", "2026-12-17", "2026-12-18"]
    at = lambda sid, pid, i: datetime.fromtimestamp(asof.known_ts(cal, sid, pid, ds, i, 30), KST).strftime("%m-%d %H:%M")  # noqa: E731
    assert at("IDX.KR.KOSPI", "kis", 2) == "12-18 16:00"
    assert at("IDX.US.SPX", "kis", 1) == "12-18 06:30"            # 간밤 미국 종가는 다음 날 국내 장전에 알 수 있음
    assert datetime.fromtimestamp(asof.known_ts(cal, "IDX.US.SPX", "kis", ["2026-07-01"], 0, 30), KST).strftime("%H:%M") == "05:30"      # 서머타임
    assert asof.known_ts(cal, "RATE.US.UST10Y", "fred", ds, 1, 30) > ts("2026-12-18", "08:30")     # 발표가 늦는 자료는 장전에 못 씀
    assert asof.provisional(cal, "IDX.KR.KOSPI", "2026-12-18", ts("2026-12-18", "11:00")) and not asof.provisional(
        cal, "IDX.KR.KOSPI", "2026-12-18", ts("2026-12-18", "18:00"))


def test_resolve_time_future_and_modes():
    now = ts("2026-12-18", "10:00")
    assert state.resolve_time(CFG, now, phase="pre")["time"] == "08:30"
    r = state.resolve_time(CFG, now, phase="post")                # 오늘 장후는 아직 → 지금으로, 구분도 장중
    assert r["as_of"] == now and r["phase"] == "intraday" and r["note"]
    assert state.resolve_time(CFG, now, phase="post", day="2026-12-17")["as_of"] == ts("2026-12-17", "18:30")
    for kw in ({"day": "2026-12-19"}, {"day": "2026-12-18", "t": "11:00"}, {"day": "2026-13-01"}):
        with pytest.raises(ValueError):
            state.resolve_time(CFG, now, **kw)


def test_premarket_excludes_same_day_close_and_is_reproducible(env):  # noqa: F811
    nas, _ = env
    fill(nas)
    store.build(nas, margin_min=30, dry_run=False, now=5)
    b = bundle(nas)
    now = ts("2026-12-21", "12:00")
    pre = state.snapshot(b, state.resolve_time(CFG, now, phase="pre", day="2026-12-18"), CFG)
    post = state.snapshot(b, state.resolve_time(CFG, now, phase="post", day="2026-12-18"), CFG)
    d = lambda s, sid: next(x["obs_date"] for g in s["groups"] for x in g["items"] if x["series_id"] == sid)  # noqa: E731
    assert (d(pre, "IDX.KR.KOSPI"), d(pre, "IDX.US.SPX")) == ("2026-12-17", "2026-12-17")
    assert (d(post, "IDX.KR.KOSPI"), d(post, "IDX.US.SPX")) == ("2026-12-18", "2026-12-17")
    assert len(pre["axes"]) == 12 and all(a["label"] and a["basis"] and a["code"] for a in pre["axes"])
    assert pre == state.snapshot(bundle(nas), state.resolve_time(CFG, now, phase="pre", day="2026-12-18"), CFG)

    # 기준시각 뒤 원본이 어떻게 바뀌어도 그 시점 분석은 같다
    nas.execute("UPDATE md_daily SET c = c * 2, updated_at = updated_at + 1000 WHERE trade_date >= '2026-12-18'")
    nas.execute("UPDATE md_observation SET value = value + 1, updated_at = updated_at + 1000 WHERE obs_date >= '2026-12-18'")
    nas.commit()
    assert {r["action"] for r in store.plan(nas)} == {"changed"}
    store.build(nas, margin_min=30, dry_run=False, now=6)
    b2 = bundle(nas)
    assert b2.version != b.version
    assert state.snapshot(b2, state.resolve_time(CFG, now, phase="pre", day="2026-12-18"), CFG) == pre
    assert state.snapshot(b2, state.resolve_time(CFG, now, phase="post", day="2026-12-18"), CFG) != post


def test_missing_series_still_works_and_reason(env):  # noqa: F811
    nas, _ = env
    fill(nas, 300, only=["IDX.KR.KOSPI", "IDX.US.SPX"])
    store.build(nas, margin_min=30, dry_run=False, now=5)
    s = state.snapshot(bundle(nas), state.resolve_time(CFG, ts("2026-12-21", "12:00"), phase="post", day="2026-12-18"), CFG)
    assert s["coverage"]["ok"] == 2 and all(x["reason"] for x in s["excluded"])
    ax = {a["axis"]: a for a in s["axes"]}
    assert ax["equity"]["coverage"] == 80 and ax["usd"]["code"] == "unknown" and ax["usd"]["level"] is None
    old = state.snapshot(bundle(nas), state.resolve_time(CFG, ts("2026-12-21", "12:00"), day="2020-01-02"), CFG)
    assert old["coverage"]["ok"] == 0


# ====================================================================== 저장
def test_partial_rebuild_equals_full(env):  # noqa: F811
    nas, _ = env
    ds = fill(nas, 700, only=["IDX.US.SPX", "RATE.US.UST10Y"])
    r = store.build(nas, margin_min=30, dry_run=False, now=5)
    assert r["counts"]["new"] == 2 and r["written"] == 1400
    assert store.build(nas, margin_min=30, dry_run=False, now=6)["counts"]["same"] == 2
    nas.execute("UPDATE md_daily SET c = c * 1.05, updated_at = updated_at + 50 WHERE series_id='IDX.US.SPX' AND trade_date=%s", (ds[350],))
    nas.commit()
    r = store.build(nas, margin_min=30, dry_run=False, now=7)
    assert r["counts"]["changed"] == 1 and 0 < r["written"] < 400      # 영향 받는 구간만
    q = "SELECT series_id, obs_date, " + ", ".join(features.COLS) + " FROM md_feature_daily ORDER BY series_id, obs_date"
    part = nas.query(q)
    store.build(nas, margin_min=30, dry_run=False, full=True, now=8)
    assert nas.query(q) == part


def test_service_caches_and_survives_nas_outage(env, tmp_path):  # noqa: F811
    from stockapp.db import open_db
    from stockapp.settings import Settings

    nas, _ = env
    fill(nas, 300, only=["IDX.KR.KOSPI", "IDX.US.SPX"])
    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()

    class Md:
        up, reads = True, 0

        def read(self, fn):
            if not self.up:
                raise mdnas.NasUnavailable("network", "끊김")
            self.reads += 1
            return fn(nas, 10.0, None)
    md = Md()
    svc = AnalysisService(db=db, md=md, cfg=CFG, now=lambda: ts("2026-12-21", "12:00"))
    with pytest.raises(NotReady) as e:
        svc.run_state({"phase": "pre"})
    assert e.value.code == "not_built" and svc.latest("state") is None
    store.build(nas, margin_min=30, dry_run=False, now=5)
    a = svc.run_state({"phase": "pre", "date": "2026-12-18"})
    b = svc.run_state({"phase": "pre", "date": "2026-12-18"})
    assert a["cache"]["key"] == b["cache"]["key"] and a["axes"] == b["axes"]
    n = md.reads
    assert svc.latest("state")["when"] == a["when"] and md.reads == n         # 화면 열기는 NAS 를 읽지 않음
    md.up = False
    c = svc.run_state({"phase": "post", "date": "2026-12-18"})
    assert c["warning"] and c["coverage"]["ok"] == 2
    fresh = AnalysisService(db=db, md=md, cfg=CFG, now=lambda: ts("2026-12-21", "12:00"))
    with pytest.raises(NotReady):
        fresh.run_state({"phase": "post"})


def test_api_guest_blocked_and_empty_state(live):  # noqa: F811
    from fastapi.testclient import TestClient

    s, db, _ = live
    app, c, _ = make(s, db)
    r = c.get("/api/market-analysis/state").json()["data"]
    assert r["empty"] and r["reason"]
    r = c.post("/api/market-analysis/state", json={"phase": "pre"})
    assert r.status_code == 200 and r.json()["data"]["empty"] and r.json()["data"]["reason"]        # NAS 미설정 → 이유(예시 자료를 만들지 않음)
    assert c.post("/api/market-analysis/state", json={"date": "2099-01-01"}).status_code == 400
    assert TestClient(app).get("/api/market-analysis/state").status_code in (401, 403)
