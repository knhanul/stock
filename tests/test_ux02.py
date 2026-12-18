"""UX-02: 오늘의 시장 이야기·테마 움직임 유형·주요 변화 시간표·테마 상세(단계·역할·구성 수)."""

import re

import pytest

from stockapp import lab
from stockapp.db import Database
from stockapp.engine.indicators import fmt_num
from stockapp.market import MarketView, theme_detail
from stockapp.repo import Ctx, Repo
from stockapp.timeutil import at

D = "2026-12-17"


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    r = Repo(Database("sqlite", path=str(tmp_path_factory.mktemp("ux02") / "t.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def snap(repo, t, d=D, scope="full"):
    return MarketView(repo, Ctx(d, at(d, t), scope=scope), scope).snapshot()


def test_single_stock_spike_vs_broad_rise_explained_differently(repo):
    a = snap(repo, "09:30")
    b = snap(repo, "10:30")
    conc = [t for t in a["themes"] if t["movement"]["kind"] == "일부 종목 쏠림"]
    spread = [t for t in b["themes"] if t["movement"]["kind"] == "상승 확산"]
    assert conc and spread
    assert "한 종목" in conc[0]["movement"]["text"] and "함께 오르는 것은 아닙니다" in conc[0]["movement"]["text"]
    assert "여러 종목이 함께" in spread[0]["movement"]["text"]
    assert a["story"]["kind"] == "한 종목 쏠림" and "확산 아님" in a["story"]["headline"]
    assert b["story"]["kind"] == "테마 확산"


def test_story_numbers_match_raw(repo):
    s = snap(repo, "10:30")
    r1 = s["story"]["reasons"][0]["text"]
    assert fmt_num(s["index"]["change_pct"], "%") in r1
    assert f"오른 종목 {s['breadth']['up']}개" in r1 and f"내린 종목 {s['breadth']['down']}개" in r1
    assert s["evidence"]["E-up"]["value"] == s["breadth"]["up"]
    t = next(t for t in s["themes"] if t["movement"]["kind"] == "상승 확산")
    ev = t["movement"]["evidence"]
    assert ev["up"] == t["up"] and ev["observed"] == t["members_observed"]
    assert f"{t['members_observed']}종목 중" in t["movement"]["text"] and f" {t['up']}종목이 오르고({t['breadth']:.0%})" in t["movement"]["text"]
    assert set(s["story"]["reasons"][1]["evidence"]) <= set(s["evidence"])


def test_partial_observation_not_called_full_market(repo):
    s = snap(repo, "10:30", scope="top:10")
    assert s["scope"]["full_market"] is False
    assert "전체 시장 아님" in s["story"]["reasons"][0]["text"]
    assert "합성 시장에서" not in " ".join(x["text"] for x in s["commentary"])


def test_market_value_dedup_multi_theme(repo):
    s = snap(repo, "10:30")
    mv = MarketView(repo, Ctx(D, at(D, "10:30")))
    i = mv.i
    uniq = sum(mv.v("value_cum", x, mv.sym_idx(x, i)) or 0 for x in set(mv.observed(i)))
    assert s["value_dedup"]["market_total"] == uniq == s["trade_value"]["cum"]
    multi = [x for x in mv.stocks if len(repo.themes_of(x, D, at(D, "10:30"))) > 1]
    if multi:
        assert s["value_dedup"]["theme_sum"] > s["value_dedup"]["market_total"] - 1


def test_no_prev_day_comparison_held(repo):
    first = repo.days()[0]
    s = snap(repo, "10:30", d=first)
    assert s["trade_value"]["ratio"] is None and "보류" in s["story"]["prev_compare"]


def test_timeline_items_known_at_that_time(repo):
    s = snap(repo, "11:30")
    assert s["timeline"]
    for x in s["timeline"]:
        assert re.match(r"\d\d:\d\d", x["t"]) and x["avail_kst"] and x["avail_kst"] <= f"{D} 11:30:00"
    # 이전 시각 화면에는 이후 변화가 없다
    early = snap(repo, "09:30")
    assert all(x["t"] <= "09:30" for x in early["timeline"])


def test_theme_detail_stages_roles_counts(repo):
    d = theme_detail(repo, Ctx(D, at(D, "10:30")), "T04")
    states = [x["state"] for x in d["stages"]]
    assert states == ["잠잠", "움직임 감지", "확산", "주도", "약화", "소멸"]
    seen = {h["state"] for h in d["theme"]["state_history"]}
    assert all(x["observed"] == (x["state"] in seen) for x in d["stages"])
    assert sum(1 for x in d["stages"] if x["current"]) == 1
    assert d["current_state"]["minutes"] >= 1
    c = d["counts"]
    assert c["total"] >= c["observed"] >= c["valid"]
    r = d["roles"]
    assert r["top_value"]["symbol"] == max(d["members"], key=lambda m: m["value_cum"] or 0)["symbol"]
    assert r["top_gain"]["change_pct"] == max(m["change_pct"] for m in d["members"] if m["change_pct"] is not None)
    assert set(d["changes"]["recent_pp"]) == {1, 3, 5} or set(d["changes"]["recent_pp"]) == {"1", "3", "5"}
