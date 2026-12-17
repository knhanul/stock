"""UX-03: 종목 발견 이야기·빠른 필터·관찰 요약(근접 기준·중복 없는 합계)·지연 중 알림 보류·해제 되돌리기."""

import pytest

from stockapp import discovery, lab, monitor
from stockapp.db import Database
from stockapp.repo import Ctx, Feed, Repo
from stockapp.timeutil import at

D = "2026-12-17"


@pytest.fixture()
def repo(tmp_path):
    r = Repo(Database("sqlite", path=str(tmp_path / "t.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def live(t, feed=None):
    return Ctx(D, at(D, t), feed or Feed(), mode="live")


def test_watch_counts_0_1_12(repo):
    m = monitor.monitor(repo, live("10:00"))
    assert m["summary"]["전체"] == 0 and m["items"] == []
    monitor.add_watch(repo, "900402", "builtin:orb5", 1, D)
    m = monitor.monitor(repo, live("10:00"))
    assert m["summary"]["전체"] == 1
    syms = [s for s in repo.listed_on(D) if repo.symbols()[s]["kind"] == "stock"][:11]
    for s in syms:
        if s != "900402":
            monitor.add_watch(repo, s, "builtin:orb5", 1, D)
    monitor.add_watch(repo, syms[-1], "builtin:orb_story", 1, D)
    m = monitor.monitor(repo, live("10:00"))
    n = m["summary"]["전체"]
    assert n == len(m["items"]) >= 12
    # 한 관찰은 한 칸에만: 칸 합 = 전체
    assert sum(v for k, v in m["summary"].items() if k != "전체") == n
    assert "우선순위" in m["bucket_rule"] and "추정하지 않음" in m["near_rule"]


def test_same_symbol_different_strategies(repo):
    a = monitor.add_watch(repo, "900402", "builtin:orb5", 1, D)
    b = monitor.add_watch(repo, "900402", "builtin:orb_story", 1, D)
    assert a["watch_id"] != b["watch_id"]
    m = monitor.monitor(repo, live("09:20"))
    st = {(i["strategy_id"], i["state"], i["bucket"]) for i in m["items"]}
    assert ("builtin:orb_story", "형성 중", "근접") in st and ("builtin:orb5", "결과 추적", "충족") in st
    ws = monitor.watches_for(repo, "900402", D)
    assert {w["strategy_id"] for w in ws} == {"builtin:orb5", "builtin:orb_story"}


def test_no_new_alert_during_delay_and_resume_after_reconnect(repo):
    monitor.add_watch(repo, "900402", "builtin:orb5", 1, D)
    m = monitor.monitor(repo, live("09:30", Feed("delayed", 900)))
    assert all(i["bucket"] == "지연" for i in m["items"])
    assert m["alerts"] == [] and repo.db.query("SELECT * FROM alerts") == []
    m2 = monitor.monitor(repo, live("09:30"))  # 재연결(정상) → 그때 판단해 알림
    assert any(a["state"] == "충족" for a in m2["alerts"])
    # 같은 상태 반복 알림은 만들지 않음
    m3 = monitor.monitor(repo, live("09:31"))
    assert len([a for a in m3["alerts"] if a["state"] == "충족"]) == len([a for a in m2["alerts"] if a["state"] == "충족"])


def test_remove_and_undo(repo):
    w = monitor.add_watch(repo, "900402", "builtin:orb5", 1, D)
    monitor.remove_watch(repo, w["watch_id"])
    assert monitor.monitor(repo, live("10:00"))["items"] == []
    assert monitor.restore_watch(repo, w["watch_id"])["restored"] is True
    assert len(monitor.monitor(repo, live("10:00"))["items"]) == 1


def test_symbol_story_origin_and_past_reasons_preserved(repo):
    ctx = Ctx(D, at(D, "11:30"))
    found = [e for e in discovery.history(repo, ctx, discovery.Filters())["events"] if e["action"] == "편입"]
    assert found
    sym = found[0]["symbol"]
    st = discovery.symbol_story(repo, ctx, sym)
    assert st["origin"] == "발굴" and st["first_found"]["t"] == found[0]["t"]
    assert st["first_found"]["reasons"] == found[0]["reasons"]  # 그때 남긴 근거 그대로
    assert st["first_found"]["inputs"]["data_until"] <= found[0]["t"]
    assert len(st["drop_conditions"]) == 3
    never = [s for s in repo.listed_on(D) if repo.symbols()[s]["kind"] == "stock" and s not in {e["symbol"] for e in found}]
    assert discovery.symbol_story(repo, ctx, never[0])["origin"] == "직접 선택"


def test_quick_filters_computable_and_disabled(repo):
    d = discovery.discover(repo, Ctx(D, at(D, "10:30")))
    q = d["quick"]
    assert q["exec_strength"]["available"] is False and "분봉" in q["exec_strength"]["reason"]
    assert all(q[k]["available"] for k in ("value_surge", "theme_spread", "theme_leader", "laggard", "slow_volume"))
    assert q["theme_spread"]["symbols"]  # 10:30 조선 확산
    allrows = {r["symbol"]: r for r in d["candidates"] + d["not_selected"]}
    for s in q["value_surge"]["symbols"]:
        assert allrows[s]["inputs"]["rel_volume_15m"] >= 3 and allrows[s]["inputs"]["value_rank"] <= 10
