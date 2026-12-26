"""STOCK-UX-HOME-01: 홈 읽기 전용 요약(알림·억제 수 불변, 권한, 장 구분)과 이야기 버전 링크의 시점 검사."""

import pytest
from fastapi.testclient import TestClient

from stockapp import homeview, lab, monitor
from stockapp.db import Database
from stockapp.repo import Ctx, Feed, Repo
from stockapp.timeutil import at

from test_auth_nuni_id import FakeNuni, env, login, make as make_auth, rsa_key  # noqa: F401  (공용 가짜 로그인)
from test_stock13_story import make as make_story, nas  # noqa: F401

DATE = "2026-12-17"


@pytest.fixture()
def repo(tmp_path):
    r = Repo(Database("sqlite", path=str(tmp_path / "u.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def ctx(t, mode="live"):
    return Ctx(DATE, at(DATE, t), Feed(), mode=mode)


def alerts(db):
    return db.query("SELECT alert_key, state, suppressed_repeats FROM alerts ORDER BY alert_key")


def test_home_never_writes_alerts_but_watch_still_does(repo):
    monitor.add_watch(repo, "900402", "builtin:orb_story", 1, DATE)
    monitor.add_watch(repo, "900401", "builtin:orb5", 1, DATE)
    before_w = repo.db.query("SELECT * FROM watchlist")
    for _ in range(3):
        s = homeview.watch_summary(repo, ctx("13:00"), allowed=True)
    assert alerts(repo.db) == [] and repo.db.query("SELECT * FROM watchlist") == before_w
    m = monitor.monitor(repo, ctx("13:00"))                       # 관찰 화면은 예전처럼 알림을 만든다
    made = alerts(repo.db)
    assert made and s["total"] == 2
    assert {k: v for k, v in m["summary"].items() if k != "전체"} == s["summary"]
    assert {i["watch_id"]: (i["state"], i["bucket"]) for i in m["items"]} == {i["watch_id"]: (i["state"], i["bucket"]) for i in s["items"]}
    for _ in range(3):
        homeview.watch_summary(repo, ctx("13:00"), allowed=True)
    assert alerts(repo.db) == made                                 # 반복 억제 수도 그대로


def test_watch_items_are_recent_first_and_capped(repo):
    for sym in ("900401", "900402", "900101", "900102"):
        monitor.add_watch(repo, sym, "builtin:orb5", 1, DATE)
    s = homeview.watch_summary(repo, ctx("13:00"), allowed=True)
    ts = [i["last_change_kst"] or "" for i in s["items"]]
    assert s["total"] == 4 and len(s["items"]) == 3 and ts == sorted(ts, reverse=True)
    assert homeview.watch_summary(repo, ctx("13:00"), allowed=False) == {"allowed": False}
    assert homeview.watch_summary(repo, Ctx("2026-12-16", at("2026-12-16", "10:00"), Feed(), mode="fixed"), allowed=True)["total"] == 0


@pytest.mark.parametrize("t,phase", [("08:30", "pre"), ("09:00", "intraday"), ("15:29", "intraday"), ("15:30", "post")])
def test_session_phase(repo, t, phase):
    s = homeview.session(repo, ctx(t), homeview.CalendarCache(repo.db).get())
    assert (s["phase"], s["today"], s["waiting"]) == (phase, DATE, False)


def test_session_weekend_is_closed_and_weekday_without_data_waits(repo):
    cal = homeview.CalendarCache(repo.db).get()
    sat = homeview.session(repo, Ctx(DATE, at("2026-12-19", "10:30"), Feed(), mode="live"), cal)
    assert (sat["phase"], sat["today"], sat["date"]) == ("closed", "2026-12-19", DATE)
    fri = homeview.session(repo, Ctx(DATE, at("2026-12-18", "10:30"), Feed(), mode="live"), cal)
    assert fri["phase"] == "intraday" and fri["waiting"] and fri["calendar"] == "open"          # 거래소 휴장일 목록에 있는 해라 자료가 없어도 여는 날로 안다


def test_home_route_open_and_guest(tmp_path_factory, tmp_path, rsa_key):  # noqa: F811
    from stockapp.api import create_app
    from stockapp.settings import Settings

    c = TestClient(create_app(Settings(data_dir=str(tmp_path)), auth_env={}))
    d = c.get("/api/home").json()["data"]
    assert d["watch"]["allowed"] and d["watch"]["total"] == 0 and d["session"]["date"] == DATE
    fake = FakeNuni(rsa_key)
    g = make_auth(tmp_path_factory, "uxhome", env(STOCKAPP_PUBLIC_READ="1"), fake)
    assert g.get("/api/home").json()["data"]["watch"] == {"allowed": False}      # 항목도 개수도 없음
    login(g, fake)
    assert g.get("/api/home").json()["data"]["watch"]["allowed"] is True


def test_story_version_link_respects_fixed_time(nas, tmp_path):  # noqa: F811
    svc = make_story(nas, tmp_path)
    svc.generate({}, by="member")
    s = svc.db.one("SELECT * FROM st_story ORDER BY as_of DESC LIMIT 1")
    assert not svc.story({"id": s["story_id"]}).get("empty")
    late = svc.story({"id": s["story_id"], "date": s["story_date"], "t": "00:01"})
    assert late["empty"] and late["code"] == "later" and "scenes" not in late
    assert svc.story({"id": s["story_id"], "date": s["story_date"], "t": "23:59"})["story_id"] == s["story_id"]
