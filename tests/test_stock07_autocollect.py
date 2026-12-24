"""STOCK-07 자동 수집·누락 자동 복구: 계획(외부 호출 0)·증분·따라잡기·누락 탐색/복구·NAS 장애·재시도·중복 방지·달력·
시장 이야기 준비 상태·보고서·관리자 권한·내부 실행 신호. 외부 응답은 가짜(FakeTransport), NAS 는 sqlite 모의 또는
시험용 MySQL 5.6(STOCKAPP_TEST_MYSQL56, max_allowed_packet 1MiB). 운영 NAS·실제 공급처·실제 인증정보를 쓰지 않는다.
"""

from __future__ import annotations

import os
import urllib.parse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from stockapp import auth, mdnas
from stockapp.autocollect import gaps as G
from stockapp.autocollect import planner as PL
from stockapp.autocollect import rules as R
from stockapp.autocollect import state as A
from stockapp.autocollect.markets import Calendar, avail_ts, expected_latest, market_for, session_info
from stockapp.autocollect.readiness import story_readiness
from stockapp.autocollect.worker import AutoWorker
from stockapp.backfill import store as S
from stockapp.extract.adapters import Ctx, retry_after
from stockp0.http import HttpResponse

from test_stock05_extract import ADMIN, MEMBER, SECRETS, World, live, make, nuni_env, run  # noqa: F401
from test_stock04_md import env  # noqa: F401
from test_stock06_backfill import KeepNas, allow, nas_count, nas_of, ready_world  # noqa: F401

KST = ZoneInfo("Asia/Seoul")
TODAY = date(2026, 12, 18)          # 금요일
FRED10 = {"series_id": "RATE.US.UST10Y", "provider_id": "fred"}
VIXK = {"series_id": "IDX.US.VIX", "provider_id": "kis"}
KTB3 = {"series_id": "RATE.KR.KTB3Y", "provider_id": "ecos"}


def kst(y, m, d, hh=8, mm=0) -> float:
    return datetime(y, m, d, hh, mm, tzinfo=KST).timestamp()


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def setup(s, db, *, world=None, keys=("RATE.US.UST10Y|fred|DGS10", "IDX.US.VIX|kis|VIX", "RATE.KR.KTB3Y|ecos|817Y002/010200000"),
          terms=("fred", "kis", "ecos"), now=None):
    app, c, w = ready_world(s, db, world, keys=keys, terms=terms)
    clk = Clock(now or kst(2026, 12, 19, 8, 0))
    app.state.autocollect.wall = clk
    app.state.backfill.wall = clk
    return app, c, w, clk


def aworker(app, db, nas, clk, **kw):
    x = app.state.extract

    def ctx_factory(b):
        return Ctx(budget=b, transport=x.tr, today=datetime.fromtimestamp(clk(), KST).date(), external_ok=True, key=x._key, cred=x._cred,
                   macro_svc=app.state.macro, db=db)

    def connect():
        nas.connects += 1
        if nas.down:
            from test_stock06_backfill import OpErr
            raise OpErr(2003, "Can't connect to MySQL server")
        return nas
    svc = app.state.autocollect
    return AutoWorker(db=db, connect_nas=connect, ctx_factory=ctx_factory, hub=app.state.hub, external_allowed=lambda: (True, ""),
                      sleep=lambda _s: None, poll_s=0, nas_backoff_s=0, wall=clk, today=lambda: datetime.fromtimestamp(clk(), KST).date(),
                      after_task=svc.reconcile, **kw)


def enable(c, links):
    r = c.post("/api/data/autocollect/enable", json={"enabled": True, "links": links})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def tick(c):
    r = c.post("/api/data/autocollect/tick", json={})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def row(c, link):
    return next(r for r in c.get("/api/data/autocollect/overview").json()["data"]["rows"]
                if r["series_id"] == link["series_id"] and r["provider_id"] == link["provider_id"])


def weekdays(a: date, b: date) -> int:
    return sum(1 for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5)


def seed_cal(nas, market, a: date, b: date, closed=()):
    m = __import__("stockapp.autocollect.markets", fromlist=["MARKET_BY_ID"]).MARKET_BY_ID[market]
    rows = []
    d = a
    while d <= b:
        if d.weekday() < 5:
            o = 0 if d.isoformat() in closed else 1
            rows.append((market, d.isoformat(), o, m.open_local if o else None, m.close_local if o else None, None, None, 0, "시험 휴장" if not o else None,
                         m.tz, "시험 달력", "official", 1))
        d += timedelta(days=1)
    cols = ["market_id", "trade_date", "is_open", "open_local", "close_local", "open_at", "close_at", "early_close", "holiday_reason", "tz", "source",
            "verify_status", "updated_at"]
    mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, "md_market_calendar", cols, ["market_id", "trade_date"], cols[2:]), rows)
    nas.commit()


# ====================================================================== 계획·권한(외부 호출 0)
def test_overview_preview_no_external_no_nas_and_disabled_by_default(live):
    s, db, _ = live
    app, c, w, clk = setup(s, db)
    n0 = len(w.calls)
    o = c.get("/api/data/autocollect/overview")
    assert o.status_code == 200, o.text
    d = o.json()["data"]
    assert {r["provider_id"] for r in d["rows"] if r["enabled"]} == {"yahoo"}      # 기본으로 켜는 것은 사용자가 정한 야후뿐(D-172)
    assert d["readiness"]["total"] == 12 and "핵심 지표 12개 중" in d["readiness"]["summary"]
    p = c.post("/api/data/autocollect/preview", json={}).json()["data"]
    assert p["external_calls"] == 0 and p["nas_access"] == 0 and p["due"] == 0
    c.get("/api/data/gaps/overview")
    c.get("/api/data/autocollect/calendar")
    c.get("/api/data/autocollect/report?period=7d")
    assert len(w.calls) == n0                                   # 화면·계획·보고서는 외부 호출 0
    assert db.scalar("SELECT COUNT(*) FROM bf_job") == 0        # 쓰기 0


def test_enable_all_never_forces_unconfirmed_terms(live):
    s, db, _ = live
    app, c, w, clk = setup(s, db, terms=("fred",))
    r = c.post("/api/data/autocollect/enable", json={"enabled": True, "scope": "all"}).json()["data"]
    on = {(x["series_id"], x["provider_id"]) for x in c.get("/api/data/autocollect/overview").json()["data"]["rows"] if x["enabled"]}
    assert ("RATE.US.UST10Y", "fred") in on
    assert ("IDX.US.VIX", "kis") not in on and ("CMD.WTI", "kis") not in on      # 이용조건 미확인은 켜지지 않음
    assert any(x["provider_id"] == "kis" for x in r["refused"])
    # 이용조건을 금지로 바꾸면 다음 실행부터 즉시 반영(수집 불가, 대기열 0)
    allow(c, "fred", items=("auto_collect",), status="forbidden")
    app.state.extract._hold_cache = None
    assert row(c, FRED10)["status"] == "blocked"
    tick(c)
    assert db.scalar("SELECT COUNT(*) FROM bf_task WHERE provider_id='fred'") == 0


def test_admin_only_and_not_configured(live):
    s, db, _ = live
    app, c, w, clk = setup(s, db)
    m = TestClient(app, raise_server_exceptions=False)
    m.cookies.set(auth.SESSION_COOKIE, auth.new_session(MEMBER, "회원", auth.config(nuni_env())))
    for path in ("/api/data/autocollect/overview", "/api/data/gaps/overview", "/api/data/autocollect/report"):
        assert m.get(path).status_code == 403
    assert m.post("/api/data/autocollect/tick", json={}).status_code == 403
    assert m.post("/api/data/autocollect/enable", json={"enabled": True, "scope": "all"}).status_code == 403
    app2, c2, _ = make(s, db, admins=None)
    r = c2.get("/api/data/autocollect/overview")
    assert r.status_code in (403, 503) and "설정" in r.text


def test_internal_signal_token_and_single_scheduler(live, monkeypatch):
    s, db, _ = live
    app, c, w, clk = setup(s, db)
    monkeypatch.setenv("STOCKAPP_INTERNAL_TOKEN", "t-internal-test")
    anon = TestClient(app, raise_server_exceptions=False)
    assert anon.post("/api/internal/jobs/md-auto").status_code == 401
    r = anon.post("/api/internal/jobs/md-auto", headers={"X-Internal-Token": "t-internal-test"}, json={})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["nothing_to_do"]
    assert "md-auto" in anon.get("/api/internal/jobs", headers={"X-Internal-Token": "t-internal-test"}).json()["jobs"]
    app.state.autocollect.scheduler = "worker"
    r = anon.post("/api/internal/jobs/md-auto", headers={"X-Internal-Token": "t-internal-test"}, json={})
    assert r.json()["skipped"] == "scheduler"                    # 일정 주체는 하나


# ====================================================================== 증분·반복·따라잡기
def test_incremental_collect_repeat_and_catchup_after_3day_outage(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    enable(c, [FRED10, VIXK])
    r0 = row(c, VIXK)
    assert r0["status"] == "no_data" and r0["expected_date"] == "2026-12-18"      # 미국 12-18(금) 마감 06:00 KST + 90분 → 07:30 공개
    assert row(c, FRED10)["expected_date"] == "2026-12-17"                       # FRED 는 다음 영업일 반영
    t = tick(c)
    assert t["enqueued"] == 2 and t["external_calls"] == 0
    pr = {x["series_id"]: x["priority"] for x in S.tasks(db, job_id=t["job_id"])}
    assert pr["RATE.US.UST10Y"] == R.LANES[2][1] and pr["IDX.US.VIX"] == R.LANES[2][1]    # 시장 이야기 핵심 → 2단계
    aworker(app, db, nas, clk).run(once=True)
    n1 = nas_count(nas, "md_daily", "IDX.US.VIX", "kis")
    assert n1 == weekdays(date(2026, 11, 17), date(2026, 12, 18))
    st = A.link(db, "IDX.US.VIX", "kis")
    assert st["last_ok_at"] and st["consec_fail"] == 0 and st["last_data_date"] == "2026-12-18"
    assert row(c, VIXK)["status"] == "up_to_date"
    # 같은 시각에 다시 실행 신호 → 할 일 없음(외부 호출 0)
    calls = len(w.calls)
    t2 = tick(c)
    assert t2["enqueued"] == 0 and t2["nothing_to_do"]
    aworker(app, db, nas, clk).run(once=True)
    assert len(w.calls) == calls
    # 3일 서버 중단 뒤(12-23 수 08:00) — 실행 신호 한 번으로 미수집 거래일 + 중첩 구간만
    clk.t = kst(2026, 12, 24, 8, 0)
    t3 = tick(c)
    assert t3["enqueued"] == 2
    calls = len(w.calls)
    aworker(app, db, nas, clk).run(once=True)
    new_calls = [u for u in w.calls[calls:] if "chartprice" in u]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(new_calls[0]).query))
    assert q["FID_INPUT_DATE_1"] == "20261213"                 # NAS 최종일 12-18 − 중첩 5일부터(전체 과거 재수집 없음)
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == n1 + weekdays(date(2026, 12, 21), date(2026, 12, 23))
    tt = S.tasks(db, job_id=t3["job_id"])
    vix = next(x for x in tt if x["series_id"] == "IDX.US.VIX")
    # 중첩 구간은 다시 받아 대조만(새 행 = 새 거래일 수). 가짜 공급처는 위치에 따라 값이 달라 '수정'으로 잡힘 → 이전 값은 수정 이력에
    assert vix["rows_new"] == weekdays(date(2026, 12, 21), date(2026, 12, 23)) and vix["rows_same"] + vix["rows_changed"] >= 3
    if vix["rows_changed"]:
        assert nas.query("SELECT COUNT(*) FROM md_value_revision WHERE series_id='IDX.US.VIX' AND provider_id='kis'")[0][0] >= vix["rows_changed"]
    f = next(x for x in tt if x["series_id"] == "RATE.US.UST10Y")
    assert f["state"] in ("done", "partial") and f["target_from"] == "2026-12-10"   # 12-17 − 중첩 7일
    # 동일 작업 반복: 같은 기간 즉시 수집을 다시 해도 새 행 0
    rn = c.post("/api/data/autocollect/run-now", json={"links": [VIXK]}).json()["data"]
    assert rn["tasks"] == 1
    aworker(app, db, nas, clk).run(once=True)
    t4 = S.tasks(db, job_id=rn["job_id"])[0]
    assert t4["rows_new"] == 0 and t4["rows_same"] > 0 and t4["state"] in ("done", "partial")
    rep = c.get("/api/data/autocollect/report?period=7d").json()["data"]
    assert rep["counts"]["tasks_ok"] >= 5 and rep["counts"]["by_provider"]["kis"]["success_rate"] == 100.0
    md = c.get("/api/data/autocollect/report?period=7d&format=md")
    assert md.status_code == 200 and "공급처별 성공률" in md.text
    for x in SECRETS:
        assert x not in md.text and x not in str(rep)


def test_nas_outage_7days_waits_then_resumes_without_duplicates(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    enable(c, [VIXK])
    tick(c)
    aworker(app, db, nas, clk).run(once=True)
    base = nas_count(nas, "md_daily", "IDX.US.VIX", "kis")
    # NAS 7일 중단
    nas.down = True
    clk.t = kst(2026, 12, 29, 8, 0)
    t = tick(c)
    assert t["enqueued"] == 1
    calls = len(w.calls)
    wk = aworker(app, db, nas, clk)
    wk.run(once=True)
    task = S.tasks(db, job_id=t["job_id"])[0]
    assert task["state"] == "waiting_nas"
    assert len(w.calls) == calls                      # NAS 가 없으면 공급처를 부르지 않음(OVH 에 쌓지 않음)
    assert row(c, VIXK)["status"] == "nas_wait"
    assert tick(c)["enqueued"] == 0                   # 같은 연결 중복 작업 없음
    # 복구 → 미완료 작업 이어받기
    nas.down = False
    clk.t = kst(2027, 1, 5, 8, 0)
    wk2 = aworker(app, db, nas, clk)
    wk2.nas_down_until = 1.0
    wk2.run(once=True)
    task = S.tasks(db, job_id=t["job_id"])[0]
    assert task["state"] in ("done", "partial"), task["last_error"]
    # 다음 실행 신호가 나머지 기간을 따라잡음
    t2 = tick(c)
    assert t2["enqueued"] == 1
    aworker(app, db, nas, clk).run(once=True)
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == base + weekdays(date(2026, 12, 21), date(2027, 1, 4))
    dup = nas.query("SELECT trade_date, COUNT(*) FROM md_daily WHERE series_id='IDX.US.VIX' AND provider_id='kis' GROUP BY trade_date HAVING COUNT(*) > 1")
    assert not dup


def test_provider_failure_retry_schedule_then_recovers(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    world = World()
    app, c, w, clk = setup(s, db, world=world)
    enable(c, [FRED10])
    world.mode["fred"] = "429"
    tick(c)
    aworker(app, db, nas, clk).run(once=True)
    r = row(c, FRED10)
    assert r["status"] == "retry_wait" and r["consec_fail"] == 1 and r["last_error_label"] == "호출 한도 초과"
    assert r["next_retry_at"] - clk.t == pytest.approx(5 * 60, abs=5)
    assert tick(c)["enqueued"] == 0                     # 5분 전에는 다시 부르지 않음
    clk.t += 6 * 60
    world.mode.pop("fred")
    assert tick(c)["enqueued"] == 1
    aworker(app, db, nas, clk).run(once=True)
    r = row(c, FRED10)
    assert r["consec_fail"] == 0 and r["status"] in ("up_to_date", "waiting_provider")
    # 재시도 간격은 설정 가능
    c.post("/api/data/autocollect/schedule", json={"links": [FRED10], "change": {"retry_min": [1, 2]}})
    assert row(c, FRED10)["config"]["retry_min"] == [1, 2]


def test_auth_expired_not_retried_until_credentials_change(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    world = World()
    app, c, w, clk = setup(s, db, world=world)
    enable(c, [VIXK])
    world.mode["kis"] = "auth"
    app.state.macro._kis = None
    tick(c)
    aworker(app, db, nas, clk).run(once=True)
    r = row(c, VIXK)
    assert r["status"] == "failed" and r["last_error_label"] == "인증 만료·인증 실패"
    clk.t += 3 * 3600
    assert tick(c)["enqueued"] == 0                          # 무한 재시도 없음
    # 관리자가 인증정보를 다시 등록(개정 번호 증가) → 다음 실행에서 다시 시도
    db.execute("INSERT INTO provider_state (provider, revision, updated_at) VALUES ('kis', 99, 1) "
               "ON CONFLICT(provider) DO UPDATE SET revision=revision+1")
    world.mode.pop("kis")
    assert tick(c)["enqueued"] == 1
    # '실패 항목 다시 수집'
    world.mode["kis"] = "auth"
    aworker(app, db, nas, clk).run(once=True)
    world.mode.pop("kis")
    rr = c.post("/api/data/autocollect/retry-failed", json={}).json()["data"]
    assert rr["tasks"] == 1


def test_process_killed_mid_task_resumes_and_duplicate_signals(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    enable(c, [VIXK, FRED10])
    t = tick(c)
    tid = next(x["id"] for x in S.tasks(db, job_id=t["job_id"]) if x["series_id"] == "IDX.US.VIX")
    # 수집 중 프로세스 종료 흉내: running 으로 남음 + 워커 잠금 신호 끊김
    S.update_task(db, tid, state="running")
    db.execute("INSERT INTO bf_lock (name, owner, pid, host, started_at, heartbeat_at) VALUES ('md-backfill-worker','dead',1,'h',1,1)")
    assert row(c, VIXK)["status"] == "running"
    assert tick(c)["enqueued"] == 0                     # 중복 실행 없음
    aworker(app, db, nas, clk).run(once=True)            # 새 워커: 끊긴 잠금 넘겨받고 진행 중 task 이어받기
    assert S.get_task(db, tid)["state"] in ("done", "partial")
    # 실행 신호 동시 도착(n8n 중복) → 하나만
    svc = app.state.autocollect
    owner = svc._lock(clk.t)
    assert svc.tick(trigger="n8n")["skipped"] == "busy"
    svc._unlock(owner)
    # 수동 즉시 수집과 자동 실행 충돌 → 연결당 작업 하나
    clk.t = kst(2026, 12, 22, 8, 0)
    rn = c.post("/api/data/autocollect/run-now", json={"links": [VIXK]}).json()["data"]
    assert rn["tasks"] == 1
    t2 = tick(c)
    assert all(x["series_id"] != "IDX.US.VIX" for x in S.tasks(db, job_id=t2["job_id"])) if t2["job_id"] else True
    assert any("IDX.US.VIX" in x for x in t2["skipped"]) or row(c, VIXK)["status"] in ("queued", "running")


def test_backfill_and_auto_do_not_collide_and_auto_goes_first(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    # STOCK-06 과거 수집이 같은 연결에 대기 중이면 자동 수집은 그 연결을 건너뜀
    r = c.post("/api/data/backfill/jobs", json={"links": [VIXK], "period": "custom", "start": "2026-01-01", "end": "2026-12-18", "mode": "full"})
    assert r.status_code == 200, r.text
    enable(c, [VIXK, FRED10])
    t = tick(c)
    made = {x["series_id"] for x in S.tasks(db, job_id=t["job_id"])}
    assert made == {"RATE.US.UST10Y"}
    # 대기열 순서: 자동 수집(우선순위 음수)이 과거 수집(1~3)보다 먼저
    wk = aworker(app, db, nas, clk)
    first = wk.claim()
    assert first["mode"] == "auto"
    # 과거 수집이 도는 중에 급한 자동 수집이 오면 구간 사이에서 양보(이어받기 위치 유지)
    S.update_task(db, first["id"], state="queued")
    bft = next(x for x in S.tasks(db, series_id="IDX.US.VIX") if x["mode"] == "full")
    from stockapp.backfill.engine import Pause
    with pytest.raises(Pause):
        wk._control({**bft, "priority": 1})
    # 쉬는 시간(--quiet, 장중 과거 수집 멈춤)은 장기 백필에만: 자동 수집은 계속, 과거 수집 task 는 고르지 않음
    clk.t = kst(2026, 12, 21, 10, 0)            # 월요일 10:00 KST
    qw = aworker(app, db, nas, clk, quiet="08:30-16:00")
    got = qw.claim()
    assert got["mode"] == "auto"
    qw._control(got)                              # 자동 수집은 쉬는 시간에도 멈추지 않음
    S.update_task(db, got["id"], state="done")
    assert qw.claim() is None                     # 남은 것은 과거 수집뿐 → 쉬는 시간이라 고르지 않음
    with pytest.raises(Pause):
        qw._control({**bft, "priority": 0})


# ====================================================================== 누락 탐색·복구
def test_mid_gap_found_and_repaired_with_calendar_holiday_not_gap(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db, now=kst(2026, 12, 18, 20, 0))
    seed_cal(nas, "KRX", date(2026, 10, 1), date(2026, 12, 31), closed=("2026-12-25",))
    wk = aworker(app, db, nas, clk)
    wk.refresh_calendar()
    enable(c, [KTB3])
    assert row(c, KTB3)["expected_date"] == "2026-12-18"
    tick(c)
    wk.run(once=True)
    full = nas_count(nas, "md_observation", "RATE.KR.KTB3Y", "ecos")
    assert full > 15
    # 과거 중간 날짜 2개 삭제(최댓값만 보면 놓치는 누락)
    nas.execute("DELETE FROM md_observation WHERE series_id='RATE.KR.KTB3Y' AND provider_id='ecos' AND obs_date IN ('2026-12-02','2026-12-03')")
    nas.commit()
    r = G.scan(nas, "RATE.KR.KTB3Y", "ecos", "2026-11-18", "2026-12-18", now=1)
    assert r["missing"] == [["2026-12-02", "2026-12-03"]] and not r["suspect"]
    # 다음 거래일 자동 수집 → 최근 탐색 구간의 확정 누락을 찾아 바로 복구
    clk.t = kst(2026, 12, 21, 20, 0)
    tick(c)
    wk.run(once=True)
    assert nas_count(nas, "md_observation", "RATE.KR.KTB3Y", "ecos") == full + weekdays(date(2026, 12, 21), date(2026, 12, 21))
    st = nas.query("SELECT state FROM md_gap WHERE series_id='RATE.KR.KTB3Y' AND provider_id='ecos' AND gap_from='2026-12-02'")
    assert st and st[0][0] == "filled"
    g = c.get("/api/data/gaps/overview").json()["data"]
    assert any(x["from"] == "2026-12-02" and x["code"] == "filled" for x in g["rows"])
    # 휴장일(12-25)은 자료가 없어도 누락이 아님
    clk.t = kst(2026, 12, 28, 20, 0)
    wk.refresh_calendar()
    assert row(c, KTB3)["expected_date"] == "2026-12-28"
    r = G.scan(nas, "RATE.KR.KTB3Y", "ecos", "2026-12-21", "2026-12-28", now=2)
    assert all("2026-12-25" not in (a, b) for a, b in r["missing"]) and r["holiday_days"] >= 1


def test_suspect_gap_without_calendar_repaired_once_then_absent(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    enable(c, [VIXK])
    tick(c)
    wk = aworker(app, db, nas, clk)
    wk.run(once=True)
    nas.execute("DELETE FROM md_daily WHERE series_id='IDX.US.VIX' AND provider_id='kis' AND trade_date='2026-12-09'")
    nas.commit()
    r = G.scan(nas, "IDX.US.VIX", "kis", "2026-11-18", "2026-12-18", now=1)
    assert r["suspect"] == [["2026-12-09", "2026-12-09"]] and not r["missing"]      # NYSE 달력 없음 → 확정 아님(누락 의심)
    clk.t = kst(2026, 12, 22, 8, 0)
    tick(c)
    wk.run(once=True)
    assert nas.query("SELECT state FROM md_gap WHERE series_id='IDX.US.VIX' AND gap_from='2026-12-09'")[0][0] == "filled"
    # 관리자 무시·해제 → 워커가 NAS 에 반영
    nas.execute("DELETE FROM md_daily WHERE series_id='IDX.US.VIX' AND provider_id='kis' AND trade_date='2026-12-08'")
    nas.commit()
    G.scan(nas, "IDX.US.VIX", "kis", "2026-11-18", "2026-12-18", now=3)
    wk._gaps_snapshot("IDX.US.VIX", "kis")
    rr = c.post("/api/data/gaps/ignore", json={**VIXK, "from": "2026-12-08", "kind": "calendar_unknown", "reason": ""})
    assert rr.status_code == 400                               # 사유 필수
    c.post("/api/data/gaps/ignore", json={**VIXK, "from": "2026-12-08", "kind": "calendar_unknown", "reason": "시험 휴장"})
    wk._housekeeping()
    assert nas.query("SELECT state FROM md_gap WHERE series_id='IDX.US.VIX' AND gap_from='2026-12-08'")[0][0] == "ignored"
    c.post("/api/data/gaps/unignore", json={**VIXK, "from": "2026-12-08", "kind": "calendar_unknown"})
    wk._housekeeping()
    assert nas.query("SELECT state FROM md_gap WHERE series_id='IDX.US.VIX' AND gap_from='2026-12-08'")[0][0] == "open"
    # 선택 재수집(관리자) → 복구 작업
    g = c.get("/api/data/gaps/overview").json()["data"]
    it = next(x for x in g["rows"] if x["from"] == "2026-12-08")
    rc = c.post("/api/data/gaps/recollect", json={"items": [it]}).json()["data"]
    assert rc["tasks"] == 1
    wk.run(once=True)
    assert nas.query("SELECT state FROM md_gap WHERE series_id='IDX.US.VIX' AND gap_from='2026-12-08'")[0][0] == "filled"


def test_gap_scan_request_makes_no_external_calls(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w, clk = setup(s, db)
    enable(c, [VIXK])
    tick(c)
    wk = aworker(app, db, nas, clk)
    wk.run(once=True)
    wk.snapshot_link("IDX.US.VIX", "kis", "daily")
    calls = len(w.calls)
    r = c.post("/api/data/gaps/scan", json={"scope": "all", "start": "2026-01-01", "end": "2026-12-18"}).json()["data"]
    assert r["tasks"] >= 1 and r["external_calls"] == 0
    wk.run(once=True)
    assert len(w.calls) == calls
    j = S.tasks(db, job_id=r["job_id"])[0]
    assert j["state"] == "done"
    # 탐색 끝은 기대 최신일까지(공개 전 날짜를 '누락 의심'으로 세지 않음)
    exp = row(c, VIXK)["expected_date"]
    assert exp and j["target_to"] == min("2026-12-18", exp)
    r2 = c.post("/api/data/gaps/scan", json={"links": [VIXK], "start": "2026-12-01", "end": "2026-12-31"}).json()["data"]
    assert S.tasks(db, job_id=r2["job_id"])[0]["target_to"] == exp


# ====================================================================== 달력·시간대·발표 주기(순수 계산)
def test_us_dst_and_market_timezones():
    cal = Calendar()
    # 2026-03-06(금, 표준시) 마감 16:00 EST = 3-7 06:00 KST, 2026-03-09(월, 서머타임) 16:00 EDT = 3-10 05:00 KST
    assert session_info(cal, "NYSE", date(2026, 3, 6))["close_kst"] == "2026-03-07 06:00"
    i = session_info(cal, "NYSE", date(2026, 3, 9))
    assert i["close_kst"] == "2026-03-10 05:00" and i["dst"]
    # 런던·베를린은 3월 마지막 일요일 전환(미국과 다른 날)
    assert session_info(cal, "LSE", date(2026, 3, 27))["close_kst"] == "2026-03-28 01:30"
    assert session_info(cal, "LSE", date(2026, 3, 30))["close_kst"] == "2026-03-31 00:30"
    assert session_info(cal, "JPX", date(2026, 7, 1))["close_kst"] == "2026-07-01 15:30"      # 일본은 서머타임 없음(한국과 같은 시각)
    for tz in ("Asia/Seoul", "America/New_York", "Asia/Tokyo", "Asia/Shanghai", "Asia/Hong_Kong", "Asia/Taipei", "Europe/London", "Europe/Berlin"):
        ZoneInfo(tz)
    # 미국 장 마감 뒤 + 90분: 서머타임이면 한국 06:30, 표준시면 07:30
    assert datetime.fromtimestamp(avail_ts(cal, "NYSE", date(2026, 7, 1), delay_min=90), KST).strftime("%H:%M") == "06:30"
    assert datetime.fromtimestamp(avail_ts(cal, "NYSE", date(2026, 12, 1), delay_min=90), KST).strftime("%H:%M") == "07:30"


def test_different_holidays_kr_closed_us_open():
    # 한국 휴장(달력 is_open=0)·미국 개장: 미국 자료는 수집, 한국은 '정상 휴장'
    cal = Calendar({"KRX": {"2026-12-25": {"o": 0}, "2026-12-24": {"o": 1}}, "NYSE": {"2026-12-25": {"o": 0}, "2026-12-24": {"o": 1, "c": "13:00"}}})
    now = kst(2026, 12, 26, 8, 0)
    exp, _ = expected_latest(cal, "KRX", now, delay_min=60)
    assert exp == date(2026, 12, 24)
    exp_us, _ = expected_latest(cal, "NYSE", now, delay_min=90)
    assert exp_us == date(2026, 12, 24)
    assert session_info(cal, "NYSE", date(2026, 12, 24))["close_local"] == "13:00"     # 조기 폐장은 달력 행으로
    # 주말만으로 거래일을 단정하지 않음: 달력 없는 평일은 unknown
    assert Calendar().status("NYSE", date(2026, 12, 25)) == "unknown" and Calendar().status("NYSE", date(2026, 12, 26)) == "closed"
    # KR 휴장일(12-25 금)에 미국 장은 열림(예: 미국 거래일·한국 휴장) → 미국 연결은 최신일이 새로 생김
    cal2 = Calendar({"KRX": {"2026-10-09": {"o": 0}}, "NYSE": {"2026-10-09": {"o": 1}}})
    exp_kr, _ = expected_latest(cal2, "KRX", kst(2026, 10, 10, 9, 0), delay_min=60)
    exp_us2, _ = expected_latest(cal2, "NYSE", kst(2026, 10, 10, 9, 0), delay_min=90)
    assert exp_kr == date(2026, 10, 8) and exp_us2 == date(2026, 10, 9)
    row_ = {"series_id": "IDX.KR.KOSPI", "provider_id": "kis", "kind": "collect", "collectable": True, "nas_last": "2026-10-08"}
    cfg = {**R.defaults("IDX.KR.KOSPI", "kis"), "enabled": True}
    p = PL.plan_link(row_, cfg, {"last_attempt_at": int(kst(2026, 10, 9, 8, 20))}, cal2, kst(2026, 10, 10, 9, 0))
    assert p["status"] in ("holiday", "up_to_date") and not p["due"]
    assert market_for("IDX.JP.N225") == "JPX" and market_for("IDX.DE.DAX") == "XETRA" and market_for("FX.USDKRW.BOK_BASE") == "KRX"


def test_economic_release_lag_no_repeated_calls_and_revision_overlap():
    cfg = {**R.defaults("ECO.US.CPI", "fred"), "enabled": True}
    assert cfg["kind"] == "release" and cfg["release_lag_days"] == 12
    row_ = {"series_id": "ECO.US.CPI", "provider_id": "fred", "kind": "collect", "collectable": True, "nas_last": "2026-10-01"}
    cal = Calendar()
    # 12-10: 11월분 발표 예상(11-30 + 12일) 전 → 10월까지 보유면 최신, 호출 없음
    p = PL.plan_link(row_, cfg, {}, cal, kst(2026, 12, 10, 23, 40))
    assert p["status"] == "up_to_date" and not p["due"] and p["expected_date"] == "2026-10-01"
    # 12-13: 발표 예상일 지남 → 하루 한 번 확인, 기간은 마지막 보유 기간 − 3개월(수정 발표 확인)
    p = PL.plan_link(row_, cfg, {}, cal, kst(2026, 12, 13, 23, 40))
    assert p["due"] and p["target_from"] == "2026-07-01"
    # 방금 확인했는데 아직 없음(발표 지연) → 같은 날 다시 부르지 않음
    p = PL.plan_link(row_, cfg, {"last_attempt_at": int(kst(2026, 12, 13, 23, 40))}, cal, kst(2026, 12, 14, 9, 0))
    assert not p["due"] and p["status"] == "waiting_provider"
    # 오래 늦으면 '제공 지연'
    p = PL.plan_link(row_, cfg, {"last_attempt_at": int(kst(2027, 1, 9, 23, 40))}, cal, kst(2027, 1, 10, 9, 0))
    assert p["status"] in ("delayed", "waiting_provider")
    # 공식 발표일을 등록하면 그 날짜 기준
    cfg2 = {**cfg, "release_dates": ["2026-12-11"]}
    p = PL.plan_link(row_, cfg2, {}, cal, kst(2026, 12, 11, 23, 40))
    assert p["due"]


def test_readiness_partial_data_never_raises():
    rows = [{"series_id": "IDX.KR.KOSPI", "provider_id": "kis", "last_date": "2026-12-18", "expected_date": "2026-12-18", "status": "up_to_date",
             "enabled": True, "collectable": True},
            {"series_id": "IDX.US.SPX", "provider_id": "kis", "last_date": "2026-12-17", "expected_date": "2026-12-18", "status": "waiting_provider",
             "enabled": True, "collectable": True},
            {"series_id": "IDX.US.SOX", "provider_id": "kis", "last_date": "2026-12-10", "expected_date": "2026-12-18", "status": "retry_wait",
             "enabled": True, "collectable": True, "consec_fail": 2, "last_error_label": "네트워크 오류"},
            {"series_id": "CMD.WTI", "provider_id": "yahoo", "last_date": None, "expected_date": "2026-12-18", "status": "unsupported",
             "blocked": ["이용조건 자동 수집 금지"], "collectable": False}]
    r = story_readiness(rows)
    by = {i["series_id"]: i["state"] for i in r["items"]}
    assert by["IDX.KR.KOSPI"] == "fresh" and by["IDX.US.SPX"] == "waiting" and by["IDX.US.SOX"] == "failed" and by["CMD.WTI"] == "terms"
    assert by["IDX.US.DJI"] == "lacking"
    assert r["summary"].startswith("핵심 지표 12개 중 1개 확보") and r["usable"]
    assert story_readiness([])["ready"] == 0


def test_error_classes_and_retry_after():
    assert R.classify_error("no_cred") == "cred_missing" and not R.ERROR_CLASSES["cred_missing"][1]
    assert R.classify_error("auth_failed") == "auth_expired"
    assert R.classify_error("terms") == "terms"
    assert R.classify_error("rate_limited") == "rate_limit" and R.ERROR_CLASSES["rate_limit"][1]
    assert R.classify_error("provider_error") == "provider_server"
    assert R.classify_error("network") == "network"
    assert R.classify_error("empty") == "no_data"
    assert R.classify_error("repeat") == "format" and R.classify_error("out_of_range") == "format"
    assert R.classify_error("verify") == "quality"
    assert R.classify_error("nas_connect") == "nas_conn" and R.classify_error("nas_sql") == "nas_write"
    assert R.classify_error("unexpected") == "other" and not R.ERROR_CLASSES["other"][1]
    assert len(R.ERROR_CLASSES) == 14
    assert retry_after(HttpResponse(429, {"Retry-After": "120"}, {})) == 120.0
    assert retry_after(HttpResponse(429, {}, {})) is None


def test_schedule_edit_validation_and_restore(live):
    s, db, _ = live
    app, c, w, clk = setup(s, db)
    r = c.post("/api/data/autocollect/schedule", json={"provider": "fred", "change": {"overlap": 9, "fixed_times": ["06:10"], "kind": "after_close"}})
    assert r.status_code == 200 and r.json()["data"]["changed"] >= 1
    x = row(c, FRED10)
    assert x["config"]["overlap"] == 9 and "overlap" in x["customized"]
    assert c.post("/api/data/autocollect/schedule", json={"links": [FRED10], "change": {"overlap": 999}}).status_code == 400
    assert c.post("/api/data/autocollect/schedule", json={"links": [FRED10], "change": {"fixed_times": ["25:00"]}}).status_code == 400
    assert c.post("/api/data/autocollect/schedule", json={"links": [FRED10], "change": {"bogus": 1}}).status_code == 400
    c.post("/api/data/autocollect/schedule", json={"group": "F", "change": {"lookback_days": 60}})
    assert row(c, FRED10)["config"]["lookback_days"] == 60
    c.post("/api/data/autocollect/restore", json={"links": [FRED10]})
    assert row(c, FRED10)["config"]["overlap"] == 7 and not row(c, FRED10)["customized"]
    # 전체 일시정지 → 실행 신호가 아무것도 만들지 않음
    enable(c, [FRED10])
    c.post("/api/data/autocollect/pause", json={"paused": True})
    assert row(c, FRED10)["status"] == "paused" and tick(c)["enqueued"] == 0
    c.post("/api/data/autocollect/pause", json={"paused": False})
    assert tick(c)["enqueued"] == 1


def test_cli_md_auto(tmp_path, capsys):
    from stockapp.cli import main

    d = str(tmp_path / "d")
    assert main(["md-auto", "status", "--data-dir", d]) == 0
    assert "summary" in capsys.readouterr().out
    assert main(["md-auto", "plan", "--data-dir", d, "--provider", "fred"]) == 0
    assert '"external_calls": 0' in capsys.readouterr().out
    assert main(["md-auto", "tick", "--data-dir", d, "--dry-run"]) == 0
    assert main(["md-auto", "report", "--data-dir", d, "--format", "md"]) == 0
    assert "자동 수집 관리자 보고서" in capsys.readouterr().out
    assert main(["md-auto", "calendar-show", "--data-dir", d, "--days", "3"]) == 0
    csvf = tmp_path / "nyse.csv"
    csvf.write_text("trade_date,is_open,close_local,holiday_reason\n2027-01-01,0,,New Year\n2027-11-26,1,13:00,\n", encoding="utf-8")
    assert main(["md-auto", "calendar-import", "--data-dir", d, "--market", "NYSE", "--file", str(csvf)]) == 0
    out = capsys.readouterr().out
    assert '"dry_run": true' in out and '"early_close": 1' in out


def test_migration_008_additive():
    base = os.path.join(os.path.dirname(__file__), "..", "src", "stockapp", "migrations")
    for d in ("sqlite", "postgres"):
        sql = open(os.path.join(base, d, "008_autocollect.sql"), encoding="utf-8").read().upper()
        assert "DROP " not in sql and "ALTER " not in sql and "DELETE " not in sql


def test_n8n_example_has_no_secret_or_real_address():
    """n8n 가져오기 예시: 신호 하나, 기존 내부 경로, 토큰·주소는 n8n 환경변수 참조뿐(평문 없음), 꺼진 상태로 가져옴."""
    import json
    import re

    p = os.path.join(os.path.dirname(__file__), "..", "deploy", "n8n", "md-auto.workflow.example.json")
    raw = open(p, encoding="utf-8").read()
    wf = json.loads(raw)
    assert wf["active"] is False
    http = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.httpRequest"]
    assert len(http) == 1
    assert http[0]["parameters"]["url"] == "={{ $env.STOCKAPP_BASE_URL }}/api/internal/jobs/md-auto"
    hdr = http[0]["parameters"]["headerParameters"]["parameters"][0]
    assert hdr["name"] == "X-Internal-Token" and hdr["value"] == "={{ $env.STOCKAPP_INTERNAL_TOKEN }}"
    assert not re.search(r"https?://(?!\{)", raw.replace("={{ $env.STOCKAPP_BASE_URL }}", ""))
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", raw)


# ====================================================================== 야후 원자재 매일 자동 수집(D-172)
WTI_Y = {"series_id": "CMD.WTI", "provider_id": "yahoo"}


class YahooWorld(World):
    """야후 차트 응답(가짜)을 더한 공급처. until 까지의 평일 일봉을 요청 구간만큼 준다."""

    def __init__(self, until: date, **mode):
        super().__init__(**mode)
        self.until = until

    def __call__(self, method, url, headers, body):
        u = urllib.parse.urlparse(url)
        if not u.netloc.endswith("finance.yahoo.com"):
            return super().__call__(method, url, headers, body)
        self.calls.append(url)
        if self.mode.get("yahoo") == "429":
            return HttpResponse(429, {}, "Too Many Requests")
        q = dict(urllib.parse.parse_qsl(u.query))
        ny = ZoneInfo("America/New_York")
        days = [d for i in range(800) if (d := self.until - timedelta(days=i)).weekday() < 5]
        ts = sorted(int(datetime(d.year, d.month, d.day, tzinfo=ny).timestamp()) for d in days)
        ts = [x for x in ts if int(q["period1"]) <= x < int(q["period2"])]
        px = [70.0 + (x // 86400 % 9) * 0.1 for x in ts]
        return HttpResponse(200, {}, {"chart": {"result": [{"meta": {"currency": "USD", "exchangeTimezoneName": "America/New_York"}, "timestamp": ts,
                                                            "indicators": {"quote": [{"open": px, "high": px, "low": px, "close": px, "volume": [1] * len(px)}]}}],
                                                "error": None}})


def yahoo_setup(s, db, tmp, world, now):
    """yahoo.db 에 2025-01-01~2026-12-10 이 저장돼 있는 상태(버튼으로 받아 둔 자료)."""
    from stockapp.yahoo import YahooStore

    st = YahooStore(str(tmp / "yahoo.db"))
    held = [d for i in range(709) if (d := date(2025, 1, 1) + timedelta(days=i)).weekday() < 5]
    st.save("CL=F", [{"date": d.isoformat(), "open": 60.0, "high": 60.0, "low": 60.0, "close": 60.0, "volume": 1} for d in held], {"currency": "USD"}, "max", 1)
    st.close()
    app, c, w, clk = setup(s, db, world=world, now=now)
    return app, c, w, clk, type("Y", (), {"path": str(tmp / "yahoo.db")})(), held


def yahoo_rows(y):
    import sqlite3

    con = sqlite3.connect(y.path)
    try:
        return dict(con.execute("SELECT trade_date, close FROM yahoo_daily WHERE symbol='CL=F'").fetchall())
    finally:
        con.close()


def test_yahoo_daily_auto_on_by_default(live, env):  # noqa: F811
    s, db, tmp = live
    nas = nas_of(env)
    w0 = YahooWorld(date(2026, 12, 18))
    app, c, w, clk, y, held = yahoo_setup(s, db, tmp, w0, kst(2026, 12, 18, 8, 0))       # 목요일 17일 장이 끝난 뒤, 18일 장은 진행 중
    r = row(c, WTI_Y)
    assert r["enabled"] and r["collectable"] and r["due"] and r["expected_date"] == "2026-12-17", r
    tick(c)
    aworker(app, db, nas, clk, yahoo_store=y).run(once=True)
    got = yahoo_rows(y)
    t = db.one("SELECT * FROM bf_task WHERE provider_id='yahoo' AND series_id='CMD.WTI'")
    assert t["state"] == "done", t["last_error"]
    assert max(got) == "2026-12-17"                                                      # 진행 중인 날의 값은 저장하지 않음
    assert {"2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"} <= set(got)          # 버튼을 누르지 않은 날도 메움
    assert nas_count(nas, "md_daily", "CMD.WTI", "yahoo") == len(got) == len(held) + 5   # 처음에는 보유분 전체를 NAS 로
    assert row(c, WTI_Y)["status"] in ("up_to_date", "waiting_provider")
    n = len(w.calls)
    tick(c)
    aworker(app, db, nas, clk, yahoo_store=y).run(once=True)
    assert len(w.calls) == n                                                             # 같은 날 다시 부르지 않음
    clk.t = kst(2026, 12, 19, 8, 0)                                                      # 다음 날 아침
    app.state.extract._hold_cache = None
    tick(c)
    aworker(app, db, nas, clk, yahoo_store=y).run(once=True)
    assert max(yahoo_rows(y)) == "2026-12-18" and nas_count(nas, "md_daily", "CMD.WTI", "yahoo") == len(held) + 6


def test_yahoo_daily_failure_nas_down_and_switch_off(live, env):  # noqa: F811
    s, db, tmp = live
    nas = nas_of(env)
    w0 = YahooWorld(date(2026, 12, 18), yahoo="429")
    app, c, w, clk, y, held = yahoo_setup(s, db, tmp, w0, kst(2026, 12, 18, 8, 0))
    before = yahoo_rows(y)
    tick(c)
    aworker(app, db, nas, clk, yahoo_store=y).run(once=True)
    r = row(c, WTI_Y)
    assert r["status"] == "retry_wait" and r["last_error_class"] == "rate_limit" and yahoo_rows(y) == before      # 실패해도 기존 값 그대로
    # 공급처가 회복됐지만 NAS 가 끊긴 날: yahoo.db 에는 남는다
    w0.mode.clear()
    clk.t += 3600
    nas.down = True
    tick(c)
    aworker(app, db, nas, clk, yahoo_store=y).run(once=True)
    assert max(yahoo_rows(y)) == "2026-12-17"
    # 끄면 기본값 복원을 눌러도 켜지지 않고, 새 작업을 만들지 않는다
    app2 = c.post("/api/data/autocollect/enable", json={"enabled": False, "links": [WTI_Y]})
    assert app2.status_code == 200 and not row(c, WTI_Y)["enabled"]
    app.state.autocollect.restore_defaults(links=[WTI_Y])
    assert not row(c, WTI_Y)["enabled"]


def test_yahoo_blocked_when_terms_forbid(live):
    s, db, tmp = live
    app, c, w, clk, y, held = yahoo_setup(s, db, tmp, YahooWorld(date(2026, 12, 18)), kst(2026, 12, 18, 8, 0))
    allow(c, "yahoo", items=("auto_collect",), status="forbidden")
    assert row(c, WTI_Y)["status"] == "blocked"
    n = len(w.calls)
    tick(c)
    assert db.scalar("SELECT COUNT(*) FROM bf_task WHERE provider_id='yahoo'") == 0 and len(w.calls) == n
    assert app.state.hub.terms_allow("yahoo", "external_ai") is False and app.state.hub.terms_allow("yahoo", "public") is False
