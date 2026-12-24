"""STOCK-06 과거 데이터 수집·NAS 적재: 이용조건 일괄 관리·계획(외부 호출 0)·수집 워커(구간·트랜잭션·검증·이어받기)·누락 구간·
야후 이관·관리자 권한. 외부 응답은 모두 가짜(FakeTransport), NAS 는 sqlite 모의 또는 시험용 MySQL 5.6(STOCKAPP_TEST_MYSQL56).
운영 NAS·실제 공급처·실제 인증정보를 쓰지 않는다.
"""

from __future__ import annotations

import os
import sqlite3
import urllib.parse
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from stockapp import admin, auth, mdnas
from stockapp.archive import NasStore
from stockapp.backfill import engine as E
from stockapp.backfill import plan as P
from stockapp.backfill import policy as POL
from stockapp.backfill import store as S
from stockapp.backfill import yahoo_migrate as Y
from stockapp.backfill.standardize import clean, response_sig, to_md
from stockapp.extract.adapters import Ctx
from stockapp.yahoo import YahooStore
from stockp0.http import HttpResponse

from test_stock05_extract import ADMIN, MEMBER, SECRETS, World, live, make, nuni_env, run  # noqa: F401
from test_stock04_md import env  # noqa: F401

TODAY = date(2026, 12, 18)
FRED10 = {"series_id": "RATE.US.UST10Y", "provider_id": "fred"}
VIXK = {"series_id": "IDX.US.VIX", "provider_id": "kis"}
KTB3 = {"series_id": "RATE.KR.KTB3Y", "provider_id": "ecos"}
CPI = {"series_id": "ECO.US.CPI", "provider_id": "fred"}
WTI_Y = {"series_id": "CMD.WTI", "provider_id": "yahoo"}


# ====================================================================== 시험 도구
class OpErr(Exception):
    """pymysql OperationalError 흉내(코드 2013 = 연결 끊김)."""


OpErr.__name__ = "OperationalError"


class _Cur:
    def __init__(self, cur, owner):
        object.__setattr__(self, "_c", cur)
        object.__setattr__(self, "_o", owner)

    def execute(self, sql, params=()):
        self._o._chk(sql)
        return self._c.execute(sql, params)

    def executemany(self, sql, rows):
        self._o._chk(sql)
        return self._c.executemany(sql, rows)

    def __getattr__(self, k):
        return getattr(self._c, k)

    def __setattr__(self, k, v):
        setattr(self._c, k, v)


class _Conn:
    def __init__(self, conn, owner):
        self._c, self._o = conn, owner

    def cursor(self):
        return _Cur(self._c.cursor(), self._o)

    def commit(self):
        return self._c.commit()

    def rollback(self):
        return self._c.rollback()

    def close(self):
        pass

    def __getattr__(self, k):
        return getattr(self._c, k)


class KeepNas(NasStore):
    """워커가 close 해도 시험 연결을 유지하고, down=True 면 연결 끊김을 낸다. fail_on_write=n 이면 값 표에 n번째 쓰기부터 끊김."""

    def __init__(self, base: NasStore) -> None:
        super().__init__(_Conn(base.conn, self), base.dialect)
        self.base = base
        self.down = False
        self.fail_on_write: int | None = None
        self.writes = 0
        self.connects = 0

    def _chk(self, sql: str) -> None:
        if self.down:
            raise OpErr(2013, "Lost connection to MySQL server during query")
        u = sql.lstrip().upper()
        if u.startswith(("INSERT", "UPDATE", "REPLACE")) and any(t in sql for t in ("md_daily", "md_observation", "md_economic")):
            self.writes += 1
            if self.fail_on_write is not None and self.writes >= self.fail_on_write:
                self.down = True
                raise OpErr(2013, "Lost connection to MySQL server during query")

    def close(self) -> None:
        pass


def nas_of(env_) -> KeepNas:
    nas, _ = env_
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False)
    return KeepNas(nas)


def worker(app, db, nas, **kw):
    x = app.state.extract

    def ctx_factory(b):
        return Ctx(budget=b, transport=x.tr, today=TODAY, external_ok=True, key=x._key, cred=x._cred, macro_svc=app.state.macro, db=db)

    def connect():
        nas.connects += 1
        if nas.down:
            raise OpErr(2003, "Can't connect to MySQL server")
        return nas
    kw.setdefault("today", lambda: TODAY)
    return E.Worker(db=db, connect_nas=connect, ctx_factory=ctx_factory, hub=app.state.hub, external_allowed=lambda: (True, ""),
                    sleep=lambda _s: None, poll_s=0, nas_backoff_s=0, **kw)


def allow(c, pid, *, items=("long_term", "auto_collect"), series_ids=None, status="conditional"):
    ch = [{"provider": pid, "item": i, "status": status, "restriction": "시험용 제한(출처표시)" if status == "conditional" else None,
           "basis": "시험", "checked_on": "2026-12-21", **({"series_ids": series_ids} if series_ids else {})} for i in items]
    p = c.post("/api/data/terms/preview", json={"changes": ch})
    assert p.status_code == 200, p.text
    a = c.post("/api/data/terms/apply", json={"changes": ch, "token": p.json()["data"]["token"]})
    assert a.status_code == 200, a.text
    return p.json()["data"]


def ready_world(s, db, world=None, keys=("RATE.US.UST10Y|fred|DGS10", "IDX.US.VIX|kis|VIX", "RATE.KR.KTB3Y|ecos|817Y002/010200000",
                                          "ECO.US.CPI|fred|CPIAUCSL"), terms=("fred", "kis", "ecos")):
    """실제 수신 검증(가짜 응답) + 이용조건 등록까지 마친 앱."""
    app, c, w = make(s, db, world)
    run(c, {"keys": list(keys), "period": "5d"})
    for pid in terms:
        allow(c, pid)
    app.state.extract._hold_cache = None
    return app, c, w


def enqueue(c, links, *, period="custom", start="2026-01-01", end="2026-12-18", mode="full", scope="selected"):
    r = c.post("/api/data/backfill/jobs", json={"links": links, "period": period, "start": start, "end": end, "mode": mode, "scope": scope})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def nas_count(nas, table, sid, pid):
    return nas.query(f"SELECT COUNT(*) FROM {table} WHERE series_id=%s AND provider_id=%s", (sid, pid))[0][0]


def tasks_of(db, jid):
    return {(t["series_id"], t["provider_id"]): t for t in S.tasks(db, job_id=jid)}


# ====================================================================== 이용조건 일괄 관리(4절)
def test_terms_items_and_status_labels():
    from stockapp import provider_registry as R

    labels = dict(R.TERMS_ITEMS)
    for k, v in (("personal_view", "개인 조회"), ("internal_stats", "개인 분석"), ("long_term", "장기 데이터 저장"), ("auto_collect", "자동 수집"),
                 ("internal_display", "내부 웹서비스 표시"), ("external_ai", "외부 AI 전달"), ("public", "외부 공개"), ("redistribute", "제3자 재배포")):
        assert labels[k] == v
    assert [R.TERMS_STATUS[k] for k in ("allowed", "conditional", "forbidden", "unknown")] == ["허용", "조건부 허용", "금지", "미확인"]


def test_restricted_default_policy_blocks_and_writes_nothing(live):
    s, db, _ = live
    app, c, w = make(s, db)
    run(c, {"keys": ["IDX.US.VIX|kis|VIX"], "period": "5d"})
    app.state.extract._hold_cache = None
    hub = app.state.hub
    assert hub.terms_effective("kis", "long_term")["status"] == "unknown"         # 근거 확인 전(기본 정책)
    cand = c.get("/api/data/terms/candidates").json()["data"]
    assert {p["provider"] for p in cand["providers"]} >= {"fred", "ecos", "datago", "kis", "yahoo"}
    assert db.scalar("SELECT COUNT(*) FROM provider_terms") == 0                              # 기본 정책 조회는 쓰기 없음
    row = next(r for r in c.get("/api/data/backfill/overview").json()["data"]["rows"] if r["series_id"] == "IDX.US.VIX" and r["provider_id"] == "kis")
    assert not row["collectable"] and any("장기 데이터 저장" in b for b in row["blocked"])
    r = c.post("/api/data/backfill/jobs", json={"links": [VIXK], "period": "1y"})
    assert r.status_code == 400 and "이용조건" in r.text or "장기" in r.text
    # 근거를 찾지 못한 항목은 미확인 그대로(허용으로 바꾸지 않음)
    assert next(x for x in POL.candidate_changes("kis") if x["item"] == "long_term")["status"] == "unknown"
    ch = POL.candidate_changes("fred")
    assert all(x.get("dataset") in ("",) for x in ch)                                      # 개별 검토 예외는 기본 제외
    assert any(x["dataset"] == "VIXCLS" for x in POL.candidate_changes("fred", include_review=True))


def test_preview_token_apply_and_tally(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    run(c, {"keys": ["IDX.US.VIX|kis|VIX"], "period": "5d"})
    app.state.extract._hold_cache = None
    ch = [{"provider": "kis", "item": i, "status": "conditional", "basis": "시험: 서면 동의 받음", "restriction": "동의 범위 안에서만"} for i in ("long_term", "auto_collect")]
    p = c.post("/api/data/terms/preview", json={"changes": ch}).json()["data"]
    assert p["count"] == 2 and p["token"]
    assert p["tally_after"].get("READY", 0) >= p["tally_before"].get("READY", 0) + 1
    assert any(x["series_id"] == "IDX.US.VIX" and x["after"] == "READY" for x in p["ready_changes"])
    assert app.state.hub.terms_effective("kis", "long_term")["status"] == "unknown"   # 미리보기는 쓰기 없음
    bad = c.post("/api/data/terms/apply", json={"changes": ch, "token": "0" * 24})
    assert bad.status_code == 400
    ok = c.post("/api/data/terms/apply", json={"changes": ch, "token": p["token"]})
    assert ok.status_code == 200 and ok.json()["data"]["applied"] == 2
    e = app.state.hub.terms_effective("kis", "long_term")
    assert e["status"] == "conditional" and e["permitted"] and e["restriction"]
    # 개별 검토 대상(VIXCLS·BAMLH0A0HYM2)은 공급처 기본을 물려받지 않음
    v = app.state.hub.terms_effective("fred", "long_term", "VIXCLS")
    assert not v["permitted"] and v["individual_review"]
    assert not app.state.hub.terms_effective("fred", "long_term", "BAMLH0A0HYM2")["permitted"]
    # 이전 값은 이력으로 남음(추가만)
    assert db.scalar("SELECT COUNT(*) FROM provider_terms WHERE provider='kis'") >= 2
    assert db.scalar("SELECT COUNT(*) FROM provider_terms_detail WHERE restriction IS NOT NULL") >= 2


def test_conditional_needs_restriction_and_yahoo_rules(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    r = c.post("/api/data/terms/preview", json={"changes": [{"provider": "fred", "item": "long_term", "status": "conditional", "basis": "x"}]})
    assert r.status_code == 400 and "제한" in r.text
    r = c.post("/api/data/terms/preview", json={"changes": [{"provider": "yahoo", "item": "auto_collect", "status": "allowed", "basis": "x"}]})
    assert r.status_code == 200                       # 사용자 결정 D-172: 야후 자동 수집 허용
    r = c.post("/api/data/terms/preview", json={"changes": [{"provider": "yahoo", "item": "external_ai", "status": "allowed", "basis": "x"}]})
    assert r.status_code == 400


def test_per_series_exception_overrides_provider_default(live):
    s, db, _ = live
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST10Y|fred|DGS10", "RATE.US.UST2Y|fred|DGS2"), terms=("fred",))
    allow(c, "fred", items=("long_term",), series_ids=["RATE.US.UST2Y"], status="forbidden")
    hub = app.state.hub
    assert hub.terms_effective("fred", "long_term", "DGS10")["permitted"]
    e = hub.terms_effective("fred", "long_term", "DGS2")
    assert e["source"] == "exception" and e["status"] == "forbidden" and not e["permitted"]
    rows = {(r["series_id"], r["provider_id"]): r for r in c.get("/api/data/backfill/overview").json()["data"]["rows"]}
    assert rows[("RATE.US.UST10Y", "fred")]["collectable"] and not rows[("RATE.US.UST2Y", "fred")]["collectable"]


# ====================================================================== 화면·계획: 외부 호출 0, NAS 0
def test_overview_and_plan_make_no_external_or_nas_calls(live):
    s, db, _ = live
    app, c, w = ready_world(s, db)
    n0 = len(w.calls)
    called = []
    app.state.mdnas.configured = True
    app.state.mdnas.connect = lambda: called.append(1)
    ov = c.get("/api/data/backfill/overview").json()["data"]
    sm = ov["summary"]
    assert sm["series_total"] == 62 and sm["links_total"] == 77 and sm["series_without_source"] == 1     # ICE DXY 공급처 미확보
    assert sm["collectable"] >= 4
    for k in ("queued", "running", "done", "partial", "failed", "terms_needed", "nas_rows"):
        assert k in sm
    p = c.post("/api/data/backfill/plan", json={"scope": "collectable", "period": "all"}).json()["data"]
    assert p["external_calls_now"] == 0 and len(p["items"]) >= 4 and p["summary"]["total"]["calls"] > 0
    for per in ("1m", "1y", "3y", "5y", "10y", "20y", "since2000", "all"):
        assert c.post("/api/data/backfill/plan", json={"links": [FRED10], "period": per}).status_code == 200
    assert c.post("/api/data/backfill/plan", json={"links": [FRED10], "period": "custom", "start": "2020-01-01", "end": "2020-12-31"}).status_code == 200
    assert c.post("/api/data/backfill/plan", json={"links": [FRED10], "period": "custom", "start": "2021-01-01", "end": "2020-12-31"}).status_code == 400
    c.get(f"/api/data/backfill/detail?series_id=RATE.US.UST10Y&provider_id=fred")
    assert len(w.calls) == n0 and not called
    # 키움·토스 연결은 수집 대상 아님(수집기·토스 워커 소관)
    rows = {(r["series_id"], r["provider_id"]): r for r in ov["rows"]}
    assert not rows[("IDX.KR.KOSPI", "toss")]["collectable"] and not rows[("IDX.KR.KOSPI", "kiwoom")]["collectable"]


def test_admin_only(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    anon = TestClient(app, raise_server_exceptions=False)
    assert anon.get("/api/data/backfill/overview").status_code == 401
    anon.cookies.set(auth.SESSION_COOKIE, auth.new_session(MEMBER, "회원", auth.config(nuni_env())))
    for m, u in (("get", "/api/data/backfill/overview"), ("post", "/api/data/backfill/plan"), ("post", "/api/data/backfill/jobs"),
                 ("get", "/api/data/terms/candidates"), ("post", "/api/data/terms/apply"), ("post", "/api/data/backfill/yahoo/preview")):
        r = getattr(anon, m)(u, **({"json": {}} if m == "post" else {}))
        assert r.status_code == 403, u
    _, nc, _ = make(s, db, admins=None)
    assert nc.get("/api/data/backfill/overview").json()["code"] == "admin_not_configured"


# ====================================================================== 수집 워커(6·7·8절)
def test_worker_collects_to_nas_and_repeat_is_idempotent(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w = ready_world(s, db)
    j = enqueue(c, [FRED10, VIXK, KTB3, CPI])
    assert j["tasks"] == 4
    wk = worker(app, db, nas)
    wk.run(once=True)
    ts = tasks_of(db, j["job_id"])
    assert all(t["state"] in ("done", "partial") for t in ts.values()), [(k, t["state"], t["last_error"]) for k, t in ts.items()]
    n10 = nas_count(nas, "md_observation", "RATE.US.UST10Y", "fred")
    nvix = nas_count(nas, "md_daily", "IDX.US.VIX", "kis")
    nk = nas_count(nas, "md_observation", "RATE.KR.KTB3Y", "ecos")
    ncpi = nas_count(nas, "md_economic", "ECO.US.CPI", "fred")
    assert n10 > 200 and nvix > 200 and nk > 200 and ncpi > 200
    # FRED 정상 결측('.')은 NULL(0 으로 바꾸지 않음)
    assert nas.query("SELECT COUNT(*) FROM md_observation WHERE series_id='RATE.US.UST10Y' AND provider_id='fred' AND value IS NULL")[0][0] >= 1
    # 경제통계는 발표판(ALFRED) 구분 저장
    assert nas.query("SELECT DISTINCT source_vintage FROM md_economic WHERE series_id='ECO.US.CPI'")[0][0] == "alfred"
    # NAS 수집 기록·OVH 보유 요약
    assert nas.query("SELECT COUNT(*) FROM md_collection WHERE job_kind='backfill' AND state='done'")[0][0] == 4
    snap = S.load_meta(db, S.META_NAS)
    assert snap["links"]["RATE.US.UST10Y|fred"]["rows"] == n10
    assert ts[("RATE.US.UST10Y", "fred")]["rows_new"] == n10
    # 같은 기간 다시 수집: 새 행 0, 수정 이력 0
    j2 = enqueue(c, [FRED10, VIXK, KTB3, CPI], mode="recollect")
    worker(app, db, nas).run(once=True)
    t2 = tasks_of(db, j2["job_id"])
    assert all(t["rows_new"] == 0 and t["rows_changed"] == 0 for t in t2.values()), [(k, t["rows_new"], t["rows_changed"]) for k, t in t2.items()]
    assert t2[("RATE.US.UST10Y", "fred")]["rows_same"] == n10
    assert nas_count(nas, "md_observation", "RATE.US.UST10Y", "fred") == n10 and nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == nvix
    assert nas_count(nas, "md_economic", "ECO.US.CPI", "fred") == ncpi and nas_count(nas, "md_observation", "RATE.KR.KTB3Y", "ecos") == nk
    assert nas.query("SELECT COUNT(*) FROM md_value_revision")[0][0] == 0
    # 화면 요약 반영
    ov = c.get("/api/data/backfill/overview").json()["data"]
    assert ov["summary"]["nas_rows"] >= n10 + nvix + nk + ncpi and ov["summary"]["done"] + ov["summary"]["partial"] >= 4
    txt = str(ov) + str([S.events(db, t["id"]) for t in t2.values()])
    for sec in SECRETS:
        assert sec not in txt


def test_missing_only_skips_held_segments_without_calls(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w = ready_world(s, db, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    enqueue(c, [VIXK], start="2026-06-01")
    worker(app, db, nas).run(once=True)
    n0 = len(w.calls)
    j = enqueue(c, [VIXK], start="2026-01-01", mode="missing_only")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    ev = S.events(db, t["id"])
    assert any(e["kind"] == "skip" for e in ev)
    kis_calls = [u for u in w.calls[n0:] if "chartprice" in u]
    assert 1 <= len(kis_calls) <= 3      # 없는 앞부분만 받음


def test_value_change_keeps_previous_in_revision(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)

    class W2(World):
        bump = 0.0

        def __call__(self, method, url, headers, body):
            r = super().__call__(method, url, headers, body)
            if self.bump and "chartprice" in url and isinstance(r.body, dict):
                for x in r.body.get("output2") or []:
                    x["ovrs_nmix_prpr"] = f"{float(x['ovrs_nmix_prpr']) + self.bump:.2f}"
            return r
    w = W2()
    app, c, _ = ready_world(s, db, world=w, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    enqueue(c, [VIXK], start="2026-10-01")
    worker(app, db, nas).run(once=True)
    n = nas_count(nas, "md_daily", "IDX.US.VIX", "kis")
    w.bump = 1.0
    j = enqueue(c, [VIXK], start="2026-10-01", mode="recollect")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    assert t["rows_changed"] == n and t["rows_new"] == 0
    assert nas.query("SELECT COUNT(*) FROM md_value_revision WHERE target='daily' AND series_id='IDX.US.VIX'")[0][0] == n
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == n


def test_duplicate_job_prevented(live, env):  # noqa: F811
    s, db, _ = live
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST10Y|fred|DGS10",), terms=("fred",))
    j1 = enqueue(c, [FRED10])
    assert j1["tasks"] == 1
    r = c.post("/api/data/backfill/jobs", json={"links": [FRED10], "period": "1y"})
    assert r.status_code == 400 and "진행 중" in r.text
    # 저장 계층에서도 막힘(동시 요청)
    j3 = S.create_job(db, kind="collect", mode="full", label="x", params={}, by="t",
                      tasks=[{**FRED10, "store_kind": "observation", "frequency": "D", "target_from": "2026-01-01", "target_to": "2026-02-01"}])
    assert j3["tasks"] == 0 and j3["skipped"]


def test_nas_outage_pauses_and_resumes_from_last_segment(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w = ready_world(s, db, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    # 기준: 끊김 없이 받은 건수
    ref = KeepNas(NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite"))
    ref.migrate()
    mdnas.apply(ref)
    mdnas.seed(ref, dry_run=False)
    enqueue(c, [VIXK], start="2025-12-01")
    worker(app, db, ref).run(once=True)
    full = nas_count(ref, "md_daily", "IDX.US.VIX", "kis")
    db.execute("DELETE FROM bf_task")
    db.execute("DELETE FROM bf_job")
    j = enqueue(c, [VIXK], start="2025-12-01")
    nas.fail_on_write = 2          # 두 번째 구간 저장 중 끊김
    wk = worker(app, db, nas)
    wk.run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    assert t["state"] == "waiting_nas" and t["error_kind"].startswith("nas_") and t["cursor_from"]
    first_cursor = t["cursor_from"]
    part = nas_count(nas.base, "md_daily", "IDX.US.VIX", "kis")
    assert 0 < part < full
    # 끊긴 동안: 다시 돌려도 NAS 대기(받은 값은 OVH 에 쌓지 않음)
    worker(app, db, nas).run(once=True)
    assert tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]["state"] == "waiting_nas"
    assert db.scalar("SELECT COUNT(*) FROM bf_event WHERE kind='nas_down'") >= 1
    # 복구 → 이어받기(마지막 성공 구간부터)
    nas.down = False
    nas.fail_on_write = None
    calls0 = len(w.calls)
    wk2 = worker(app, db, nas)
    wk2.nas_down_until = 1.0      # 재연결 확인부터
    wk2.run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    assert t["state"] in ("done", "partial"), (t["state"], t["last_error"])
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == full
    resumed_calls = [u for u in w.calls[calls0:] if "chartprice" in u]
    assert resumed_calls
    # 이어받기는 마지막 성공 구간 바로 앞부터 — 이미 저장된 최근 구간을 다시 받지 않음
    first_end = (date.fromisoformat(first_cursor) - timedelta(days=1)).strftime("%Y%m%d")
    assert "FID_INPUT_DATE_2=" + first_end in resumed_calls[0]
    assert any(e["kind"] == "resume" for e in S.events(db, t["id"]))


def test_pause_resume_stop_and_restart_recovery(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST10Y|fred|DGS10", "IDX.US.VIX|kis|VIX"), terms=("fred", "kis"))
    j = enqueue(c, [FRED10])
    assert c.post(f"/api/data/backfill/jobs/{j['job_id']}/pause").json()["data"]["tasks_changed"] == 1
    worker(app, db, nas).run(once=True)
    assert tasks_of(db, j["job_id"])[("RATE.US.UST10Y", "fred")]["state"] == "paused"
    c.post(f"/api/data/backfill/jobs/{j['job_id']}/resume")
    worker(app, db, nas).run(once=True)
    assert tasks_of(db, j["job_id"])[("RATE.US.UST10Y", "fred")]["state"] in ("done", "partial")
    j2 = enqueue(c, [VIXK])
    c.post(f"/api/data/backfill/jobs/{j2['job_id']}/stop")
    worker(app, db, nas).run(once=True)
    assert tasks_of(db, j2["job_id"])[("IDX.US.VIX", "kis")]["state"] == "stopped"
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") == 0
    # 재시작 복구: 진행 중으로 남은 task 는 대기로(위치 유지)
    j3 = enqueue(c, [VIXK])
    tid = tasks_of(db, j3["job_id"])[("IDX.US.VIX", "kis")]["id"]
    S.update_task(db, tid, state="running", cursor_from="2026-10-01")
    assert S.recover_running(db) == 1
    t = S.get_task(db, tid)
    assert t["state"] == "queued" and t["cursor_from"] == "2026-10-01"
    # 중지 요청이 구간 사이에서 반영됨
    calls = {"n": 0}
    wk = worker(app, db, nas)
    orig = wk._segment

    def seg(*a, **k):
        calls["n"] += 1
        r = orig(*a, **k)
        db.execute("UPDATE bf_job SET state='stopped' WHERE id=?", (j3["job_id"],))
        return r
    wk._segment = seg
    wk.run(once=True)
    assert calls["n"] == 1 and S.get_task(db, tid)["state"] == "stopped"


def test_one_worker_at_a_time(live):
    s, db, _ = live
    make(s, db)
    o = S.acquire_lock(db)
    with pytest.raises(S.Conflict):
        S.acquire_lock(db)
    assert S.worker_state(db)["alive"]
    S.release_lock(db, o)
    assert not S.worker_state(db)["alive"]
    S.acquire_lock(db, now=1)                    # 오래된 잠금(신호 끊김)은 넘겨받음
    S.acquire_lock(db)


def test_daily_call_cap_pauses_then_continues_next_day(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, w = ready_world(s, db, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    j = enqueue(c, [VIXK], start="2025-06-01")
    day = {"d": TODAY}
    wk = worker(app, db, nas, daily_caps={"kis": 3}, today=lambda: day["d"])
    wk.run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    assert t["state"] == "queued" and "상한" in " ".join(e["detail"] or "" for e in S.events(db, t["id"]))
    assert S.load_meta(db, S.META_CALLS)["calls"]["kis"] <= 3
    worker(app, db, nas, daily_caps={"kis": 3}, today=lambda: day["d"]).run(once=True)     # 같은 날: 더 부르지 않음
    assert S.load_meta(db, S.META_CALLS)["calls"]["kis"] <= 3
    day["d"] = TODAY + timedelta(days=1)
    worker(app, db, nas, daily_caps={"kis": 100}, today=lambda: day["d"]).run(once=True)
    assert tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]["state"] in ("done", "partial")


def test_provider_end_detected_by_empty_segments(live, env, monkeypatch):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST2Y|fred|DGS2",), terms=("fred",))
    monkeypatch.setitem(P.PROFILES, "fred", P.Profile("fred", 3650, 3650, 0.6, 3000, 2, "시험"))
    j = enqueue(c, [{"series_id": "RATE.US.UST2Y", "provider_id": "fred"}], start="1940-01-01")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("RATE.US.UST2Y", "fred")]
    assert t["state"] in ("done", "partial") and t["got_from"] == "1976-06-01" and t["provider_end"] == "1976-06-01"
    assert any(e["kind"] == "provider_end" for e in S.events(db, t["id"]))


def test_out_of_range_and_repeated_responses_stop_task_without_saving(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)

    class Stuck(World):
        stuck = False

        def __call__(self, method, url, headers, body):
            if self.stuck and "chartprice" in url:
                days = [date(2026, 12, 1) + timedelta(days=i) for i in range(10)]
                return HttpResponse(200, {}, {"rt_cd": "0", "output1": {}, "output2": [
                    {"stck_bsop_date": d.strftime("%Y%m%d"), "ovrs_nmix_prpr": "15.1"} for d in days if d.weekday() < 5]})
            return super().__call__(method, url, headers, body)
    w = Stuck()
    app, c, _ = ready_world(s, db, world=w, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    w.stuck = True
    j = enqueue(c, [VIXK], start="2025-01-01")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("IDX.US.VIX", "kis")]
    assert t["state"] == "failed" and t["error_kind"] == "out_of_range"
    assert nas_count(nas, "md_daily", "IDX.US.VIX", "kis") <= 10
    rows = [{"date": "2026-01-02", "value": 1.0}]
    assert response_sig(rows) == response_sig([dict(rows[0])])


def test_gaps_recorded_with_calendar_and_gap_mode_refills(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    hole = (date(2026, 11, 9), date(2026, 11, 13))

    class Holes(World):
        on = True

        def __call__(self, method, url, headers, body):
            r = super().__call__(method, url, headers, body)
            if self.on and "ecos.bok.or.kr" in url and isinstance(r.body, dict) and "StatisticSearch" in r.body:
                rows = r.body["StatisticSearch"]["row"]
                r.body["StatisticSearch"]["row"] = [x for x in rows if not (hole[0].strftime("%Y%m%d") <= x["TIME"] <= hole[1].strftime("%Y%m%d"))]
            return r
    w = Holes()
    w.on = False
    app, c, _ = ready_world(s, db, world=w, keys=("RATE.KR.KTB3Y|ecos|817Y002/010200000",), terms=("ecos",))
    w.on = True
    # KRX 달력(개장일 = 평일)
    d = date(2026, 10, 1)
    cal = []
    while d <= TODAY:
        cal.append(("KRX", d.isoformat(), 1 if d.weekday() < 5 else 0, "Asia/Seoul", "시험", 0))
        d += timedelta(days=1)
    nas.execute("DELETE FROM md_market_calendar WHERE market_id='KRX' AND trade_date >= '2026-10-01'")
    mdnas.executemany(nas, "INSERT INTO md_market_calendar (market_id, trade_date, is_open, tz, verify_status, updated_at) VALUES (%s,%s,%s,%s,%s,%s)", cal)
    nas.commit()
    j = enqueue(c, [KTB3], start="2026-10-01")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("RATE.KR.KTB3Y", "ecos")]
    assert t["state"] == "partial" and t["gaps_open"] == 1
    g = nas.query("SELECT gap_from, gap_to, state FROM md_gap WHERE series_id='RATE.KR.KTB3Y' AND gap_kind='missing'")
    assert [(str(mdnas._norm(a))[:10], str(mdnas._norm(b))[:10], st) for a, b, st in g] == [("2026-11-09", "2026-11-13", "open")]
    # 누락 구간만 다시: 공급처가 이번엔 주면 채워짐
    w.on = False
    S.save_meta(db, S.META_NAS, {"links": {"RATE.KR.KTB3Y|ecos": {"rows": 10, "gaps_open": 1}}})
    p = c.post("/api/data/backfill/plan", json={"scope": "gaps", "period": "1y"}).json()["data"]
    assert [i["series_id"] for i in p["items"]] == ["RATE.KR.KTB3Y"] and p["mode"] == "gaps"
    j2 = enqueue(c, [KTB3], mode="gaps", start="2026-10-01")
    worker(app, db, nas).run(once=True)
    t2 = tasks_of(db, j2["job_id"])[("RATE.KR.KTB3Y", "ecos")]
    assert t2["state"] == "done" and t2["rows_new"] == 5
    assert nas.query("SELECT state FROM md_gap WHERE series_id='RATE.KR.KTB3Y' AND gap_kind='missing'")[0][0] == "filled"


def test_weekday_gap_without_calendar_is_not_called_missing(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("RATE.KR.KTB3Y|ecos|817Y002/010200000",), terms=("ecos",))
    j = enqueue(c, [KTB3], start="2026-10-01")
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("RATE.KR.KTB3Y", "ecos")]
    assert t["gaps_open"] == 0
    assert nas.query("SELECT COUNT(*) FROM md_gap WHERE gap_kind='missing'")[0][0] == 0      # 달력 없음 → 누락 판정 안 함


def test_permission_rechecked_by_worker(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST10Y|fred|DGS10",), terms=("fred",))
    j = enqueue(c, [FRED10])
    allow(c, "fred", items=("auto_collect",), status="forbidden")         # 대기 중에 이용조건이 바뀜
    worker(app, db, nas).run(once=True)
    t = tasks_of(db, j["job_id"])[("RATE.US.UST10Y", "fred")]
    assert t["state"] == "failed" and t["error_kind"] == "terms"
    assert nas_count(nas, "md_observation", "RATE.US.UST10Y", "fred") == 0


# ====================================================================== 표준화·품질(12절)
def test_quality_flags_and_wti_negative_ok(env):  # noqa: F811
    nas = nas_of(env)
    rows = [{"date": "2020-04-17", "value": 18.27, "open": 19.0, "high": 20.0, "low": 17.0},
            {"date": "2020-04-20", "value": -37.63, "open": 17.7, "high": 17.85, "low": -40.32},
            {"date": "2020-04-21", "value": 10.01, "open": 1.0, "high": 0.5, "low": 0.1, "volume": -3}]
    table, md, q = to_md("CMD.WTI", "yahoo", rows, fetched_at=1_700_000_000, today=TODAY)
    assert table == "md_daily" and q["negative"] == 1 and q["ohlc_bad"] == ["2020-04-21"] and q["vol_bad"] == ["2020-04-21"]
    assert md[1]["quality"] in ("ok", "outlier") and md[2]["quality"] == "suspect"
    mdnas.upsert_daily(nas, md, now=1_700_000_000)
    got = dict(nas.query("SELECT trade_date, quality FROM md_daily WHERE series_id='CMD.WTI' AND trade_date='2020-04-20'"))
    assert list(got.values())[0] != "suspect"                       # 음수 가격 허용 지표 — 오류 아님
    r, cnt = clean([{"date": "2020-01-02", "value": 1}, {"date": "2020-01-02", "value": 2}, {"date": "2019-12-01", "value": 3},
                    {"date": None, "value": 4}], "2020-01-01", "2020-01-31")
    assert len(r) == 1 and r[0]["value"] == 2 and cnt == {"outside": 1, "no_date": 1, "dup": 1}


def test_segments_newest_first_and_estimates():
    assert P.next_segment("2026-01-01", "2026-12-18", None, 120) == ("2026-08-21", "2026-12-18")
    assert P.next_segment("2026-01-01", "2026-12-18", "2026-08-21", 120) == ("2026-04-23", "2026-08-20")
    assert P.next_segment("2026-01-01", "2026-12-18", "2026-01-01", 120) is None
    e = P.estimate("kis", "D", "2000-01-01", "2026-12-18")
    assert e["segments"] == 83 and e["calls"] == 84
    assert P.resolve_period("since2000", TODAY) == ("2000-01-01", "2026-12-18", True)
    assert P.resolve_period("all", TODAY, official_start="1962-01-02~(공식)", pid="fred")[0] == "1962-01-02"
    assert P.resolve_period("all", TODAY, official_start=None, pid="kis")[0] == P.FLOOR["kis"]
    assert E.in_quiet("08:30-16:00", __import__("datetime").datetime(2026, 12, 18, 10, 0, tzinfo=E.KST))
    assert not E.in_quiet("08:30-16:00", __import__("datetime").datetime(2026, 12, 19, 10, 0, tzinfo=E.KST))     # 토요일


def test_small_packet_budget_splits_batches(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("RATE.US.UST10Y|fred|DGS10",), terms=("fred",))
    j = enqueue(c, [FRED10], start="2006-01-01")
    seen = []
    orig = mdnas.executemany

    def spy(n, sql, rows, batch=500, *, max_packet=None):
        seen.append((sql.split()[2] if sql.startswith("INSERT") else sql[:20], len(rows)))
        return orig(n, sql, rows, batch, max_packet=max_packet)
    mdnas.executemany = spy
    try:
        worker(app, db, nas, max_packet=200_000).run(once=True)
    finally:
        mdnas.executemany = orig
    t = tasks_of(db, j["job_id"])[("RATE.US.UST10Y", "fred")]
    assert t["state"] in ("done", "partial") and t["rows_new"] > 5000
    assert nas_count(nas, "md_observation", "RATE.US.UST10Y", "fred") == t["rows_new"]


# ====================================================================== 야후 이관(10절)
def _yahoo_db(tmp_path):
    ys = YahooStore(os.path.join(str(tmp_path), "yahoo.db"))
    rows = [{"date": d.isoformat(), "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.5 + i * 0.01, "volume": 1000 + i}
            for i, d in enumerate(x for x in (date(2024, 1, 1) + timedelta(days=k) for k in range(900)) if x.weekday() < 5)]
    rows.append({"date": "2020-04-20", "open": 17.7, "high": 17.85, "low": -40.32, "close": -37.63, "volume": 1})
    ys.save("CL=F", rows, {"currency": "USD"}, "max", 1_700_000_000)
    ys.save("GC=F", rows[:100], {"currency": "USD"}, "max", 1_700_000_000)
    n = len(rows)
    ys._c().close()
    ys._conn = None
    return os.path.join(str(tmp_path), "yahoo.db"), n


def test_yahoo_preview_migrate_verify_readonly(live, env):  # noqa: F811
    s, db, tmp = live
    path, n = _yahoo_db(tmp)
    before = (os.path.getsize(path), sqlite3.connect(path).execute("SELECT COUNT(*), SUM(close) FROM yahoo_daily").fetchone())
    nas = nas_of(env)
    app, c, w = make(s, db)
    n0 = len(w.calls)
    pv = Y.preview(path, None, now=1_700_000_000, today=TODAY)
    wti = next(x for x in pv["symbols"] if x["symbol"] == "CL=F")
    assert wti["source_rows"] == n and wti["nas_rows"] is None and wti["errors"] == 0
    pv2 = Y.preview(path, nas, now=1_700_000_000, today=TODAY)
    assert next(x for x in pv2["symbols"] if x["symbol"] == "CL=F")["new"] == n
    # 이용조건을 금지로 기록하면 이관 대상 아님
    allow(c, "yahoo", items=("long_term",), status="forbidden")
    app.state.extract._hold_cache = None
    app.state.backfill.yahoo_path = path
    rows = {(r["series_id"], r["provider_id"]): r for r in c.get("/api/data/backfill/overview").json()["data"]["rows"]}
    assert rows[("CMD.WTI", "yahoo")]["kind"] == "migrate" and not rows[("CMD.WTI", "yahoo")]["collectable"]
    allow(c, "yahoo", items=("long_term",))
    rows = {(r["series_id"], r["provider_id"]): r for r in c.get("/api/data/backfill/overview").json()["data"]["rows"]}
    assert rows[("CMD.WTI", "yahoo")]["collectable"], rows[("CMD.WTI", "yahoo")]["blocked"]
    j = enqueue(c, [WTI_Y, {"series_id": "CMD.GOLD", "provider_id": "yahoo"}])
    assert j["tasks"] == 2
    wk = worker(app, db, nas, yahoo_store=type("Y", (), {"path": path})())
    wk.run(once=True)
    ts = tasks_of(db, j["job_id"])
    assert ts[("CMD.WTI", "yahoo")]["state"] == "done", ts[("CMD.WTI", "yahoo")]["last_error"]
    assert nas_count(nas, "md_daily", "CMD.WTI", "yahoo") == n and nas_count(nas, "md_daily", "CMD.GOLD", "yahoo") == 100
    v = Y.verify(path, nas, now=1_700_000_000, today=TODAY)
    assert v["ok"], [x for x in v["symbols"] if not x["ok"]]
    vw = next(x for x in v["symbols"] if x["symbol"] == "CL=F")
    assert vw["nas_first"] == "2020-04-20" and vw["value_diff"] == 0 and vw["missing_in_nas"] == 0 and vw["nas_null_close"] == 0
    # 다시 이관해도 중복 없음
    j2 = enqueue(c, [WTI_Y])
    worker(app, db, nas, yahoo_store=type("Y", (), {"path": path})()).run(once=True)
    assert tasks_of(db, j2["job_id"])[("CMD.WTI", "yahoo")]["rows_new"] == 0 and nas_count(nas, "md_daily", "CMD.WTI", "yahoo") == n
    # yahoo.db 그대로, 야후 요청 없음
    after = (os.path.getsize(path), sqlite3.connect(path).execute("SELECT COUNT(*), SUM(close) FROM yahoo_daily").fetchone())
    assert after == before and not any("yahoo" in u for u in w.calls[n0:])
    # NAS 값이 달라지면 검증이 잡아냄
    nas.execute("UPDATE md_daily SET c=c+1, row_hash='x' WHERE series_id='CMD.WTI' AND provider_id='yahoo' AND trade_date='2024-01-02'")
    nas.commit()
    bad = Y.verify(path, nas, now=1_700_000_000, today=TODAY)
    assert not bad["ok"] and next(x for x in bad["symbols"] if x["symbol"] == "CL=F")["examples"]["diff"] == ["2024-01-02"]


def test_yahoo_missing_file_not_created(tmp_path):
    p = os.path.join(str(tmp_path), "yahoo.db")
    with pytest.raises(FileNotFoundError):
        Y.YahooRO(p)
    assert not os.path.exists(p)


# ====================================================================== 상세보기(13절): 서버 집계·페이지
def test_detail_nas_summary_page_chart(live, env):  # noqa: F811
    s, db, _ = live
    nas = nas_of(env)
    app, c, _ = ready_world(s, db, keys=("IDX.US.VIX|kis|VIX",), terms=("kis",))
    enqueue(c, [VIXK], start="2024-01-01")
    worker(app, db, nas).run(once=True)
    from stockapp.backfill import nasview as NV

    sm = NV.summary(nas, "IDX.US.VIX", "kis")
    assert sm["rows"] > 500 and [y["year"] for y in sm["years"]] == [2024, 2025, 2026] and sm["runs"][0]["job_kind"] == "backfill"
    pg = NV.page(nas, "IDX.US.VIX", "kis", limit=50)
    assert len(pg["rows"]) == 50 and pg["rows"][0]["date"] == sm["last"]
    pg2 = NV.page(nas, "IDX.US.VIX", "kis", before=pg["next_before"], limit=500)
    assert len(pg2["rows"]) == NV.PAGE_MAX and pg2["rows"][0]["date"] < pg["rows"][-1]["date"]
    ch = NV.chart(nas, "IDX.US.VIX", "kis", "2024-01-01", "2026-12-18", max_points=100)
    assert len(ch["points"]) <= 100 and ch["source_rows"] == sm["rows"]
    d = c.get("/api/data/backfill/detail?series_id=IDX.US.VIX&provider_id=kis").json()["data"]
    assert d["tasks"] and d["row"]["series_id"] == "IDX.US.VIX"
    assert c.get("/api/data/backfill/detail?series_id=NOPE&provider_id=kis").status_code == 404


def test_cli_md_backfill_plan_and_status(tmp_path, capsys, monkeypatch):
    from stockapp import cli

    monkeypatch.setenv("STOCKAPP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STOCKAPP_MODE", "synthetic")
    for k in ("NAS_STOCK_DB_HOST", "NAS_STOCK_DB_USER", "NAS_STOCK_DB_NAME"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["md-backfill", "status", "--data-dir", str(tmp_path)]) == 0
    assert '"worker"' in capsys.readouterr().out
    assert cli.main(["md-backfill", "plan", "--scope", "collectable", "--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert '"external_calls_now": 0' in out
    assert cli.main(["md-backfill", "enqueue", "--links", "RATE.US.UST10Y@fred", "--data-dir", str(tmp_path)]) == 0
    assert '"dry_run": true' in capsys.readouterr().out


def test_migration_007_is_additive():
    base = os.path.join(os.path.dirname(__file__), "..", "src", "stockapp", "migrations")
    for d in ("sqlite", "postgres"):
        sql = open(os.path.join(base, d, "007_backfill.sql"), encoding="utf-8").read().upper()
        assert "DROP " not in sql and "ALTER " not in sql and "DELETE " not in sql
        assert sql.count("CREATE TABLE") == 5


_ = (urllib, admin)
