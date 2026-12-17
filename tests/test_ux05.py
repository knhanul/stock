"""UX-05: 기법 연구소 편집 경험. 자연어 요약, 입력 위치별 문제(논리 모순·데이터 부족 구분), 잘못된 기간·단위 차단,
사람이 읽는 변경표, 기법 안내(수익률 없음)."""

import copy

import pytest

from stockapp import lab
from stockapp.db import Database
from stockapp.repo import Repo


@pytest.fixture()
def repo(tmp_path):
    r = Repo(Database("sqlite", path=str(tmp_path / "t.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def spec(repo, sid="builtin:orb5"):
    return copy.deepcopy(lab.get(repo, sid)["spec"])


def test_explain_then_and_and(repo):
    s = lab.explain(spec(repo, "builtin:orb_story"))
    assert s[0].startswith("1단계") and "첫 5분 범위 고가" in s[0]
    assert "10분 동안 유지" in s[1] and "15분 안에" in s[1]
    assert s[2].startswith("진행 중 무효") and "처음부터 다시" in s[2]
    assert "손절 -2.0%" in s[-1]
    o = lab.explain(spec(repo))
    assert o[0].startswith("다음이 모두 맞음") and "2.0배 이상" in o[0]


def test_issues_distinguish_conflict_and_missing_data(repo):
    s = spec(repo)
    s["root"] = {"op": "AND", "id": "g", "args": [{"op": "CMP", "id": "a", "ind": "change_pct", "cmp": ">", "value": 3},
                                                 {"op": "CMP", "id": "b", "ind": "change_pct", "cmp": "<=", "value": 3}]}
    c = lab.check(s)
    assert not c["runnable"] and {(i["cond"], i["kind"]) for i in c["issues"]} >= {("a", "논리 모순"), ("b", "논리 모순")}
    s["root"] = {"op": "AND", "id": "g", "args": [{"op": "CMP", "id": "a", "ind": "exec_strength", "cmp": ">=", "value": 120},
                                                 {"op": "CMP", "id": "b", "ind": "rel_volume_1m", "cmp": ">=", "value": 2}]}
    kinds = {i["kind"] for i in lab.check(s)["issues"]}
    assert "데이터 부족" in kinds and "논리 모순" not in kinds


@pytest.mark.parametrize("bad", [0, -5, 2.5, "15"])
def test_bad_window_blocks_with_location(repo, bad):
    s = spec(repo)
    s["root"]["args"][0]["ref"]["params"]["window"] = bad
    c = lab.check(s)
    assert not c["runnable"]
    assert any(i["cond"] == "c1" and i["kind"] == "형식 오류" and "기간" in i["reason"] for i in c["issues"])


def test_unit_mismatch_blocks_with_location(repo):
    s = spec(repo)
    s["root"]["args"][1]["unit"] = "%"
    c = lab.check(s)
    assert not c["runnable"] and any(i["cond"] == "c2" and i["kind"] == "단위 불일치" for i in c["issues"])


def test_broken_spec_does_not_crash(repo):
    for s in ({}, {"root": None}, {"root": {"op": "AND", "id": "g", "args": []}}):
        c = lab.check(s)
        assert not c["runnable"] and c["issues"]


def test_human_readable_diff(repo):
    a = spec(repo, "builtin:orb_story")
    b = copy.deepcopy(a)
    b["root"]["steps"][0]["cond"]["args"][1]["value"] = 2.5
    b["root"]["steps"][1]["hold_min"] = 15
    b["root"]["reset"] = "stop"
    b["exit"]["stop_pct"] = -3.0
    rows = lab.spec_diff(a, b)
    what = {r["what"]: r for r in rows}
    assert what["조건 s1b"]["after"].endswith("2.5배 이상")
    assert what["2단계 유지 시간(분)"]["before"] == "10" and what["2단계 유지 시간(분)"]["after"] == "15"
    assert what["무효 후"]["after"] == "stop" and what["청산 손절(%)"]["after"] == "-3.0"
    assert lab.spec_diff(a, a) == []


def test_not_preserved_through_save(repo):
    s = spec(repo)
    s["root"]["args"].append({"op": "NOT", "id": "n1", "arg": {"op": "CMP", "id": "n1a", "ind": "change_pct", "cmp": ">=", "value": 10}})
    c = lab.create(repo, "NOT 보존", s)
    got = lab.get(repo, c["strategy_id"])["spec"]
    assert any(a.get("op") == "NOT" for a in got["root"]["args"])
    assert any("다음이 아님" in x for x in lab.explain(got))


def test_guide_has_no_return_numbers(repo):
    for sid in ("builtin:orb5", "builtin:orb_story", "builtin:theme_corise"):
        g = lab.guide(repo, sid)
        assert g["purpose"] and g["needs"] and "수익률은 표시하지 않습니다" in g["no_returns"]
        assert not ({"win_rate", "avg_return", "returns", "pnl"} & set(g))
    assert lab.guide(repo, "builtin:orb5")["ok_example"] and lab.guide(repo, "builtin:orb5")["bad_example"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import load

    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("ux05app")), live_start_hhmm="09:20")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0), raise_server_exceptions=False)


def test_api_check_diff_guide_and_conflict(client):
    sp = client.get("/api/strategy?sid=builtin:orb5").json()["data"]["spec"]
    c = client.post("/api/lab/check", json={"spec": sp}).json()["data"]
    assert c["runnable"] and c["summary"] and c["knobs"]
    sp2 = copy.deepcopy(sp)
    sp2["root"]["args"][1]["value"] = 2.5
    d = client.post("/api/lab/diff", json={"sid": "builtin:orb5", "base_version": 1, "spec": sp2}).json()["data"]
    assert d["rows"] and d["rows"][0]["what"] == "조건 c2"
    assert client.get("/api/lab/guide?sid=builtin:orb5").json()["data"]["needs"]
    # 동시 편집 충돌: 기준 버전이 최신이 아니면 409
    u = client.post("/api/strategy", json={"name": "충돌 시험", "spec": sp}).json()["data"]["strategy_id"]
    assert client.post("/api/strategy/version", json={"sid": u, "spec": sp2, "base_version": 1}).status_code == 200
    r = client.post("/api/strategy/version", json={"sid": u, "spec": sp, "base_version": 1})
    assert r.status_code == 409 and "충돌" in r.json()["reason"]
