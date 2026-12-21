"""STOCK-05 데이터 추출 검증: 공급처 어댑터·허용 목록·품질 검사·비교·범위 탐색·실행 제한·NAS 1MiB 묶음·진단 보완.

모든 외부 응답은 가짜(FakeTransport)이고 키·회원 ID 는 시험용 가짜 값이다. 운영 NAS·실제 공급처에 연결하지 않는다.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import urllib.parse
from datetime import date, timedelta

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockapp import admin, auth, mdcatalog, mdnas, sysdiag
from stockapp.api import create_app
from stockapp.archive import NasStore
from stockapp.db import Database
from stockapp.extract import allowlist as AL
from stockapp.extract import compare as CMP
from stockapp.extract import quality as Q
from stockapp.extract import service as XS
from stockapp.extract.sources import all_sources, registered, series_list
from stockapp.repo import Repo
from stockapp.settings import Settings
from stockp0.http import FakeTransport, HttpResponse

ADMIN = "0190f5a2-7c1e-7d3a-9b2f-5a5a5a5a5a05"     # 가짜 회원 ID
MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000005aa"
FRED_KEY = "abcdef0123456789abcdef0123456789"       # 가짜(32자 형식만 맞춤)
ECOS_KEY = "E05FAKEECOSKEY0001"
DATAGO_KEY = "E05fake+key/abc=="
KIS_KEY, KIS_SECRET = "E05-FAKE-KIS-APPKEY", "E05-FAKE-KIS-SECRET-xyz"
SECRETS = [FRED_KEY, ECOS_KEY, DATAGO_KEY, urllib.parse.quote(DATAGO_KEY, safe=""), KIS_KEY, KIS_SECRET, "TOKEN-E05-KIS", ADMIN]


def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{ADMIN},{MEMBER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


def weekdays(a: date, b: date):
    d = a
    while d <= b:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


class World:
    """가짜 공급처. mode 로 공급처별 이상 상황을 만든다. 호출 이력은 calls."""

    def __init__(self, **mode):
        self.mode = mode
        self.calls: list[str] = []

    def __call__(self, method, url, headers, body):
        self.calls.append(url)
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        m = self.mode
        if u.netloc == "api.stlouisfed.org":
            if m.get("fred") == "badkey":
                return HttpResponse(400, {}, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered."})
            if m.get("fred") == "429":
                return HttpResponse(429, {}, {"error_code": 429, "error_message": "Too Many Requests."})
            sid = q.get("series_id")
            start = {"DGS10": "1962-01-02", "VIXCLS": "1990-01-02", "DGS2": "1976-06-01"}.get(sid, "2000-01-03")
            if u.path.endswith("/series"):
                return HttpResponse(200, {}, {"seriess": [{"id": sid, "title": sid, "units": "Percent" if sid.startswith("DGS") else "Index",
                                                           "frequency_short": "D", "observation_start": start, "observation_end": "2026-12-18"}]})
            if u.path.endswith("/vintagedates"):
                return HttpResponse(200, {}, {"vintage_dates": ["2026-11-01", "2026-12-01"]})
            a, b = date.fromisoformat(q["observation_start"]), date.fromisoformat(q["observation_end"])
            a = max(a, date.fromisoformat(start))
            obs = []
            for i, d in enumerate(weekdays(a, b)):
                v = "." if i == 2 else (f"{15 + (i % 5) * 0.1:.2f}" if sid == "VIXCLS" else f"{4 + (i % 7) * 0.01:.2f}")
                o = {"date": d.isoformat(), "value": v}
                if "realtime_start" in q:
                    o.update(realtime_start=q["realtime_start"], realtime_end=q["realtime_end"])
                obs.append(o)
            return HttpResponse(200, {}, {"observations": obs, "units": "lin"})
        if u.path == "/oauth2/tokenP":
            if m.get("kis") == "auth":
                return HttpResponse(403, {}, {"error_code": "EGW00103", "error_description": "유효하지 않은 AppKey입니다."})
            return HttpResponse(200, {}, {"access_token": "TOKEN-E05-KIS", "expires_in": 86400})
        if u.path.endswith("/inquire-daily-chartprice"):
            code = q["FID_INPUT_ISCD"]
            if m.get("kis") == "rt1":
                return HttpResponse(200, {}, {"rt_cd": "1", "msg_cd": "OPSQ2000", "msg1": "ERROR INPUT FIELD"})
            a = date(int(q["FID_INPUT_DATE_1"][:4]), int(q["FID_INPUT_DATE_1"][4:6]), int(q["FID_INPUT_DATE_1"][6:]))
            b = date(int(q["FID_INPUT_DATE_2"][:4]), int(q["FID_INPUT_DATE_2"][4:6]), int(q["FID_INPUT_DATE_2"][6:]))
            days = sorted(weekdays(a, b), reverse=True)[:100]       # 한 번에 최대 100행(가짜) → 종료일 이동 페이지
            rows = [{"stck_bsop_date": d.strftime("%Y%m%d"), "ovrs_nmix_prpr": f"{15.3 + (i % 5) * 0.1:.2f}" if code == "VIX" else "48500.1",
                     "ovrs_nmix_oprc": "1", "ovrs_nmix_hgpr": "99999", "ovrs_nmix_lwpr": "0.5"} for i, d in enumerate(days)]
            if m.get("kis") == "dup" and rows:
                rows.append(dict(rows[0]))
                rows.append({**rows[0], "stck_bsop_date": "2026-13-45"})
            return HttpResponse(200, {}, {"rt_cd": "0", "output1": {"hts_kor_isnm": code}, "output2": rows})
        if u.netloc == "ecos.bok.or.kr":
            if m.get("ecos") == "empty":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
            if m.get("ecos") == "602":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "ERROR-602", "MESSAGE": "과도한 OpenAPI호출로 이용이 제한되었습니다."}})
            if "/StatisticItemList/" in u.path:
                return HttpResponse(200, {}, {"StatisticItemList": {"list_total_count": 1, "row": [
                    {"STAT_CODE": "817Y002", "STAT_NAME": "시장금리(일별)", "ITEM_CODE": "010200000", "ITEM_NAME": "국고채(3년)", "CYCLE": "D",
                     "START_TIME": "19950103", "END_TIME": "20261218", "DATA_CNT": 7000, "UNIT_NAME": "연%"}]}})
            parts = u.path.split("/")
            a, b = parts[-3], parts[-2]
            rows = [{"TIME": d.strftime("%Y%m%d"), "DATA_VALUE": "1450.1", "UNIT_NAME": "원", "STAT_NAME": "환율"}
                    for d in weekdays(date(int(a[:4]), int(a[4:6]), int(a[6:])), date(int(b[:4]), int(b[4:6]), int(b[6:])))]
            return HttpResponse(200, {}, {"StatisticSearch": {"list_total_count": len(rows), "row": rows}})
        if u.netloc == "apis.data.go.kr":
            if m.get("datago") == "noop":
                return HttpResponse(200, {}, "<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>NO_OPENAPI_SERVICE_ERROR</returnAuthMsg>"
                                             "<returnReasonCode>12</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
            a, b = q["beginBasDt"], q["endBasDt"]
            da = date(int(a[:4]), int(a[4:6]), int(a[6:]))
            db_ = date(int(b[:4]), int(b[4:6]), int(b[6:])) - timedelta(days=3)     # 최근 영업일 제공 지연(가짜)
            items = [{"basDt": d.strftime("%Y%m%d"), "idxNm": q["idxNm"], "clpr": "2500.5", "mkp": "1", "hipr": "2600", "lopr": "2400"}
                     for d in weekdays(da, db_)]
            return HttpResponse(200, {}, {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
                                                       "body": {"totalCount": len(items), "items": {"item": items}}}})
        raise AssertionError(f"예상 밖 호출 {url}")


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db, tmp_path
    db.close()


def make(s, db, world=None, *, keys=True, admins=ADMIN, extra=None):
    env = {"STOCKAPP_SECRETS_KEY": Fernet.generate_key().decode(), **(extra or {})}
    if keys:
        env.update({"FRED_API_KEY": FRED_KEY, "BOK_ECOS_API_KEY": ECOS_KEY, "DATA_GO_KR_SERVICE_KEY": DATAGO_KEY,
                    "KIS_APP_KEY": KIS_KEY, "KIS_APP_SECRET": KIS_SECRET, "KIS_ENV": "mock"})
    if admins is not None:
        env[admin.ADMIN_ENV] = admins
    app = create_app(s, db=db, auth_env=nuni_env(), provider_env=env)
    world = world or World()
    fake = AL.GuardedTransport(FakeTransport(world))
    x = app.state.extract
    x.tr = fake
    x.sleep = lambda _s: None
    app.state.macro.tr = fake
    app.state.macro._kis = None
    app.state.sysdiag.cpu_sample_s = 0.0
    c = TestClient(app, raise_server_exceptions=False)
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(ADMIN, "관리자", auth.config(nuni_env())))
    return app, c, world


def run(c, body, wait=20.0):
    r = c.post("/api/data/extract/run", json=body)
    assert r.status_code == 200, r.text
    jid = r.json()["data"]["id"]
    t0 = time.time()
    while time.time() - t0 < wait:
        j = c.get(f"/api/data/extract/jobs/{jid}").json()["data"]
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("실행이 끝나지 않음")


def item(j, key):
    return next(i for i in j["items"] if i["key"] == key)


def no_secret(text: str):
    for s in SECRETS:
        assert s not in text, s


# ====================================================================== 목록·정의
def test_catalog_indicators_core15_seven_providers_no_external_call(live):
    s, db, _ = live
    _, c, w = make(s, db)
    d = c.get("/api/data/extract/catalog").json()["data"]
    assert len(d["series"]) == 62 and d["summary"]["total"] == 62           # STOCK-05A: 34 → 62(ECOS·FRED·국내 지수·투자자 수급 추가)
    assert d["counts"]["total_series"] == 62 and d["counts"]["total_links"] >= d["counts"]["total_series"]
    assert len(d["core15"]) == 15 and set(d["core15"]) <= {x["series_id"] for x in d["series"]}
    assert len(d["yahoo9"]) == 9
    assert {p["id"] for p in d["providers"]} == {"kis", "kiwoom", "toss", "ecos", "datago", "fred", "yahoo"}
    dxy = next(x for x in d["series"] if x["series_id"] == "FX.DXY")
    assert dxy["sources"] == [] and "unconfirmed" in dxy["flags"]           # ICE DXY: 공급처 미확정(FRED 광의 지수로 대체 안 함)
    assert d["summary"]["unconfirmed"] >= 1
    assert w.calls == []                                                   # 화면 열기 = 외부 호출 0
    assert len(registered()) == 77 and len({x.key for x in all_sources()}) == len(all_sources())
    no_secret(json.dumps(d, ensure_ascii=False))


def test_access_admin_only_and_not_configured(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    anon = TestClient(app, raise_server_exceptions=False)
    assert anon.get("/api/data/extract/catalog").status_code == 401
    assert anon.post("/api/data/extract/run", json={"keys": []}).status_code == 401
    anon.cookies.set(auth.SESSION_COOKIE, auth.new_session(MEMBER, "회원", auth.config(nuni_env())))
    assert anon.get("/api/data/extract/catalog").status_code == 403
    assert anon.get("/api/data/extract/report?format=md").status_code == 403
    _, nc, _ = make(s, db, admins=None)
    assert nc.get("/api/data/extract/catalog").json()["code"] == "admin_not_configured"
    _, off, _ = make(s, db, extra={admin.AREA_ENV: "0"})
    assert off.get("/api/data/extract/catalog").status_code == 404


def test_plan_has_no_external_calls_and_shows_estimates(live):
    s, db, _ = live
    _, c, w = make(s, db)
    keys = ["RATE.US.UST10Y|fred|DGS10", "IDX.US.VIX|kis|VIX", "CMD.WTI|kis|-", "IDX.KR.KOSDAQ|kiwoom|101", "CMD.WTI|yahoo|CL=F"]
    p = c.post("/api/data/extract/plan", json={"keys": keys, "mode": "external", "period": "20d"}).json()["data"]
    by = {i["key"]: i for i in p["items"]}
    assert by["RATE.US.UST10Y|fred|DGS10"]["action"] == "run" and by["RATE.US.UST10Y|fred|DGS10"]["est_calls"] == 2
    assert by["CMD.WTI|kis|-"]["action"] == "needs_check"                 # 원자재 시장코드 미확인 → 성공으로 꾸미지 않음
    assert by["IDX.KR.KOSDAQ|kiwoom|101"]["action"] == "worker_needed"
    assert by["CMD.WTI|yahoo|CL=F"]["est_calls"] == 0                      # 저장 자료: 외부 호출 없음
    assert p["est_total"] >= 3 and w.calls == []
    # 잘못된 기간·과도한 사용자 기간
    r = c.post("/api/data/extract/plan", json={"keys": keys, "period": "custom", "from": "2020-01-01", "to": "2026-12-01"})
    assert r.status_code == 400 and "최대" in r.json()["detail"]
    r = c.post("/api/data/extract/plan", json={"keys": keys, "period": "custom", "from": "2026-13-01", "to": "2026-12-01"})
    assert r.status_code == 400
    assert c.post("/api/data/extract/plan", json={"keys": ["없는|키|x"]}).status_code == 400
    # 월·분기 통계는 통계 주기에 맞춘 기간(후보는 3년)
    p = c.post("/api/data/extract/plan", json={"keys": ["~FRED:CPIAUCSL|fred|CPIAUCSL"], "period": "5d"}).json()["data"]
    assert "3년" in p["items"][0]["period_label"]


def test_no_credential_is_not_called(live):
    s, db, _ = live
    _, c, w = make(s, db, keys=False)
    p = c.post("/api/data/extract/plan", json={"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"}).json()["data"]
    assert p["items"][0]["action"] == "no_cred" and p["est_total"] == 0
    j = run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"})
    assert item(j, "RATE.US.UST10Y|fred|DGS10")["status"] == "no_cred" and w.calls == []
    p = c.post("/api/data/extract/plan", json={"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d", "only_registered": True}).json()["data"]
    assert p["items"] == [] and p["skipped_no_cred"]


# ====================================================================== 실제 수신(가짜 응답)
def test_fred_normal_missing_is_null_not_zero_and_metadata_saved(live):
    s, db, _ = live
    app, c, w = make(s, db)
    k = "RATE.US.UST10Y|fred|DGS10"
    j = run(c, {"keys": [k], "period": "20d"})
    it = item(j, k)
    assert it["status"] == "ok" and it["n"] >= 10 and it["unit_source"] == "Percent"
    d = c.get(f"/api/data/extract/jobs/{j['id']}/item", params={"key": k}).json()["data"]
    assert any(r["value"] is None for r in d["rows"])                     # '.' → 결측(None), 0 으로 바꾸지 않음
    assert not any(r["value"] == 0 for r in d["rows"])
    miss = next(x for x in it["quality"]["checks"] if x["id"] == "missing")
    assert miss["state"] in (Q.WARN, Q.FAIL)
    # 메타데이터만 저장(값 없음)
    row = db.query("SELECT * FROM extract_check WHERE series_id=? ORDER BY id DESC LIMIT 1", ("RATE.US.UST10Y",))[0]
    assert row["status"] == "ok" and row["nas_state"] == "미전송" and row["by_sub"] == "admin"
    blob = json.dumps(dict(row), ensure_ascii=False)
    assert "4.0" not in (row["quality_json"] or "") and ADMIN not in blob
    no_secret(json.dumps(j, ensure_ascii=False) + json.dumps(d, ensure_ascii=False))
    # 이력·카탈로그에 반영(실제 수신 성공, STOCK-05A 상태 이름)
    cat = c.get("/api/data/extract/catalog").json()["data"]
    assert cat["summary"]["received"] >= 1
    src = next(x for x in next(s_ for s_ in cat["series"] if s_["series_id"] == "RATE.US.UST10Y")["sources"] if x["provider_id"] == "fred")
    assert src["state"] == "실제 수신 성공" and src["verify"]["has_success"]
    h = c.get("/api/data/extract/history").json()["data"]["history"]
    assert h and h[0]["series_id"] == "RATE.US.UST10Y"
    # CSV 내려받기: 이용조건 문구 + BOM, 키 없음
    r = c.get(f"/api/data/extract/jobs/{j['id']}/download", params={"key": k, "format": "csv"})
    assert r.status_code == 200 and r.text.startswith("\ufeff#") and "date" in r.text
    no_secret(r.text)


def test_fred_vintage_as_of_and_vintage_dates(live):
    s, db, _ = live
    _, c, w = make(s, db)
    k = "RATE.US.UST10Y|fred|DGS10"
    j = run(c, {"keys": [k], "period": "5d", "as_of": "2026-11-15"})
    d = c.get(f"/api/data/extract/jobs/{j['id']}/item", params={"key": k}).json()["data"]
    assert all(r.get("realtime_start") == "2026-11-15" for r in d["rows"])
    assert any("realtime_start=2026-11-15" in u for u in w.calls)
    v = c.post("/api/data/extract/fred/vintages", json={"series": "CPIAUCSL"}).json()["data"]
    assert v["recent"][-1] == "2026-12-01"
    r = c.post("/api/data/extract/fred/vintages", json={"series": "x;DROP"})
    assert r.status_code == 400


def test_auth_fail_rate_limit_and_other_items_continue(live):
    s, db, _ = live
    _, c, w = make(s, db, World(fred="badkey"))
    j = run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10", "CMD.WTI|kis|-", "IDX.KR.KOSPI|datago|코스피"], "period": "5d"})
    assert item(j, "RATE.US.UST10Y|fred|DGS10")["status"] == "auth_failed"
    assert item(j, "CMD.WTI|kis|-")["status"] == "needs_check"
    assert item(j, "IDX.KR.KOSPI|datago|코스피")["status"] == "ok"          # 한 공급처 실패가 다른 항목을 멈추지 않음
    no_secret(json.dumps(j, ensure_ascii=False))
    _, c2, _ = make(s, db, World(fred="429"))
    j = run(c2, {"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"})
    assert item(j, "RATE.US.UST10Y|fred|DGS10")["status"] == "rate_limited"


def test_kis_http200_error_duplicates_invalid_dates_and_paging(live):
    s, db, _ = live
    _, c, _ = make(s, db, World(kis="rt1"))
    j = run(c, {"keys": ["IDX.US.VIX|kis|VIX"], "period": "5d"})
    assert item(j, "IDX.US.VIX|kis|VIX")["status"] == "http200_error"
    _, c, w = make(s, db, World(kis="dup"))
    j = run(c, {"keys": ["IDX.US.VIX|kis|VIX"], "period": "20d"})
    it = item(j, "IDX.US.VIX|kis|VIX")
    ids = {x["id"]: x for x in it["quality"]["checks"]}
    assert it["status"] == "ok" and ids["dup_raw"]["state"] == Q.WARN
    assert ids["date_format"]["state"] in (Q.WARN, Q.FAIL)
    assert ids["ohlc"]["state"] == Q.PASS                                  # 고가 ≥ 종가 ≥ 저가(값을 고치지 않음)
    assert sum(1 for u in w.calls if u.endswith("/oauth2/tokenP")) == 1   # 토큰 한 번만(웹은 한투 조회 토큰만, 토스·키움 토큰 없음)
    _, c, w = make(s, db)
    j = run(c, {"keys": ["IDX.US.VIX|kis|VIX"], "period": "1y"})
    it = item(j, "IDX.US.VIX|kis|VIX")
    assert it["pages"] >= 2 and it["max_rows_per_call"] == 100           # 종료일을 옮겨 이어 받기


def test_kis_auth_fail(live):
    s, db, _ = live
    _, c, _ = make(s, db, World(kis="auth"))
    j = run(c, {"keys": ["FX.USDKRW|kis|FX@KRW"], "period": "5d"})
    assert item(j, "FX.USDKRW|kis|FX@KRW")["status"] == "auth_failed"
    no_secret(json.dumps(j, ensure_ascii=False))


def test_datago_delay_and_unconfirmed_operation(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    j = run(c, {"keys": ["IDX.KR.KOSPI|datago|코스피"], "period": "20d"})
    it = item(j, "IDX.KR.KOSPI|datago|코스피")
    assert it["status"] == "ok" and any("지연" in n for n in it["notes"])
    dl = next(x for x in it["quality"]["checks"] if x["id"] == "delay")
    assert dl["state"] != Q.FAIL                                           # 제공 지연은 오류 아님
    _, c, _ = make(s, db, World(datago="noop"))
    j = run(c, {"keys": ["IDX.KR.KOSPI|datago|코스피"], "period": "5d"})
    it = item(j, "IDX.KR.KOSPI|datago|코스피")
    assert it["status"] == "invalid" and "확인 필요" in it["message"]


def test_ecos_empty_rate_limit_and_item_search(live):
    s, db, _ = live
    k = "FX.USDKRW.BOK_BASE|ecos|731Y001/0000001"
    _, c, _ = make(s, db)
    j = run(c, {"keys": [k], "period": "5d"})
    assert item(j, k)["status"] == "ok" and item(j, k)["unit_source"] == "원"
    _, c, _ = make(s, db, World(ecos="empty"))
    assert item(run(c, {"keys": [k], "period": "5d"}), k)["status"] == "empty"
    _, c, _ = make(s, db, World(ecos="602"))
    assert item(run(c, {"keys": [k], "period": "5d"}), k)["status"] == "rate_limited"
    # 통계 코드는 하드코딩하지 않고 항목 검색으로 확인 → 후보로 실행
    _, c, w = make(s, db)
    r = c.post("/api/data/extract/ecos/items", json={"table": "817Y002"}).json()["data"]
    assert r["items"][0]["item"] == "010200000" and len(w.calls) == 1
    j = run(c, {"keys": [], "ecos": [{"table": "817Y002", "item": "010200000", "cycle": "D", "name": "국고채(3년)"}], "period": "5d"})
    assert j["items"][0]["status"] == "ok" and j["items"][0]["series_id"].startswith("~ECOS:")
    assert c.post("/api/data/extract/ecos/items", json={"table": "../../x"}).status_code == 400


def test_compare_same_series_and_never_merge_yield_with_price(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    j = run(c, {"keys": ["IDX.US.VIX|kis|VIX", "IDX.US.VIX|fred|VIXCLS", "RATE.US.UST10Y|kis|Y0202", "RATE.US.UST10Y|fred|DGS10"],
                "period": "20d", "mode": "compare"})
    by = {(x["series_id"], x["a"], x["b"]): x for x in j["compare"]}
    vix = next(v for k, v in by.items() if k[0] == "IDX.US.VIX")
    assert vix["verdict"] in ("일치(허용오차 안)", "정합성 오류 후보", "기준 다름", "기준 미확인") and vix["common_days"] >= 5
    ust = next(v for k, v in by.items() if k[0] == "RATE.US.UST10Y")
    # 한투 Y0202 는 운영에서 수익률로 관측(STOCK-05A)됐지만 시장 호가 수익률 vs FRED 만기 고정(CMT) → 정의 다름, 오류로 판정 안 함
    assert ust["verdict"] == "기준 다름"
    assert any("수익률" in x or "가격" in x for x in CMP.NOT_SAME_SERIES) or CMP.NOT_SAME_SERIES


def test_range_probe_is_sample_not_official_start(live):
    s, db, _ = live
    _, c, w = make(s, db)
    k = "IDX.US.VIX|fred|VIXCLS"
    j = run(c, {"keys": [k], "mode": "range"})
    it = item(j, k)
    rg = it["range"]
    assert it["status"] == "ok" and rg["official_start"] == "1990-01-02"
    assert any(p["state"].startswith("공식 시작 이전") for p in rg["probes"]) or rg["oldest_seen"] >= "1990-01-02"
    assert "단정하지 않습니다" in rg["note"] and rg["full_history"].startswith("전체 이력 수집 안 함")
    assert len(w.calls) <= len(XS.PROBES) + 1
    # 저장 자료 범위: 외부 호출 없음
    n0 = len(w.calls)
    j = run(c, {"keys": ["IDX.KR.KOSPI|kiwoom|001"], "mode": "range"})
    assert len(w.calls) == n0 and item(j, "IDX.KR.KOSPI|kiwoom|001")["status"] in ("stored_ok", "stored_empty")


def test_stop_and_call_limit_keep_completed(live):
    s, db, _ = live
    app, c, w = make(s, db)
    x = app.state.extract
    gate = threading.Event()

    def slow(_s):
        gate.wait(2)
    x.sleep = slow                                                          # 호출 간격 대기 중에 중지
    keys = ["RATE.US.UST10Y|fred|DGS10", "RATE.US.UST2Y|fred|DGS2", "RATE.US.EFFR|fred|DFF", "IDX.US.VIX|fred|VIXCLS"]
    r = c.post("/api/data/extract/run", json={"keys": keys, "period": "5d"}).json()["data"]
    time.sleep(0.2)
    c.post(f"/api/data/extract/jobs/{r['id']}/stop")
    gate.set()
    for _ in range(200):
        j = c.get(f"/api/data/extract/jobs/{r['id']}").json()["data"]
        if j["state"] != "running":
            break
        time.sleep(0.05)
    assert j["state"] == "stopped"
    st = [i["status"] for i in j["items"]]
    assert "stopped" in st
    # 실패·중지 항목만 다시
    x.sleep = lambda _s: None
    r2 = c.post(f"/api/data/extract/jobs/{r['id']}/retry").json()["data"]
    assert r2["progress"]["total"] == sum(1 for s_ in st if s_ != "ok")
    for _ in range(200):
        j2 = c.get(f"/api/data/extract/jobs/{r2['id']}").json()["data"]
        if j2["state"] != "running":
            break
        time.sleep(0.05)
    assert all(i["status"] == "ok" for i in j2["items"])
    # 호출 상한
    b = AL.Budget({"fred": 1}, {"fred": 0.0})
    b.spend("fred")
    with pytest.raises(AL.CallLimit):
        b.spend("fred")
    b2 = AL.Budget({"fred": 5}, {"fred": 0.0})
    b2.stop.set()
    with pytest.raises(AL.Stopped):
        b2.spend("fred")


def test_one_run_at_a_time(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    gate = threading.Event()
    app.state.extract.sleep = lambda _s: gate.wait(2)
    r = c.post("/api/data/extract/run", json={"keys": ["RATE.US.UST10Y|fred|DGS10", "RATE.US.UST2Y|fred|DGS2"], "period": "5d"})
    assert r.status_code == 200
    r2 = c.post("/api/data/extract/run", json={"keys": ["RATE.US.EFFR|fred|DFF"], "period": "5d"})
    assert r2.status_code == 429
    gate.set()


# ====================================================================== 허용 목록(조회 전용)
def test_allowlist_blocks_arbitrary_and_trading_urls():
    w = World()
    g = AL.GuardedTransport(FakeTransport(w))
    for url in ("https://evil.example.com/x", "http://api.stlouisfed.org/fred/series/observations",
                "https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/trading/order-cash",
                "https://openapivts.koreainvestment.com:29443/uapi/domestic-stock/v1/trading/inquire-balance",
                "https://api.kiwoom.com/api/dostk/acnt", "https://api.stlouisfed.org/fred/category"):
        with pytest.raises(AL.NotAllowed):
            g.request("GET", url, {}, None, 5)
    assert w.calls == []
    with pytest.raises(AL.NotAllowed):
        g.request("GET", "https://openapi.koreainvestment.com:9443/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", {"tr_id": "TTTC0802U"}, None, 5)
    for kind, bad in (("fred", "DGS10&api_key=x"), ("ecos_table", "../x"), ("kis", "A B"), ("ecos_item", "1;2")):
        with pytest.raises(AL.NotAllowed):
            AL.check_code(kind, bad)
    tbl = AL.table()
    assert all("order" not in r["path"].lower() for r in tbl) and {r["provider"] for r in tbl} >= {"kis", "ecos", "datago", "fred"}
    assert not any(r["provider"] == "toss" for r in tbl)                    # 웹은 토스를 부르지 않음


# ====================================================================== 품질 검사(단위)
def test_quality_calendar_units_negative_and_weekend_not_assumed():
    rows = [{"date": "2026-12-14", "value": 1.0}, {"date": "2026-12-16", "value": 1.1}, {"date": "2026-12-16", "value": 1.2},
            {"date": "2026-12-18", "value": None}]
    r = Q.check(rows, frequency="D", kind="index", unit_expected="포인트", unit_source=None, negative_allowed=False,
                req_from="2026-12-14", req_to="2026-12-18", calendar=["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-18"],
                calendar_label="시험 달력", raw_order="asc", today=date(2026, 12, 21))
    ids = {c["id"]: c for c in r["checks"]}
    assert ids["duplicate"]["state"] == Q.FAIL and "2026-12-16" in r["duplicates"]
    assert r["gaps"] == ["2026-12-15"]                                    # 달력의 거래일만 누락으로(12-17 은 달력상 휴장)
    r2 = Q.check([{"date": "2026-12-14", "value": 1.0}, {"date": "2026-12-16", "value": 1.0}], frequency="D", kind="index", unit_expected="포인트",
                 unit_source=None, negative_allowed=False, req_from="2026-12-14", req_to="2026-12-16", calendar=None, calendar_label="달력 미확인",
                 raw_order="asc", today=date(2026, 12, 21))
    cg = next(c for c in r2["checks"] if c["id"] == "calendar_gap")
    assert cg["state"] == Q.UNK                                            # 주말만으로 거래일을 추정하지 않음
    neg = [{"date": "2020-04-20", "value": -37.63}]
    a = Q.check(neg, frequency="D", kind="price", unit_expected="USD/배럴", unit_source=None, negative_allowed=True, req_from="2020-04-20",
                req_to="2020-04-20", calendar=None, calendar_label="", raw_order="asc", today=date(2026, 12, 21))
    assert next(c for c in a["checks"] if c["id"] == "negative")["state"] != Q.FAIL     # WTI 음수 허용
    b = Q.check(neg, frequency="D", kind="index", unit_expected="포인트", unit_source=None, negative_allowed=False, req_from="2020-04-20",
                req_to="2020-04-20", calendar=None, calendar_label="", raw_order="asc", today=date(2026, 12, 21))
    assert next(c for c in b["checks"] if c["id"] == "negative")["state"] == Q.FAIL
    bp = Q.check([{"date": "2026-12-18", "value": 425.0}], frequency="D", kind="rate", unit_expected="%", unit_source=None, negative_allowed=False,
                 req_from="2026-12-18", req_to="2026-12-18", calendar=None, calendar_label="", raw_order="asc", today=date(2026, 12, 21))
    assert next(c for c in bp["checks"] if c["id"] == "unit_hint")["state"] == Q.WARN    # % 와 bp(또는 가격) 혼동 후보


def test_compare_pair_rules():
    a = {"provider_id": "kis", "basis": {"kind": "fx", "unit": "원", "instrument": "USD/KRW", "price_basis": "x"},
         "rows": [{"date": "2026-12-18", "value": 1450.0}]}
    b = {"provider_id": "ecos", "basis": {"kind": "fx", "unit": "원", "instrument": "USD/KRW", "price_basis": "y"},
         "rows": [{"date": "2026-12-18", "value": 1451.0}]}
    assert CMP.pair("FX.USDKRW", a, b)["verdict"] == "기준 다름"            # 가격 기준이 다르면 오류로 판정 안 함
    b["basis"]["price_basis"] = "x"
    assert CMP.pair("FX.USDKRW", a, b)["verdict"].startswith("일치")
    b["rows"] = [{"date": "2026-12-18", "value": 1500.0}]
    assert CMP.pair("FX.USDKRW", a, b)["verdict"] == "정합성 오류 후보"
    b["rows"] = [{"date": "2026-12-17", "value": 1450.0}]
    assert CMP.pair("FX.USDKRW", a, b)["verdict"] == "비교 불가"


# ====================================================================== 저장 자료(야후·토스)·NAS 실패 구분
def test_yahoo_stored_and_missing_file_not_created(live):
    s, db, tmp = live
    _, c, w = make(s, db)
    j = run(c, {"keys": ["CMD.WTI|yahoo|CL=F"], "mode": "stored", "period": "20d"})
    assert item(j, "CMD.WTI|yahoo|CL=F")["status"] == "stored_empty" and not (tmp / "yahoo.db").exists()
    from stockapp.yahoo import YahooStore

    y = YahooStore(str(tmp / "yahoo.db"))
    today = date.today()
    y.save("CL=F", [{"date": (today - timedelta(days=i)).isoformat(), "open": 1, "high": 2, "low": -40, "close": -37.6 if i == 3 else 70.0 + i, "volume": 5}
                    for i in range(1, 10)], {"currency": "USD"}, "1y", int(time.time()))
    j = run(c, {"keys": ["CMD.WTI|yahoo|CL=F"], "mode": "stored", "period": "20d"})
    it = item(j, "CMD.WTI|yahoo|CL=F")
    assert it["status"] == "stored_ok" and it["n"] == 9 and w.calls == []
    assert next(x for x in it["quality"]["checks"] if x["id"] == "negative")["state"] != Q.FAIL
    assert any("외부 공개" in n for n in it["notes"])


def test_toss_nas_failure_is_separate_from_api_failure(live):
    s, db, _ = live
    app, c, _ = make(s, db, extra={"NAS_STOCK_DB_HOST": "127.0.0.1", "NAS_STOCK_DB_PORT": "1", "NAS_STOCK_DB_USER": "u",
                                   "NAS_STOCK_DB_PASSWORD": "nas-pw-FAKE-05", "NAS_STOCK_DB_NAME": "nuni_stock"})
    j = run(c, {"keys": ["IDX.KR.KOSPI|toss|KOSPI"], "mode": "stored", "period": "20d", "use_nas": True}, wait=40)
    it = item(j, "IDX.KR.KOSPI|toss|KOSPI")
    assert it["status"] in ("nas_failed", "stored_empty")
    if it["status"] == "nas_failed":
        assert it["error_type"] != "auth"
    assert "nas-pw-FAKE-05" not in json.dumps(j, ensure_ascii=False)


# ====================================================================== 보고서·진단 일관성
def test_report_download_md_json_without_secrets(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    j = run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10", "CMD.WTI|kis|-"], "period": "5d"})
    r = c.get("/api/data/extract/report", params={"format": "md", "job": j["id"]})
    assert r.status_code == 200 and "stock-extraction-check-" in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.md"')
    no_secret(r.text)
    assert str(s.data_dir) not in r.text and "DATABASE" not in r.text
    rj = c.get("/api/data/extract/report", params={"format": "json", "job": j["id"]})
    assert rj.status_code == 200
    d = json.loads(rj.text)
    no_secret(rj.text)
    assert "4.0" not in json.dumps(d.get("job") or {})                     # 시세 값 없음


def test_provider_dims_consistent_across_screens(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"})
    ov = c.get("/api/data/providers").json()["data"]
    fred = next(p for p in ov["providers"] if p["id"] == "fred")
    assert fred["dims"]["reception"]["state"] == "실제 수신 확인"
    assert fred["dims"]["conn_test"]["state"] in ("미확인", "최근 연결 성공", "최근 연결 실패")   # 연결 확인과 실제 수신은 따로
    yh = next(p for p in ov["providers"] if p["id"] == "yahoo")
    assert yh["dims"]["reception"]["state"] == "해당 없음"
    cat = c.get("/api/data/extract/catalog").json()["data"]
    assert next(p for p in cat["providers"] if p["id"] == "fred")["dims"]["reception"] == fred["dims"]["reception"]
    sd = c.get("/api/data/system").json()["data"]
    assert sd["providers"]["rows"]


# ====================================================================== NAS 1MiB 전송 제한·검증 결과 보내기
def test_packet_aware_batches_and_too_large_row():
    rows = [("x" * 1000, i) for i in range(3000)]
    g = mdnas.batches(rows, max_rows=500, max_bytes=200_000)
    assert sum(len(x) for x in g) == 3000 and all(sum(mdnas.row_bytes(r) for r in x) <= 200_000 for x in g)
    assert all(len(x) <= 500 for x in g) and len(g) > 6
    with pytest.raises(mdnas.PacketTooLarge):
        mdnas.batches([("y" * 300_000,)], max_rows=10, max_bytes=200_000)
    con = sqlite3.connect(":memory:")
    nas = NasStore(con, "sqlite")
    nas.execute("CREATE TABLE t (a TEXT, b INTEGER)")
    n = mdnas.executemany(nas, "INSERT INTO t (a, b) VALUES (%s, %s)", rows, max_packet=1024 * 1024)
    assert n == 3000 and nas.query("SELECT COUNT(*) FROM t")[0][0] == 3000
    with pytest.raises(mdnas.PacketTooLarge):
        mdnas.executemany(nas, "INSERT INTO t (a, b) VALUES (%s, %s)", [("z" * (2 * 1024 * 1024), 1)])


def test_push_extract_checks_to_mock_nas_and_seed_keeps_verified(live):
    s, db, _ = live
    _, c, _ = make(s, db)
    run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10", "CMD.WTI|kis|-"], "period": "5d"})
    con = sqlite3.connect(":memory:", check_same_thread=False)
    nas = NasStore(con, "sqlite")
    nas.migrate()
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False)
    rows = XS.pending_nas(db)
    assert len(rows) == 2 and all("rows" not in r for r in rows)
    r = mdnas.push_extract_checks(nas, rows)
    assert r["collection_rows"] == 2
    vs = nas.query("SELECT verify_status FROM md_series_source WHERE series_id='RATE.US.UST10Y' AND provider_id='fred'")[0][0]
    assert vs.startswith(mdnas.VERIFIED_PREFIX + "실제수신") and len(vs) <= 32
    assert nas.query("SELECT COUNT(*) FROM md_collection WHERE job_kind='extract_check'")[0][0] == 2
    mdnas.push_extract_checks(nas, rows)                                     # 다시 보내도 중복 없음
    assert nas.query("SELECT COUNT(*) FROM md_collection WHERE job_kind='extract_check'")[0][0] == 2
    mdnas.seed(nas, dry_run=False)                                           # seed 가 검증 결과를 덮어쓰지 않음
    assert nas.query("SELECT verify_status FROM md_series_source WHERE series_id='RATE.US.UST10Y' AND provider_id='fred'")[0][0] == vs
    XS.mark_nas(db, [x["id"] for x in rows], ok=True)
    assert XS.pending_nas(db) == [] and XS.local_status(db)["by_nas_state"] == {"전송 완료": 2}


def test_cli_extract_status_push_dry_run_and_diag(tmp_path, capsys, monkeypatch):
    from stockapp import cli

    monkeypatch.setenv("STOCKAPP_MODE", "synthetic")
    for k in ("NAS_STOCK_DB_HOST", "NAS_STOCK_DB_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["extract", "status", "--data-dir", str(tmp_path)]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["table"] is True and st["by_nas_state"] == {}
    assert cli.main(["extract", "push-nas", "--data-dir", str(tmp_path)]) == 0          # --yes 없으면 보내지 않음
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    out = tmp_path / "diag.md"
    assert cli.main(["diag", "--data-dir", str(tmp_path), "--out", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "CLI 진단" in md and "웹 서버 가동 시간" in md


# ====================================================================== 시스템 진단 보완(16절)
def test_sysdiag_min_max_separate_and_unknown_text(tmp_path):
    p = tmp_path / "toss.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE toss_bars_1m (date TEXT, symbol TEXT, t INTEGER, c REAL, PRIMARY KEY (date, symbol, t)) WITHOUT ROWID")
    con.executemany("INSERT INTO toss_bars_1m VALUES (?,?,?,?)", [(f"2026-12-{d:02d}", f"{s:06d}", t, 1.0) for d in (1, 18) for s in range(50) for t in range(3)])
    con.commit()
    con.close()
    info = sysdiag.inspect_sqlite(str(p), "toss", "토스", (("toss_bars_1m", "date", "토스 분봉"),), (), deep=False)
    rg = info["date_ranges"][0]
    assert rg["first"] == "2026-12-01" and rg["last"] == "2026-12-18" and rg["state"] == sysdiag.OK
    assert sysdiag._range_txt({"what": "토스", "first": None, "last": "2026-12-18", "state": sysdiag.UNKNOWN, "note": "처음 날짜를 시간 한도"}).startswith("토스 확인 불가~2026-12-18")
    assert "—~—" not in sysdiag._range_txt({"what": "토스", "state": sysdiag.UNKNOWN, "note": "시간 한도"})


def test_sysdiag_nas_saved_state_and_process_role():
    r = sysdiag.nas_readiness(True, None, None, saved=None)
    assert r["state"] == "확인 전" and r["state_note"]
    saved = {"last": {"ok": False, "checked_at": 1766300000, "error_kind": "timeout", "error_kind_ko": "응답 시간 초과"},
             "last_ok": {"ok": True, "checked_at": 1766200000, "version": "5.6.30", "schema_version": 1}}
    r = sysdiag.nas_readiness(True, None, None, saved=saved)
    assert r["state"] == sysdiag.FAIL and r["last_check"]["error_type"] == "응답 시간 초과" and r["last_check"]["schema_version"] == 1
    assert "DB 저장" in r["last_check"]["source"]
    r = sysdiag.nas_readiness(True, {"ok": True, "checked_kst": "x", "version": "5.6.30"}, None, saved=saved)
    assert r["state"] == sysdiag.OK and "이번 웹 프로세스" in r["last_check"]["source"]
    p = sysdiag.process_info("cli", 1000, 1003)
    assert p["process_role"] == "cli" and "웹 서버 가동 시간이 아님" in p["uptime_basis"]
    w = sysdiag.process_info("web", 1000, 5000)
    assert w["process_role"] == "web" and w["uptime_s"] == 4000


def test_sysdiag_report_uses_saved_nas_and_cli_role(live):
    s, db, _ = live
    app, c, _ = make(s, db, extra={"NAS_STOCK_DB_HOST": "10.99.88.55", "NAS_STOCK_DB_USER": "u", "NAS_STOCK_DB_PASSWORD": "nas-pw-FAKE-05b",
                                   "NAS_STOCK_DB_NAME": "nuni_stock"})
    d = c.get("/api/data/system").json()["data"]
    assert d["nas"]["state"] == "확인 전" and d["app"]["process_role"] == "web"
    app.state.md_svc.local.save({"checked_at": int(time.time()), "ok": True, "version": "5.6.30", "schema_version": 1}) if hasattr(app.state, "md_svc") else None
    md = sysdiag.export_markdown(sysdiag.export_json(app.state.sysdiag.report(viewer_reason="cli")))
    assert "nas-pw-FAKE-05b" not in md and "10.99.88.55" not in md
    assert "웹 서버 가동 시간" in md


# ====================================================================== 시험용 MySQL 5.6(STOCKAPP_TEST_MYSQL56 있을 때) — 같은 논리를 실제 5.6 에서
from test_stock04_md import applied, env  # noqa: E402,F401


def test_md_push_and_packet_batches_on_nas_dialects(env, live):  # noqa: F811
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False)
    s, db, _ = live
    _, c, _ = make(s, db)
    run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10", "IDX.US.VIX|kis|VIX"], "period": "5d"})
    rows = XS.pending_nas(db)
    r = mdnas.push_extract_checks(nas, rows)
    assert r["collection_rows"] == 2 and r["series_sources"] == 2
    mdnas.push_extract_checks(nas, rows)
    assert nas.query("SELECT COUNT(*) FROM md_collection WHERE job_kind='extract_check'")[0][0] == 2
    assert nas.query("SELECT verify_status FROM md_series_source WHERE series_id='IDX.US.VIX' AND provider_id='kis'")[0][0].startswith("검증:실제수신")
    # 1MiB 기준 묶음: 약 3MB 를 여러 문장으로 나눠 보냄
    nas.execute("CREATE TABLE IF NOT EXISTS md_t_pkt (a VARCHAR(1100), b INT)" + (" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if nas.dialect == "mysql" else ""))
    big = [("가" * 330 + "x" * 10, i) for i in range(3000)]
    n = mdnas.executemany(nas, "INSERT INTO md_t_pkt (a, b) VALUES (%s, %s)", big, max_packet=1024 * 1024)
    nas.commit()
    assert n == 3000 and nas.query("SELECT COUNT(*) FROM md_t_pkt")[0][0] == 3000
    nas.execute("DROP TABLE md_t_pkt")
