"""정해진 시각의 시장 이야기(D-176): 수집 워커 없이 생성, 하루 한 번씩, 실패 재시도, 휴장일·꺼짐. 합성 값만 쓴다."""

from __future__ import annotations

import pytest

from stockapp import mdnas
from stockapp.marketstory.schedule import StorySchedule, parse_times
from stockapp.settings import load

from test_fix02_story import MACRO, new_nas, svc
from test_stock10_analysis import ts

TIMES = parse_times("18:30, 08:30,10:30,13:30,16:10")
FRI = "2026-12-18"


@pytest.fixture
def s(tmp_path):
    return svc(new_nas(MACRO), tmp_path, use_legacy=False)


def at(s, hm, d=FRI):
    s.clock.t = ts(d, hm)


def test_each_time_once_without_worker(s):
    sc = StorySchedule(s, TIMES, live=True)
    at(s, "08:29")
    assert sc.tick() is None
    at(s, "08:31")
    r = sc.tick()
    assert r["slot"] == "08:30" and r["state"] == "made" and r["story_id"] == f"{FRI}-pre-v1" and sc.tick() is None
    row = s.row(r["story_id"])
    assert row["origin"] == "live" and row["created_by"] == "schedule" and row["as_of"] == ts(FRI, "08:31")
    at(s, "10:30")
    assert StorySchedule(s, TIMES, live=True).tick()["story_id"] == f"{FRI}-intraday-v1"
    assert StorySchedule(s, TIMES, live=True).tick() is None                     # 서버를 다시 시작해도 같은 예정을 되풀이하지 않음
    at(s, "13:30")
    assert sc.tick()["state"] == "same"                                          # 자료가 그대로면 새 버전을 쌓지 않음
    at(s, "16:10")
    assert sc.tick()["story_id"] == f"{FRI}-post-v1"                             # 코스피 종가가 없어도 기다리지 않고 만든다


def test_missed_time_not_made_in_next_phase(s):
    sc = StorySchedule(s, TIMES, live=True)
    at(s, "09:10")
    assert sc.tick() is None
    at(s, "11:40")
    assert sc.tick()["slot"] == "10:30"                                          # 같은 장중이면 늦게라도 지금 자료로
    assert s.db.scalar("SELECT COUNT(*) FROM st_story WHERE phase='pre'") == 0


def test_failure_is_recorded_and_retried(s, monkeypatch):
    sc = StorySchedule(s, TIMES, live=True)
    good = s.an.md

    class Down:
        def read(self, fn):
            raise mdnas.NasUnavailable("connect", "x")
    s.an.md = Down()
    at(s, "10:30")
    assert sc.tick()["state"] == "failed" and sc.tick() is None
    assert s.db.scalar("SELECT COUNT(*) FROM ops_log WHERE kind='market-story'") == 1
    monkeypatch.setattr(StorySchedule, "running", True)
    ok, text = sc.report()
    assert ok is False and "10:30 실패(connect, 1번 시도, 10:35 다시 시도)" in text and "08:30 건너뜀" in text
    at(s, "10:35")
    assert sc.tick()["tries"] == 2                                               # 다음은 10분 뒤
    s.an.md = good
    at(s, "10:44")
    assert sc.tick() is None
    at(s, "10:45")
    assert sc.tick()["state"] == "made" and sc.report()[0] is True


def test_weekend_off_and_next_time(s, monkeypatch):
    sc = StorySchedule(s, TIMES, live=True)
    at(s, "10:30", "2026-12-19")
    assert sc.tick()["state"] == "holiday" and sc.tick() is None
    assert s.db.scalar("SELECT COUNT(*) FROM st_story") == 0
    at(s, "10:30")
    for off in (StorySchedule(s, [], live=True), StorySchedule(s, TIMES, live=False)):
        assert off.tick() is None and off.start() is False
    s.next_auto = sc.next_time
    assert "다음 자동 생성" not in s.story({"date": FRI})["reason"]                # 돌고 있지 않으면 약속하지 않음
    monkeypatch.setattr(StorySchedule, "running", True)
    assert s.story({"date": FRI, "t": "10:30"})["reason"].endswith("다음 자동 생성은 오늘 13:30입니다.")


def test_setting_format():
    assert load(env={"STOCKAPP_MD_STORY_TIMES": ""}).md_story_times == "" and parse_times(load(env={}).md_story_times) == TIMES
    with pytest.raises(ValueError):
        load(env={"STOCKAPP_MD_STORY_TIMES": "8:30"})


def put(s, v, by, as_of, made, phase="post", d=FRI):
    """이미 저장된 이야기(본문은 표시만)."""
    src = dict(s.row(f"{FRI}-post-v1"))
    src.pop("synced_hash", None)
    src.update(story_id=f"{d}-{phase}-v{v}", story_date=d, phase=phase, version=v, created_by=by, as_of=ts(d, as_of), created_at=ts(d, made), input_hash=f"h{v}{phase}")
    s.db.execute(f"INSERT INTO st_story ({', '.join(src)}) VALUES ({', '.join('?' * len(src))})", list(src.values()))
    return src["story_id"]


def test_newer_auto_story_is_not_hidden_by_scheduled_one(s):
    """운영 사례(D-190): 18:55 기준 예약 생성본(v2) 뒤에 만든 자동 갱신본(v4)의 as_of 가 18:30 이어도 v4 가 최신이다."""
    at(s, "18:30")
    s.generate({"date": FRI, "phase": "post"}, by="auto")
    v2 = put(s, 2, "schedule", "18:55", "18:56")
    put(s, 3, "auto", "18:30", "19:05")
    v4 = put(s, 4, "auto", "18:30", "19:16")
    put(s, 1, "ai", "10:30", "20:00", phase="intraday")                          # 늦게 붙은 장중 조사 결과가 장후를 가리지 않음
    at(s, "20:30")
    assert s.story({})["story_id"] == s.story({"date": FRI, "phase": "post"})["story_id"] == v4
    assert s.story({"date": FRI, "t": "18:57"})["story_id"] == v2                 # 그 시각에 실제로 있던 이야기
    assert [x["story_id"] for x in s.archive("2026-12")["days"][0]["stories"]] == [v4, f"{FRI}-intraday-v1"]
    assert s.head(FRI, "post")["story_id"] == v4


def test_past_intraday_rebuild_does_not_replace_later_one(s):
    at(s, "18:30")
    s.generate({"date": FRI, "phase": "post"})
    late = put(s, 1, "schedule", "13:30", "13:30", phase="intraday")
    put(s, 2, "member", "10:30", "16:00", phase="intraday")
    at(s, "20:00")
    assert s.story({"date": FRI, "phase": "intraday"})["story_id"] == late


def test_refresh_uses_data_up_to_now(s):
    at(s, "19:16")
    r = s.auto()
    assert r["created"] and s.row(r["story_id"])["as_of"] == ts(FRI, "19:16")      # 예전에는 18:30 으로 고정돼 그 뒤 자료가 빠졌음
    at(s, "20:00")
    assert s.auto()["state"] == "unchanged"
