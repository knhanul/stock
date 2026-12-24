"""UX-04: 종목 장면 차트 공통화. 요청 기준(종목·전략·버전·시각·초안), 다섯 장면, 미지원 전략은 예시로 대체하지 않음,
관찰 화면과 같은 판정, 미래 자료 차단, 편집 초안(5분→15분, 2배→2.5배) 반영."""

import copy
import json

import pytest
from test_ux00 import FutureMutated

from stockapp import lab, monitor, story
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


def B(repo, sid, t="10:30", symbol="900402", version=None, **kw):
    g = lab.get(repo, sid, version)
    return story.build_for(repo, Ctx(D, at(D, t)), symbol, g["spec"], strategy_id=sid, version=g["version"], name=g["name"], **kw)


def test_orb_five_scenes_in_order_with_evidence(repo):
    s = B(repo, "builtin:orb_story")
    assert s["supported"] and [x["key"] for x in s["scenes"]] == ["price", "volume", "trigger", "hold", "now"]
    assert "처음 5분 동안 10,000원에서 10,300원 사이" in s["scenes"][0]["text"]  # CLAUDE.md 예시 문장 유지
    for sc in s["scenes"]:
        assert sc["title"] and "layers" in sc and "evidence" in sc and ("t" in sc)
        assert sc["text"] or sc["reason"]  # 자료가 없으면 사유
    assert s["request"] == {"symbol": "900402", "strategy_id": "builtin:orb_story", "version": 1, "as_of_kst": s["cursor_kst"], "draft": False, "example": False}


@pytest.mark.parametrize("sid", ["builtin:orb5", "builtin:vwap_cross", "builtin:pullback_rebound", "builtin:theme_corise"])
def test_other_supported_strategies_not_fixed_to_orb(repo, sid):
    s = B(repo, sid)
    assert s["supported"] and s["strategy_id"] == sid
    assert s["spec_name"] == lab.get(repo, sid)["name"]
    if sid == "builtin:vwap_cross":
        assert s["range"] is None and "VWAP" in s["scenes"][0]["text"]
        assert s["scenes"][1]["ready"] is False and "거래량 조건이 없습니다" in s["scenes"][1]["reason"]


def test_unsupported_strategy_is_not_replaced_by_example(repo):
    s = B(repo, "builtin:exec_strength")
    assert s["supported"] is False and s["strategy_id"] == "builtin:exec_strength" and s["symbol"] == "900402"
    assert all(not sc["ready"] and "예시로 대체하지 않습니다" in sc["reason"] for sc in s["scenes"])
    assert s["events"] == [] and s["judgement"] is None


@pytest.mark.parametrize("sid", ["builtin:orb5", "builtin:orb_story", "builtin:pullback_rebound"])
@pytest.mark.parametrize("t", ["09:15", "09:20", "10:30"])
def test_judgement_matches_watch(repo, sid, t):
    w = monitor.add_watch(repo, "900402", sid, 1, D)
    m = monitor.monitor(repo, Ctx(D, at(D, t), Feed(), mode="live"))
    item = next(i for i in m["items"] if i["watch_id"] == w["watch_id"])
    s = B(repo, sid, t)
    assert s["judgement"]["status"] == item["evaluation"]["status"]
    assert s["judgement"]["progress"] == item["evaluation"]["progress"]
    assert s["scenes"][4]["evidence"]["status"] == item["evaluation"]["status"]


@pytest.mark.parametrize("t", ["09:21", "10:00"])
def test_no_future_information(repo, t):
    mut = FutureMutated(repo, D, at(D, t))
    for sid in ("builtin:orb_story", "builtin:orb5"):
        a, b = B(repo, sid, t), B(mut, sid, t)
        assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
        k = a["cursor_index"]
        assert all(x["i"] <= k for x in a["bars"]) and all(e["i"] <= k for e in a["events"])


def test_user_v2_and_draft_knobs(repo):
    base = lab.get(repo, "builtin:orb5")["spec"]
    c = lab.create(repo, "내 ORB", base)
    sid = c["strategy_id"]
    v1 = B(repo, sid)
    kn = {k["kind"]: k for k in v1["knobs"]}
    assert kn["window"]["value"] == 5 and kn["value"]["value"] == 2.0
    # 초안: 5분 → 15분, 2배 → 2.5배 (knob 경로로 수정)
    spec = copy.deepcopy(base)

    def put(root, path, v):
        cur = root
        for p in path[:-1]:
            cur = cur[p]
        cur[path[-1]] = v

    for p in kn["window"]["paths"]:
        put(spec["root"], p, 15)
    vk = next(k for k in v1["knobs"] if k["kind"] == "value" and "거래량" in k["label"])
    for p in vk["paths"]:
        put(spec["root"], p, 2.5)
    d = story.build_for(repo, Ctx(D, at(D, "10:30")), "900402", spec, strategy_id=sid, version=1, draft=True)
    assert d["draft"] and "처음 15분 동안" in d["scenes"][0]["text"]
    assert {k["kind"]: k["value"] for k in d["knobs"] if k["kind"] in ("window",)} == {"window": 15}
    # 저장하면 v2, 다시 열면 같은 값
    r = lab.save_version(repo, sid, spec, base_version=1)
    assert r["ok"] and r["version"] == 2
    v2 = B(repo, sid, version=2)
    assert "처음 15분 동안" in v2["scenes"][0]["text"] and v2["version"] == 2
    assert any(k["value"] == 2.5 for k in v2["knobs"])
    assert B(repo, sid, version=1)["scenes"][0]["text"].startswith("처음 5분")  # 저장한 v1은 그대로


def test_orb_story_window_knob_merges_all_refs(repo):
    s = B(repo, "builtin:orb_story")
    w = [k for k in s["knobs"] if k["kind"] == "window"]
    assert len(w) == 1 and len(w[0]["paths"]) == 3  # 돌파 기준·거리·무효 조건이 같은 범위


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import load

    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("ux04app")), live_start_hhmm="09:20")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0), raise_server_exceptions=False)


def test_api_story_by_strategy_and_draft(client):
    r = client.get(f"/api/story/900402?date={D}&t=10:30&sid=builtin:vwap_cross").json()["data"]
    assert r["strategy_id"] == "builtin:vwap_cross" and r["supported"]
    legacy = client.get(f"/api/story/900402?date={D}&t=10:30&or_window=15").json()["data"]
    assert legacy["params"]["or_window"] == 15  # 기존 매개변수 호환
    spec = client.get("/api/strategy?sid=builtin:orb5").json()["data"]["spec"]
    spec["root"]["args"][1]["value"] = 2.5
    d = client.post("/api/story/900402", json={"spec": spec, "sid": "builtin:orb5", "base_version": 1, "date": D, "t": "10:30"}).json()["data"]
    assert d["draft"] and any(k["value"] == 2.5 for k in d["knobs"])
    assert client.post("/api/story/900402", json={"spec": {}}).status_code == 400
