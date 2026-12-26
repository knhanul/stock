"""STOCK-13 시장 이야기: AI 없이 표시, 미래 정보 차단, 장전·장후 기준일, 버전 보존, 사례·사건 연결, 자료 부족, 권한. 합성 값만 쓴다."""

from __future__ import annotations

import json
import re

import pytest

from stockapp.aistory.service import AiStoryService
from stockapp.analysis import config, store
from stockapp.analysis.service import AnalysisService, NotReady
from stockapp.autocollect.markets import Calendar
from stockapp.marketstory.service import MarketStoryService
from stockapp.marketstory.words import josa

from test_stock04_md import env  # noqa: F401
from test_stock10_analysis import CFG, fill, ts
from test_stock11_similar import Md
from test_stock12_aistory import FED, answer, ev


class Clock:
    t = ts("2026-12-18", "18:40")

    def __call__(self):
        return self.t


def make(nas, tmp_path, *, cfg=CFG, ai=True, permitted=None):
    from stockapp.db import open_db
    from stockapp.settings import Settings

    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    c = Clock()
    a = AiStoryService(db=db, now=c, permitted=permitted) if ai else None
    an = AnalysisService(db=db, md=Md(nas), cfg=cfg, now=c, events=a.case_events if a else None)
    s = MarketStoryService(db=db, analysis=an, ai=a, cal=lambda: Calendar({"KRX": {"2026-12-25": {"o": 0, "c": None, "v": "official"}}}), now=c)
    s.clock = c
    return s


@pytest.fixture(scope="module")
def nas():
    import sqlite3

    from stockapp.archive import NasStore

    n = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    n.migrate()
    fill(n, 700)
    store.build(n, margin_min=30, dry_run=False, now=5)
    return n


def research(s, d, *events, kind="HISTORICAL_EVENT", checks=((FED, "opened"),)):
    r = s.ai.request(kind, {"date": d}, origin="admin", force=True)
    assert r["created"], r
    t = s.ai.poll("m", None)["task"]
    r = s.ai.submit(t["task_id"], {"claim_token": t["claim_token"], "output": answer(*events), "url_checks": [{"url": u, "state": x} for u, x in checks]})
    assert r["accepted"] and r["events"] == len(events), r


def texts(o):
    return [x["text"] for x in o["scenes"]["summary"]["lines"]]


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def test_story_without_ai_has_all_scenes(nas, tmp_path):
    s = make(nas, tmp_path, ai=False)
    r = s.generate({"date": "2026-12-18", "phase": "post"})
    o = s.story({})
    assert o["story_id"] == r["story_id"] == "2026-12-18-post-v1" and o["origin"] == "live" and o["ai"] is None
    assert 3 <= len(texts(o)) <= 5 and o["title"] and len(o["scenes"]["world"]) == 4
    assert [x["series_id"] for x in o["scenes"]["overnight"]["rows"]] == ["IDX.US.DJI", "IDX.US.SPX", "IDX.US.COMP", "IDX.US.SOX", "IDX.US.VIX"]
    assert o["scenes"]["korea"]["basis"] == "12월 18일 종가" and "국내 거래대금" in o["scenes"]["korea"]["missing"] and len(o["scenes"]["similar"]["cases"]) == 3
    assert [x["label"] for x in o["scenes"]["after"]["markets"][0]["rows"]] == ["당일", "1거래일", "3거래일", "5거래일", "20거래일"]
    p = json.loads(s.row(r["story_id"])["payload"])
    for x in p["sentences"]:                                                         # 문장마다 종류와 근거
        assert x["kind"] in ("fact", "event", "interp") and x["src"], x
        assert not re.search(r"때문|탓|매수하|매도하|오를 것|내릴 것|확률이 높", x["text"]), x["text"]
    assert not any("sentences" in x for x in walk(o))
    n = o["scenes"]["korea"]["flows"][0]
    assert "value" not in n and n["direction"] in ("순매수", "순매도")                    # 단위 미확인 금액은 보이지 않음


def test_pre_and_post_use_different_days(nas, tmp_path):
    s = make(nas, tmp_path)
    a, b = (s.story({"id": s.generate({"date": "2026-12-17", "phase": p})["story_id"]}) for p in ("pre", "post"))
    assert {r["obs_date"] for r in a["scenes"]["korea"]["rows"]} == {"2026-12-16"} and {r["obs_date"] for r in b["scenes"]["korea"]["rows"]} == {"2026-12-17"}
    assert a["scenes"]["overnight"]["us_date"] == b["scenes"]["overnight"]["us_date"] == "2026-12-16" and texts(a)[0].startswith("간밤 미국 시장에서")
    assert a["scenes"]["after"]["markets"][0]["rows"][0]["label"] == "당일(1거래일)" and a["origin"] == "rebuilt" and b["origin_label"].startswith("나중에")
    assert a["phases"] == ["pre"] or set(a["phases"]) <= {"pre", "post"}


def test_fixed_time_never_shows_later_story(nas, tmp_path):
    s = make(nas, tmp_path)
    s.generate({"date": "2026-12-17", "phase": "pre"})
    s.generate({"date": "2026-12-17", "phase": "post"})
    assert s.story({"date": "2026-12-17", "t": "10:00"})["phase"] == "pre" and s.story({"date": "2026-12-17", "t": "20:00"})["phase"] == "post"
    e = s.story({"date": "2026-12-17", "t": "08:00"})
    assert e["empty"] and e["can_build"] and e["nav"]["prev"] == "2026-12-16" and e["nav"]["next"] == "2026-12-18"
    s.clock.t = ts("2026-12-28", "10:00")
    assert s.nav(__import__("datetime").date(2026, 12, 24))["next"] == "2026-12-28"          # 휴장(12-25)·주말 건너뜀
    with pytest.raises(NotReady):
        s.generate({"date": "2026-12-25", "phase": "pre"})
    assert s.story({"date": "2026-12-25"})["code"] == "holiday"
    f = s.story({})
    assert not f["fresh"]["current"] and "2026-12-17 장후 기준" in f["fresh"]["text"]          # 묵은 이야기임을 알림


def test_versions_are_kept(nas, tmp_path):
    s = make(nas, tmp_path)
    r = s.generate({"date": "2026-12-18", "phase": "post"})
    assert not s.generate({"date": "2026-12-18", "phase": "post"})["created"]
    before = s.row(r["story_id"])
    d = ev(title="연준 기준금리 결정", occurred_date="2026-12-17", occurred_time="14:00", published_at="2026-12-17T14:00:00-05:00", category="fed", aftermath=[])
    late = ev(title="저녁에 공개된 발표", occurred_date="2026-12-18", occurred_time="19:00", timezone="Asia/Seoul", published_at="2026-12-18T19:00:00+09:00", category="policy", countries=["KR"],
              aftermath=[], sources=[{"title": "x", "publisher": "x", "url": "https://www.bok.or.kr/x", "published_date": None}])
    s.clock.t = ts("2026-12-18", "20:00")
    research(s, "2026-12-18", d, late, kind="DAILY_BRIEF", checks=((FED, "opened"), ("https://www.bok.or.kr/x", "opened")))
    o = s.story({})
    assert o["version"] == 2 and [e["title"] for e in o["scenes"]["overnight"]["events"]] == ["연준 기준금리 결정"]         # 기준시각 뒤 공개된 사건은 넣지 않음
    assert o["scenes"]["overnight"]["events"][0]["sources"][0]["url"].startswith("https://www.federalreserve.gov") and any("공식 자료 확인" in t for t in texts(o))
    assert s.row(r["story_id"]) == before and [v["version"] for v in o["versions"]] == [2, 1]
    eid = o["scenes"]["overnight"]["events"][0]["event_id"]
    x = s.event_detail(eid)
    assert x["stories"][0]["story_id"] == o["story_id"] and x["market"] is None
    m = s.event_market(eid)
    k = {r["series_id"]: r for r in m["rows"]}
    assert k["IDX.US.SPX"]["day0"] == "2026-12-17" and k["IDX.KR.KOSPI"]["day0"] == "2026-12-18" and s.event_detail(eid)["market"]["rows"]      # 미국 오후 발표 → 국내는 다음 거래일


def test_case_events_then_and_hindsight(nas, tmp_path):
    s = make(nas, tmp_path)
    o = s.story({"id": s.generate({"date": "2026-12-18", "phase": "pre"})["story_id"]})
    c = o["scenes"]["similar"]["cases"][0]
    assert c["title"].endswith("전후") and c["then"] == [] and o["research"][c["date"]]["label"] == "조사 전"          # 사건을 지어내지 않음
    d = c["date"]
    s.research(d)
    assert s.story({})["research"][d]["label"] == "연결 대기"
    s.ai.queue.cancel(1, s.now())
    research(s, d, ev(title="그날 새벽 알려진 일", occurred_date=d, occurred_time="05:00", timezone="Asia/Seoul", published_at=f"{d}T05:00:00+09:00", aftermath=[{"date": "2026-12-30", "text": "아직 오지 않은 일"}]),
             ev(title="그날 저녁에 벌어진 다른 사건", occurred_date=d, occurred_time="21:00", timezone="Asia/Seoul", published_at=f"{d}T21:00:00+09:00", category="war", aftermath=[],
                sources=[{"title": "y", "publisher": "y", "url": "https://www.bok.or.kr/y", "published_date": None}]), checks=((FED, "opened"), ("https://www.bok.or.kr/y", "opened")))
    n = s.story({"date": "2026-12-18"})["scenes"]["similar"]["cases"][0]
    assert [e["title"] for e in n["then"]] == ["그날 새벽 알려진 일"] and n["then"][0]["aftermath"] == [] and [e["title"] for e in n["hindsight"]] == ["그날 저녁에 벌어진 다른 사건"]
    assert n["title"].endswith("— 그날 새벽 알려진 일") and s.story({})["research"][d]["state"] in ("done", "partial")


def test_auto_waits_and_builds_once(nas, tmp_path):
    s = make(nas, tmp_path)
    s.ai.set_cfg({"auto_enabled": True})
    s.clock.t = ts("2026-12-21", "05:00")
    assert s.auto()["state"] == "too_early"
    s.clock.t = ts("2026-12-21", "16:00")
    assert s.auto()["state"] == "waiting"                                                   # 월요일 코스피 종가가 아직 없음
    s.clock.t = ts("2026-12-19", "10:00")
    assert s.auto()["state"] == "holiday"
    s.clock.t = ts("2026-12-18", "18:40")
    r = s.auto()
    assert r["created"] and r["requested"] == ["DAILY_BRIEF"] + ["HISTORICAL_EVENT"] * 3 and s.auto()["state"] == "unchanged"
    assert s.story({})["story_id"] == r["story_id"] and s.archive("2026-12")["days"][0]["stories"][0]["features"] is not None


def test_ai_summary_only_with_permission_and_matching_story(nas, tmp_path):
    s = make(nas, tmp_path, permitted=lambda a, b: True)
    s.ai.set_cfg({"auto_enabled": True, "auto_cases": 0})
    sid = s.generate({"date": "2026-12-18", "phase": "post"})["story_id"]
    assert s.request_summary(sid) and not s.request_summary(sid)                             # 날짜·구분마다 한 번
    t = s.ai.poll("m", None)["task"]
    base = json.loads(s.row(sid)["payload"])["sentences"]
    out = {"schema": "story-summary-v1", "title": "차분히 정리한 하루", "lines": [x["text"] for x in base[:3]], "refs": [base[0]["id"]]}
    assert s.ai.submit(t["task_id"], {"claim_token": t["claim_token"], "output": json.dumps(out, ensure_ascii=False)})["accepted"]
    o = s.story({})
    assert o["version"] == 2 and o["ai"]["title"] == "차분히 정리한 하루" and o["scenes"]["summary"]["lines"]            # 규칙 문장도 남음
    q = make(nas, tmp_path / "b")
    q.ai.set_cfg({"auto_enabled": True})
    assert not q.request_summary(q.generate({"date": "2026-12-18", "phase": "post"})["story_id"])     # 허용 확인 없음 → 보내지 않음


def test_missing_data_is_hidden_not_invented(env, tmp_path):  # noqa: F811
    n, _ = env
    keep = ["IDX.KR.KOSPI", "IDX.US.SPX", "RATE.US.UST10Y"]
    fill(n, 400, only=keep)
    store.build(n, margin_min=30, dry_run=False, now=5)
    s = make(n, tmp_path, cfg=config.load(override={"similar": {"min_coverage": 30.0}}))
    o = s.story({"id": s.generate({"date": "2026-12-18", "phase": "post"})["story_id"]})
    assert [r["series_id"] for r in o["scenes"]["overnight"]["rows"]] == ["IDX.US.SPX"] and [t["key"] for t in o["scenes"]["world"]] == ["rates"]
    assert o["readiness"]["state"] == "partial" and "나스닥" in o["readiness"]["missing"] and "코스닥" in o["scenes"]["korea"]["missing"] and o["scenes"]["korea"]["flows"] == []


def test_api_members_only_and_no_nas(tmp_path):
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import Settings

    c = TestClient(create_app(Settings(data_dir=str(tmp_path)), auth_env={}))
    assert c.get("/api/market-stories/story").json()["data"]["empty"] and c.get("/api/market-stories/archive").json()["data"]["days"] == []
    assert c.get("/api/market-stories/events").json()["data"]["total"] == 0 and c.get("/api/market-stories/events/none").status_code == 404
    assert c.post("/api/market-stories/build", json={"date": "2020-01-02", "phase": "pre"}).json()["data"]["empty"]        # NAS 미설정 → 이유
    from stockapp.auth import GUEST_BLOCK_GET
    assert "/api/market-stories/" in GUEST_BLOCK_GET
    off = TestClient(create_app(Settings(data_dir=str(tmp_path / "b"), md_story_enabled=False), auth_env={}))
    assert off.get("/api/market-stories/story").status_code == 404


def test_josa():
    assert [josa(w, "은", "는") for w in ("코스피", "코스닥", "S&P500", "미국 10년 금리", "반도체지수(SOX)")] == ["코스피는", "코스닥은", "S&P500은", "미국 10년 금리는", "반도체지수(SOX)는"]
