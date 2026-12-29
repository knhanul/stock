"""구독 밖 종목의 표시용 값: 토스 분봉으로 채우되 테마 집계와 기존 키는 그대로."""

import pytest
from fastapi.testclient import TestClient

from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings
from stockapp.timeutil import at

D, PREV = "2026-12-17", "2026-12-16"
A, B, OUT, QUIET = "900000", "900001", "900008", "900009"


@pytest.fixture()
def get(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    st = HotStore(db)
    st.ensure_trading_day(D, PREV)
    db.upsert("symbols", ["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"],
              [(c, "가상" + c[-1], "stock", "KOSPI", "2000-01-01", None, "live") for c in (A, B, OUT, QUIET)])
    st.write_prev_close(D, [(c, 1000) for c in (A, B, OUT, QUIET)])
    db.execute("INSERT INTO themes VALUES ('T1','가상테마')")
    for c in (A, B, OUT, QUIET):
        db.execute("INSERT INTO theme_membership VALUES ('T1',?,'2026-01-01',NULL,1)", (c,))
    o = at(D, "09:00")
    for m in range(60):
        for c, p in ((A, 1020), (B, 1010)):
            st.write_bars(c, D, [(m, p, p, p, p, 5, 5000)], src="kiwoom_ws", avail=o + m * 60 + 63, overwrite=True)
        st.write_index(D, [(m, 2500.0)], avail=o + m * 60 + 63)
    ts = TossStore(str(tmp_path / "toss.db"))
    ts.write_1m([(D, OUT, 541 + m, p, p, p, p, 2, 2 * p, "krx", o + m * 60 + 600) for m in range(50) for p in (1000 + m,)])
    ts.write_1m([(D, A, 600, 1, 1, 1, 1, 9, 9, "krx", o)])        # 실시간으로 받는 종목은 토스 값으로 바꾸지 않는다
    cl = TestClient(create_app(s, db=db, wall=lambda: at(D, "10:01"), auth_env={}, provider_env={}))
    yield lambda path, t: cl.get(f"{path}?mode=fixed&date={D}&t={t}").json()["data"]
    db.close()


def test_theme_members_filled_without_touching_theme(get):
    d = get("/api/themes/T1", "10:00")
    m = {x["symbol"]: x for x in d["members"]}
    x = m[OUT]["late"]
    assert (x["t"], x["price"], x["change_pct"], x["change_5m"]) == ("09:49", 1049, 4.9, round((1049 / 1044 - 1) * 100, 2))
    assert x["value_cum"] == sum(2 * (1000 + i) for i in range(50))
    assert m[OUT]["change_pct"] is None and m[OUT]["missing"] and m[OUT]["value_rank"] is None      # 기존 키는 그대로
    assert "late" not in m[A] and "late" not in m[QUIET]
    assert (d["theme"]["avg_change_pct"], d["theme"]["members_priced"], d["counts"]["valid"]) == (1.5, 2, 2)


def test_late_values_follow_fixed_time(get):
    x = {m["symbol"]: m for m in get("/api/themes/T1", "09:30")["members"]}[OUT]["late"]
    assert (x["t"], x["price"]) == ("09:20", 1020)       # 그 시각까지 받은 봉만


def test_symbol_state_and_price(get):
    s = get(f"/api/symbols/{OUT}", "10:00")
    assert s["data_state"]["state"] == "분봉 늦음" and "+4.90%" in s["data_state"]["reason"]
    assert get(f"/api/symbols/{QUIET}", "10:00")["data_state"]["state"] == "무체결"       # 어디에도 체결이 없으면 그대로
    b = get(f"/api/bars/{OUT}", "10:00")
    assert (b["source"], b["change_pct"], set(b["bars"][-1])) == ("toss", 4.9, {"i", "t", "c", "v"})
    assert "change_pct" not in get(f"/api/bars/{A}", "10:00")
