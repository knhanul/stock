"""미국 증시 조기 폐장은 미국 거래일에 표시하고 실제 한국 마감 시각은 유지한다."""

from datetime import date, timedelta

import pytest

from stockapp.marketcalendar.service import kst
from test_event_calendar import db_of, svc
from test_stock10_analysis import ts


@pytest.mark.parametrize("local,close_day,hm,kr,dst", [
    ("2026-12-24", "2026-12-25", "03:00", "2026-12-28", False),  # 크리스마스이브
    ("2026-11-27", "2026-11-28", "03:00", "2026-11-30", False),  # 블랙프라이데이
    ("2025-07-03", "2025-07-04", "02:00", "2025-07-04", True),   # 독립기념일 전날, 서머타임
    ("2028-07-03", "2028-07-04", "02:00", "2028-07-04", True),
])
def test_us_early_close_on_us_trading_date(tmp_path, local, close_day, hm, kr, dst):
    db = db_of(tmp_path)
    d, k = date.fromisoformat(local), date.fromisoformat(close_day)
    s = svc(db, ts((d - timedelta(days=1)).isoformat(), "12:00"))
    sid = f"NYSE-HOURS-{d:%Y%m%d}"

    on_day = [x for x in s.listing(local, local)["items"] if x["type"] == "early_us"]
    assert len(on_day) == 1
    x = on_day[0]
    assert (x["sid"], x["date"], x["local_date"], x["date_kst"], x["time_kst"]) == (sid, local, local, close_day, hm)
    assert kst(x["scheduled_at"], "%Y-%m-%d %H:%M") == f"{close_day} {hm}"
    assert x["state"] == "upcoming" and x["dday"] == 1
    assert not [i for i in s.listing(close_day, close_day)["items"] if i["sid"] == sid]

    detail = s.detail(sid)
    assert detail["item"] == x
    assert detail["local_time"] == f"미국 {d.month}월 {d.day}일 09:30~13:00" + (" (서머타임)" if dst else "")
    assert detail["kr_session"]["date"] == kr

    before = svc(db, ts(close_day, "01:00")).detail(sid)["item"]
    assert before["state"] != "done"
    after = svc(db, ts(close_day, hm)).detail(sid)["item"]
    assert after["state"] == "done"

    story = next(i for i in s.for_story(local, s.now()) if i["sid"] == sid)
    assert (story["date"], story["date_kst"], story["time_kst"]) == (local, close_day, hm)


def test_christmas_early_close_separate_from_holidays(tmp_path):
    db = db_of(tmp_path)
    s = svc(db, ts("2026-12-26", "15:30"))
    week = s.listing("2026-12-21", "2026-12-27")["items"]
    month = s.listing("2026-12-01", "2026-12-31")["items"]
    for items in (week, month):
        assert [x["date"] for x in items if x["type"] == "early_us"] == ["2026-12-24"]
        assert {x["title"] for x in items if x["date"] == "2026-12-25"} == {"국내 증시 휴장", "미국 증시 휴장"}

    d = s.detail("NYSE-HOURS-20261224")
    assert d["kr_session"] == {"date": "2026-12-28", "same_day": False, "sure": True}
    assert d["previous"]["date"] == "2026-11-27"
    assert d["next"] is None                 # 다음 조기 폐장은 110일 조회 범위 밖
    assert s.detail("NYSE-HOURS-20261127")["next"]["date"] == "2026-12-24"
    assert d["item"]["components"] == ["조기 폐장"]
    assert d["item"]["state"] == "done"
    assert not d["is_session"]                 # 실제 한국 마감일인 12월 25일은 국내 휴장

    july = svc(db, ts("2025-07-05", "12:00")).detail("NYSE-HOURS-20250703")
    assert july["is_session"] and july["past"]
    assert july["item"]["date_kst"] == "2025-07-04"
