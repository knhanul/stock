"""STOCK-FIX-02 시장 이야기: 유사 시장과 분리, 확보 수준, 기존 자료(분봉·yahoo.db) 일별 집계, 달력·최신성, 이용 제한. 합성 값만 쓴다."""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from stockapp import mdnas
from stockapp.aistory.service import AiStoryService
from stockapp.analysis import config, legacy, store
from stockapp.analysis.service import AnalysisService, NotReady
from stockapp.archive import NasStore
from stockapp.autocollect.markets import Calendar
from stockapp.marketstory import cal as story_cal
from stockapp.marketstory.build import data_level
from stockapp.marketstory.service import MarketStoryService

from test_stock10_analysis import CFG, fill, ts, walk, weekdays
from test_stock11_similar import Md
from test_stock04_md import env  # noqa: F401
from test_stock05_extract import live, make  # noqa: F401

MACRO = ["FX.USDKRW.BOK_BASE", "RATE.KR.KTB3Y", "RATE.KR.BASE", "RATE.US.UST2Y", "RATE.US.UST10Y"]


class Clock:
    t = ts("2026-12-18", "18:40")

    def __call__(self):
        return self.t


def new_nas(only=None, n=300, end=date(2026, 12, 18)):
    nas = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    nas.migrate()
    if only:
        fill(nas, n, only=only, end=end)
        store.build(nas, margin_min=30, dry_run=False, now=ts("2026-12-18", "18:00"))
    else:
        mdnas.apply(nas)
        mdnas.seed(nas, dry_run=False, calendar=False)
    return nas


def svc(nas, tmp_path, *, allowed=lambda s, p: True, use_legacy=True, ai=False, yahoo=None, code="001"):
    from stockapp.db import open_db
    from stockapp.settings import Settings

    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    c = Clock()
    a = AiStoryService(db=db, now=c, permitted=None) if ai else None
    src = legacy.LegacySource(db=db, yahoo_path=yahoo, allowed=allowed, kiwoom_code=code) if use_legacy else None
    s = MarketStoryService(db=db, analysis=AnalysisService(db=db, md=Md(nas), cfg=CFG, now=c, legacy=src), ai=a, cal=lambda: story_cal.load(db), now=c)
    s.clock = c
    return s


def toss(nas, days, *, codes=("KOSPI", "KOSDAQ"), last=930, skip=0):
    """하루 390봉(09:01~15:30 끝). 하루 종가는 walk 값, 마지막 봉만 종가이고 앞 봉은 조금 낮다."""
    rows = []
    for code in codes:
        for d, c in zip(days, walk(legacy.TOSS[code], len(days))):
            rows += [(d, code, t, c * .99, c * 1.002, c * .98, c if t == 930 else c * .995, 10, 1) for t in range(541 + skip, last + 1)]
    nas.conn.executemany("INSERT OR REPLACE INTO toss_index_1m (date, code, t, o, h, l, c, volume, archived_at) VALUES (?,?,?,?,?,?,?,?,?)", rows)
    nas.commit()


def kiwoom(db, days, values, *, upto=389):
    db.conn.executemany("INSERT OR REPLACE INTO index_1m (date, m, ts, value, avail) VALUES (?,?,?,?,?)",
                        [(d, m, 0, v, ts(d, "09:00") + (m + 1) * 60) for d, v in zip(days, values) for m in range(upto + 1)])


def yahoo_db(path, days, symbols):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE yahoo_daily (symbol TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, currency TEXT, unit TEXT, name TEXT, fetched_at INTEGER, "
              "PRIMARY KEY (symbol, trade_date))")
    for sym in symbols:
        c.executemany("INSERT INTO yahoo_daily (symbol, trade_date, close, volume, fetched_at) VALUES (?,?,?,?,?)",
                      [(sym, d, v, 5, ts("2026-12-18", "12:00")) for d, v in zip(days, walk("CMD.WTI" + sym, len(days)))])
    c.commit()
    c.close()
    return str(path)


def story(s, d="2026-12-18", phase="post"):
    return s.story({"id": s.generate({"date": d, "phase": phase})["story_id"]})


def said(o):
    return " ".join(x["text"] for sc in (o["scenes"]["summary"]["lines"], o["scenes"]["korea"]["lines"], o["scenes"]["overnight"]["lines"]) for x in sc)


def states(o):
    return {k: v["state"] for k, v in o["scene_status"].items()}


# ---------------------------------------------------------------- 시나리오 1·6·9: 확보 수준과 장면별 독립
def test_macro_only_makes_partial_story(tmp_path):
    s = svc(new_nas(MACRO), tmp_path, use_legacy=False)
    o = story(s)
    st = states(o)
    assert o["readiness"]["level"] == "MACRO_ONLY" and o["readiness"]["notice"].startswith("현재 확보된 환율과 금리 자료를 중심으로 시장을 정리했습니다.")
    assert st["summary"] == st["world"] == st["watch"] == "ok" and {st[k] for k in ("overnight", "korea", "similar", "then", "after")} == {"no_data"}
    assert [t["key"] for t in o["scenes"]["world"]] == ["rates", "fx"] and o["scenes"]["world"][0]["chart"] and len(o["scenes"]["summary"]["lines"]) >= 2
    assert not any(w in o["title"] + said(o) for w in ("코스피", "코스닥", "주식시장", "S&P", "다른 곳은 잔잔", "잔잔한 시장"))
    assert s.an.latest_similar() is None                                       # 유사 시장 화면의 '마지막 결과'를 빈 결과로 덮지 않음
    assert {x["series_id"] for x in o["basis"]} == set(MACRO) and all(x["obs_date"] <= "2026-12-18" for x in o["basis"])


def test_domestic_only_and_overseas_only(tmp_path):
    o = story(svc(new_nas(["IDX.KR.KOSPI"]), tmp_path / "a", use_legacy=False))
    assert o["readiness"]["level"] == "DOMESTIC_ONLY" and states(o)["korea"] == "ok" and states(o)["overnight"] == states(o)["world"] == "no_data"
    assert states(o)["similar"] == "limited" and "충족률" in o["scene_status"]["similar"]["reason"] and "코스피는" in said(o) and "S&P" not in said(o)
    o = story(svc(new_nas(["IDX.US.SPX", "IDX.US.COMP"]), tmp_path / "b", use_legacy=False))
    assert o["readiness"]["level"] == "OVERSEAS_ONLY" and states(o)["overnight"] == "ok" and states(o)["korea"] == states(o)["similar"] == "no_data"
    assert "코스피" not in o["title"] + said(o)


def test_level_rules():
    core = {"a": True, "b": False}
    assert data_level({"kr", "fx"}, core) == "PARTIAL" and data_level({"flow"}, core) == "DOMESTIC_ONLY" and data_level(set(), core) == "NO_DATA"
    assert data_level({"kr", "us", "fx", "rate", "cmd"}, {"a": True, "b": True}) == "FULL"


def test_low_coverage_limits_only_similar(tmp_path):
    s = svc(new_nas([*MACRO, "IDX.KR.KOSPI", "IDX.KR.KOSDAQ"]), tmp_path, use_legacy=False)
    o = story(s)
    assert o["readiness"]["level"] == "PARTIAL" and states(o)["similar"] == "limited" and states(o)["then"] == states(o)["after"] == "no_data" and not o["scenes"]["similar"]["cases"]
    assert states(o)["korea"] == states(o)["world"] == states(o)["summary"] == "ok" and CFG["similar"]["min_coverage"] == 70.0


def test_unexpected_similar_error_is_recorded_not_hidden(tmp_path, monkeypatch):
    s = svc(new_nas(MACRO), tmp_path, use_legacy=False)
    monkeypatch.setattr(s.an, "_similar", lambda *a: 1 / 0)
    o = story(s)
    assert states(o)["similar"] == "error" and states(o)["world"] == "ok"
    assert "ZeroDivisionError" in s.db.scalar("SELECT detail FROM ops_log WHERE kind='market-story'")


def test_no_data_and_old_data(tmp_path):
    s = svc(new_nas(), tmp_path)
    with pytest.raises(NotReady) as e:
        s.generate({"date": "2026-12-18", "phase": "post"})
    assert e.value.code == "not_built" and "stockapp" not in str(e.value) and "준비" in str(e.value)
    assert s.story({})["empty"] and s.db.scalar("SELECT COUNT(*) FROM st_story") == 0
    s = svc(new_nas(MACRO, end=date(2026, 12, 8)), tmp_path / "old", use_legacy=False)      # 유효 거래일을 넘긴 값뿐
    with pytest.raises(NotReady) as e:
        s.generate({"date": "2026-12-18", "phase": "post"})
    assert e.value.code == "no_data"


# ---------------------------------------------------------------- 시나리오 4·5·8: 분봉 → 일별 집계
def test_toss_minutes_become_daily_values(tmp_path):
    nas, days = new_nas(MACRO), weekdays(290)
    toss(nas, days)
    toss(nas, ["2026-12-17"], last=900)                      # 같은 봉을 다시 넣어도(재실행) 겹치지 않음
    s = svc(nas, tmp_path)
    o = story(s)
    k = {r["series_id"]: r for r in o["scenes"]["korea"]["rows"]}
    assert o["readiness"]["level"] == "PARTIAL" and set(k) == {"IDX.KR.KOSPI", "IDX.KR.KOSDAQ"}
    assert k["IDX.KR.KOSPI"]["provider_id"] == "toss" and k["IDX.KR.KOSPI"]["method"] == "minute" and k["IDX.KR.KOSPI"]["obs_date"] == "2026-12-18"
    assert k["IDX.KR.KOSPI"]["value"] == pytest.approx(walk("IDX.KR.KOSPI", 290)[-1], abs=1e-3) and "1분봉을 하루로 모아" in said(o)
    assert nas.query("SELECT COUNT(*) FROM md_daily")[0][0] == 0                                # 읽을 때만 계산, 복사 저장 없음
    assert not s.generate({"date": "2026-12-18", "phase": "post"})["created"]                    # 같은 자료 → 새 버전 없음
    v = s.an.bundle
    s.an.ensure()
    assert s.an.bundle is v


def test_incomplete_day_is_not_final(tmp_path):
    nas, days = new_nas(MACRO), weekdays(30)
    toss(nas, days[:-2], codes=("KOSPI",))
    toss(nas, [days[-2]], codes=("KOSPI",), last=800)                    # 13:20 에 끊김
    toss(nas, [days[-1]], codes=("KOSPI",), skip=60)                     # 앞 1시간 없음(마감 봉은 있음)
    got = legacy.toss_days(nas.query, Calendar(), days[0], days[-1])["IDX.KR.KOSPI"]
    assert got[days[-3]]["state"] == "final" and got[days[-3]]["h"] and got[days[-2]]["state"] == "partial"
    assert got[days[-1]]["state"] == "gaps" and got[days[-1]]["o"] is got[days[-1]]["h"] is None
    s = svc(nas, tmp_path)
    b, _ = s.an.ensure()
    t = b.tracks["IDX.KR.KOSPI"][0]
    assert days[-2] not in t.dates and t.dates[-1] == days[-1] and len(t.dates) - 1 in t.suspect
    info = next(x for x in b.legacy if x["series_id"] == "IDX.KR.KOSPI" and x["provider_id"] == "toss")
    assert info["partial"] == 1 and info["partial_last"] == [days[-2]] and info["gaps"] == 1
    # 늦게 여는 날(10:00~16:30)은 390봉이 16:30 에 끝난다
    late = {"n": 390, "a": 601, "z": 990, "o": 1, "h": 2, "l": 1, "c": 2}
    assert legacy.day_value("2026-11-19", late)["state"] == "final" and legacy.day_value("2026-11-19", {**late, "z": 930, "n": 330})["state"] == "gaps"


def test_kiwoom_newer_value_is_separate_and_labelled(tmp_path):
    nas, days = new_nas(MACRO), weekdays(290)
    toss(nas, days)
    s = svc(nas, tmp_path)
    c = walk("IDX.KR.KOSPI", 290)[-1]
    kiwoom(s.db, ["2026-12-18", "2026-12-21", "2026-12-22"], [c, c * 1.01, c * 1.02])
    kiwoom(s.db, ["2026-12-23"], [c], upto=30)
    s.clock.t = ts("2026-12-23", "09:31")
    o = story(s, "2026-12-23", "pre")
    k = {r["series_id"]: r for r in o["scenes"]["korea"]["rows"]}
    assert (k["IDX.KR.KOSPI"]["provider_id"], k["IDX.KR.KOSPI"]["obs_date"]) == ("kiwoom", "2026-12-22") and (k["IDX.KR.KOSDAQ"]["provider_id"], k["IDX.KR.KOSDAQ"]["obs_date"]) == ("toss", "2026-12-18")
    t = [x["text"] for x in o["scenes"]["korea"]["lines"]]
    assert t[0].startswith("12월 22일 코스피는 1.0% 올랐습니다") and t[1].startswith("12월 18일 코스닥")          # 날짜가 다른 값을 한 문장에 섞지 않음
    assert o["session"]["status"] == "observed" or o["session"]["status"] == "unknown"
    s2 = svc(nas, tmp_path / "x", code="101")
    kiwoom(s2.db, ["2026-12-18"], [1.0])
    b, _ = s2.an.ensure()
    assert {t.provider_id for t in b.tracks["IDX.KR.KOSPI"]} == {"toss"}
    s3 = svc(nas, tmp_path / "y")
    kiwoom(s3.db, ["2026-12-18"], [c * 1.2])                                 # 토스와 크게 다르면 쓰지 않음
    b, _ = s3.an.ensure()
    assert {t.provider_id for t in b.tracks["IDX.KR.KOSPI"]} == {"toss"} and any("넘게 달라" in (x.get("reason") or "") for x in b.legacy)


def test_source_priority_keeps_one_provider(tmp_path):
    nas, days = new_nas(), weekdays(300)
    toss(nas, days, codes=("KOSPI",))

    def official(n, now):
        mdnas.upsert_daily(nas, [{"series_id": "IDX.KR.KOSPI", "provider_id": "datago", "trade_date": d, "c": 500.0 + i, "source_basis": "시험", "is_final": 1} for i, d in enumerate(days[-n:])], now=now)
        store.build(nas, margin_min=30, dry_run=False, now=now)
    official(20, ts("2026-12-18", "18:00"))
    s = svc(nas, tmp_path)
    a = story(s)
    assert a["scenes"]["korea"]["rows"][0]["provider_id"] == "toss"              # 공식 일봉 이력이 짧으면 비교를 할 수 없어 분봉 집계를 유지
    official(300, ts("2026-12-18", "18:20"))
    s.clock.t = ts("2026-12-18", "18:50")
    b = story(s, phase="post")
    assert b["scenes"]["korea"]["rows"][0]["provider_id"] == "datago" and b["story_id"] != a["story_id"]
    s.clock.t = ts("2026-12-21", "09:00")
    assert s._source_changes({"basis": [{**a["basis"][0]}]}, s.clock.t) == ["코스피 자료 출처가 공공데이터포털 공식 일봉에서 토스증권 분봉 집계로 바뀌었습니다."]


# ---------------------------------------------------------------- 시나리오 7·10·11
def test_ai_unavailable_and_future_blocked(tmp_path):
    nas, days = new_nas(MACRO), weekdays(290)
    toss(nas, days)
    s = svc(nas, tmp_path, ai=True)
    o = story(s, "2026-12-17", "pre")
    assert o["ai"] is None and o["scenes"]["summary"]["lines"]
    assert all(x["obs_date"] < "2026-12-17" for x in o["basis"])
    with pytest.raises(ValueError):
        s.generate({"date": "2026-12-21", "phase": "pre"})


def test_provider_policy_blocks_reading(tmp_path):
    days = weekdays(290)
    nas = new_nas(MACRO)
    toss(nas, days, codes=("KOSPI",))
    y = yahoo_db(tmp_path / "yahoo.db", days, ["CL=F", "GC=F"])
    s = svc(nas, tmp_path / "a", yahoo=y, allowed=lambda sid, pid: pid == "yahoo")
    o = story(s)
    assert states(o)["korea"] == "no_data" and [t["key"] for t in o["scenes"]["world"]] == ["rates", "fx", "energy", "gold"] and o["readiness"]["level"] == "MACRO_ONLY"
    assert any(x["provider_id"] == "toss" and "이용 정책" in x["reason"] for x in s.an.bundle.legacy)
    from stockapp.aistory.policy import filter_sentences

    p = json.loads(s.row(o["story_id"])["payload"])["sentences"]
    assert any(["CMD.WTI", "yahoo"] in x["src"] for x in p)
    kept = filter_sentences(p, lambda sid, pid: pid != "yahoo")
    assert not any("yahoo" in json.dumps(x, ensure_ascii=False) for x in (kept[0] if isinstance(kept, tuple) else kept))      # 외부 AI 로 야후 원본·파생값이 나가지 않음


def test_wording_dates_old_values(tmp_path):
    """12월 22일 이야기가 12월 18일 자료를 쓰면 기준일을 밝히고 '오늘'이라고 하지 않는다."""
    nas, days = new_nas(MACRO), weekdays(290)
    toss(nas, days)
    s = svc(nas, tmp_path)
    s.clock.t = ts("2026-12-22", "18:40")
    o = story(s, "2026-12-22", "post")
    assert o["scenes"]["korea"]["lines"][0]["text"].startswith("12월 18일 코스피") and "오늘" not in said(o)
    assert o["scenes"]["korea"]["stale"] and o["scenes"]["korea"]["basis"] == "12월 18일 종가"
    row = next(x for x in o["basis"] if x["series_id"] == "IDX.KR.KOSPI")
    assert row["obs_date"] == "2026-12-18" and row["status"] == "delayed"


# ---------------------------------------------------------------- 거래일 달력
def test_calendar_sync_and_four_states(tmp_path):
    nas = new_nas()
    nas.conn.executemany("INSERT INTO trading_days (date, open_ts, close_ts, archived_at) VALUES (?,?,?,1)", [(d, ts(d, "09:00"), ts(d, "15:30")) for d in ("2026-12-21", "2026-12-22", "2026-12-23")])
    c = store.load_calendar(nas.query)
    assert c.status("KRX", date(2026, 12, 22)) == "open"
    now = ts("2026-12-23", "09:03")
    assert store.sync_calendar(nas, now) == 2 and store.sync_calendar(nas, now) == 0       # 오늘(미리 등록된 날)은 넣지 않음, 다시 해도 그대로
    s = svc(nas, tmp_path)
    kiwoom(s.db, ["2026-12-22"], [1.0])
    s.db.upsert("meta", ["k", "v"], ["k"], [("an.calendar", json.dumps({"markets": {"KRX": {"2026-12-24": {"o": 1, "c": None, "v": "official"}, "2026-12-25": {"o": 0, "c": None, "v": "official"}}}}))])
    cal = story_cal.load(s.db)
    assert [story_cal.basis(cal, date(2026, 12, d))["status"] for d in (24, 25, 22, 23, 26)] == ["open", "closed", "observed", "open", "closed"]     # 23일은 거래소 휴장일 목록(EVENT-01)
    assert story_cal.basis(cal, date(2027, 1, 20))["status"] == "unknown"                                   # 거래소가 아직 공지하지 않은 해


def test_config_priority_known():
    assert config.load()["source_priority"]["IDX.KR.KOSPI"][0] == "datago"


# ---------------------------------------------------------------- 보유 분봉 변환(미리보기·저장 차단·멱등)·관리자 진단
def test_convert_preview_blocked_then_idempotent(live, env):  # noqa: F811
    from stockapp.analysis import store as an_store
    from test_stock06_backfill import nas_of, worker
    from stockapp.backfill import convert as C

    st, db, _ = live
    app, c, _ = make(st, db)
    hub, nas = app.state.hub, nas_of(env)
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False, calendar=False)
    days = weekdays(40)
    for t in ("DELETE FROM toss_index_1m", "DELETE FROM md_daily"):
        nas.execute(t)
    rows = [("INSERT INTO toss_index_1m (date, code, t, o, h, l, c, volume, archived_at) VALUES (%s,%s,%s,1,1,1,%s,1,1)", (d, "KOSPI", m, 100.0 + i))
            for i, d in enumerate(days) for m in range(541, 931 if i != 20 else 700)]
    for q, p in rows:
        nas.execute(q, p)
    nas.commit()
    now, req = ts("2026-12-18", "18:00"), {"links": ["IDX.KR.KOSPI@toss"], "mode": "full"}
    p = C.preview(nas.query, db=db, hub=hub, now=now, code="001", req=req)["items"][0]
    assert (p["days"], p["final"], p["partial"], p["new"], p["storage_ok"]) == (40, 39, 1, 39, False) and p["partial_dates"] == [days[20]] and p["storage_reasons"]
    with pytest.raises(PermissionError):
        C.enqueue(db, hub, req, by=None, now=now, today=date(2026, 12, 18))
    assert nas.query("SELECT COUNT(*) FROM md_daily")[0][0] == 0
    # 관리자가 이용조건 확인 값으로 장기 저장을 허용한 경우에만 저장된다
    from test_stock06_backfill import allow

    allow(c, "toss", items=("long_term",))
    for new, same in ((39, 0), (0, 39)):                                                          # 두 번째 실행: 같은 값은 쓰지 않음
        j = C.enqueue(db, hub, req, by=None, now=now, today=date(2026, 12, 18))
        worker(app, db, nas).run(once=True)
        t = db.one("SELECT * FROM bf_task WHERE job_id=?", (j["job_id"],))
        assert (t["state"], t["rows_new"], t["rows_same"]) == ("done", new, same), t
    r = nas.query("SELECT COUNT(*), SUM(is_final) FROM md_daily WHERE provider_id='toss'")[0]
    assert int(r[0]) == int(r[1]) == 39
    p = C.preview(nas.query, db=db, hub=hub, now=now, code="001", req={**req, "mode": "new"})["items"][0]
    assert p["new"] == p["changed"] == 0 and p["from"] >= days[-8]
    r = an_store.build(nas, margin_min=30, dry_run=False, now=now, series=["IDX.KR.KOSPI"])
    assert r["written"] >= 39 and an_store.build(nas, margin_min=30, dry_run=False, now=now, series=["IDX.KR.KOSPI"])["written"] == 0


def test_diag_admin_only_and_separates_raw_from_missing(live, tmp_path):  # noqa: F811
    from stockapp.marketstory import diag

    src = {"tracks": [{"series_id": "IDX.KR.KOSPI", "provider_id": "toss", "first": "2025-01-02", "last": "2026-12-18", "n": 300, "read_time": True}], "legacy": []}
    cat = {"series": [{"series_id": "CMD.WTI", "sources": [{"provider_id": "yahoo", "cap": "stored", "holding": {"last": "2026-12-18"}, "cred": {}, "verify": {}}]}]}
    by = {r["series_id"]: r for r in diag.series_rows(cat, {}, src, {})}
    assert [by[s]["state"] for s in ("IDX.KR.KOSPI", "CMD.WTI", "IDX.US.SPX")] == ["ready", "convert", "none"] and by["CMD.WTI"]["state_ko"] == "원본 자료 보유·분석용 변환 필요"
    st, db, _ = live
    app, c, _ = make(st, db)
    assert TestClient(app, raise_server_exceptions=False).get("/api/data/story-readiness").status_code == 401
    r = c.get("/api/data/story-readiness")
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert [x["key"] for x in d["steps"]] == ["connected", "received", "raw", "standard", "features", "story", "schedule", "similar", "ai"] and next(x for x in d["steps"] if x["key"] == "features")["state"] == "확인 전"


# ---------------------------------------------------------------- 그 뒤 시장: 표본이 적으면 헤드라인·주목할 것에 올리지 않는다
def test_weak_after_signal_stays_in_scene_seven(tmp_path, monkeypatch):
    import functools
    from stockapp.analysis import state as st
    from stockapp.marketstory import build as b

    ids = sorted({x for _, _, xs in st.GROUPS for x in xs})
    o = story(svc(new_nas(ids), tmp_path / "a", use_legacy=False))
    sg = o["scenes"]["after"]["signal"]
    assert o["after_rule"] == b.AFTER_RULE
    assert sg and sg["valid"] < 10 and not sg["strong"] and sg["note"] == f"표본 {sg['valid']}번이라 참고용"
    assert sg["text"] not in [x["text"] for x in o["scenes"]["summary"]["lines"]]
    assert all(w.get("from") != "after" for w in o["scenes"]["watch"]["items"])
    monkeypatch.setattr(b, "after_signal", functools.partial(b.after_signal, strong_valid=sg["valid"]))
    o = story(svc(new_nas(ids), tmp_path / "b", use_legacy=False))
    assert o["scenes"]["after"]["signal"]["strong"] and o["scenes"]["summary"]["lines"][0]["text"] == sg["text"]
    assert o["scenes"]["watch"]["items"][0]["from"] == "after"
