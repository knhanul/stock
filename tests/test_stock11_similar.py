"""STOCK-11 과거 유사 시장: 충족률 비교 제한, 같은 사건 중복 제거, 유사도와 이후 성과 분리, 장전 규칙, 재현성, 외부 전달 차단. 합성 값만."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from stockapp import mdnas
from stockapp.analysis import brief, calc, config, outcomes, similar, state, store
from stockapp.analysis.service import AnalysisService, NotReady
from stockapp.db import open_db
from stockapp.settings import Settings

from test_stock04_md import env  # noqa: F401
from test_stock10_analysis import CFG, END, bundle, fill, ts, weekdays  # noqa: F401

NOW = ts("2026-12-21", "12:00")


class Md:
    def __init__(self, nas):
        self.nas, self.up = nas, True

    def read(self, fn):
        if not self.up:
            raise mdnas.NasUnavailable("network", "끊김")
        return fn(self.nas, 30.0, None)


def service(nas, tmp_path, cfg=CFG, **kw):
    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    return AnalysisService(db=db, md=Md(nas), cfg=cfg, now=lambda: NOW, **kw)


@pytest.fixture
def world(tmp_path):
    """sqlite 모의 NAS 700거래일."""
    import sqlite3

    from stockapp.archive import NasStore

    nas = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    nas.migrate()
    fill(nas, 700)
    store.build(nas, margin_min=30, dry_run=False, now=5)
    return nas, service(nas, tmp_path)


def picked(r):
    return [(c["date"], c["score"]) for c in r["similar"]["cases"]]


def test_weights_not_dominated_by_many_us_indices():
    w = similar.weights_for(CFG, "all")
    assert {g: round(sum(p.values()) * 100, 6) for g, p in w.items()} == {"us": 25, "kr": 15, "rate": 15, "fx": 15, "cmd": 15, "vol": 10, "flow": 5}
    c = similar.weights_for(CFG, "custom", {"CMD.GOLD": 3, "IDX.US.SPX": 1})
    assert c["cmd"]["CMD.GOLD"] == pytest.approx(.75)
    for bad in ({}, {"ECO.US.CPI": 1}, {"X": 1}, {"CMD.GOLD": -1}):
        with pytest.raises(ValueError):
            similar.weights_for(CFG, "custom", bad)


def test_run_basic_rules(world):
    _, svc = world
    r = svc.run_similar({"phase": "pre", "date": "2026-12-18"})
    s = r["similar"]
    cs = s["cases"]
    assert len(cs) >= 5 and [c["score"] for c in cs] == sorted((c["score"] for c in cs), reverse=True)
    assert all(0 <= c["score"] <= 100 and c["coverage"] == pytest.approx(100) and not c["limited"] for c in cs)
    days = [d for d in weekdays(700) if d < "2026-12-18"]
    pos = [days.index(c["date"]) for c in cs]
    assert max(pos) < len(days) - 20                                       # 직전 20거래일 제외
    assert all(abs(a - b) > 20 for k, a in enumerate(pos) for b in pos[k + 1:])      # 같은 사건은 하나만
    assert all(c["span"]["from"] <= c["date"] <= c["span"]["to"] for c in cs)
    raw = svc.run_similar({"phase": "pre", "date": "2026-12-18", "dedupe": False})["similar"]["cases"]
    p2 = [days.index(c["date"]) for c in raw]
    assert any(abs(a - b) <= 20 for k, a in enumerate(p2) for b in p2[k + 1:]) and raw[0]["date"] == cs[0]["date"]
    # 같은 조건은 저장된 같은 결과, 새로 계산해도 같은 결과
    again = svc.run_similar({"phase": "pre", "date": "2026-12-18"})
    assert again["similar"]["cache"]["key"] == s["cache"]["key"] and picked(again) == picked(r)
    svc.db.execute("DELETE FROM an_result")
    assert picked(svc.run_similar({"phase": "pre", "date": "2026-12-18"})) == picked(r)


def test_similarity_ignores_outcomes_and_future(world, tmp_path):
    """이후 결과·기준시각 뒤 자료를 바꿔도 선정·점수는 같다. 장전에는 당일 국내 종가가 들어가지 않는다."""
    nas, svc = world
    req = {"phase": "pre", "date": "2026-12-01"}
    a = svc.run_similar(req)
    assert all(x["now_date"] < "2026-12-01" and x["then_date"] < c["date"] for c in a["similar"]["cases"] for x in c["items"])
    nas.execute("UPDATE md_daily SET c = c * 1.5, h = h * 1.5, updated_at = updated_at + 9 WHERE trade_date >= '2026-12-01'")
    nas.commit()
    store.build(nas, margin_min=30, dry_run=False, now=9)
    b = svc.run_similar(req)
    assert b["similar"]["data_version"] != a["similar"]["data_version"]
    assert picked(a) == picked(b) and [c["outcome"] for c in a["similar"]["cases"]] == [c["outcome"] for c in b["similar"]["cases"]]
    src = Path(similar.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import) .*outcomes", src, re.M)


def test_outcomes_start_point_and_unrealized(world):
    nas, _ = world
    b = bundle(nas)
    t = b.pick("IDX.KR.KOSPI", NOW, 30)[0]
    v, k = t.f["value"], t.dates.index("2026-11-10")
    pre, post = (outcomes.after(b, t, "2026-11-10", p, NOW) for p in ("pre", "post"))
    assert pre["base_date"] == t.dates[k - 1] and pre["d1"] == pytest.approx((v[k] / v[k - 1] - 1) * 100) == pytest.approx(pre["prev_close"])
    assert post["base_date"] == "2026-11-10" and post["d5"] == pytest.approx((v[k + 5] / v[k] - 1) * 100)
    assert pre["open_close"] == pytest.approx((1 / .998 - 1) * 100)
    assert pre["max_up"] >= max(0, pre["d20"]) and pre["max_down"] <= 0 and pre["mdd"] <= 0
    early = outcomes.after(b, t, "2026-11-10", "pre", ts("2026-11-13", "08:30"))       # 그 시점에는 아직 모르는 결과
    assert early["d3"] is not None and early["d5"] is None and early["max_up"] is None
    s = outcomes.summarize([1.0, -2.0, 0.01, None], .05, 10)
    assert (s["n"], s["valid"], s["up"], s["down"], s["flat"], s["small_sample"]) == (4, 3, 1, 1, 1, True)
    assert outcomes.summarize([None], .05, 10) == {"n": 1, "valid": 0, "small_sample": True}


def test_low_coverage_dates_are_separated(tmp_path, env):  # noqa: F811
    """자료가 적은 과거 날은 본 순위에 섞지 않는다(점수를 올려 주지도, 0점으로 치지도 않음)."""
    nas, _ = env
    fill(nas, 600)
    cut = weekdays(600)[420]
    for t, c in (("md_daily", "trade_date"), ("md_observation", "obs_date")):
        nas.execute(f"DELETE FROM {t} WHERE {c} < %s AND series_id NOT IN ('IDX.KR.KOSPI','IDX.US.SPX','IDX.US.COMP','IDX.KR.KOSDAQ')", (cut,))
    nas.commit()
    store.build(nas, margin_min=30, dry_run=False, now=5)
    s = service(nas, tmp_path).run_similar({"phase": "post", "date": "2026-12-18"})["similar"]
    assert s["counts"]["limited"] > 0 and s["limited"]
    assert all(c["limited"] and c["coverage"] < 70 for c in s["limited"] if c["date"] < cut)
    assert all(c["coverage"] >= 70 for c in s["cases"])
    x = s["limited"][0]
    assert abs(x["score"] - 50) <= abs(x["raw_score"] - 50)               # 빠진 만큼 중립(50)으로


def test_identical_pattern_scores_highest(world):
    """같은 자료끼리는 100점, 값이 멀수록 낮아진다."""
    nas, _ = world
    b = bundle(nas)
    items, ex = similar.prepare(b, NOW, CFG, similar.weights_for(CFG, "all"))
    assert not ex and len(items) == 24
    for x in items:
        assert x.score(x.i) == pytest.approx(100)
        assert all(0 <= s <= 100 for k in range(300, 400) if (s := x.score(k)) is not None)


def test_type_change_period_and_custom(world):
    _, svc = world
    r = svc.run_similar({"phase": "post", "date": "2026-12-18", "type": "custom", "weights": {"CMD.WTI": 2, "FX.DXY": 1}, "years": 1})["similar"]
    assert all({x["item"] for x in c["items"]} == {"CMD.WTI", "FX.DXY"} for c in r["cases"]) and r["cases"][-1]["date"] >= "2025-12-18"
    for bad in ({"years": 2}, {"type": "x"}, {"min_coverage": 5}, {"weights": 3, "type": "custom"}, {"from": "2026-01-01", "to": "2025-01-01"}, {"date": "2027-01-01"}):
        with pytest.raises(ValueError):
            svc.run_similar(bad)


def test_paths_do_not_show_current_future(world):
    _, svc = world
    s = svc.run_similar({"phase": "pre", "date": "2026-10-01"})["similar"]
    cur = s["current_paths"]["IDX.KR.KOSPI"]
    assert cur["from"] + len(cur["y"]) == 1 and cur["y"][-1] == 100 and cur["date0"] < "2026-10-01"
    p = s["cases"][0]["paths"]
    assert p["IDX.KR.KOSPI"]["from"] == -20 and len(p["IDX.KR.KOSPI"]["y"]) == 41 and p["RATE.US.UST10Y"]["mode"] == "bp"
    assert all(c["events"] == [] for c in s["cases"])


def test_external_brief_withholds_unpermitted(world, tmp_path):
    nas, svc = world
    r = svc.run_similar({"phase": "post", "date": "2026-12-18"})
    key = r["similar"]["cache"]["key"]
    inn, out = svc.brief(key, external=False), svc.brief(key, external=True)
    assert inn["changes"] and inn["similar"][0]["score"] and inn["stats"]
    assert out["changes"] == [] and out["features"] == [] and out["axes"] == [] and out["stats"] == {}      # 허용 확인 없음 → 전부 차단
    assert set(out["similar"][0]) == {"rank", "date", "span"} and out["permission"]["similarity_withheld"] and out["sent"] is False
    some = brief.build(r["state"], r["similar"], external=True, permitted=lambda s, p: s.startswith("RATE."))
    assert some["changes"] and all(c["series_id"].startswith("RATE.") for c in some["changes"])


def test_outage_uses_last_result(world):
    _, svc = world
    svc.run_similar({"phase": "post", "date": "2026-12-18"})
    svc.md.up = False
    assert svc.latest_similar()["similar"]["cases"]
    svc.bundle = None
    with pytest.raises(NotReady):
        svc.run_similar({"phase": "pre", "date": "2026-12-18"})
