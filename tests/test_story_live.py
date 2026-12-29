"""장중 이야기에 그때의 지수 등락을 넣고(D-198), 늦은 지수와 기준일을 알린다. 합성 값만 쓴다."""

from __future__ import annotations

import json
import sqlite3

from stockapp.marketstory import cal as story_cal
from stockapp.marketstory import live
from stockapp.marketstory.schedule import StorySchedule, parse_times

from test_fix02_story import MACRO, kiwoom, new_nas, svc, toss, weekdays
from test_stock10_analysis import ts, walk

D, PREV = "2026-12-23", "2026-12-22"


def quotes(path, **kw):
    x = {"date": D, "t": 565, "value": 101.0, "prev_close": 100.0, "prev_date": PREV, "at": ts(D, "09:26"), **kw}
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS quotes_meta (k TEXT PRIMARY KEY, v TEXT)")
    c.execute("INSERT OR REPLACE INTO quotes_meta VALUES ('last_index', ?)", (json.dumps({"KOSDAQ": x}),))
    c.commit()
    c.close()
    return str(path)


def setup(tmp_path, q=None):
    nas = new_nas(MACRO)
    toss(nas, weekdays(290))
    s = svc(nas, tmp_path)
    c = walk("IDX.KR.KOSPI", 290)[-1]
    kiwoom(s.db, ["2026-12-18", "2026-12-21", PREV], [c, c * 1.01, c * 1.02])
    s.an.intraday_fn = lambda a: live.index_now(a, rows=live.db_rows(s.db), cal=story_cal.load(s.db), quotes_path=q)
    return s, c * 1.02


def test_intraday_story_uses_today_and_renews(tmp_path):
    s, prev = setup(tmp_path, quotes(tmp_path / "q.db"))
    sc = StorySchedule(s, parse_times("08:30,10:30,13:30"), live=True)
    s.clock.t = ts(D, "08:30")
    pre = json.loads(s.row(sc.tick()["story_id"])["payload"])
    assert pre["scenes"]["korea"]["now"] is None and "장중" not in pre["title"]
    assert pre["scenes"]["korea"]["late"] == "코스닥은 12월 22일 종가가 아직 없어 12월 18일 값입니다." == pre["digest"]["late"]
    kiwoom(s.db, [D], [prev * .97], upto=23)                                      # 09:24 까지
    s.clock.t = ts(D, "09:27")
    a = json.loads(s.row(s.generate({}, by="auto")["story_id"])["payload"])
    assert a["title"].startswith("코스피 3.0% 하락(09:24 장중, 확정 아님)") and a["title"] != pre["title"]
    assert a["scenes"]["summary"]["lines"][0]["text"] == "12월 23일 09:24까지 코스피는 직전 거래일 종가보다 3.0% 내렸습니다(장중 값, 확정 아님)."
    ch = {x["series_id"]: x for x in a["digest"]["changes"]}
    assert (ch["IDX.KR.KOSPI"]["obs_date"], ch["IDX.KR.KOSPI"]["at"]) == (D, "09:24") and (ch["IDX.KR.KOSDAQ"]["d1"], ch["IDX.KR.KOSDAQ"]["at"]) == (1.0, "09:25")
    assert a["scenes"]["korea"]["rows"][0]["obs_date"] == PREV                     # 확정 종가 줄은 그대로
    assert a["scenes"]["world"] == pre["scenes"]["world"]      # 장중 값은 흐름 계산에 섞이지 않음
    kiwoom(s.db, [D], [prev * 1.01], upto=89)
    s.clock.t = ts(D, "10:30")
    r = sc.tick()
    assert r["state"] == "made" and s.row(r["story_id"])["title"].startswith("코스피 1.0% 상승(10:30 장중")
    s.clock.t = ts(D, "13:30")                                                    # 수신이 끊겨 3시간 지난 값은 쓰지 않는다
    assert "장중, 확정 아님" not in s.row(sc.tick()["story_id"])["title"]
    day = s.archive("2026-12")["days"][0]["stories"]
    assert {x["phase"] for x in day} == {"pre", "intraday"}


def test_only_known_values_and_real_previous_close(tmp_path):
    s, prev = setup(tmp_path)
    kiwoom(s.db, [D], [prev * 1.02], upto=60)
    go = lambda hm, q=None, **kw: live.index_now(ts(D, hm), rows=live.db_rows(s.db), cal=story_cal.load(s.db), quotes_path=q, **kw)  # noqa: E731
    assert go("08:50") is None and go("09:10")["at"] == "09:10" and round(go("09:10")["d1"], 6) == 2.0
    assert go("09:10", index_code="101") is None
    q = quotes(tmp_path / "q.db")
    assert len(go("09:25", q)["items"]) == 1 and len(go("09:26", q)["items"]) == 2       # 받기 전 시각에는 보이지 않음
    assert len(go("09:26", str(tmp_path / "none.db"))["items"]) == 1
    assert go("09:26", quotes(tmp_path / "q.db", prev_date="2026-12-21"))["items"][1]["d1"] is None      # 전일 종가가 직전 거래일 것이 아니면 비움
    s.db.execute("DELETE FROM index_1m WHERE date=? AND m>=380", (PREV,))               # 전일 마감 봉이 없으면 종가로 보지 않음
    assert go("09:10")["d1"] is None


def test_web_and_worker_share_the_rule(tmp_path):
    """실시세 모드에서 웹(api)과 수집 워커(factory)가 같은 장중 값을 쓴다."""
    from types import SimpleNamespace

    from stockapp.api import create_app
    from stockapp.db import Database
    from stockapp.marketstory import factory
    from stockapp.repo import Repo
    from stockapp.settings import Settings

    st = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    kiwoom(db, [PREV], [100.0])
    kiwoom(db, [D], [98.0], upto=9)
    quotes(tmp_path / "quotes.db")
    app = create_app(st, db=db, wall=lambda: float(ts(D, "09:27")), auth_env={}, provider_env={})
    w = factory.make(st, db, {"hub": SimpleNamespace(terms_allow=lambda *a: False), "md": None, "yahoo_path": None})
    a, b = app.state.analysis.intraday_fn(ts(D, "09:27")), w.an.intraday_fn(ts(D, "09:27"))
    assert a == b and round(a["d1"], 6) == -2.0 and [x["at"] for x in a["items"]] == ["09:10", "09:25"]
    db.close()
