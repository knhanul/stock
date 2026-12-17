"""서비스 엔진 시험(합성 전용). CLAUDE.md 회귀 표, 시점 정합성, 시장·발굴·관찰·이야기·연구소·실험·재생·일괄 검증·AI."""

import copy

import pytest

from stockapp import ai, batch, discovery, experiment, lab, monitor, replay, story
from stockapp.db import Database
from stockapp.engine.conditions import analyze
from stockapp.engine.evaluate import engine_for, evaluate_at, signals
from stockapp.engine.indicators import node_key
from stockapp.market import MarketView, theme_detail
from stockapp.repo import Ctx, Feed, Repo
from stockapp.settings import Settings
from stockapp.timeutil import at

D = "2026-12-17"


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    db = Database("sqlite", path=str(tmp_path_factory.mktemp("sa") / "t.db"))
    r = Repo(db)
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def C(i, ind, cmp, v, **kw):
    return {"op": "CMP", "id": i, "ind": ind, "cmp": cmp, "value": v, **kw}


def spec(root):
    return {"name": "t", "root": root}


# ------------------------------------------------------------ CLAUDE.md 회귀 표
def test_duplicate_merged_ge2_ge3():
    a = analyze(spec({"op": "AND", "id": "g", "args": [C("a", "rel_volume_1m", ">=", 2), C("b", "rel_volume_1m", ">=", 3)]}))
    assert a["status"] == "valid"
    assert a["merged"] and "3" in str(a["merged"][0])


def test_range_merge_3_10_and_5_15_gives_5_10():
    a = analyze(spec({"op": "AND", "id": "g", "args": [C("a", "change_pct", ">=", 3), C("b", "change_pct", "<=", 10),
                                                         C("c", "change_pct", ">=", 5), C("d", "change_pct", "<=", 15)]}))
    assert a["status"] == "valid"
    txt = str(a["merged"])
    assert "5" in txt and "10" in txt


@pytest.mark.parametrize("args", [
    [C("a", "change_pct", ">", 3), C("b", "change_pct", "<=", 3)],
    [C("a", "rsi", ">=", 70), C("b", "rsi", "<=", 30)],
])
def test_conflicts_blocked(args):
    a = analyze(spec({"op": "AND", "id": "g", "args": args}))
    assert a["status"] == "conflict" and a["conflicts"]


def test_then_or_and_timeframes_allowed():
    then = {"op": "THEN", "id": "p", "steps": [{"cond": C("a", "change_pct", ">", 3)}, {"cond": C("b", "change_pct", "<=", 3), "within_min": 10}]}
    assert analyze(spec(then))["status"] == "valid"
    assert analyze(spec({"op": "OR", "id": "g", "args": [C("a", "change_pct", ">", 3), C("b", "change_pct", "<=", 3)]}))["status"] == "valid"
    tf = {"op": "AND", "id": "g", "args": [C("a", "rsi", ">=", 70, params={"timeframe": "1m"}), C("b", "rsi", "<=", 30, params={"timeframe": "5m"})]}
    assert analyze(spec(tf))["status"] == "valid"


def test_missing_exec_strength_is_unknown_and_no_alert(repo):
    s = spec({"op": "AND", "id": "g", "args": [C("a", "exec_strength", ">=", 120), C("b", "rel_volume_1m", ">=", 2)]})
    a = analyze(s)
    assert a["status"] == "data_missing"
    r = evaluate_at(repo, Ctx(D, at(D, "09:30")), s, "900402")
    assert r["status"] == "평가 불가" and r["alert_allowed"] is False


def test_unknown_indicator_invalid():
    assert analyze(spec(C("a", "nope", ">=", 1)))["status"] == "invalid"


# ------------------------------------------------------------ 지표·시점
def test_node_computed_once(repo):
    e = engine_for(repo, D)
    k = node_key("vwap", "900402")
    e.series(k)
    n = e.computed
    e.series(k)
    assert e.computed == n


def test_or_high_not_available_before_window(repo):
    e = engine_for(repo, D)
    s = e.series(node_key("or_high", "900402", {"window": 5}))
    assert all(v is None for v in s[:4]) and s[4] is not None


def test_future_bars_not_visible(repo):
    ctx = Ctx(D, at(D, "09:15:30"))
    b = story.build(repo, ctx, "900402")
    assert b["bars"] and b["bars"][-1]["t"] <= "09:14"
    assert all(e["t"] <= "09:15" for e in b["events"])


def test_story_sentences_match_claude_example(repo):
    b = story.build(repo, Ctx(D, at(D, "09:30")), "900402")
    texts = [s["text"] for s in b["scenes"]]
    assert texts[0] == "처음 5분 동안 10,000원에서 10,300원 사이를 움직였습니다."
    assert "기준선" in texts[1]
    assert b["state_now"] == "충족"


# ------------------------------------------------------------ 시장
def test_market_numbers_match_evidence(repo):
    snap = MarketView(repo, Ctx(D, at(D, "09:40"))).snapshot()
    ev = snap["evidence"]
    assert ev["E-up"]["value"] == snap["breadth"]["up"]
    assert ev["E-val"]["value"] == snap["trade_value"]["cum"]
    for s in snap["commentary"]:
        assert all(e in ev for e in s["evidence"])
    # 거래대금은 종목당 1회(테마 중복 합산 없음): 테마 점유율 합이 1을 넘을 수 있지만 시장 합계는 종목 합과 같다
    mv = MarketView(repo, Ctx(D, at(D, "09:40:02")))
    snap2 = mv.snapshot()
    syms = mv.observed(mv.i)
    assert len(syms) == len(set(syms))
    assert snap2["trade_value"]["cum"] == sum(engine_for(repo, D).value(node_key("value_cum", s), mv.sym_idx(s, mv.i)) or 0 for s in syms)


def test_scope_top_n_label(repo):
    snap = MarketView(repo, Ctx(D, at(D, "10:00")), "top:10").snapshot()
    assert snap["scope"]["full_market"] is False and "전체 시장 아님" in snap["scope"]["label"]


def test_single_stock_spike_is_not_spread(repo):
    for i in range(10, 380, 30):
        th = MarketView(repo, Ctx(D, at(D, "09:00") + 60 * i + 62)).themes(i)
        for t in th:
            if t["state"] in ("확산", "주도"):
                assert not t["single_stock_concentration"] or t["up2"] >= 3


def test_empty_and_disconnected_feed(repo):
    snap = MarketView(repo, Ctx(D, at(D, "10:00"), Feed("empty"), "live")).snapshot()
    assert snap["status"] != "ok"
    ctx = Ctx(D, at(D, "10:00"), Feed("disconnected", 0, at(D, "09:40")), "live")
    assert repo.feed_status(ctx)["state"] == "끊김"
    assert repo.feed_status(Ctx(D, at(D, "10:00"), Feed("delayed", 180), "live"))["state"] == "지연"
    # 과거 날짜 재생은 피드 장면 영향 없음
    assert repo.feed_status(Ctx("2026-12-10", at("2026-12-10", "10:00"), Feed("empty"), "replay"))["state"] == "정상"


def test_theme_membership_point_in_time(repo):
    before = repo.members("T04", "2026-12-09", at("2026-12-09", "10:00"))
    after = repo.members("T04", "2026-12-10", at("2026-12-10", "10:00"))
    assert "900506" not in before and "900506" in after
    assert theme_detail(repo, Ctx("2026-12-09", at("2026-12-09", "10:00")), "T04")["theme"]["members_total"] == len(before)


# ------------------------------------------------------------ 발굴
def test_discovery_reproducible_snapshot(repo):
    ctx = Ctx(D, at(D, "09:30"))
    a = discovery.discover(repo, ctx)
    b = discovery.discover(repo, ctx)
    assert [c["symbol"] for c in a["candidates"]] == [c["symbol"] for c in b["candidates"]]
    s1 = discovery.save_snapshot(repo, ctx, discovery.Filters())
    s2 = discovery.save_snapshot(repo, ctx, discovery.Filters())
    assert s1["payload_hash"] == s2["payload_hash"] and s2["reproduced"]
    kinds = {x["kind"] for x in a["excluded"]}
    assert {"ETF", "미분류"} <= kinds


# ------------------------------------------------------------ 관찰·알림
def test_monitor_alert_once_and_hold_on_delay(repo):
    w = monitor.add_watch(repo, "900402", "builtin:orb_story", 1, D)
    assert monitor.add_watch(repo, "900402", "builtin:orb_story", 1, D)["existing"]
    ctx = Ctx(D, at(D, "09:40"))
    m1 = monitor.monitor(repo, ctx)
    m2 = monitor.monitor(repo, ctx)
    keys1 = {a["alert_key"] for a in m1["alerts"]}
    assert keys1 == {a["alert_key"] for a in m2["alerts"]}
    assert all(a["channel"] == "local" and a["delivered"] == 0 for a in m1["alerts"])
    it = next(i for i in monitor.monitor(repo, Ctx(D, at(D, "09:40"), Feed("delayed", 600), "live"))["items"] if i["watch_id"] == w["watch_id"])
    assert it["evaluation"]["alert_allowed"] is False


def test_halted_symbol_shows_no_trade(repo):
    from stockapp.engine.evaluate import symbol_data_state

    st = symbol_data_state(repo, Ctx(D, at(D, "13:10")), "900203")
    assert st["state"] in ("무체결", "수신 공백")


# ------------------------------------------------------------ 연구소
def test_lab_versions_restore_conflict(repo):
    base = lab.get(repo, "builtin:orb5")
    r = lab.create(repo, "내 시험", base["spec"])
    sid = r["strategy_id"]
    s2 = copy.deepcopy(base["spec"])
    s2["root"]["args"][1]["value"] = 3.0
    ok = lab.save_version(repo, sid, s2, base_version=1)
    assert ok["ok"] and ok["version"] == 2
    stale = lab.save_version(repo, sid, base["spec"], base_version=1)
    assert not stale["ok"] and "충돌" in stale["reason"]
    rs = lab.restore(repo, sid, 1)
    assert rs["version"] == 3 and lab.get(repo, sid, 3)["spec_hash"] == lab.get(repo, sid, 1)["spec_hash"]
    cmp = lab.compare(repo, sid, 1, 2)
    assert cmp["conditions"] and cmp["conditions"][0]["change"] == "변경"
    bad = copy.deepcopy(base["spec"])
    bad["root"] = {"op": "AND", "id": "g", "args": [C("a", "change_pct", ">", 3), C("b", "change_pct", "<=", 3)]}
    v = lab.save_version(repo, sid, bad, base_version=3)
    with pytest.raises(lab.Blocked):
        lab.runnable(repo, sid, v["version"])


# ------------------------------------------------------------ 실험
def test_experiment_costs_and_signal_vs_fill(repo):
    r = experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:orb5", save=False)
    t = r["trades"][0]
    assert t["fill_i"] > t["signal_i"]
    assert t["net"] < t["gross"] and t["fees"] > 0
    r2 = experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:orb5", save=False)
    assert r["result_hash"] == r2["result_hash"]
    free = experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:orb5", save=False,
                          cost=experiment.CostModel(commission_bps=0, sell_tax_bps=0, slippage_ticks=0))
    assert free["summary"]["total_net"] > r["summary"]["total_net"]


def test_experiment_blocked_and_unlisted_days(repo):
    assert experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:exec_strength")["status"] == "차단"
    r = experiment.run(repo, symbol="900611", date_from="2026-12-01", date_to=D, strategy_id="builtin:orb5", save=False)
    assert any("상장 전" in s["reason"] for s in r["skipped_days"])


def test_partial_fill_with_low_participation(repo):
    r = experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:orb5", save=False, capital=5_000_000_000,
                       fill=experiment.FillModel(max_participation=0.01, fill_bars=1))
    t = r["trades"][0]
    assert t["qty"] < t["qty_wanted"] and any("부분" in f for f in t["flags"])


def test_future_mutation_does_not_change_past_signal(repo):
    s = lab.get(repo, "builtin:orb5")["spec"]
    tr = replay.TruncatedRepo(repo, D, at(D, "09:20"))
    sig_trunc = signals(tr, s, "900402", D, upto=19)
    sig_full = signals(repo, s, "900402", D, upto=19)
    assert sig_trunc == sig_full


# ------------------------------------------------------------ 재생·일괄
def test_replay_record_verify_match(repo):
    r = replay.record(repo, D, "builtin:orb_story", ["900402", "900401"], until_m=40)
    v = replay.verify(repo, r["rec_id"])
    assert v["match"] is True and not v["mismatches"]


def test_replay_events_and_gaps(repo):
    ev = replay.events(repo, "2026-12-10")
    assert any(e["kind"] == "gap" for e in ev)
    f = replay.frame(repo, "2026-12-10", at("2026-12-10", "09:40"))
    assert f["gaps"] == []  # 공백(10:30)은 아직 일어나지 않음


def test_batch_reproducible_and_split(repo):
    a = batch.run(repo, strategy_id="builtin:orb5", date_from="2026-12-08", date_to=D, split_date="2026-12-14", save=False)
    b = batch.run(repo, strategy_id="builtin:orb5", date_from="2026-12-08", date_to=D, split_date="2026-12-14", save=False)
    assert a["result_hash"] == b["result_hash"]
    assert set(a["periods"]) == {"개발", "검증"}
    assert all(t["period"] == ("개발" if t["date"] < "2026-12-14" else "검증") for t in a["trades"])
    assert "편향" in a["biased_comparison"]["label"]


# ------------------------------------------------------------ AI
@pytest.mark.parametrize("mode,accepted", [("echo", True), ("change_number", False), ("add_cause", False), ("slow", False),
                                            ("error", False), ("down", False), ("empty", False), ("late", False)])
def test_ai_adapter_validation(repo, mode, accepted):
    s = Settings(ai_enabled=True, ai_endpoint="mock://x", ai_timeout_s=0.2)
    r = ai.explain_market(repo, Ctx(D, at(D, "09:40")), s, transport=ai.MockTransport(mode))
    assert r["ai_used"] is accepted
    assert r["text"]  # 실패해도 기본 해설로 대체


def test_ai_disabled_by_default(repo):
    r = ai.explain_market(repo, Ctx(D, at(D, "09:40")), Settings())
    assert r["ai_used"] is False and "꺼짐" in r["ai_status"]
