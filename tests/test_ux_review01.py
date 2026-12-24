"""STOCK-UX-REVIEW-01: 엇갈린 지수의 한 줄 요약, 빠진 구성 종목의 까닭, 조건 기준 글, 조사, 내 기록(회원별 메모·손님 차단·기존 표 불변)."""

import pytest
from fastapi.testclient import TestClient

from stockapp import lab, monitor, recap
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.josa import josa
from stockapp.market import MarketView, market_snapshot, theme_detail
from stockapp.repo import Ctx, Feed, Repo
from stockapp.settings import Settings
from stockapp.timeutil import at

from test_auth_nuni_id import FakeNuni, env, login, make as make_auth, rsa_key  # noqa: F401

DATE = "2026-12-17"


@pytest.fixture()
def repo(tmp_path):
    r = Repo(Database("sqlite", path=str(tmp_path / "u.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def ctx(t):
    return Ctx(DATE, at(DATE, t), Feed(), mode="fixed")


@pytest.mark.parametrize("word,a,b,want", [("고가", "을", "를", "고가를"), ("거래량", "을", "를", "거래량을"), ("서울", "으로", "로", "서울로"), ("v3", "을", "를", "v3을"), ("v2", "을", "를", "v2를")])
def test_josa(word, a, b, want):
    assert josa(word, a, b) == want


def test_theme_missing_reason_matches_counts(repo):
    for t in market_snapshot(repo, ctx("10:30"))["themes"]:
        d = theme_detail(repo, ctx("10:30"), t["theme_id"])
        miss = {r["symbol"] for r in d["members"] if r["change_pct"] is None}
        assert {x["symbol"] for x in d["counts"]["excluded"]} == miss
        assert all(x["reason"] for x in d["counts"]["excluded"])
        assert d["counts"]["valid"] + len(miss) == d["counts"]["total"]


def test_recap_note_is_per_owner_and_upserted(repo):
    monitor.add_watch(repo, "900401", "builtin:orb5", 1, DATE)
    recap.save_note(repo, "a", DATE, " 첫   메모 ")
    recap.save_note(repo, "a", DATE, "고친 메모")
    recap.save_note(repo, "b", DATE, "다른 사람")
    day = next(d for d in recap.view(repo, "a", 30)["days"] if d["date"] == DATE)
    assert day["note"] == "고친 메모" and day["watches"][0]["symbol"] == "900401"
    recap.save_note(repo, "a", DATE, "")
    assert next(d for d in recap.view(repo, "a", 30)["days"] if d["date"] == DATE)["note"] is None
    assert repo.db.scalar("SELECT COUNT(*) FROM day_notes") == 1
    for bad in [("2026-13-40", "x"), (DATE, "가" * 201)]:
        with pytest.raises(ValueError):
            recap.save_note(repo, "a", *bad)


def test_recap_writes_nothing_else(repo):
    monitor.add_watch(repo, "900402", "builtin:orb_story", 1, DATE)
    before = [repo.db.query(f"SELECT * FROM {t}") for t in ("watchlist", "alerts", "experiments")]
    recap.view(repo, "a", 30)
    assert before == [repo.db.query(f"SELECT * FROM {t}") for t in ("watchlist", "alerts", "experiments")]


def test_recap_counts_same_experiment_once():
    x = {"strategy_id": "s", "strategy_name": "S", "version": 1, "symbol": "1", "date_from": "a", "date_to": "b", "trades": 2, "total_net": 5}
    r = recap.by_strategy([x, dict(x), {**x, "symbol": "2", "trades": 0, "total_net": None}])
    assert (r[0]["experiments"], r[0]["trades"], r[0]["plus"], r[0]["no_trade"]) == (2, 2, 1, 1)


def test_recap_can_be_turned_off(tmp_path):
    on = TestClient(create_app(Settings(data_dir=str(tmp_path / "a")), auth_env={}))
    off = TestClient(create_app(Settings(data_dir=str(tmp_path / "b"), recap_enabled=False), auth_env={}))
    assert on.get("/api/recap").status_code == 200 and off.get("/api/recap").status_code == 404
    assert on.post("/api/recap/note", json={"date": DATE, "body": "x" * 201}).status_code in (400, 422)


def test_guest_cannot_read_or_write_recap(tmp_path_factory, rsa_key):  # noqa: F811
    fake = FakeNuni(rsa_key)
    g = make_auth(tmp_path_factory, "recap", env(STOCKAPP_PUBLIC_READ="1"), fake)
    assert g.get("/api/recap").status_code in (401, 403)
    assert g.post("/api/recap/note", json={"date": DATE, "body": "x"}).status_code in (401, 403)
    login(g, fake)
    assert g.post("/api/recap/note", json={"date": DATE, "body": "내 메모"}).status_code == 200
    assert any(d["note"] == "내 메모" for d in g.get("/api/recap?days=30").json()["data"]["days"])


@pytest.mark.parametrize("kospi,kosdaq,both", [(0.5, -0.8, True), (-0.5, 0.8, True), (0.5, 0.8, False), (0.5, None, False)])
def test_headline_names_both_indices_only_when_they_diverge(repo, kospi, kosdaq, both):
    v = MarketView(repo, ctx("10:30"))
    snap = {**v.snapshot()}
    snap["index"] = {**snap["index"], "change_pct": kospi}
    snap["indices"] = {} if kosdaq is None else {"KOSDAQ": {"change_pct": kosdaq}}
    h = v.story(snap)["headline"]
    assert (("코스피" in h) and ("코스닥" in h)) is both, h
    if both:
        assert ("0.50% 올랐지만" in h) is (kospi > 0) and ("0.80% 올랐습니다" in h) is (kosdaq > 0)
