"""STOCK-03 데이터 공급처·인증정보 통합 관리: 7개 공급처 상태 계산·인증정보 변경·연결 확인·권한·비밀값 비노출·이용조건.

모든 시험은 가짜 인증정보와 합성 응답(FakeTransport)만 쓴다. 실제 외부 공급처 연결은 운영 환경 확인 항목이다.
"""

from __future__ import annotations

import json
import logging
import urllib.parse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockp0.http import FakeTransport, HttpResponse, TransportTimeout
from stockapp import admin, auth, fred, provider_hub, provider_keys, provider_registry
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings

SKEY = Fernet.generate_key().decode()
ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"   # 가짜 회원 ID
MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa"
FRED_KEY = "abcdef0123456789abcdef0123456789"   # 가짜 32자
FRED_KEY2 = "0123456789abcdef0123456789abcdef"
ECOS_ENV = "ENVECOSKEY0003"
KIS_ENV_KEY, KIS_ENV_SEC = "ENV-KIS-APPKEY-0003", "ENV-KIS-SECRET-0003"
SECRETS = [FRED_KEY, FRED_KEY2, ECOS_ENV, KIS_ENV_KEY, KIS_ENV_SEC, SKEY, "tid-fake-03", "tsec-fake-03"]
IDS = ["toss", "kis", "kiwoom", "ecos", "datago", "fred", "yahoo"]


def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{ADMIN},{MEMBER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db, tmp_path
    db.close()


class FredFake:
    def __init__(self):
        self.mode = "ok"
        self.calls: list[str] = []

    def __call__(self, method, url, headers, body):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        assert u.netloc == "api.stlouisfed.org" and u.path == "/fred/series/observations" and method == "GET"
        self.calls.append(q["series_id"])
        m = self.mode
        if m == "timeout":
            raise TransportTimeout("timed out")
        if m == "badkey":
            return HttpResponse(400, {}, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered. "
                                                                               f"Read https://api.stlouisfed.org/x?api_key={q['api_key']}"})
        if m == "limit":
            return HttpResponse(429, {}, {"error_code": 429, "error_message": "Too Many Requests.  Exceeded Rate Limit"})
        if m == "shape":
            return HttpResponse(200, {}, {"seriess": []})
        if m == "missing":
            return HttpResponse(200, {}, {"observations": [{"date": "2026-12-18", "value": "."}, {"date": "2026-12-17", "value": "."}]})
        if m == "mixed":
            return HttpResponse(200, {}, {"observations": [{"date": "2026-12-18", "value": "."}, {"date": "2026-12-17", "value": "4.15"}]})
        return HttpResponse(200, {}, {"observations": [{"date": "2026-12-18", "value": "4.20"}, {"date": "2026-12-17", "value": "4.18"}]})


class MacroFake:
    """ECOS·공공데이터포털 가짜 응답(HTTP 200 안의 오류 포함)."""

    def __init__(self):
        self.ecos = "ok"
        self.datago = "ok"
        self.calls = 0

    def __call__(self, method, url, headers, body):
        self.calls += 1
        if "ecos.bok.or.kr" in url:
            if self.ecos == "badkey":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
            return HttpResponse(200, {}, {"StatisticSearch": {"row": [{"TIME": "20261218", "DATA_VALUE": "1450.1"}]}})
        if "apis.data.go.kr" in url:
            if self.datago == "denied":
                return HttpResponse(200, {}, "<OpenAPI_ServiceResponse><returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg>"
                                             "<returnReasonCode>20</returnReasonCode></OpenAPI_ServiceResponse>")
            return HttpResponse(200, {}, {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [{"basDt": "20261218", "idxNm": "코스피"}]},
                                                                                                "totalCount": 1}}})
        raise AssertionError(f"예상 밖 호출 {urllib.parse.urlparse(url).netloc}")


def make(s, db, *, auth_env=None, admins=ADMIN, extra=None):
    env = {provider_keys.KEY_ENV: SKEY, **(extra or {})}
    if admins:
        env[admin.ADMIN_ENV] = admins
    app = create_app(s, db=db, wall=lambda: 1_000_000.0, auth_env=nuni_env() if auth_env is None else auth_env, provider_env=env)
    ff, mf = FredFake(), MacroFake()
    app.state.hub.tr = FakeTransport(ff)
    app.state.macro.tr = FakeTransport(mf)
    return TestClient(app, raise_server_exceptions=False), app, ff, mf


def login(c, sub=ADMIN, ae=None):
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(sub, "회원", auth.config(ae or nuni_env())))
    return c


def rows(c):
    r = c.get("/api/data/providers")
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()["data"]["providers"]}, r.json()["data"]


def chk(c, app, pid, service=None):
    app.state.macro._last_check.clear()
    app.state.hub._last.clear()
    r = c.post(f"/api/data/providers/{pid}/check", json={"service": service} if service else {})
    assert r.status_code == 200, r.text
    return r.json()["data"]["result"]


def no_secrets(text: str):
    for v in SECRETS:
        assert v not in text, f"비밀값 노출: {v[:5]}…"


@pytest.fixture()
def no_net(monkeypatch):
    calls = []
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("외부 호출")))
    return calls


# ---------------------------------------------------------------- 공급처 목록·레지스트리
def test_registry_single_source_and_seven_providers(live, no_net):
    s, db, _ = live
    assert [p.id for p in provider_registry.PROVIDERS] == IDS
    # 키가 필요한 공급처는 모두 기존 인증정보 저장소에 있고, 기존 공급처(kis·kiwoom·ecos·datago)는 그대로
    assert {p.id for p in provider_registry.PROVIDERS if p.cred_mode == "keys"} == set(provider_keys.PROVIDERS)
    assert provider_keys.PROVIDERS["fred"].secrets[0].env == "FRED_API_KEY"
    c, *_ = make(s, db)
    by, d = rows(login(c))
    assert list(by) == IDS and d["summary"]["total"] == 7
    assert not no_net


def test_states_registered_is_not_success_and_partial_and_keyless(live, no_net):
    s, db, _ = live
    c, app, *_ = make(s, db, extra={"BOK_ECOS_API_KEY": ECOS_ENV, "KIS_APP_KEY": KIS_ENV_KEY, "TOSS_CLIENT_ID": "tid-fake-03", "TOSS_CLIENT_SECRET": "tsec-fake-03"})
    by, d = rows(login(c))
    assert by["ecos"]["cred_state"] == "환경변수 사용" and by["ecos"]["verdict"] == "unknown" and by["ecos"]["auth"] == "미확인"   # 등록 ≠ 성공
    assert by["kis"]["cred_state"] == "일부 설정" and "App Secret" in by["kis"]["cred_detail"] and by["kis"]["needs_setup"]
    assert by["fred"]["cred_state"] == "미등록" and by["fred"]["error_type"] == "인증정보 누락"
    assert by["toss"]["cred_state"] == "워커 관리" and by["toss"]["registered"] is True
    assert by["yahoo"]["cred_state"] == "인증키 불필요" and by["yahoo"]["auth"] == "해당 없음" and by["yahoo"]["verdict"] == "unknown"
    sm = d["summary"]
    # 야후는 등록·미등록 어느 쪽에도 세지 않음
    assert sm["keyless"] == 1 and sm["registered"] == 2 and sm["needs_setup"] == 4 and sm["recent_ok"] == 0 and sm["unknown"] == 7
    assert sm["registered"] + sm["needs_setup"] + sm["keyless"] == 7
    # 대시보드도 같은 계산 결과
    ov = {p["id"]: p for p in c.get("/api/data/overview").json()["data"]["providers"]}
    assert len(ov) == 7 and all(ov[k]["verdict"] == by[k]["verdict"] and ov[k]["cred_state"] == by[k]["cred_state"] for k in IDS)
    assert ov["yahoo"]["credential"] == "키 필요 없음" and ov["fred"]["connection"] == "미설정"
    assert not no_net


def test_fred_register_check_change_delete_env_fallback(live):
    s, db, _ = live
    c, app, ff, _ = make(s, db, extra={"FRED_API_KEY": FRED_KEY2})
    login(c)
    by, _ = rows(c)
    assert by["fred"]["cred_state"] == "환경변수 사용"
    # 화면 등록(기존 저장소, 암호화)
    r = c.post("/api/data/providers/fred/credentials", json={"values": {"api_key": FRED_KEY}})
    assert r.status_code == 200 and r.json()["data"]["saved"]["changed"] == ["api_key"]
    no_secrets(r.text)
    assert FRED_KEY not in json.dumps(db.query("SELECT * FROM provider_credentials"))
    by, _ = rows(c)
    assert by["fred"]["cred_state"] == "등록됨" and by["fred"]["verdict"] == "unknown"
    # 연결 확인 성공 → 최근 연결 성공
    res = chk(c, app, "fred")
    assert res["outcome"] == "ok" and res["auth_state"] == "인증 성공" and res["data_state"] == "수신 성공" and ff.calls == ["DGS10"]
    assert res["detail"]["base_date"] == "2026-12-18" and res["duration_ms"] >= 0 and res["requested_at"]
    by, d = rows(c)
    assert by["fred"]["verdict"] == "ok" and d["summary"]["recent_ok"] == 1
    det = c.get("/api/data/providers/fred").json()["data"]
    ds = {x["id"]: x for x in det["datasets"]}
    assert ds["DGS10"]["status"] == "실제 수신 확인" and ds["DGS2"]["status"] == "공식 문서 확인" and ds["DFF"]["status"] == "제공 여부 확인 필요"
    assert det["history"][0]["outcome"] == "ok" and det["history"][0]["stale"] is False
    # 빈 입력은 삭제가 아님
    assert c.post("/api/data/providers/fred/credentials", json={"values": {"api_key": ""}}).status_code == 400
    assert rows(c)[0]["fred"]["cred_state"] == "등록됨"
    # 인증정보 변경 → 이전 성공은 현재 결과가 아님
    c.post("/api/data/providers/fred/credentials", json={"values": {"api_key": FRED_KEY2}})
    by, d = rows(c)
    assert by["fred"]["verdict"] == "unknown" and by["fred"]["stale"] and "다시 확인" in by["fred"]["note"] and d["summary"]["recent_ok"] == 0
    assert c.get("/api/data/providers/fred").json()["data"]["history"][0]["stale"] is True
    # 삭제: 확인 절차 필요, 삭제 뒤 환경변수로 대체(안내 문구)
    assert c.delete("/api/data/providers/fred/credentials").status_code == 400
    r = c.delete("/api/data/providers/fred/credentials?confirm=fred")
    assert r.status_code == 200 and r.json()["data"]["credentials"]["source"] == "env"
    assert "환경변수" in r.json()["data"]["credentials"]["delete_effect"]
    assert rows(c)[0]["fred"]["cred_state"] == "환경변수 사용"


def test_server_switch_invalidates_previous_result(live):
    s, db, _ = live
    c, app, _, _ = make(s, db)
    login(c)
    ks = app.state.hub.keys
    ks.save("ecos", {"api_key": "SCRECOSKEY0003"})
    ks.save("kis", {"app_key": "SCR-KIS-APPKEY-0003", "app_secret": "SCR-KIS-SECRET-0003", "server": "real"})
    import time as _t
    ks.record_check("kis", {"checked_at": int(_t.time()) - 60, "outcome": "ok", "outcome_label": "성공", "auth": "성공(새 토큰 발급)", "data": "수신 성공 3건"})
    assert rows(c)[0]["kis"]["verdict"] == "ok" and rows(c)[0]["kis"]["server_label"] == "실전"
    c.post("/api/data/providers/kis/credentials", json={"values": {"server": "mock"}})
    k = rows(c)[0]["kis"]
    assert k["verdict"] == "unknown" and k["stale"] and k["server_label"] == "모의"


def test_check_classification_http200_errors_timeout_limit_missing_shape(live):
    s, db, _ = live
    c, app, ff, mf = make(s, db, extra={"FRED_API_KEY": FRED_KEY, "BOK_ECOS_API_KEY": ECOS_ENV, "DATA_GO_KR_SERVICE_KEY": "Ab+cd/EF=gh0003"})
    login(c)
    ff.mode = "badkey"
    r = chk(c, app, "fred")
    assert r["outcome"] == "auth_failed" and r["error_type"] == "잘못된 인증정보" and r["auth_state"] == "인증 실패"
    assert FRED_KEY not in json.dumps(r) and "api_key=***" in r["message"]
    ff.mode = "limit"
    r = chk(c, app, "fred")
    assert r["outcome"] == "rate_limited" and r["error_type"] == "호출 한도 초과"
    ff.mode = "timeout"
    r = chk(c, app, "fred")
    assert r["outcome"] == "network" and r["error_type"] == "응답 시간 초과"
    ff.mode = "shape"
    r = chk(c, app, "fred")
    assert r["outcome"] == "provider_error" and r["error_type"] == "응답 형식 변경" and r["data_state"] == "수신 실패"
    ff.mode, ff.calls = "missing", []
    r = chk(c, app, "fred")   # 모두 결측 → 0 으로 바꾸지 않고 '자료 없음'
    assert r["outcome"] == "no_data" and r["data_state"] == "수신 데이터 없음" and r["auth_state"] == "인증 성공" and ff.calls == ["DGS10", "DGS2", "DFF"]
    assert all(t["numeric"] == 0 and t["missing"] == 2 for t in r["detail"]["tried"])
    assert rows(c)[0]["fred"]["verdict"] == "unknown"       # 인증 성공·자료 없음은 성공도 실패도 아님
    ff.mode = "mixed"
    r = chk(c, app, "fred")
    assert r["outcome"] == "ok" and r["detail"]["missing"] == 1 and "4.15" in r["message"] and "결측 1건" in r["data"]
    assert fred.parse_value(".") is None and fred.parse_value("") is None and fred.parse_value("0") == 0.0 and fred.parse_value("NaN") is None
    # HTTP 200 안의 오류: ECOS INFO-100, 공공데이터포털 SERVICE_ACCESS_DENIED
    mf.ecos = "badkey"
    r = chk(c, app, "ecos")
    assert r["outcome"] == "auth_failed" and r["error_type"] == "잘못된 인증정보"
    mf.datago = "denied"
    r = chk(c, app, "datago")
    assert r["outcome"] == "permission" and r["error_type"] == "서비스 활용 미신청"
    no_secrets(json.dumps(db.query("SELECT * FROM provider_check_log")))


def test_datago_services_are_separate(live):
    s, db, _ = live
    c, app, _, mf = make(s, db, extra={"DATA_GO_KR_SERVICE_KEY": "Ab+cd/EF=gh0003"})
    login(c)
    r = chk(c, app, "datago")
    assert r["outcome"] == "ok" and r["service"] == ""
    n = mf.calls
    r = chk(c, app, "datago", "stock")
    assert r["outcome"] == "unsupported" and r["data_state"] == "구현 확인 필요" and mf.calls == n     # 미구현 서비스는 호출하지 않음
    sv = {x["id"]: x for x in rows(c)[0]["datago"]["services"]}
    assert sv["index"]["data"] == "수신 성공" and sv["index"]["application"].startswith("승인 확인")
    assert sv["stock"]["data"] == "구현 확인 필요" and sv["stock"]["application"] == "미확인"     # 한 서비스 성공 ≠ 전체 성공
    assert sv["product"]["data"] == "구현 확인 필요"
    assert c.post("/api/data/providers/datago/check", json={"service": "nope"}).status_code == 400


def test_worker_managed_kiwoom_and_toss_no_token_issue(live, tmp_path):
    s, db, root = live
    c, app, ff, mf = make(s, db, extra={"KIWOOM_APP_KEY": "ENV-KW-APPKEY-0003", "KIWOOM_SECRET_KEY": "ENV-KW-SECRET-0003"})
    login(c)
    app.state.hub.tr = FakeTransport(lambda *a: (_ for _ in ()).throw(AssertionError("웹이 외부 호출")))
    app.state.macro.tr = app.state.hub.tr
    # 워커 기록 없음 → 워커 연결 필요(미확인)
    r = chk(c, app, "kiwoom")
    assert r["outcome"] == "worker_unknown" and r["error_type"] == "워커 연결 필요"
    r = chk(c, app, "toss")
    assert r["outcome"] == "worker_unknown"
    assert rows(c)[0]["toss"]["verdict"] == "unknown"
    # 수집기 정상 기록
    import time as _t
    HotStore(db).set_status(state="collecting", heartbeat_s=5, ws="connected", last_event_ts=int(_t.time()) - 30,
                            cred=app.state.hub.keys.revisions())
    r = chk(c, app, "kiwoom")
    assert r["outcome"] == "worker_ok" and r["auth_state"] == "인증 성공" and r["data_state"] == "수신 성공" and r["detail"]["cred_matches"]
    # 워커 연결 실패(하트비트 오래됨)
    from stockapp.live import store as _store
    db.execute("UPDATE meta SET v=? WHERE k=?", (json.dumps({"state": "collecting", "heartbeat_s": 5, "updated_at": int(_t.time()) - 3600}), _store.STATUS_KEY))
    r = chk(c, app, "kiwoom")
    assert r["outcome"] == "worker_down" and r["error_type"] == "워커 연결 실패"
    # 토스 워커 기록(toss.db)
    ts = TossStore(str(root / "toss.db"))
    now = int(_t.time())
    ts.set_meta("toss_status", json.dumps({"state": "waiting", "updated_at": now - 60, "client": {"token_issued": 1},
                                           "last_fill": {"at": now - 300, "bars": 1200}, "recent_errors": []}))
    r = chk(c, app, "toss")
    assert r["outcome"] == "worker_ok" and r["auth_state"] == "인증 성공" and r["data_state"] == "수신 성공"
    ts.set_meta("toss_status", json.dumps({"state": "waiting", "updated_at": now - 60, "client": {"token_issued": 0},
                                           "recent_errors": ["12-20 09:00:01 TOSS_AUTH_REJECTED status=401"]}))
    r = chk(c, app, "toss")
    assert r["outcome"] == "auth_failed" and r["error_type"] == "잘못된 인증정보"
    ts.close()
    # 웹이 토스·키움 토큰을 발급하지 않음
    assert app.state.macro._kiwoom is None
    assert not app.state.hub.tr.calls


def test_yahoo_keyless_uses_stored_results_only(live, no_net):
    s, db, _ = live
    c, app, *_ = make(s, db)
    login(c)
    r = chk(c, app, "yahoo")
    assert r["outcome"] == "stored_none" and r["auth_state"] == "해당 없음"
    y = rows(c)[0]["yahoo"]
    assert y["verdict"] == "unknown" and y["cred_state"] == "인증키 불필요"   # 키 불필요 ≠ 연결 성공
    t = {i["item"]: i for i in c.get("/api/data/providers/yahoo").json()["data"]["terms"]["items"]}
    assert t["external_ai"]["status"] == "policy_block" and t["auto_collect"]["status"] == "conditional"
    assert not no_net


def test_duplicate_click_and_cooldown(live):
    s, db, _ = live
    c, app, ff, _ = make(s, db, extra={"FRED_API_KEY": FRED_KEY})
    login(c)
    hub = app.state.hub
    hub._locks["fred"].acquire()
    try:
        r = c.post("/api/data/providers/fred/check", json={})
        assert r.status_code == 429 and "진행 중" in r.json()["detail"] and ff.calls == []
    finally:
        hub._locks["fred"].release()
    hub._last.clear()
    assert c.post("/api/data/providers/fred/check", json={}).status_code == 200
    assert c.post("/api/data/providers/fred/check", json={}).status_code == 429 and ff.calls == ["DGS10"]


def test_terms_metadata(live):
    s, db, _ = live
    c, app, *_ = make(s, db)
    login(c)
    t = c.get("/api/data/providers/fred").json()["data"]["terms"]
    assert t["overall"] == "저장·수집 가능" and {i["item"]: i["status"] for i in t["items"]}["long_term"] == "conditional"   # 프로그램 기본 정책
    hub = app.state.hub
    assert hub.terms_allow("fred", "long_term", "VIXCLS") is False and hub.terms_allow("yahoo", "external_ai") is False
    # 근거 없이 허용으로 바꿀 수 없음
    assert c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "auto_collect", "status": "allowed"}]}).status_code == 400
    r = c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "auto_collect", "status": "allowed", "basis": "시험용 근거",
                                                                    "url": "https://example.test/terms", "checked_on": "2026-12-20"}]})
    assert r.status_code == 200 and hub.terms_allow("fred", "auto_collect") is True
    # 데이터별 예외 + 이전 값 보존(추가만)
    c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "auto_collect", "status": "forbidden", "dataset": "VIXCLS", "basis": "CBOE 저작권(시험)"}]})
    assert hub.terms_allow("fred", "auto_collect", "VIXCLS") is False and hub.terms_allow("fred", "auto_collect", "DGS10") is True
    c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "auto_collect", "status": "unknown"}]})
    assert db.scalar("SELECT COUNT(*) FROM provider_terms WHERE provider='fred' AND item='auto_collect' AND dataset=''") == 2
    assert hub.terms_allow("fred", "auto_collect") is False
    # 야후 외부 AI 전송 제한은 사용자 결정으로 유지
    r = c.put("/api/data/providers/yahoo/terms", json={"changes": [{"item": "external_ai", "status": "allowed", "basis": "x"}]})
    assert r.status_code == 400 and "D-029" in r.json()["detail"]
    assert c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "x", "status": "allowed"}]}).status_code == 400
    assert c.put("/api/data/providers/fred/terms", json={"changes": [{"item": "public", "status": "allowed", "dataset": "NOPE", "basis": "x"}]}).status_code == 400


# ---------------------------------------------------------------- 보안
ENDPOINTS = [("get", "/api/data/providers", None), ("get", "/api/data/providers/fred", None), ("get", "/api/data/providers/fred/history", None),
             ("post", "/api/data/providers/fred/credentials", {"values": {"api_key": FRED_KEY}}),
             ("delete", "/api/data/providers/fred/credentials?confirm=fred", None), ("post", "/api/data/providers/fred/check", {}),
             ("put", "/api/data/providers/fred/terms", {"changes": [{"item": "public", "status": "unknown"}]}), ("get", "/api/data/clock", None)]


def _call(c, m, path, body):
    return getattr(c, m)(path, json=body) if body is not None else getattr(c, m)(path)


def test_access_control_all_endpoints(live):
    s, db, _ = live
    c, app, ff, _ = make(s, db, extra={"FRED_API_KEY": FRED_KEY})
    expect = {"member": (403, "not_admin"), "anon": (401, "login_required")}
    login(c, MEMBER)
    for m, p, b in ENDPOINTS:
        r = _call(c, m, p, b)
        assert (r.status_code, r.json().get("code")) == expect["member"], p
    c.cookies.clear()
    for m, p, b in ENDPOINTS:
        assert _call(c, m, p, b).status_code == expect["anon"][0], p   # 로그인 미들웨어가 먼저 401
    g, *_ = make(s, db, auth_env=nuni_env(STOCKAPP_PUBLIC_READ="1"))
    for m, p, b in ENDPOINTS:
        assert _call(g, m, p, b).status_code == 403, p
    n, *_ = make(s, db, admins=None)
    login(n, ADMIN)
    for m, p, b in ENDPOINTS:
        r = _call(n, m, p, b)
        assert (r.status_code, r.json().get("code")) == (403, "admin_not_configured"), p
    # 기존 운영 경로도 같은 보호 수준
    login(c, MEMBER)
    for m, p, b in [("get", "/api/ops/providers", None), ("post", "/api/ops/providers/fred", {"values": {"api_key": FRED_KEY}}),
                    ("post", "/api/ops/providers/fred/check", None), ("delete", "/api/ops/providers/fred?confirm=fred", None)]:
        assert _call(c, m, p, b).status_code == 403, p
    assert ff.calls == [] and db.scalar("SELECT COUNT(*) FROM provider_credentials") == 0
    # 관리자는 모두 가능
    login(c, ADMIN)
    for m, p, b in ENDPOINTS:
        assert _call(c, m, p, b).status_code in (200, 400), p   # 400: 삭제 순서상 등록값 없음 등 입력 문제만


def test_no_secrets_in_responses_logs_and_no_external_on_view(live, caplog, monkeypatch):
    s, db, _ = live
    caplog.set_level(logging.DEBUG)
    c, app, ff, mf = make(s, db, extra={"BOK_ECOS_API_KEY": ECOS_ENV, "KIS_APP_KEY": KIS_ENV_KEY, "KIS_APP_SECRET": KIS_ENV_SEC,
                                         "TOSS_CLIENT_ID": "tid-fake-03", "TOSS_CLIENT_SECRET": "tsec-fake-03"})
    login(c)
    bodies = [c.post("/api/data/providers/fred/credentials", json={"values": {"api_key": FRED_KEY}}).text]
    # 화면 진입·새로고침(조회 API 여러 번)에는 외부 호출 0회
    for _ in range(2):
        for p in ["/api/data/overview", "/api/data/providers", *[f"/api/data/providers/{i}" for i in IDS], "/api/data/providers/fred/history"]:
            r = c.get(p)
            assert r.status_code == 200, p
            bodies.append(r.text)
    assert ff.calls == [] and mf.calls == 0
    ff.mode = "badkey"
    bodies.append(c.post("/api/data/providers/fred/check", json={}).text)
    bodies.append(c.get("/api/ops/providers").text)
    for b in bodies:
        no_secrets(b)
    no_secrets(caplog.text)
    for t in ("provider_state", "provider_check_log", "ops_log", "provider_terms"):
        no_secrets(json.dumps(db.query(f"SELECT * FROM {t}"), ensure_ascii=False))
    assert ADMIN not in json.dumps(db.query("SELECT * FROM provider_check_log"))


def test_no_auth_synthetic_allows_test_settings_only(tmp_path):
    (tmp_path / "syn").mkdir()
    s = Settings(data_dir=str(tmp_path / "syn"), real_provider_enabled=True) if "real_provider_enabled" in Settings.__dataclass_fields__ \
        else Settings(data_dir=str(tmp_path / "syn"))
    app = create_app(s, wall=lambda: 1_000_000.0, auth_env={}, provider_env={provider_keys.KEY_ENV: SKEY, "FRED_API_KEY": FRED_KEY})
    app.state.hub.tr = FakeTransport(lambda *a: (_ for _ in ()).throw(AssertionError("외부 호출")))
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/data/providers").status_code == 200
    assert c.post("/api/data/providers/ecos/credentials", json={"values": {"api_key": "TESTONLYKEY"}}).status_code == 200   # 시험용 설정은 가능
    r = c.post("/api/data/providers/fred/check", json={}).json()["data"]["result"]
    assert r["outcome"] == "blocked" and not app.state.hub.tr.calls                                 # 실제 공급처 호출 없음


def test_clock_and_hub_registry_extensible():
    # 새 공급처 추가는 레지스트리 한 줄: 정의가 화면 응답에 그대로 실린다
    d = provider_registry.definition("fred")
    assert d["env_vars"][0][0] == "FRED_API_KEY" and any("errors.html" in x["url"] for x in d["docs"])
    assert provider_hub._age_label(30) == "방금" and provider_hub._age_label(7200) == "2시간 전"
