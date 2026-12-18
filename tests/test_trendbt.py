"""추세 백테스트(지연 재현) 시험. 외부 통신 없음."""

from __future__ import annotations

import time

import pytest

from stockapp.db import Database
from stockapp.live.tossstore import TossStore
from stockapp.settings import Settings
from stockapp.trendbt import Params, TrendBacktester, day_features, evaluate

D1, D2, D3 = "2026-12-15", "2026-12-16", "2026-12-17"


def bars(date, s, *, step, vol, t_to=931, start=1000, spike=None):
    out, c = [], start
    for t in range(541, t_to + 1):
        h = c + 5 if not (spike and spike[0] <= t <= spike[1]) else c * 2
        out.append((date, s, t, c, h, c - 5, c, vol, c * vol, "krx", 0))
        c += step
    return out


def setup(tmp_path, *, spike=None):
    db = Database("sqlite", path=str(tmp_path / "main.db"))
    db.execute("CREATE TABLE symbols (symbol TEXT, name TEXT, kind TEXT)")
    db.execute("CREATE TABLE theme_membership (theme_id TEXT, symbol TEXT, valid_from TEXT, valid_to TEXT, known_at INTEGER)")
    syms = [f"{i:06d}" for i in range(1, 31)]
    db.executemany("INSERT INTO symbols VALUES (?,?,?)", [(s, f"N{s}", "stock") for s in syms])
    db.executemany("INSERT INTO theme_membership VALUES (?,?,?,?,?)", [("UP", s, "2020-01-01", None, 0) for s in syms[:10]])
    ts = TossStore(str(tmp_path / "toss.db"))
    rows = []
    for i, s in enumerate(syms):
        for d in (D1, D2):
            rows += bars(d, s, step=0, vol=500)
        up = i < 20
        rows += bars(D3, s, step=1 if up else -1, vol=200000, spike=spike if i == 0 else None)
    ts.write_1m(rows)
    return db, syms


def test_day_features_delay_and_forward(tmp_path):
    db, syms = setup(tmp_path)
    p = Params(delay_min=15, step_min=10, start="10:00", end="10:20")
    kinds = {s: "stock" for s in syms}
    d = day_features(str(tmp_path / "toss.db"), db, D3, p, kinds=kinds, names={})
    assert d["prev_days"] == 2 and [tm["t"] for tm in d["times"]] == [600, 610, 620]
    tm = d["times"][0]
    assert tm["n_liquid"] == 30 and tm["state"] == "허용"                     # 상승 20/30, VWAP 위 20/30
    it = {x["symbol"]: x for x in tm["items"]}[syms[0]]
    assert it["lag"] == 15 and it["ref_days"] == 2 and it["rv"] is None       # 과거 5일 미만 → 평소 대비 없음
    # 진입 = 601 종가(1000+60), 60분 뒤 = 661 종가
    assert it["entry"] == 1060 and it["fwd"]["60"] == round((1120 / 1060 - 1) * 100, 3)
    assert it["fwd"]["close"] == round((1390 / 1060 - 1) * 100, 3)


def test_no_lookahead_after_delay(tmp_path):
    """t−지연 뒤의 봉(현재가 봉 제외)을 바꿔도 t 시점 지표는 같아야 한다."""
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir(), b.mkdir()
    db_a, syms = setup(a)
    db_b, _ = setup(b, spike=(590, 598))                                     # 10:00 평가의 t−15=585 뒤, t=600 전
    p = Params(delay_min=15, step_min=10, start="10:00", end="10:00")
    kinds = {s: "stock" for s in syms}
    fa = day_features(str(a / "toss.db"), db_a, D3, p, kinds=kinds, names={})["times"][0]["items"]
    fb = day_features(str(b / "toss.db"), db_b, D3, p, kinds=kinds, names={})["times"][0]["items"]
    pick = lambda xs: {k: v for k, v in next(x for x in xs if x["symbol"] == syms[0]).items() if k not in ("fwd", "entry")}  # noqa: E731
    assert pick(fa) == pick(fb)


def test_evaluate_conditions_regime_and_samples(tmp_path):
    db, syms = setup(tmp_path)
    p = Params(delay_min=15, step_min=10, start="10:00", end="10:20")
    kinds = {s: "stock" for s in syms}
    d = day_features(str(tmp_path / "toss.db"), db, D3, p, kinds=kinds, names={})
    r = evaluate([d], {"ret30_min": 0.5, "regimes": ["허용"], "once_per_day": True}, names={})
    assert r["signals"] == 20 and r["symbols"] == 20                          # 오르는 20종목, 하루 한 번
    assert r["summary"]["60"]["avg"] > 0 and r["baseline"]["60"]["n"] == 90   # 기준선 = 3시각 × 30종목
    assert r["history_days"] == {"20일 이상": 0, "5~19일": 0, "5일 미만": 20} and r["rv_missing"] == 20
    assert evaluate([d], {"ret30_min": 0.5, "regimes": ["차단"]}, names={})["signals"] == 0
    assert evaluate([d], {"ret30_min": 0.5, "min_ref_days": 5}, names={})["signals"] == 0
    r2 = evaluate([d], {"top_n": 3, "once_per_day": False}, names={})
    assert r2["signals"] == 9


def test_backtester_run_and_cache(tmp_path):
    db, syms = setup(tmp_path)
    s = Settings(mode="live", data_dir=str(tmp_path))
    bt = TrendBacktester(s, db)
    assert [x["date"] for x in bt.available_days()] == [D1, D2, D3]
    run = bt.start({"date_from": D3, "date_to": D3, "start": "10:00", "end": "10:20", "ret30_min": 0.5})
    for _ in range(100):
        if bt.get(run["id"])["status"] != "running":
            break
        time.sleep(0.05)
    g = bt.get(run["id"])
    assert g["status"] == "done" and g["result"]["signals"] == 20 and g["params"]["regimes"] is None
    assert bt.list()[0]["signals"] == 20
    with pytest.raises(ValueError):
        bt.start({"date_from": "2026-01-01", "date_to": "2026-01-02"})
    with pytest.raises(ValueError):
        Params(delay_min=5)
