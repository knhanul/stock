"""STOCK-09: 데이터 사전 보유 집계·연도/월/일 판정·권한(합성 자료 + sqlite 모의 NAS, 지정 시 MySQL 5.6). 실제 NAS·운영 자료를 쓰지 않는다."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from stockapp import mdcatalog, mdnas
from stockapp.analysis import config as ancfg
from stockapp.archive import NasStore
from stockapp.datacatalog import coverage as C
from stockapp.datacatalog import helptext, items
from stockapp.datacatalog.service import CatalogService
from stockapp.settings import Settings
from stockapp.timeutil import KST
from test_stock03a_sysdiag import ADMIN, MEMBER, NAS_HOST, NAS_PW, as_user, live, make, nuni_env  # noqa: F401

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=KST).timestamp()
SPX, DJI, COMP, CPI, WTI = "IDX.US.SPX", "IDX.US.DJI", "IDX.US.COMP", "ECO.US.CPI", "CMD.WTI"
HOLIDAYS = {"2025-12-25", "2026-01-01", "2026-07-03"}


def weekdays(a: str, b: str, skip=()) -> list[str]:
    d, out = date.fromisoformat(a), []
    while d <= date.fromisoformat(b):
        if d.weekday() < 5 and d.isoformat() not in skip:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def put(n, table, dcol, sid, pid, days, **extra):
    """NOT NULL 열을 채워 넣는 시험 자료."""
    row = {"series_id": sid, "provider_id": pid, "adjust": "none", "c": 1.0, "value": 1.0, "quality": "ok", "is_final": 1, "fetched_at": 1, "updated_at": 1,
           "revision": 0, "row_hash": "x", "run_id": "t", "source_basis": "t", "realtime_start": "2026-01-01", "is_first_release": 1, "release_time_basis": "t", "source_vintage": "t", **extra}
    cols = [c for c in items.table_defs()[table]["columns"] if c in row or c == dcol]
    n.conn.cursor().executemany(n._q(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})"),
                                [tuple(d if c == dcol else row[c] for c in cols) for d in days])
    n.commit()


class Md:
    """MdNasService 와 같은 read·saved 만 가진 시험용. n 이 None 이면 NAS 연결 실패."""

    def __init__(self, n):
        self.n, self.sql = n, []

    def read(self, fn):
        if self.n is None:
            raise mdnas.NasUnavailable("network", "x")
        q = self.n.query
        self.n.query = lambda s, p=(): (self.sql.append(s), q(s, p))[1]
        try:
            return fn(self.n, 10.0, None)
        finally:
            self.n.query = q

    def saved(self):
        return {"last": None, "last_ok": None, "enabled": True, "configured": True}


def service(db, n, tmp, **kw):
    from stockapp.backfill.cli import build

    s = Settings(mode="live", data_dir=str(tmp))
    return CatalogService(db=db, settings=s, md_svc=Md(n), hub=build(s, db)["hub"], analysis_cfg=ancfg.load(None), wall=lambda: NOW,
                          paths={k: str(tmp / f"{k}.db") for k in ("toss", "quotes", "toss_deep", "yahoo")}, **kw)


@pytest.fixture()
def env(live):  # noqa: F811
    s, db, tmp = live
    n = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    n.migrate()
    mdnas.apply(n)
    yield SimpleNamespace(db=db, n=n, tmp=tmp, svc=service(db, n, tmp))
    n.close()


def fill(n):
    days = weekdays("2025-11-03", "2026-12-18", HOLIDAYS)
    put(n, "md_daily", "trade_date", SPX, "kis", [d for d in days if d not in ("2026-03-10", "2026-03-11")])      # 가운데 이틀 빠짐
    put(n, "md_daily", "trade_date", SPX, "fred", [d for d in days if d >= "2026-06-01"])                         # 같은 날을 두 공급처가 줌
    put(n, "md_daily", "trade_date", DJI, "kis", days)
    put(n, "md_daily", "trade_date", COMP, "kis", days)
    put(n, "md_economic", "period_start", CPI, "fred", [f"2026-{m:02d}-01" for m in range(1, 11) if m != 5])
    put(n, "md_economic", "period_start", CPI, "fred", ["2026-01-01"], realtime_start="2026-02-20")               # 수정 발표판(같은 달)


# ---------------------------------------------------------------- 등록부
def test_every_item_has_help_and_category():
    assert set(helptext.HELP) == set(mdcatalog.SERIES_BY_ID) == set(mdcatalog.MEANING)
    got = {c for s in mdcatalog.SERIES for c in items.series_cats(s)} | {c for d in items.DATASETS for c in d.cats}
    assert got == set(items.CATEGORIES)
    ret, defs = {r.dataset_key for r in mdcatalog.RETENTION}, items.table_defs()
    assert all(items.retention_key(s) in ret for s in mdcatalog.SERIES)
    for d in items.DATASETS:
        assert d.retention is None or d.retention in ret
        assert all(t in defs and defs[t]["pk"] for t in [*d.nas, *(x.split(":")[1] for x in d.ovh)]), d.id


# ---------------------------------------------------------------- 자료 없음
def test_empty_store_shows_registered_not_held(env):
    r = env.svc.refresh(wait=True)
    assert r["ok"] and r["errors"] == {}
    o = env.svc.overview()
    m = o["summary"]
    assert m["series"] == len(mdcatalog.SERIES) and m["registered"] == m["series"] + len(items.DATASETS)
    assert m["series_held"] == 0 and m["links"] == len(mdcatalog.series_sources()) > m["series"]
    y = env.svc.years(2020, 2026)
    spx = next(x for x in y["rows"] if x["id"] == SPX)
    assert {c["status"] for c in spx["years"]} == {"none"}
    d = env.svc.detail(SPX)
    assert d["held"] is False and d["years"] == [] and d["holdings"] == [] and d["freshness"] == "none"


# ---------------------------------------------------------------- 집계·판정
def test_year_month_day_judgement_and_no_double_count(env):
    fill(env.n)
    assert env.svc.refresh(wait=True)["ok"]
    o = {x["id"]: x for x in env.svc.overview()["items"]}
    n_days = len(weekdays("2025-11-03", "2026-12-18", HOLIDAYS))
    assert o[SPX]["nas_rows"] == env.n.query("SELECT COUNT(*) FROM md_daily WHERE series_id=%s", (SPX,))[0][0]
    yrs = {x["year"]: x for x in next(r for r in env.svc.years(2024, 2026)["rows"] if r["id"] == SPX)["years"]}
    assert yrs[2025]["days"] + yrs[2026]["days"] == n_days - 2          # 두 공급처가 준 같은 날은 하루
    assert yrs[2024]["status"] == "none" and yrs[2025]["status"] == "partial"      # 11월부터만 있으면 확보 완료가 아님
    assert yrs[2026]["status"] == "missing" and yrs[2026]["missing"] == 2
    m = {x["month"]: x for x in env.svc.months(SPX, 2026)["months"]}
    assert m["2026-03"]["missing"] == ["2026-03-10", "2026-03-11"] and m["2026-03"]["basis"] == "inferred"
    cell = {c["date"]: c["state"] for x in m.values() for c in x["cells"]}
    assert cell["2026-03-10"] == "missing" and cell["2026-07-03"] == "closed" and cell["2026-03-14"] == "closed" and cell["2026-12-18"] == "have" and cell["2026-12-25"] == "off"
    assert m["2026-07"]["status"] == "ok" and m["2026-12"]["status"] == "ok"      # 휴장일·아직 오지 않은 날은 누락이 아님
    d = env.svc.detail(SPX)
    assert d["gap_ranges"] == [{"from": "2026-03-10", "to": "2026-03-11", "days": 2}] and {h["provider"] for h in d["holdings"]} and len(d["holdings"]) == 2
    assert o[DJI]["gap_state"] == "no" and o[DJI]["freshness"] == "latest"
    # 월 발표: 5월만 빠짐, 아직 안 나온 달(11·12월)은 누락 아님, 수정 발표판은 같은 달로 셈
    c = {x["month"]: x["status"] for x in env.svc.months(CPI, 2026)["months"]}
    assert c["2026-05"] == "missing" and c["2026-01"] == c["2026-10"] == "ok" and c["2026-11"] is None and c["2026-12"] is None


def test_unknown_when_no_calendar_and_no_peer(env):
    put(env.n, "md_daily", "trade_date", WTI, "kis", weekdays("2026-01-02", "2026-12-18", {"2026-04-03"}))
    env.svc.refresh(wait=True)
    m = {x["month"]: x for x in env.svc.months(WTI, 2026)["months"]}
    assert m["2026-04"]["status"] == "unknown" and m["2026-04"]["missing"] == [] and m["2026-05"]["status"] == "ok"
    assert {c["date"]: c["state"] for c in m["2026-04"]["cells"]}["2026-04-03"] == "unknown"
    # 공식 달력이 생기면 휴장으로 바뀌거나 누락으로 확정
    for d in weekdays("2026-04-01", "2026-04-30"):
        env.n.execute("INSERT INTO md_market_calendar (market_id, trade_date, is_open, tz, verify_status, updated_at) VALUES ('CME',%s,%s,'America/Chicago','ok',1)", (d, 0 if d == "2026-04-03" else 1))
    env.n.commit()
    env.svc.refresh(wait=True)
    m = env.svc.months(WTI, 2026)["months"][3]
    assert m["status"] == "ok" and m["basis"] == "calendar"


def test_before_provider_start(env):
    env.svc.refresh(wait=True)
    y = {x["year"]: x["status"] for x in next(r for r in env.svc.years(1997, 2000)["rows"] if r["id"] == "RATE.KR.KTB3Y")["years"]}
    assert y[1997] == "before" and y[1999] == "none"


def test_incremental_refresh_reads_only_tail_and_nas_down_keeps_previous(env):
    fill(env.n)
    env.svc.refresh(wait=True)
    put(env.n, "md_daily", "trade_date", DJI, "kis", ["2026-12-19"])
    env.svc.md.sql.clear()
    r = env.svc.refresh(wait=True)
    assert r["changed"] == 1
    assert sum("GROUP BY trade_date" in x for x in env.svc.md.sql) == 1          # 바뀐 연결 하나만, 마지막 달부터 읽음
    env.db.execute("DELETE FROM dc_coverage WHERE item_id=? AND month='2026-02'", (DJI,))
    put(env.n, "md_daily", "trade_date", DJI, "kis", ["2026-12-20"])
    env.svc.refresh(wait=True)
    assert env.db.scalar("SELECT rows_n FROM dc_coverage WHERE item_id=? AND month='2026-02'", (DJI,)) == 20      # 합이 맞지 않으면 처음부터 다시 읽음
    before = env.db.scalar("SELECT COUNT(*) FROM dc_coverage")
    env.svc.md.n = None
    r = env.svc.refresh(wait=True)
    assert not r["ok"] and "이전 집계 유지" in r["nas"] and env.db.scalar("SELECT COUNT(*) FROM dc_coverage") == before


def test_minute_bars_by_date_hop_merges_ovh_and_nas(env):
    ins = "INSERT INTO toss_bars_1m ({c}) VALUES ({v})"
    cols = items.table_defs()["toss_bars_1m"]["columns"]
    days = weekdays("2026-11-02", "2026-12-18")
    env.n.conn.executemany(ins.format(c=",".join(cols), v=",".join("?" * len(cols))),
                           [tuple({"date": d, "symbol": s, "session": "krx"}.get(c, t) for c in cols) for d in days for s in ("005930", "000660") for t in (541, 542)])
    from stockapp.live.tossstore import SCHEMA

    t = sqlite3.connect(env.tmp / "toss.db")
    t.executescript(SCHEMA)
    tc = [r[1] for r in t.execute("PRAGMA table_info(toss_bars_1m)")]
    t.executemany(f"INSERT INTO toss_bars_1m ({','.join(tc)}) VALUES ({','.join('?' * len(tc))})", [tuple({"date": d, "symbol": "005930", "session": "krx"}.get(c, 541) for c in tc) for d in days[-5:]])
    t.commit()
    t.close()
    r = env.svc.refresh(wait=True)
    assert r["errors"] == {}
    d = env.svc.detail("DS.TOSS_1M")
    assert {(h["store"], h["first"], h["last"]) for h in d["holdings"]} == {("NAS", days[0], days[-1]), ("OVHCloud", days[-5], days[-1])}
    assert sum(y["days"] for y in d["years"]) == len(days)
    assert not any("COUNT(*) FROM toss_bars_1m" in x for x in env.svc.md.sql)


# ---------------------------------------------------------------- 상세·흐름·도움말
def test_detail_flow_and_help_expose_no_secret(env):
    fill(env.n)
    env.svc.refresh(wait=True)
    d = env.svc.detail("IDX.US.SOX")
    st = {f["stage"]: f["nodes"] for f in d["flow"]}
    assert any(x["path"] == "/stories" for x in st["화면"]) and all(x["state"] == "planned" for x in st["활용 예정"])
    assert d["tech"]["tables"][0]["key"] == ["series_id", "provider_id", "trade_date", "adjust"]
    assert "화면" not in {f["stage"] for f in env.svc.detail("RATE.US.HY_OAS")["flow"]}       # 분석 코드가 쓰지 않는 지표는 활용처로 적지 않음
    for i in [*mdcatalog.SERIES_BY_ID, *items.DATASET_BY_ID]:
        assert env.svc.detail(i)["meaning"]
    h = env.svc.help()
    assert len(h["topics"]) == 14 and all(t["points"] and t["current"] and t["recommended"] and t["links"] for t in h["topics"])


def test_admin_only_and_no_nas_on_view(live, monkeypatch):  # noqa: F811
    s, db, _ = live
    monkeypatch.setenv("NAS_STOCK_DB_HOST", NAS_HOST)
    monkeypatch.setenv("NAS_STOCK_DB_PASSWORD", NAS_PW)
    app, c = make(s, db)
    P = "/api/data/catalog"
    paths = [P, P + "/years?y0=2020&y1=2026", P + "/help", P + "/status", f"{P}/items/{SPX}", f"{P}/items/{SPX}/months?year=2026"]
    assert all(c.get(p).status_code == 401 for p in paths)
    as_user(c, MEMBER)
    assert all(c.get(p).status_code == 403 for p in paths) and c.post(P + "/refresh", json={}).status_code == 403

    def boom(_fn):
        raise AssertionError("화면 조회가 NAS 에 접속함")
    monkeypatch.setattr(app.state.mdnas, "read", boom)
    as_user(c, ADMIN)
    for p in paths:
        r = c.get(p)
        assert r.status_code == 200, (p, r.text[:300])
        assert NAS_PW not in r.text and NAS_HOST not in r.text and "ENVECOSKEY" not in r.text
    assert c.get(P + "/items/NOPE").status_code == 404 and c.get(P + "/years?category=없음").status_code == 400
    json.dumps(c.get(P).json())


MY = os.environ.get("STOCKAPP_TEST_MYSQL56")


@pytest.mark.skipif(not MY, reason="STOCKAPP_TEST_MYSQL56 미지정")
def test_real_mysql56_refresh(live):  # noqa: F811
    from mysqltemp import ExternalMySQL

    from stockapp import archive

    _s, db, tmp = live
    my = ExternalMySQL(MY).start()
    try:
        n = NasStore(archive.connect_mysql(archive.nas_config(my.env())), "mysql")
        n.migrate()
        mdnas.apply(n)
        fill(n)
        svc = service(db, n, tmp)
        assert svc.refresh(wait=True)["errors"] == {}
        assert svc.months(SPX, 2026)["months"][2]["missing"] == ["2026-03-10", "2026-03-11"]
        assert svc.refresh(wait=True)["changed"] == 0
        n.close()
    finally:
        my.stop()
