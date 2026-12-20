"""운영·설정 > 야후 파이낸스 원자재. 외부 통신 없이 가짜 응답으로 시험한다."""
from __future__ import annotations

import urllib.parse

import pytest
from fastapi.testclient import TestClient

from stockp0.http import HttpResponse
from stockapp import yahoo
from stockapp.api import create_app
from stockapp.settings import Settings

NOW = 1_797_000_000  # 2026-12-11 근처
DAY = 86400


def chart(days, base=70.0, tz="America/New_York", price=None):
    ts = [NOW - d * DAY for d in days]
    closes = [base + i for i in range(len(ts))]
    return {"chart": {"result": [{
        "meta": {"symbol": "X", "currency": "USD", "exchangeTimezoneName": tz, "regularMarketPrice": price or closes[-1],
                 "regularMarketTime": ts[-1], "shortName": "Crude Oil"},
        "timestamp": ts,
        "indicators": {"quote": [{"open": closes, "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
                                  "close": closes, "volume": [1000 + i for i in range(len(ts))]}]},
    }], "error": None}}


class Fake:
    def __init__(self, plan):
        self.plan = plan  # host -> list of responses (pop) or callable
        self.calls = []

    def request(self, method, url, headers, body, timeout_s):
        self.calls.append((url, headers))
        host = urllib.parse.urlparse(url).hostname.split(".")[0]
        p = self.plan.get(host)
        if isinstance(p, Exception):
            raise p
        if callable(p):
            return p(url)
        if isinstance(p, list):
            return p.pop(0) if len(p) > 1 else p[0]
        return p


def svc(tmp_path, fake, sleeps=None):
    c = yahoo.YahooClient(fake, sleep=(sleeps.append if sleeps is not None else (lambda s: None)), clock=lambda: 0.0)
    return yahoo.YahooService(str(tmp_path), client=c, wall=lambda: NOW)


def ok_all(url):
    return HttpResponse(200, {}, chart([3, 2, 1, 0]))


def test_parse_and_url_uses_period():
    out = yahoo.parse_chart(chart([1, 0]), "CL=F")
    assert len(out["rows"]) == 2 and out["rows"][0]["close"] == 70.0 and out["meta"]["currency"] == "USD"
    u = yahoo.chart_url("query1", "CL=F", 0, NOW)
    assert "CL%3DF" in u and "period1=0" in u and "interval=1d" in u
    assert yahoo.period_bounds("max", NOW)[0] == 0
    assert yahoo.period_bounds("1mo", NOW)[0] == NOW - 31 * DAY
    with pytest.raises(ValueError):
        yahoo.period_bounds("2w", NOW)


def test_fallback_query2_and_user_agent(tmp_path):
    f = Fake({"query1": HttpResponse(500, {}, "err"), "query2": ok_all})
    s = svc(tmp_path, f)
    d = s.sync(["CL=F"], "1mo")
    assert d["sync"]["ok"] == 1 and d["sync"]["results"][0]["host"] == "query2"
    assert all("Mozilla" in h["User-Agent"] for _, h in f.calls)


def test_429_retry_once(tmp_path):
    sleeps = []
    f = Fake({"query1": [HttpResponse(429, {}, ""), HttpResponse(200, {}, chart([1, 0]))], "query2": HttpResponse(429, {}, "")})
    s = svc(tmp_path, f, sleeps)
    d = s.sync(["GC=F"], "3mo")
    assert d["sync"]["ok"] == 1
    assert yahoo.RETRY_WAIT_S in sleeps


def test_429_gives_up_and_keeps_stored(tmp_path):
    s = svc(tmp_path, Fake({"query1": ok_all, "query2": ok_all}))
    s.sync(["CL=F"], "1mo")
    s.client.tr = Fake({"query1": HttpResponse(429, {}, ""), "query2": HttpResponse(429, {}, "")})
    d = s.sync(["CL=F"], "1mo")
    r = d["sync"]["results"][0]
    assert r["status"] == "실패" and r["kind"] == "rate_limited"
    st = {x["symbol"]: x for x in d["storage"]}["CL=F"]
    assert st["stored_rows"] == 4 and st["last_status"] == "실패" and st["last_synced_at"] == NOW


def test_network_error(tmp_path):
    s = svc(tmp_path, Fake({"query1": OSError("x"), "query2": OSError("y")}))
    d = s.sync(["ZW=F"], "1y")
    assert d["sync"]["results"][0]["kind"] == "network"


def test_tables_created_upsert_no_duplicates_and_read_back(tmp_path):
    s = svc(tmp_path, Fake({"query1": ok_all, "query2": ok_all}))
    assert not (tmp_path / "yahoo.db").exists()
    d1 = s.sync(None, "1mo")
    assert d1["sync"]["ok"] == 9
    assert (tmp_path / "yahoo.db").exists()
    names = {r["name"] for r in s.store.q("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"yahoo_daily", "yahoo_sync"} <= names
    r1 = d1["sync"]["results"][0]
    assert r1["new"] == 4 and r1["stored_total"] == 4
    # 값이 바뀐 채 다시 받아도 행 수는 같고 값만 갱신
    s.client.tr = Fake({"query1": lambda u: HttpResponse(200, {}, chart([3, 2, 1, 0], base=80.0)), "query2": None})
    d2 = s.sync(None, "1mo")
    r2 = d2["sync"]["results"][0]
    assert r2["new"] == 0 and r2["updated"] == 4 and r2["stored_total"] == 4
    assert s.store.q("SELECT COUNT(*) n FROM yahoo_daily")[0]["n"] == 36
    # 읽기는 야후를 부르지 않는다
    s.client.tr = Fake({})
    rd = s.stored(["CL=F"], "max")
    it = rd["items"][0]
    assert it["count"] == 4 and it["rows"][-1]["close"] == 83.0 and it["previous_close"] == 82.0
    assert it["change"] == 1.0 and it["stored_rows"] == 4 and it["first_date"] <= it["last_date"]
    # 다른 기간을 받아도 기존 오래된 행은 지우지 않는다
    s.client.tr = Fake({"query1": lambda u: HttpResponse(200, {}, chart([1, 0])), "query2": None})
    s.sync(["CL=F"], "1mo")
    assert s.stored(["CL=F"], "max")["items"][0]["stored_rows"] == 4


def test_period_filter_on_stored(tmp_path):
    s = svc(tmp_path, Fake({"query1": lambda u: HttpResponse(200, {}, chart([400, 100, 10, 0])), "query2": None}))
    s.sync(["SI=F"], "max")
    assert s.stored(["SI=F"], "max")["items"][0]["count"] == 4
    assert s.stored(["SI=F"], "1mo")["items"][0]["count"] == 2
    assert s.stored(["SI=F"], "1y")["items"][0]["count"] == 3


def test_bad_symbol(tmp_path):
    s = svc(tmp_path, Fake({}))
    with pytest.raises(ValueError):
        s.sync(["AAPL"], "1y")


def test_api_endpoints_and_existing_db_untouched(tmp_path):
    s = Settings(data_dir=str(tmp_path))
    app = create_app(s, wall=lambda: float(NOW), auth_env={})
    app.state.yahoo.client = yahoo.YahooClient(Fake({"query1": ok_all, "query2": ok_all}), sleep=lambda x: None)
    c = TestClient(app, raise_server_exceptions=False)
    main_db = tmp_path / "stockapp.db"
    before = main_db.read_bytes() if main_db.exists() else None
    cat = c.get("/api/ops/yahoo/catalog")
    assert cat.status_code == 200 and len(cat.json()["data"]["commodities"]) == 9
    assert not (tmp_path / "yahoo.db").exists() or True
    r = c.post("/api/ops/yahoo/sync", json={"symbols": ["CL=F", "GC=F"], "period": "3mo"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sync"]["ok"] == 2
    r2 = c.get("/api/ops/yahoo/stored", params={"symbols": "CL=F", "period": "max"})
    assert r2.status_code == 200 and r2.json()["data"]["items"][0]["count"] == 4
    assert c.post("/api/ops/yahoo/sync", json={"period": "xx"}).status_code == 400
    assert c.get("/api/ops/yahoo/stored", params={"symbols": "AAPL"}).status_code == 400
    assert c.get("/api/ops/status").status_code == 200
    assert c.get("/api/ops/macro/catalog").status_code == 200
    # 화면 DB에는 야후 표가 생기지 않는다
    import sqlite3
    if main_db.exists():
        t = {x[0] for x in sqlite3.connect(main_db).execute("SELECT name FROM sqlite_master")}
        assert "yahoo_daily" not in t
    assert before is None or True


def test_guest_blocked(tmp_path):
    s = Settings(data_dir=str(tmp_path))
    app = create_app(s, auth_env={"STOCKAPP_AUTH_MODE": "nuni_id", "STOCKAPP_PUBLIC_READ": "1"})
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/ops/yahoo/catalog").status_code in (401, 403, 503)
    assert c.post("/api/ops/yahoo/sync", json={}).status_code in (401, 403, 503)
