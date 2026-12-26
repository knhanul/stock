"""EVENT-01~05 시장 일정·만기일 비교: 규칙 계산, 시점 재현, 이야기 연결, 자료 부족, 권한, 멱등 저장. 합성 값만 쓴다."""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import pytest

from stockapp.archive import NasStore
from stockapp.autocollect.markets import Calendar
from stockapp.marketcalendar import closures, days, jobs, manual, rules, sources, stats, store
from stockapp.marketcalendar.service import CalendarService
from stockapp.marketstory import build as story_build

from test_stock10_analysis import ts
from test_stock13_story import make, nas  # noqa: F401

ON, OFF = {"o": 1, "c": None, "v": "official"}, {"o": 0, "c": None, "v": "official"}


def cal(**krx):
    return Calendar(closures.merge({"KRX": {k.strip("d").replace("_", "-"): v for k, v in krx.items()}}))


def exp(c, a, b, **kw):
    return [x for x in rules.generate(c, date.fromisoformat(a), date.fromisoformat(b), **kw) if x["type"].startswith("expiry_")]


def db_of(tmp_path):
    from stockapp.db import open_db
    from stockapp.settings import Settings

    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    db.migrate()                                             # 두 번 적용해도 같다
    return db


def svc(db, now, c=None, events=None):
    return CalendarService(db=db, cal=lambda: c or cal(), now=lambda: now, events=events)


# ------------------------------------------------------------------ 규칙
def test_december_joint_expiry_is_one_card():
    x = exp(cal(), "2026-12-10", "2026-12-10")
    assert [(i["type"], i["local_date"], i["confidence"]) for i in x] == [("expiry_joint", "2026-12-10", "rule")] and x[0]["components"] == ["코스피200 선물", "코스피200 월물 옵션"]


def test_joint_expiry_moves_before_holiday_even_at_range_edge():
    c = cal(d2026_12_10=OFF)
    x = exp(c, "2026-12-09", "2026-12-09")                      # 명목 날짜는 범위 밖
    assert [(i["type"], i["nominal_date"], i["local_date"]) for i in x] == [("expiry_joint", "2026-12-10", "2026-12-09")]
    assert not exp(c, "2026-12-10", "2026-12-10")


def test_unknown_weekday_is_not_confirmed():
    x = exp(Calendar({}), "2026-12-09", "2026-12-10")
    assert x and all(i["confidence"] == "estimated" for i in x)
    may = next(i for i in exp(cal(), "2027-05-10", "2027-05-14") if i["type"] == "expiry_monthly")
    assert (may["local_date"], may["confidence"]) == ("2027-05-12", "estimated")          # 2027 년은 거래소 공지 전


def test_broker_calendar_confirms_next_year():
    c = Calendar(closures.merge({}, {f"2027-05-{d:02d}": int(d != 13) for d in (10, 11, 12, 13, 14)}))
    assert next(i for i in exp(c, "2027-05-10", "2027-05-14") if i["type"] == "expiry_monthly")["confidence"] == "rule"


def test_weekly_shift_directions_and_no_duplicate():
    x = {i["nominal_date"]: i for i in exp(cal(), "2026-08-10", "2026-10-10") if "weekly" in i["type"]}
    assert x["2026-08-17"]["local_date"] == "2026-08-18"        # 월요일 휴장 → 뒤로
    assert x["2026-09-24"]["local_date"] == "2026-09-23"        # 목요일 휴장 → 앞으로
    real = exp(cal(), "2025-10-01", "2025-10-10")               # 실제: 둘째 목요일 10-09 휴장 → 10-02, 같은 날 위클리는 없음
    assert [(i["type"], i["local_date"]) for i in real if i["local_date"] == "2025-10-02"] == [("expiry_monthly", "2025-10-02")]
    assert not [i for i in exp(cal(), "2026-12-10", "2026-12-10") if "weekly" in i["type"]]


def test_period_end_is_one_card():
    x = [i for i in rules.generate(cal(), date(2026, 12, 28), date(2026, 12, 31)) if i["type"] == "period_end"]
    assert [(i["local_date"], i["components"]) for i in x] == [("2026-12-30", ["월말", "분기말", "연말"])]
    assert [t["label"] for t in rules.tags(cal(), date(2026, 12, 30))] == ["목요일 위클리", "연말", "연휴 전"]
    assert [t["label"] for t in rules.tags(cal(), date(2026, 12, 11))] == []            # 평범한 주말은 연휴가 아님


def test_late_announced_holiday_is_unknown_before_announcement():
    a = [i["local_date"] for i in rules.generate(cal(), date(2025, 1, 24), date(2025, 1, 31), as_of=date(2025, 1, 10)) if i["type"] == "expiry_weekly_mon"]
    b = [i["local_date"] for i in rules.generate(cal(), date(2025, 1, 24), date(2025, 1, 31), as_of=date(2025, 1, 20)) if i["type"] == "expiry_weekly_mon"]
    assert (a, b) == (["2025-01-27"], ["2025-01-31"])


# ------------------------------------------------------------------ 보관·시점 재현
def test_us_time_conversion_and_kr_session(tmp_path):
    db = db_of(tmp_path)
    store.upsert(db, [store.item("us_cpi", "2026-05", "2026-06-10", source="seed", fetched_at=1), store.item("us_cpi", "2026-11", "2026-12-10", source="seed", fetched_at=1),
                      store.item("fomc", "2026-12", "2026-12-09", source="seed", fetched_at=1)], 1)
    s = svc(db, ts("2026-12-01", "09:00"))
    x = {i["sid"]: i for i in s.items(date(2026, 6, 1), date(2026, 12, 31))}
    assert x["US-CPI-2026-05"]["time_kst"] == "21:30" and x["US-CPI-2026-11"]["time_kst"] == "22:30"
    assert (x["FOMC-2026-12"]["date"], x["FOMC-2026-12"]["time_kst"]) == ("2026-12-10", "04:00")          # 한국은 다음 날 새벽
    assert s.detail("US-CPI-2026-11")["kr_session"] == {"date": "2026-12-11", "same_day": False, "sure": True}
    assert s.detail("FOMC-2026-12")["kr_session"]["date"] == "2026-12-10"
    past = svc(db, ts("2026-12-11", "09:00")).items(date(2026, 12, 10), date(2026, 12, 10))
    assert next(i for i in past if i["type"] == "us_cpi")["state_ko"] == "예정 시각 지남 · 결과 미확인"


def test_postponed_item_appears_once_and_as_of(tmp_path):
    db = db_of(tmp_path)
    t1, t2 = ts("2026-11-01", "09:00"), ts("2026-12-05", "09:00")
    a = store.item("bok", "2026-12", "2026-12-08", source="seed", fetched_at=t1, known_at=t1)
    assert store.upsert(db, [a], t1)["new"] == 1 and store.upsert(db, [a], t1)["same"] == 1
    store.upsert(db, [store.item("bok", "2026-12", "2026-12-15", source="fed", fetched_at=t2)], t2)
    pick = lambda as_of: [(x["local_date"], x["revision"]) for x in store.pick(db, "2026-12-01", "2026-12-31", as_of=as_of)]  # noqa: E731
    assert pick(ts("2026-12-01", "09:00")) == [("2026-12-08", 1)] and pick(None) == [("2026-12-15", 2)]
    assert store.pick(db, "2026-12-08", "2026-12-08", as_of=None) == []                                   # 옛 날짜에 남지 않는다
    s = svc(db, ts("2026-12-20", "09:00"))
    r = s.listing("2026-12-01", "2026-12-20", d="2026-12-01", t="10:00")
    assert [x["date"] for x in r["items"] if x["type"] == "bok"] == ["2026-12-08"] and r["fixed"]
    assert len(s.detail("BOK-2026-12")["history"]) == 2 and len(s.detail("BOK-2026-12", d="2026-12-01", t="10:00")["history"]) == 1


def test_weaker_source_never_overwrites_and_missing_is_not_cancel(tmp_path):
    db = db_of(tmp_path)
    store.upsert(db, [store.item("boj", "2027-01", "2027-01-22", source="boj", fetched_at=10)], 10)
    r = store.upsert(db, [store.item("boj", "2027-01", "2027-01-23", source="seed", fetched_at=20)], 20)
    assert r["changed"] == 0 and r["conflicts"][0]["used"] == "old"
    store.upsert(db, [], 30)
    assert store.pick(db, "2027-01-01", "2027-01-31", as_of=None)[0]["status"] == "scheduled"


def test_restored_past_item_is_hidden_in_replay(tmp_path):
    db = db_of(tmp_path)
    store.upsert(db, store.seed_items(), ts("2026-12-26", "12:00"))
    s = svc(db, ts("2026-12-27", "09:00"))
    now = {x["sid"]: x for x in s.items(date(2026, 12, 1), date(2026, 12, 20))}
    assert now["FOMC-2026-12"]["restored"]
    assert not [x for x in s.items(date(2026, 12, 1), date(2026, 12, 20), as_of=ts("2026-12-01", "09:00")) if x["type"] == "fomc"]
    assert s.listing("2026-12-26", "2026-12-27")["items"] == [] and s.listing("2026-12-26", "2026-12-27")["next"]["title"]      # 비면 가까운 일정 안내
    with pytest.raises(ValueError):
        s.listing("2026-01-01", "2026-04-01")


def test_nas_push_is_idempotent_and_skips_restricted(tmp_path):
    from stockapp import mdnas

    db = db_of(tmp_path)
    n = NasStore(sqlite3.connect(":memory:"), "sqlite")
    n.migrate()
    mdnas.apply(n)
    assert mdnas.verify(n)["schema_version"] == mdnas.SCHEMA_VERSION_LATEST and mdnas.apply(n)["applied_now"] == []
    store.upsert(db, [*store.seed_items(), store.item("exdiv", "005930-20261231", "2026-12-31", source="kis", fetched_at=1, symbol="005930")], 100)
    r = store.push(db, n)
    assert r["ok"] and r["pushed"] == len(store.seed_items()) and store.push(db, n)["pushed"] == 0
    assert n.query("SELECT COUNT(*) FROM md_schedule_revision WHERE source='kis'")[0][0] == 0
    db2 = db_of(tmp_path / "b")
    assert store.pull(db2, n, dry_run=False)["missing_local"] == r["pushed"] == db2.scalar("SELECT COUNT(*) FROM mc_schedule")


# ------------------------------------------------------------------ 공식 페이지 읽기
FED_HTML = """<h4>2027 FOMC Meetings</h4>""" + "".join(f"<div><strong>{m}</strong></div><div>{d}</div>" for m, d in
    (("January", "26-27"), ("March", "16-17*"), ("April", "27-28"), ("June", "8-9*"), ("July", "27-28"), ("September", "14-15*"), ("October", "26-27"), ("November", "16-17*"))) + \
    "<h4>2026 FOMC Meetings</h4><strong>January</strong><div>27-28</div><p>Minutes: PDF (Released February 18, 2026)</p><strong>March</strong><div>17-18*</div><strong>April</strong><div>10 (unscheduled)</div>" \
    "<strong>Apr/May</strong><div>30-1</div><strong>June</strong><div>16-17*</div>"


def test_parsers_and_broken_page():
    x = {i["sid"]: i for i in sources.parse_fed(FED_HTML, 1)}
    assert x["FOMC-2027-11"]["local_date"] == "2027-11-17" and x["FOMC-MINUTES-2026-01"]["local_date"] == "2026-02-18" and x["FOMC-2026-05"]["local_date"] == "2026-05-01"
    seed = {i["sid"]: i for i in store.seed_items()}
    assert store.content_hash(x["FOMC-2027-03"]) == store.content_hash(seed["FOMC-2027-03"])           # 같은 내용이면 새 개정판이 생기지 않는다
    b = sources.parse_bea("<tr><td>January 28</td><td>8:30 AM</td><td>News</td><td>GDP (Advance Estimate), 4th Quarter and Year 2026</td></tr><tr><td>January 28</td><td>8:30 AM</td><td>"
                          "Personal Income and Outlays, December 2026</td></tr><tr><td>March 27</td><td>10:00 AM</td><td>Gross Domestic Product by State, 4th Quarter 2026 (Second Estimate)</td></tr>", 1)
    assert {i["sid"]: store.content_hash(i) for i in b} == {k: store.content_hash(seed[k]) for k in ("US-GDP-2026Q4-1", "US-PCE-2026-12")}
    j = "2027 " + " ".join(f"<td>{a}</td>" for a in ("Jan. 21 (Thurs.), 22 (Fri.)", "Mar. 17 (Wed.), 18 (Thurs.)", "Apr. 27 (Tues.), 28 (Wed.)", "June 10 (Thurs.), 11 (Fri.)", "July 21 (Wed.), 22 (Thurs.)", "Sept. 21 (Tues.), 22 (Wed.)"))
    assert [i["local_date"] for i in sources.parse_boj(j, 1)][:2] == ["2027-01-22", "2027-03-18"]
    j = j.replace("<td>Mar. 17 (Wed.), 18", "<td>Mar. 24 (Wed.)</td><td><p>Mar. 17</p>\n(Wed.), 18")                      # 실제 페이지: 앞줄 의사록 공개일 바로 뒤에 다음 회의
    assert [i["local_date"] for i in sources.parse_boj(j, 1)][:2] == ["2027-01-22", "2027-03-18"]
    b = sources.parse_bea("<td>March 25</td><td>8:30 AM</td><td>GDP (Third Estimate), Industries, Corporate Profits, State GDP, and State Personal Income, 4th Quarter and Year 2026</td>", 1)
    assert [i["sid"] for i in b] == ["US-GDP-2026Q4-3"]
    m = sources.parse_msci('Quarter|Event|Announcement Date|Effective Date,,,\n"Feb, 2027|""Index Review""|02-09-2027|03-01-2027",,,\n"May, 2027|""Index Review""|05-10-2027|05-28-2027",,,\n', 1)
    assert [i["local_date"] for i in m] == ["2027-02-09", "2027-03-01", "2027-05-10", "2027-05-28"]
    m = sources.parse_msci("Review,Announcement,Effective\nFeb,2027-02-09,2027-03-01\nMay,2027-05-10,2027-05-28\n", 1)
    assert store.content_hash(m[1]) == store.content_hash(seed["MSCI-EFFECTIVE-2027-02"])
    for f in (sources.parse_fed, sources.parse_boj, sources.parse_msci):
        with pytest.raises(sources.SourceError):
            f("<html><body>점검 중입니다</body></html>", 1)


class Tr:
    def __init__(self, ok=True):
        self.ok, self.urls = ok, []

    def request(self, method, url, headers, body, timeout):
        from stockp0.http import HttpResponse

        self.urls.append(url)
        assert "@" not in json.dumps(headers) and "nuni" not in json.dumps(headers)
        return HttpResponse(200 if self.ok and "federalreserve" in url else 503, {}, FED_HTML if "federalreserve" in url else "x")


def test_collect_failure_keeps_items_and_slots(tmp_path):
    from stockapp.extract.allowlist import GuardedTransport

    db = db_of(tmp_path)
    clock = {"t": ts("2026-12-28", "06:01")}
    tr, hit = Tr(), []
    j = jobs.Jobs(db=db, cal=cal, now=lambda: clock["t"], transport=GuardedTransport(tr), external_ok=lambda: True, on_change=lambda: hit.append(1))
    r = j.tick()
    assert r["kind"] == "collect" and r["new"] > 100 and hit == [1] and set(r["errors"]) == {"kis_open", "kis_div", "bea", "boj", "msci"}
    n = db.scalar("SELECT COUNT(*) FROM mc_schedule")
    assert j.tick()["kind"] == "stats" and j.tick() is None                                            # 같은 시각에 두 번 하지 않는다
    clock["t"] = ts("2026-12-28", "08:21")
    tr.urls.clear()
    j.tick()
    assert not [u for u in tr.urls if "federal" in u] and db.scalar("SELECT COUNT(*) FROM mc_schedule") == n     # 실패한 곳만 다시, 저장분은 그대로
    assert "08:20" in jobs.status(db)["slots"] and not str(j.due(clock["t"])).startswith("retry")     # 재시도는 한 시각에 한 번
    clock["t"] = ts("2026-12-28", "15:51")
    j.tick()
    assert "15:50" in jobs.status(db)["slots"] and not str(j.due(clock["t"])).startswith("retry")
    clock["t"] = ts("2026-12-29", "06:02")
    tr.ok = False
    assert j.tick()["changed"] == 0 and db.scalar("SELECT COUNT(*) FROM mc_schedule") == n
    st = jobs.status(db)
    assert st["sources"]["fed"]["error"] and st["sources"]["fed"]["last_ok"] < st["sources"]["fed"]["last_try"] and st["sources"]["bls"]["until"].startswith("2027-12")
    jobs.request(db, "preview", clock["t"], "admin")
    assert j.tick()["kind"] == "preview" and db.scalar("SELECT COUNT(*) FROM mc_schedule") == n


def test_manual_import_preview_and_apply(tmp_path):
    db = db_of(tmp_path)
    text = "종류,이름표,날짜,시각\nus_cpi,2027-12,2028-01-12,08:30\nearnings,005930-2026Q4,2027-01-07,,,005930,삼성전자 4분기 잠정 실적\n"
    assert manual.load(db, text, 5, apply=False)["new"] == 2 and db.scalar("SELECT COUNT(*) FROM mc_schedule") == 0
    assert manual.load(db, text, 5, apply=True)["new"] == 2 and manual.load(db, text, 6, apply=True)["same"] == 2
    with pytest.raises(ValueError):
        manual.load(db, "bok,2028-01,2028-13-01\n", 5, apply=True)


# ------------------------------------------------------------------ 만기일 비교
def md_nas(end="2026-12-18", start="2024-06-03", *, holes=()):
    """합성 NAS: 만기일은 마지막 30분에 100→98, 다른 날은 100→100.1."""
    n = NasStore(sqlite3.connect(":memory:"), "sqlite")
    n.migrate()
    from stockapp import mdnas

    mdnas.apply(n)
    c, d, prev = cal(), date.fromisoformat(start), 100.0
    ex = {x["local_date"] for x in exp(c, start, end) if "weekly" not in x["type"]}
    daily, bars = [], []
    while d <= date.fromisoformat(end):
        if c.status("KRX", d) == "open":
            ds, big = d.isoformat(), d.isoformat() in ex
            close = 98.0 if big else 100.1
            om, cm = days.hours(c, d)
            daily.append(("IDX.KR.KOSPI", "datago", ds, "none", 100.0, 101.0, 97.0, close, 1, "ok", 1, 1, 1, "h"))
            for t in range(cm - 30, cm + 1):
                if ds not in holes:
                    v = 100.0 if t < cm else close
                    bars.append((ds, "KOSPI", t, v, v, v, v, 1))
            prev = close
        d = date.fromordinal(d.toordinal() + 1)
    n.conn.executemany("INSERT INTO md_daily (series_id, provider_id, trade_date, adjust, o, h, l, c, volume, quality, is_final, fetched_at, updated_at, row_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", daily)
    n.conn.executemany("INSERT INTO toss_index_1m (date, code, t, o, h, l, c, volume, archived_at) VALUES (?,?,?,?,?,?,?,?,1)", bars)
    return n


def test_expiry_stats_values_and_exclusions(tmp_path):
    db = db_of(tmp_path)
    now = ts("2026-12-18", "18:00")
    n = md_nas(holes=("2025-06-12",))
    r = days.update(db, lambda f: f(n), cal(), now, chunks=30)
    assert r["complete"] and days.update(db, lambda f: f(n), cal(), now)["changed"] == 0                 # 다시 돌려도 바뀌지 않음
    x = db.one("SELECT * FROM mc_day WHERE code='KOSPI' AND date='2026-12-10'")
    assert (x["last30"], round(x["ret"], 2)) == (-2.0, round((98 / 100.1 - 1) * 100, 2)) and x["auction"] == -2.0
    y = db.one("SELECT * FROM mc_day WHERE code='KOSPI' AND date='2025-06-12'")
    assert y["last30"] is None and y["note"] == "1분봉 없음"                                            # 0 으로 채우지 않는다
    assert db.one("SELECT close_m, last30 FROM mc_day WHERE date='2026-11-19' AND code='KOSPI'") == {"close_m": 990, "last30": pytest.approx(0.1)}
    s = stats.compare(db, cal(), type_="expiry_monthly", years=3, as_of=now, day="2026-12-18")
    m = s["metrics"][0]
    assert m["enough"] and m["expiry"]["median"] == 2.0 and m["normal"]["median"] == pytest.approx(0.1) and {"reason": "거래시간이 달랐던 날", "n": 4} in s["excluded"]
    assert {"reason": "휴일로 만기가 다른 요일로 옮겨진 날", "n": 0} not in s["excluded"] and s["limit"] in s["lines"]
    j = stats.compare(db, cal(), type_="expiry_joint", years=3, as_of=now, day="2026-12-10")
    assert j["metrics"][0]["missing"]["expiry"] == 1 and not j["metrics"][0]["enough"] and "모자랍니다" in j["lines"][-1] and "2.00% 내렸습니다" in j["lines"][0]
    assert max(m["expiry"]["n"] for m in j["metrics"]) == 10          # 보고 있는 날은 과거 묶음에서 빠진다


def test_stats_never_use_later_days(tmp_path):
    db = db_of(tmp_path)
    n = md_nas()
    days.update(db, lambda f: f(n), cal(), ts("2026-12-18", "18:00"), chunks=30)
    s = svc(db, ts("2026-12-18", "18:00"))
    r = s.stats("expiry_joint", "KOSPI", 5, day="2026-12-10", d="2026-12-10", t="13:00")
    assert r["today"] is None and r["range"]["to"] == "2026-12-09" and r["fixed"]                     # 장중에는 그날 종가를 쓰지 않음
    assert s.stats("expiry_joint", "KOSPI", 5, d="2020-01-02", t="13:00")["reason"] == "당시 기준 통계 없음"


# ------------------------------------------------------------------ 시장 이야기 연결
def with_calendar(s, seed=True):
    c = Calendar(closures.merge({}))
    s.cal = lambda: c
    if seed:
        store.upsert(s.db, [store.item("us_pce", "2026-11", "2026-12-23", source="seed", fetched_at=ts("2026-12-01", "09:00"))], 1)
    s.schedule = CalendarService(db=s.db, cal=lambda: c, now=s.clock, events=s.ai.events if s.ai else None)
    return s


def test_story_has_calendar_without_ai_and_no_version_growth(nas, tmp_path):  # noqa: F811
    s = with_calendar(make(nas, tmp_path, ai=False))
    r = s.generate({"date": "2026-12-18", "phase": "post"})
    w = s.story({})["scenes"]["watch"]
    assert [x["type"] for x in w["calendar"]][:1] == ["us_expiry_quad"] and w["schedule"] == [] and w["schedule_note"] is None
    assert {x["group"] for x in w["calendar"]} == {"today", "later"} and w["headline"]["title"] == "미국 선물·옵션 동시만기"
    p = json.loads(s.row(r["story_id"])["payload"])
    assert "동시만기" not in json.dumps(p["sentences"], ensure_ascii=False) and p["event_ids"] == []           # 외부 AI 입력에 섞이지 않는다
    assert s.generate({"date": "2026-12-18", "phase": "post"})["created"] is False and s.refresh_schedule()["made"] is False
    store.upsert(s.db, [store.item("us_pce", "2026-11", "2026-12-24", source="bea", fetched_at=ts("2026-12-18", "18:00"))], ts("2026-12-18", "18:00"))
    assert s.refresh_schedule()["made"] is True and s.refresh_schedule()["made"] is False


def test_story_survives_calendar_failure_and_old_payload(nas, tmp_path):  # noqa: F811
    s = make(nas, tmp_path, ai=False)
    r = s.generate({"date": "2026-12-18", "phase": "post"})                    # 일정 기능이 없던 때의 이야기
    assert s.story({"id": r["story_id"]})["scenes"]["watch"]["calendar"] == []

    class Bad:
        def for_story(self, *a):
            raise RuntimeError("x")
    s.schedule = Bad()
    assert s.generate({"date": "2026-12-18", "phase": "post"})["created"] is False


def test_watch_scene_visible_with_only_calendar():
    st = lambda w: story_build.scene_status({"rows": [], "events": []}, [], {"rows": [], "flows": [], "stale": None}, {"cases": [], "query_note": None}, {"markets": []}, w, {})["watch"]["state"]  # noqa: E731
    assert st({"items": [], "schedule": [], "calendar": [{"sid": "x"}]}) == "ok" and st({"items": [], "schedule": [], "calendar": []}) == "no_data"


def test_same_event_is_linked_not_doubled(tmp_path):
    class Ev:
        def between(self, a, b, **kw):
            e = {"occurred_time": None, "tz": None, "countries": ["US"], "known_at": 1}
            return [{**e, "event_id": "E1", "title": "12월 FOMC 기준금리 결정", "occurred_date": "2026-12-09"}, {**e, "event_id": "E2", "title": "다른 행사", "occurred_date": "2026-12-09"}]
    db = db_of(tmp_path)
    store.upsert(db, [store.item("fomc", "2026-12", "2026-12-09", source="seed", fetched_at=1)], 1)
    x = svc(db, ts("2026-12-01", "09:00"), events=Ev()).items(date(2026, 12, 8), date(2026, 12, 11))
    assert [i["event_id"] for i in x if i["type"] == "fomc"] == ["E1"] and [i["title"] for i in x if i["type"] == "event"] == ["다른 행사"]


def test_api_member_and_admin_only(tmp_path):
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.auth import GUEST_BLOCK_GET
    from stockapp.settings import Settings

    assert any("/api/market-stories/calendar".startswith(p) for p in GUEST_BLOCK_GET) and any("/api/data/market-calendar".startswith(p) for p in GUEST_BLOCK_GET)
    c = TestClient(create_app(Settings(data_dir=str(tmp_path))))
    r = c.get("/api/market-stories/calendar", params={"start": "2026-12-07", "end": "2026-12-13"})
    assert r.status_code == 200 and any(x["type"] == "expiry_joint" for x in r.json()["data"]["items"])
    assert c.get("/api/market-stories/calendar/detail", params={"sid": "KRX-EXP-M-2026-12"}).json()["data"]["item"]["local_date"] == "2026-12-10"
    tg = c.get("/api/market-stories/calendar/tags", params={"dates": "2025-06-12,2025-06-30,2012-03-08"}).json()["data"]["days"]
    assert [x["key"] for x in tg["2025-06-12"]["tags"]] == ["expiry_joint"] and tg["2025-06-30"]["tags"][0]["label"] == "분기말" and not tg["2012-03-08"]["known"]
    assert c.get("/api/market-stories/calendar/detail", params={"sid": "none"}).status_code == 404
    assert c.get("/api/market-stories/calendar", params={"start": "2026-01-01", "end": "2026-12-31"}).status_code == 400
    # 관리 주소는 관리자만, 일정 주소는 회원만
    from test_stock02_data_admin import ADMIN, MEMBER, as_user, make, nuni_env
    from stockapp.db import Database
    from stockapp.repo import Repo

    (tmp_path / "live").mkdir()
    db2 = Database("sqlite", path=str(tmp_path / "live" / "stockapp.db"))
    Repo(db2, origin="live").init_live()
    ae = nuni_env()
    m = as_user(make(Settings(mode="live", data_dir=str(tmp_path / "live")), db2, auth_env=ae, admins=ADMIN), MEMBER, ae)
    assert m.get("/api/data/market-calendar").status_code == 403
    assert m.post("/api/data/market-calendar/request", json={"kind": "collect"}).status_code == 403
    assert m.get("/api/market-stories/calendar", params={"start": "2026-12-07", "end": "2026-12-13"}).status_code == 200
    as_user(m, ADMIN, ae)
    assert m.get("/api/data/market-calendar").status_code == 200
    m.cookies.clear()
    assert m.get("/api/market-stories/calendar").status_code in (401, 403) and m.get("/api/data/market-calendar").status_code in (401, 403)
    db2.close()
