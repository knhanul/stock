"""STOCK-08: NAS·OVH 통합 조회, 상세 대조, 보관기간 미리보기, 로컬 정리(합성 자료 + sqlite 모의 NAS). 실제 NAS·운영 자료를 쓰지 않는다."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from stockapp import mdquery, pastdays
from stockapp.archive import EXTRA_TABLES, NasStore, SqliteSource, archive_extra
from stockapp.db import Database
from stockapp.live import dayprofile
from stockapp.live.tossstore import SCHEMA as TOSS_SCHEMA
from stockapp.live.trend import compute_ref, ref_days
from stockapp.mdnas import NasUnavailable
from stockapp.repo import Ctx, Feed, Repo
from stockapp.settings import Settings
from stockapp.storagemgr import diagnose as D
from stockapp.storagemgr.service import Conflict, StorageManager
from stockapp.timeutil import KST, at, day_open_ts
from stockapp.trendbt import load_day_bars_nas
from test_stock03a_sysdiag import ADMIN, MEMBER, as_user, live, make, nuni_env  # noqa: F401

TODAY = "2026-12-20"           # 일요일(정리 가능 시간대)
SYMS = ("005930", "000660", "035720", "0001A0")


def _days(n: int) -> list[str]:
    out, d = [], date(2026, 12, 18)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return sorted(out)


def _bar(d: str, s: str, m: int, i: int) -> tuple:
    k = SYMS.index(s)
    return (d, s, m, 100 + k, 110 + i, 90, 100 + (m + i) % 9, 10 + i + k, 1000 + m, "krx", 1000 + m)


@pytest.fixture()
def env(tmp_path):
    days = _days(24)
    s = Settings(mode="live", data_dir=str(tmp_path), storage_cleanup_enabled=True)
    t = sqlite3.connect(tmp_path / "toss.db")
    t.executescript(TOSS_SCHEMA)
    for i, d in enumerate(days):
        t.executemany("INSERT INTO toss_bars_1m VALUES (?,?,?,?,?,?,?,?,?,?,?)", [_bar(d, x, m, i) for x in SYMS for m in range(541, 561)])
    t.execute("INSERT INTO toss_meta VALUES ('toss_status', ?)", (json.dumps({"state": "stopped", "updated_at": 1, "cleanup_aware": 1}),))
    t.commit()
    t.close()
    np = str(tmp_path / "nas.sqlite")
    n = NasStore(sqlite3.connect(np), "sqlite")
    n.migrate()
    src = SqliteSource(str(tmp_path / "toss.db"))
    assert archive_extra({"toss": src}, n, today=TODAY, include_today=True, trading_days=days, keep_days={"toss_keep_1m_days": 30}, only=["toss_bars_1m"])["ok"]
    src.close()
    db = Database("sqlite", path=str(tmp_path / "hot.db"))
    Repo(db, origin="live").init_live()
    db.executemany("INSERT INTO trading_days (date, prev_date, open_ts, close_ts) VALUES (?,?,?,?)", [(d, None, day_open_ts(d), day_open_ts(d) + 1) for d in days])
    clock = SimpleNamespace(now=datetime(2026, 12, 20, 12, 0, tzinfo=KST).timestamp())

    def saved():
        rows = n.query("SELECT date, status, hot_purged_at, rows_n, message FROM archive_table_log WHERE tbl='toss_bars_1m'")
        return {"last_ok": {"checked_at": int(clock.now), "archive_recent_toss": [
            {"date": r[0], "status": r[1], "purged": r[2] is not None, "rows": r[3], "message": r[4]} for r in rows]}}
    m = StorageManager(db=db, settings=s, md_saved=saved, wall=lambda: clock.now, nas_open=lambda: NasStore(sqlite3.connect(np), "sqlite"))
    yield SimpleNamespace(days=days, toss=str(tmp_path / "toss.db"), nas=n, db=db, m=m, s=s, clock=clock, np=np)
    n.close()
    db.close()


def _n(e, d=None) -> int:
    c = sqlite3.connect(e.toss)
    r = c.execute("SELECT COUNT(*) FROM toss_bars_1m" + (" WHERE date=?" if d else ""), (d,) if d else ()).fetchone()[0]
    c.close()
    return r


def _clean(e, keep, dates):
    p = e.m.preview(keep)
    return e.m.request_cleanup(keep=keep, dates=dates, token=p["token"], confirm=f"정리 {len(dates)}일", by="t", wait=True)


# ---------------------------------------------------------------- 상세 대조
def test_diagnose_kinds():
    base = {t: (100, 110, 90, 100 + t % 7, 10 + t, 1000 + t, "krx", 5) for t in range(541, 561)}
    c = lambda a, b: {k: v for k, v in D.classify_symbol("X", a, b)[0].items() if v}  # noqa: E731
    assert c(base, base) == {}
    assert c(base, {t: v for t, v in base.items() if t > 545}) == {"missing": 5}
    assert c({t: v for t, v in base.items() if t > 545}, base) == {"extra": 5}
    assert c(base, {**base, 541: (*base[541][:7], 9)}) == {"avail": 1}
    assert c(base, {**base, 541: (1, *base[541][1:7], 9)}) == {"value": 1}
    assert c(base, {**base, 541: (1, *base[541][1:7], 1)}) == {"revised": 1}
    z = (*base[541][:4], 0, *base[541][5:])
    assert c({**base, 541: z}, {**base, 541: (*z[:4], None, *z[5:])}) == {"null_zero": 1}
    assert c(base, {t + 1: v for t, v in base.items()})["time_shift"] == 20


def test_verify_resend_only_diff_and_idempotent(env):
    e, d = env, env.days[2]
    e.nas.execute("DELETE FROM toss_bars_1m WHERE date=%s AND symbol='005930' AND t<545", (d,))
    e.nas.execute("UPDATE toss_bars_1m SET o=o+1, h=h-1 WHERE date=%s AND symbol='000660' AND t=550", (d,))      # 건수·거래량·종가 합은 그대로 → 기존 대조로는 안 보임
    e.nas.commit()
    r = e.m.start("verify", {"dates": [d]}, "t", wait=True)
    assert r["state"] == "done" and r["result"]["days"][0]["state"] == "fixable"
    assert r["result"]["days"][0]["counts"]["missing"] == 4
    e.nas.commit()
    before = e.nas.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0]
    r = e.m.start("resend", {"dates": [d]}, "t", wait=True)["result"]
    assert r["ok"] and r["days"][0]["sent_symbols"] == 2 and r["days"][0]["sent_rows"] == 40     # 차이 난 두 종목만
    e.nas.commit()
    assert e.nas.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0] == before + 4
    r = e.m.start("resend", {"dates": [d]}, "t", wait=True)["result"]
    assert r["ok"] and r["days"][0]["sent_rows"] == 0                                             # 다시 실행해도 중복 없음


def test_date_shift_and_changing(env):
    e, d = env, env.days[3]           # 다음 날이 평일이 되도록 월~목 중 하나를 고른다
    d = next(x for x in e.days[2:] if date.fromisoformat(x).weekday() < 4)
    nxt = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    e.nas.execute("DELETE FROM toss_bars_1m WHERE symbol='035720' AND date=%s", (nxt,))
    e.nas.execute("UPDATE toss_bars_1m SET date=%s WHERE symbol='035720' AND date=%s", (nxt, d))
    e.nas.commit()
    lc = sqlite3.connect(e.toss)
    r = D.compare_day(D.local_q(lc), D.nas_q(e.nas, 5, None), d)
    assert r["counts"]["date_shift"] == 20 and r["counts"]["missing"] == 0 and r["state"] == "mismatch"
    # 검증하는 동안 OVH 행이 늘어남
    other, hit = e.days[8], []

    def lq(sql, p):
        rows = D.local_q(lc)(sql, p)
        if "SUM(avail)" in sql and not hit:
            hit.append(1)
            lc.execute("INSERT INTO toss_bars_1m VALUES (?,?,?,?,?,?,?,?,?,?,?)", _bar(other, "005930", 600, 1))
        return rows
    assert D.compare_day(lq, D.nas_q(e.nas, 5, None), other)["state"] == "changing"
    lc.close()


# ---------------------------------------------------------------- 보관기간 미리보기·경계
def test_preview_boundary_and_no_change(env):
    e = env
    before = _n(e)
    p = e.m.preview(10)
    assert p["window_from"] == e.days[-10] and [x["date"] for x in p["candidates"]] == e.days[:-10]     # 경계 날짜는 남김
    assert p["candidate_rows"] == 14 * 80 and p["current_rows"] == 24 * 80
    assert p["os_reclaim_now"] == 0 and p["os_reclaim_after_vacuum"] >= p["logical_bytes"] > 0
    assert any(f["affected"] and f["nas"] for f in p["features"])
    assert e.m.preview()["candidates"] == [] and e.m.policy()["keep_days"] == 30                         # 기본값 유지
    e.m.set_policy(14, "t")
    assert _n(e) == before and e.m.policy()["keep_days"] == 14 and not e.m.history()                     # 정책을 바꿔도 삭제 없음
    for bad in (4, 31):
        with pytest.raises(ValueError):
            e.m.preview(bad)


def test_mismatch_blocks_delete(env):
    e, d, d2 = env, env.days[0], env.days[1]
    e.nas.execute("UPDATE archive_table_log SET status='mismatch' WHERE date=%s", (d,))
    e.nas.execute("UPDATE toss_bars_1m SET o=o+1 WHERE date=%s AND symbol='005930' AND t=550", (d2,))    # 이관 기록은 '일치'지만 실제 값이 다름
    e.nas.commit()
    p = e.m.preview(10)
    assert [x["date"] for x in p["blocked"]] == [d]
    with pytest.raises(ValueError):
        _clean(e, 10, [d])
    r = _clean(e, 10, [d2, e.days[2]])
    assert {x["date"]: x["state"] for x in r["result"]["days"]} == {d2: "blocked", e.days[2]: "done"}
    assert _n(e, d) == 80 and _n(e, d2) == 80 and _n(e, e.days[2]) == 0


def test_cleanup_gates(env):
    e = env
    e.s = None
    ok = [e.days[0]]
    e.m.s = Settings(mode="live", data_dir=e.m.s.data_dir)      # 기본값: 정리 꺼짐
    with pytest.raises(Conflict, match="정리 기능"):
        _clean(e, 10, ok)
    e.m.s = Settings(mode="live", data_dir=e.m.s.data_dir, storage_cleanup_enabled=True)
    e.clock.now = datetime(2026, 12, 21, 10, 0, tzinfo=KST).timestamp()
    with pytest.raises(Conflict, match="시간대"):
        _clean(e, 10, ok)
    e.clock.now = datetime(2026, 12, 20, 12, 0, tzinfo=KST).timestamp()
    e.db.execute("INSERT INTO job_runs (job, triggered_by, started_at, status) VALUES ('archive-nas','api',?,'running')", (int(e.clock.now) - 60,))
    with pytest.raises(Conflict, match="이관"):
        _clean(e, 10, ok)
    e.db.execute("DELETE FROM job_runs")
    c = sqlite3.connect(e.toss)
    c.execute("UPDATE toss_meta SET v=? WHERE k='toss_status'", (json.dumps({"state": "run", "updated_at": int(e.clock.now)}),))    # 이전 판 워커
    c.commit()
    with pytest.raises(Conflict, match="워커"):
        _clean(e, 10, ok)
    c.execute("UPDATE toss_meta SET v=? WHERE k='toss_status'", (json.dumps({"cleanup_aware": 1}),))
    c.commit()
    c.close()
    p = e.m.preview(10)
    with pytest.raises(ValueError, match="확인 문구"):
        e.m.request_cleanup(keep=10, dates=ok, token=p["token"], confirm="네", by="t")
    with pytest.raises(Conflict, match="미리보기"):
        e.m.request_cleanup(keep=10, dates=ok, token="x", confirm="정리 1일", by="t")
    assert _n(e) == 24 * 80


# ---------------------------------------------------------------- 정리 뒤에도 같은 값
def test_cleanup_keeps_nas_and_trend_ref(env):
    e = env
    con = sqlite3.connect(e.toss)
    base = ref_days(con, e.days[-1], 20)
    want = {s: compute_ref(con, base, s) for s in SYMS}
    con.close()
    nas_before = e.nas.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0]
    dates = e.days[3:8]
    r = _clean(e, 10, dates)
    assert r["state"] == "done" and r["result"]["deleted_rows"] == 400, r
    e.nas.commit()
    assert e.nas.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0] == nas_before                  # NAS 는 그대로
    con = sqlite3.connect(e.toss)
    assert ref_days(con, e.days[-1], 20) == base
    for s in SYMS:                                                                                # NAS 없이도 추세 기준표가 같은 값
        got = compute_ref(con, base, s)
        assert got.keys() == want[s].keys() and all(got[k] == want[s][k] for k in got), s
    assert dayprofile.purged_dates(con) == dates and dayprofile.symbols(con, dates[0]) == sorted(SYMS)
    con.close()
    assert [h["state"] for h in e.m.history()] == ["done"] * 5
    assert {x["date"]: x["where"] for x in e.m.overview()["days"]}[dates[0]] == "NAS"
    bars = load_day_bars_nas(lambda fn: fn(e.nas, 5, None), dates[0], list(SYMS))
    assert len(bars["005930"].t) == 20
    # 정리한 날이 남아 있는 archive-nas 를 다시 돌려도 문제없음
    src = SqliteSource(e.toss)
    assert archive_extra({"toss": src}, e.nas, today=TODAY, include_today=True, trading_days=e.days, keep_days={"toss_keep_1m_days": 30}, only=["toss_bars_1m"])["ok"]
    src.close()


def test_cleanup_resume_after_interrupt(env):
    e, d = env, env.days[0]
    c = sqlite3.connect(e.toss)
    c.executescript(dayprofile.SCHEMA)
    dayprofile.build(c, d)
    c.execute("INSERT INTO toss_purged VALUES (?,?,?,?,NULL)", (d, "deleting", 80, 1))
    c.execute("DELETE FROM toss_bars_1m WHERE date=? AND symbol IN ('005930','000660')", (d,))     # 절반만 지우고 멈춘 상태
    c.commit()
    r = mdquery.read_minute_bars("035720", d, d, local_path=e.toss, nas_query=lambda q, p: e.nas.query(q, p))
    assert len(r["rows"]) == 20 and {x["_src"] for x in r["rows"]} == {"nas"}                      # 정리 중인 날은 NAS 기준
    x = next(x for x in e.m.preview(10)["candidates"] if x["date"] == d)
    assert x["resume"]
    assert _clean(e, 10, [d])["result"]["deleted_rows"] == 40 and _n(e, d) == 0
    assert c.execute("SELECT state FROM toss_purged WHERE date=?", (d,)).fetchone()[0] == "done"
    assert c.execute("SELECT COUNT(*) FROM toss_day_profile WHERE date=?", (d,)).fetchone()[0] == 4    # 처음 만든 요약을 절반짜리로 덮지 않음
    c.close()


# ---------------------------------------------------------------- 통합 조회
def test_range_merge_dedup_and_nas_down(env):
    e = env
    asked = []

    def nq(q, p):
        asked.append(p)
        return e.nas.query(q, p)
    a, b = e.days[0], e.days[-1]
    r = mdquery.read_minute_range("005930", a, b, local_path=e.toss, nas_query=nq)
    keys = [(x["date"], x["t"]) for x in r["rows"]]
    assert len(keys) == len(set(keys)) == 24 * 20 and r["nas"] == "not_needed" and not asked       # 로컬로 충분하면 NAS 에 묻지 않음
    _clean(e, 10, e.days[:5])
    asked.clear()
    r = mdquery.read_minute_range("005930", a, b, local_path=e.toss, nas_query=nq)
    assert len(r["rows"]) == 24 * 20 and r["nas"] == "ok" and max(p[2] for p in asked) <= e.days[4]     # 정리한 구간만 물음

    def down(q, p):
        raise NasUnavailable("connect", "꺼짐")
    r = mdquery.read_minute_range("005930", a, b, local_path=e.toss, nas_query=down)
    assert len(r["rows"]) == 19 * 20 and r["nas"].startswith("offline") and r["missing"]
    with pytest.raises(ValueError):
        mdquery.read_minute_range("005930", "2024-01-01", "2026-01-01", local_path=e.toss, nas_query=None)


# ---------------------------------------------------------------- 키움 과거일(재생·실험)
def _repo_with_past(tmp_path, *, fail=False):
    days = _days(12)
    db = Database("sqlite", path=str(tmp_path / "k.db"))
    rp = Repo(db, live_date=days[-1], origin="live", today=lambda: days[-1])
    rp.init_live()
    db.executemany("INSERT INTO trading_days (date, prev_date, open_ts, close_ts) VALUES (?,?,?,?)", [(d, None, day_open_ts(d), day_open_ts(d) + 1) for d in days])
    db.execute("INSERT INTO symbols (symbol, name, kind, market, listed_date, origin) VALUES ('005930','가','stock','KOSPI','2000-01-01','live')")
    n = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    n.migrate()
    calls = []
    for i, d in enumerate(days):
        rows = [("005930", d, m, day_open_ts(d) + m * 60, 100, 101, 99, 100 + i, 10, 1000, day_open_ts(d) + m * 60 + 61, "ws") for m in range(30)]
        cols = ["symbol", "date", "m", "ts", "o", "h", "l", "c", "volume", "value", "avail", "src"]
        if i >= 6:
            db.executemany(f"INSERT INTO bars_1m ({', '.join(cols)}) VALUES ({', '.join('?' * 12)})", rows)
        n.upsert("bars_1m", cols, ["symbol", "date", "m"], rows)

    def read(fn):
        calls.append(1)
        if fail:
            raise NasUnavailable("connect", "연결 실패")
        return fn(n, 5, None)
    rp.past = pastdays.PastDays(db, read)
    rp.past.remember(days[:6])
    rp.invalidate()
    return rp, days, calls


def test_past_day_from_nas(tmp_path):
    rp, days, calls = _repo_with_past(tmp_path)
    assert rp.days() == days[6:] and rp.past_days() == days[:6] and rp.all_days() == days and not calls      # 목록은 NAS 접속 없음
    assert rp.prev_days(days[-1], 5) == days[6:11] and not calls                                              # 실시간 날짜는 NAS 를 쓰지 않음
    d = days[2]
    rp.preload([d])
    ctx = Ctx(d, at(d, "09:10"), Feed(), "replay", "full")
    assert "005930" in rp.day(d) and rp.gaps(d) == [] and rp.feed_status(ctx)["state"]
    assert rp.prev_days(days[7], 5) == days[2:7]                                                              # 로컬 창 앞쪽을 이어 붙임
    n = len(calls)
    rp.prev_days(days[7], 5)
    assert len(calls) == n                                                                                     # 다시 읽지 않음


def test_past_day_nas_down(tmp_path):
    rp, days, calls = _repo_with_past(tmp_path, fail=True)
    with pytest.raises(pastdays.PastUnavailable, match="자료가 없는 것이 아닙니다"):
        rp.preload([days[2]])
    assert rp.prev_days(days[7], 5) == days[6:7]             # 로컬에 있는 날은 NAS 없이 기존처럼
    n = len(calls)
    rp.prev_days(days[7], 5)
    assert len(calls) == n                                    # 실패를 잠시 기억해 화면을 붙잡지 않음


# ---------------------------------------------------------------- 용량 기록
def test_measure_no_forecast_until_enough_history(env):
    e = env
    assert e.m.measure() > 3
    assert e.m.trend()["exhaustion"]["days_left"] is None
    gb = 1 << 30
    for i in range(10):
        day = (date(2026, 12, 11) + timedelta(days=i)).isoformat()
        e.db.upsert("storage_measure", ["day", "name", "bytes", "at"], ["day", "name"], [(day, "disk.used", (40 + i) * gb, 1), (day, "disk.total", 72 * gb, 1)])
    x = e.m.trend()
    assert x["series"]["disk.used"]["per_day"] == gb and x["exhaustion"]["days_left"] == 23
    assert all("vacuum" in f for f in e.m.sqlite_files())
    assert e.m.vacuum("toss")["ok"] is False                  # 돌려받을 공간이 적으면 실행하지 않음


# ---------------------------------------------------------------- 권한
def test_manage_api_admin_only(live):
    s, db, _ = live
    P = "/api/data/storage/manage"
    _, c = make(s, db)
    _, m = make(s, db)
    as_user(m, MEMBER)
    for cl, code in ((c, 401), (m, 403)):
        assert cl.get(P).status_code == code
        for path in ("/preview", "/verify", "/resend", "/cleanup", "/measure"):
            assert cl.post(P + path, json={"dates": ["2026-12-01"]}).status_code == code
        assert cl.put(P + "/policy", json={"keep_days": 5}).status_code == code
        assert cl.post("/api/data/history/minutes", json={}).status_code == code
    _, a = make(s, db)
    as_user(a, ADMIN)
    r = a.get(P)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["cleanup_enabled"] is False
    assert a.post(P + "/preview", json={"keep_days": 10}).status_code == 200
    assert a.post(P + "/verify", json={"dates": ["2026-12-01"]}).status_code == 409             # NAS 미설정
    assert a.post(P + "/cleanup", json={"keep_days": 10, "dates": ["2026-12-01"]}).status_code == 409


MY = os.environ.get("STOCKAPP_TEST_MYSQL56")


@pytest.mark.skipif(not MY, reason="STOCKAPP_TEST_MYSQL56 미지정")
def test_real_mysql56_verify_resend_cleanup_read(env):
    """대조·재전송·정리·과거일 읽기 SQL 이 실제 MySQL 5.6 에서도 같은 결과인지."""
    from mysqltemp import ExternalMySQL

    from stockapp import archive, mdnas

    my = ExternalMySQL(MY).start()
    e = env
    try:
        cfg = archive.nas_config(my.env())
        n = NasStore(archive.connect_mysql(cfg), "mysql")
        n.migrate()
        src = SqliteSource(e.toss)
        assert archive_extra({"toss": src}, n, today=TODAY, include_today=True, trading_days=e.days, keep_days={"toss_keep_1m_days": 30}, only=["toss_bars_1m"])["ok"]
        src.close()
        e.m.nas_open = lambda: NasStore(archive.connect_mysql(cfg), "mysql")
        e.m.nas_killer = lambda: archive.connect_mysql(cfg)
        e.m.md_saved = lambda: {"last_ok": {"checked_at": int(e.clock.now), **mdnas.status(n)}}
        d = e.days[0]
        n.execute("UPDATE toss_bars_1m SET o=o+1 WHERE date=%s AND symbol='0001A0' AND t=550", (d,))
        n.commit()
        assert e.m.start("verify", {"dates": [d]}, "t", wait=True)["result"]["days"][0]["counts"] == {"value": 1}
        r = e.m.start("resend", {"dates": [d]}, "t", wait=True)
        assert r["result"]["ok"] and r["result"]["days"][0]["sent_symbols"] == 1, r
        r = _clean(e, 10, e.days[:3])
        assert r["state"] == "done" and r["result"]["deleted_rows"] == 240, r
        n.commit()
        assert n.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0] == 24 * 80
        svc = mdnas.MdNasService(enabled=True, configured=True, connect=e.m.nas_killer, db=e.db)

        def q(sql, p):
            return svc.read(lambda nas, lim, k: mdnas.timed_query(nas, sql, p, limit_s=lim, killer=k))
        got = mdquery.read_minute_range("005930", e.days[0], e.days[-1], local_path=e.toss, nas_query=q)
        assert len(got["rows"]) == 24 * 20 and got["nas"] == "ok"
        assert len(load_day_bars_nas(svc.read, d, list(SYMS))["0001A0"].t) == 20
        n.upsert("bars_1m", ["symbol", "date", "m", "ts", "o", "h", "l", "c", "volume", "value", "avail", "src"], ["symbol", "date", "m"],
                 [("005930", d, 0, 1, 100, 101, 99, 100, 5, 500, 61, "ws")])
        n.commit()
        assert svc.read(lambda nas, lim, k: pastdays.read_day(nas, lim, k, d)).n_bars == 1
        assert any(g["name"] == "토스 1분봉" for g in e.m.overview()["nas_groups"])
        n.close()
    finally:
        my.stop()
