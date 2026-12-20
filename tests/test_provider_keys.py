"""운영·설정 > 데이터 공급처 연결: 화면 등록 키(암호화)·환경변수 우선순위·권한·비밀값 비노출·재시작 후 유지·반영 방식·연결 확인.

외부 통신 없이 가짜 응답(FakeTransport)으로 시험한다. 실제 공급처 연결은 미검증.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockp0.clock import FakeClock
from stockp0.http import FakeTransport, HttpResponse
from stockapp import auth, macro, provider_keys
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.repo import Repo
from stockapp.settings import Settings

SKEY = Fernet.generate_key().decode()
ENV_KEYS = {"KIS_APP_KEY": "ENV-KIS-APPKEY-0001", "KIS_APP_SECRET": "ENV-KIS-SECRET-0001", "KIS_ENV": "real",
            "KIWOOM_APP_KEY": "ENV-KW-APPKEY-0001", "KIWOOM_SECRET_KEY": "ENV-KW-SECRET-0001", "KIWOOM_ENV": "real",
            "BOK_ECOS_API_KEY": "ENVECOSKEY0001"}
NEW = {"kis_key": "SCR-KIS-APPKEY-9999", "kis_secret": "SCR-KIS-SECRET-9999", "kis_secret2": "SCR-KIS-SECRET-7777",
       "ecos": "SCRECOSKEY9999", "datago": "Ab+cd/EF=ghIJ12345", "kw_key": "SCR-KW-APPKEY-9999", "kw_secret": "SCR-KW-SECRET-9999"}
ALL_SECRETS = list(ENV_KEYS.values())[:2] + [ENV_KEYS["KIWOOM_APP_KEY"], ENV_KEYS["KIWOOM_SECRET_KEY"], ENV_KEYS["BOK_ECOS_API_KEY"]] + list(NEW.values()) \
    + [urllib.parse.quote(NEW["datago"], safe=""), "TOKEN-KIS-1", "TOKEN-KIS-2", "TOKEN-KW-1"]
SUB = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"
OTHER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa"


class Fake:
    """공급처 가짜 응답. 받은 키를 기록해 어떤 키로 호출했는지 확인한다."""

    def __init__(self):
        self.kis_tokens = 0
        self.kis_appkeys: list[str] = []
        self.kis_mode = "ok"
        self.ecos_mode = "ok"
        self.datago_mode = "ok"
        self.datago_keys: list[str] = []
        self.kw_tokens = 0
        self.network_down = False

    def __call__(self, method, url, headers, body):
        if self.network_down:
            raise urllib.error.URLError("[Errno -3] Temporary failure in name resolution")
        u = urllib.parse.urlparse(url)
        if u.path == "/oauth2/tokenP":
            if self.kis_mode == "badkey":
                return HttpResponse(403, {}, {"error_code": "EGW00103", "error_description": "유효하지 않은 AppKey입니다."})
            self.kis_tokens += 1
            self.kis_appkeys.append(body["appkey"])
            return HttpResponse(200, {}, {"access_token": f"TOKEN-KIS-{self.kis_tokens}", "expires_in": 86400})
        if u.path == macro.KIS_DAILY[1]:
            self.kis_appkeys.append(headers["appkey"])
            if self.kis_mode == "ratelimit":
                return HttpResponse(500, {}, {"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수를 초과하였습니다."})
            return HttpResponse(200, {}, {"rt_cd": "0", "output1": {"hts_kor_isnm": "S&P500"},
                                          "output2": [{"stck_bsop_date": "20261218", "ovrs_nmix_prpr": "6000.1"}]})
        if u.path == "/oauth2/token":
            self.kw_tokens += 1
            return HttpResponse(200, {}, {"token": f"TOKEN-KW-{self.kw_tokens}", "expires_dt": "20991231235959"})
        if u.path == "/api/dostk/chart":
            return HttpResponse(200, {}, {"return_code": 0, "inds_dt_pole_qry": [{"dt": "20261218", "cur_prc": "515048"}]})
        if u.netloc == "ecos.bok.or.kr":
            if self.ecos_mode == "badkey":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
            if self.ecos_mode == "limit":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "ERROR-602", "MESSAGE": "과도한 OpenAPI호출로 이용이 제한되었습니다."}})
            if self.ecos_mode == "empty":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
            return HttpResponse(200, {}, {"StatisticSearch": {"row": [{"TIME": "20261218", "DATA_VALUE": "1333.7"}]}})
        if u.netloc == "apis.data.go.kr":
            q = dict(urllib.parse.parse_qsl(u.query))
            self.datago_keys.append(q["serviceKey"])
            if self.datago_mode == "denied":
                return HttpResponse(200, {}, "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
                                             "<returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg><returnReasonCode>20</returnReasonCode>"
                                             "</cmmMsgHeader></OpenAPI_ServiceResponse>")
            if self.datago_mode == "unauth":
                return HttpResponse(401, {}, "Unauthorized")
            return HttpResponse(200, {}, {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": {
                "totalCount": 1, "items": {"item": [{"basDt": "20261218", "idxNm": "코스피", "clpr": "4100.5"}]}}}})
        raise AssertionError(f"예상 밖 호출 {url}")


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db, tmp_path
    db.close()


def client(s, db, env, fake=None, auth_env=None):
    app = create_app(s, db=db, wall=lambda: 1_000_000.0, auth_env=auth_env if auth_env is not None else {}, provider_env=env)
    fake = fake or Fake()
    app.state.macro.tr = FakeTransport(fake)
    app.state.macro.clock = FakeClock()
    return TestClient(app, raise_server_exceptions=False), fake, app


def base_env(**kw):
    e = {**ENV_KEYS, provider_keys.KEY_ENV: SKEY, provider_keys.NO_AUTH_ENV: "1"}
    e.update(kw)
    return e


def prov(d, pid):
    return next(p for p in d["providers"] if p["id"] == pid)


def no_secrets(text: str):
    for v in ALL_SECRETS:
        assert v not in text, f"비밀값 노출: {v[:6]}…"


# ---------------------------------------------------------------- 1. 환경변수만
def test_env_only_works_as_before(live):
    s, db, _ = live
    e = base_env()
    e.pop(provider_keys.KEY_ENV)   # 암호화 키도 없는 기존 운영 상태
    c, fake, _ = client(s, db, e)
    d = c.get("/api/ops/providers").json()["data"]
    assert d["crypto"]["ready"] is False and provider_keys.KEY_ENV in d["crypto"]["reason"]
    assert prov(d, "kis")["source"] == "env" and prov(d, "kis")["source_label"] == "서버 환경변수 사용 중" and prov(d, "kis")["server"] == "real"
    assert prov(d, "ecos")["source"] == "env" and prov(d, "datago")["source"] == "none"
    no_secrets(json.dumps(d, ensure_ascii=False))
    # 저장은 막힘(임시 키를 만들지 않음)
    r = c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}})
    assert r.status_code == 409 and provider_keys.KEY_ENV in r.json()["detail"]
    assert db.scalar("SELECT COUNT(*) FROM provider_credentials") == 0
    # 매크로·연결 확인은 환경변수 키로 동작
    cat = c.get("/api/ops/macro/catalog").json()["data"]
    assert next(p for p in cat["providers"] if p["id"] == "kis")["source"] == "env"
    r = c.post("/api/ops/providers/kis/check").json()["data"]["result"]
    assert r["outcome"] == "ok" and r["auth"].startswith("성공") and r["data"].startswith("수신 성공")
    assert fake.kis_appkeys[0] == ENV_KEYS["KIS_APP_KEY"]
    r = c.post("/api/ops/providers/datago/check").json()["data"]["result"]
    assert r["outcome"] == "no_key" and "환경변수" in r["hint"]


# ---------------------------------------------------------------- 2~4. 등록·부분 변경·삭제
def test_register_partial_update_delete(live):
    s, db, tmp = live
    c, fake, _ = client(s, db, base_env())
    # 처음 등록은 비밀 항목을 모두 넣어야 함
    r = c.post("/api/ops/providers/kis", json={"values": {"app_key": NEW["kis_key"], "server": "mock"}})
    assert r.status_code == 400 and "App Secret" in r.json()["detail"]
    r = c.post("/api/ops/providers/kis", json={"values": {"app_key": NEW["kis_key"], "app_secret": NEW["kis_secret"], "server": "mock"}})
    assert r.status_code == 200, r.text
    no_secrets(r.text)
    k = prov(r.json()["data"], "kis")
    assert k["source"] == "screen" and k["source_label"] == "화면에서 등록됨" and k["server"] == "mock" and k["revision"] == 1
    assert all(f["screen"] and f["env_set"] for f in k["fields"])
    assert "서버 환경변수(KIS_APP_KEY, KIS_APP_SECRET) 설정으로 돌아갑니다" in k["delete_effect"]
    # DB 에는 암호문만
    raw = open(tmp / "stockapp.db", "rb").read() + (open(tmp / "stockapp.db-wal", "rb").read() if os.path.exists(tmp / "stockapp.db-wal") else b"")
    for v in (NEW["kis_key"], NEW["kis_secret"]):
        assert v.encode() not in raw
    assert {r["encrypted"] for r in db.query("SELECT field, encrypted FROM provider_credentials WHERE field!='server'")} == {1}
    # 일부만 변경: App Secret 만 새 값, App Key 는 빈 칸 → 유지
    r = c.post("/api/ops/providers/kis", json={"values": {"app_key": "", "app_secret": NEW["kis_secret2"], "server": "mock"}})
    assert r.status_code == 200 and r.json()["data"]["saved"]["changed"] == ["app_secret"]
    ks = provider_keys.ProviderKeyStore(db, base_env())
    res = ks.resolve("kis")
    assert res.values == {"KIS_APP_KEY": NEW["kis_key"], "KIS_APP_SECRET": NEW["kis_secret2"], "KIS_ENV": "mock"}
    # 바뀐 것이 없으면 거절
    assert c.post("/api/ops/providers/kis", json={"values": {"app_key": "  ", "server": "mock"}}).status_code == 400
    # 서버 선택만 변경
    r = c.post("/api/ops/providers/kis", json={"values": {"server": "real"}})
    assert r.status_code == 200 and r.json()["data"]["saved"]["changed"] == ["server"]
    assert ks.resolve("kis").values["KIS_APP_SECRET"] == NEW["kis_secret2"] and ks.resolve("kis").server == "real"
    # 잘못된 입력
    assert c.post("/api/ops/providers/kis", json={"values": {"app_key": "a b c d"}}).status_code == 400
    assert c.post("/api/ops/providers/kis", json={"values": {"server": "prod"}}).status_code == 400
    assert c.post("/api/ops/providers/kis", json={"values": {"bogus": "x"}}).status_code == 400
    assert c.post("/api/ops/providers/nope", json={"values": {}}).status_code == 404
    # 삭제: 확인 없이 거절, 확인하면 환경변수로 돌아감
    assert c.delete("/api/ops/providers/kis").status_code == 400
    r = c.delete("/api/ops/providers/kis?confirm=kis")
    assert r.status_code == 200
    k = prov(r.json()["data"], "kis")
    assert k["source"] == "env" and k["server"] == "real" and not k["has_screen"] and k["revision"] == 4
    assert ks.resolve("kis").values["KIS_APP_KEY"] == ENV_KEYS["KIS_APP_KEY"]
    assert c.delete("/api/ops/providers/kis?confirm=kis").status_code == 400     # 지울 것 없음
    # 환경변수가 없는 공급처 삭제 안내
    c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}})
    e2 = base_env()
    e2.pop("BOK_ECOS_API_KEY")
    st = provider_keys.ProviderKeyStore(db, e2).status("ecos")
    assert st["source"] == "screen" and "키 미설정" in st["delete_effect"]
    # 운영 기록에는 항목 이름만
    log = json.dumps(db.query("SELECT detail FROM ops_log"), ensure_ascii=False)
    assert "kis 저장: app_key, app_secret, server" in log
    no_secrets(log)


def test_datago_encoded_key_is_decoded(live):
    s, db, _ = live
    c, fake, _ = client(s, db, base_env())
    enc = urllib.parse.quote(NEW["datago"], safe="")
    assert "%2B" in enc
    r = c.post("/api/ops/providers/datago", json={"values": {"service_key": enc}})
    assert r.status_code == 200 and "디코딩" in " ".join(r.json()["data"]["saved"]["notes"])
    assert provider_keys.ProviderKeyStore(db, base_env()).resolve("datago").values["DATA_GO_KR_SERVICE_KEY"] == NEW["datago"]
    res = c.post("/api/ops/providers/datago/check").json()["data"]["result"]
    assert res["outcome"] == "ok" and fake.datago_keys[-1] == NEW["datago"]   # 요청 주소에서 한 번만 인코딩됨(이중 인코딩 없음)
    # 환경변수에 인코딩 키를 넣어도 같은 값으로
    e = base_env(DATA_GO_KR_SERVICE_KEY=enc)
    db.execute("DELETE FROM provider_credentials WHERE provider='datago'")
    assert provider_keys.ProviderKeyStore(db, e).environ()["DATA_GO_KR_SERVICE_KEY"] == NEW["datago"]


# ---------------------------------------------------------------- 5. 권한
def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{SUB},{OTHER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


def test_access_control(live):
    s, db, _ = live
    # 로그인 없는 서버: 허용 스위치 없으면 조회·변경·확인 모두 403
    e = base_env()
    e.pop(provider_keys.NO_AUTH_ENV)
    c, _, _ = client(s, db, e)
    r = c.get("/api/ops/providers")
    assert r.status_code == 200 and r.json()["data"]["locked"] is True and "providers" not in r.json()["data"]   # 상태 자료 없음, 잠김 안내만
    assert c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}}).status_code == 403
    assert c.post("/api/ops/providers/ecos/check").status_code == 403
    assert c.delete("/api/ops/providers/ecos?confirm=ecos").status_code == 403
    # 누니 ID 로그인 서버
    ae = nuni_env()
    c, _, _ = client(s, db, e, auth_env=ae)
    assert c.get("/api/ops/providers").status_code == 401                  # 미로그인
    assert c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}}).status_code == 401
    cfg = auth.config(ae)
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(SUB, "운영자", cfg))
    # STOCK-03: 관리자 설정(STOCKAPP_OPS_ADMIN_SUBS)이 없으면 로그인 회원이라도 막는다(데이터 관리와 같은 판정)
    r = c.get("/api/ops/providers")
    assert r.status_code == 403 and r.json()["code"] == "admin_not_configured" and "providers" not in r.json()
    assert c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}}).status_code == 403
    assert c.post("/api/ops/providers/ecos/check").status_code == 403
    c, _, _ = client(s, db, {**e, provider_keys.ADMIN_ENV: SUB}, auth_env=ae)
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(SUB, "운영자", cfg))
    assert c.get("/api/ops/providers").status_code == 200
    assert c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}}).status_code == 200
    assert db.scalar("SELECT updated_by FROM provider_state WHERE provider='ecos'") == SUB
    # 로그인 없이 보기(게스트)
    c2, _, _ = client(s, db, e, auth_env=nuni_env(STOCKAPP_PUBLIC_READ="1"))
    assert c2.get("/api/ops/providers").status_code == 403
    assert c2.post("/api/ops/providers/ecos", json={"values": {"api_key": "x" * 10}}).status_code == 403
    assert c2.post("/api/ops/providers/ecos/check").status_code == 403
    # 운영 관리자 목록이 있으면 그 회원만
    c3, _, _ = client(s, db, {**e, provider_keys.ADMIN_ENV: SUB}, auth_env=ae)
    c3.cookies.set(auth.SESSION_COOKIE, auth.new_session(OTHER, "다른 회원", cfg))
    assert c3.get("/api/ops/providers").status_code == 403
    assert c3.delete("/api/ops/providers/ecos?confirm=ecos").status_code == 403
    c3.cookies.set(auth.SESSION_COOKIE, auth.new_session(SUB, "운영자", cfg))
    assert c3.get("/api/ops/providers").status_code == 200


# ---------------------------------------------------------------- 6. 비밀값 비노출(응답·로그)
def test_secrets_not_in_responses_or_logs(live, caplog):
    s, db, _ = live
    caplog.set_level(logging.DEBUG)
    c, fake, _ = client(s, db, base_env())
    bodies = []
    bodies.append(c.post("/api/ops/providers/kis", json={"values": {"app_key": NEW["kis_key"], "app_secret": NEW["kis_secret"], "server": "real"}}).text)
    bodies.append(c.post("/api/ops/providers/ecos", json={"values": {"api_key": NEW["ecos"]}}).text)
    bodies.append(c.post("/api/ops/providers/datago", json={"values": {"service_key": NEW["datago"]}}).text)
    bodies.append(c.get("/api/ops/providers").text)
    bodies.append(c.post("/api/ops/providers/kis/check").text)
    fake.kis_mode = "badkey"
    c.post("/api/ops/providers/kis", json={"values": {"app_secret": NEW["kis_secret2"]}})
    bodies.append(c.post("/api/ops/providers/kis/check").text)
    fake.ecos_mode = "badkey"
    bodies.append(c.post("/api/ops/providers/ecos/check").text)
    fake.datago_mode = "unauth"
    bodies.append(c.post("/api/ops/providers/datago/check").text)
    bodies.append(c.get("/api/ops/macro/catalog").text)
    bodies.append(c.post("/api/ops/macro/run", json={"ids": ["us_spx", "ecos_usdkrw", "dg_kospi"], "days": 7}).text)
    bodies.append(c.get("/api/ops/status").text)
    bodies.append(c.get("/api/settings").text)
    for b in bodies:
        no_secrets(b)
    no_secrets(caplog.text)
    no_secrets(json.dumps(db.query("SELECT * FROM provider_state"), ensure_ascii=False))
    no_secrets(json.dumps(db.query("SELECT * FROM ops_log"), ensure_ascii=False))
    # 예외 처리기도 가린다
    from stockp0.secrets import REDACTOR

    assert NEW["kis_key"] not in REDACTOR.text(f"ValueError('{NEW['kis_key']}')")


# ---------------------------------------------------------------- 7. 재시작 후 유지·암호화 키 불일치
def test_persists_across_restart_and_wrong_key(live):
    s, db, tmp = live
    c, _, _ = client(s, db, base_env())
    c.post("/api/ops/providers/kiwoom", json={"values": {"app_key": NEW["kw_key"], "secret_key": NEW["kw_secret"], "server": "mock"}})
    db.close()
    # 새 프로세스(새 DB 연결·새 앱)
    db2 = Database("sqlite", path=str(tmp / "stockapp.db"))
    try:
        c2, _, _ = client(s, db2, base_env())
        k = prov(c2.get("/api/ops/providers").json()["data"], "kiwoom")
        assert k["source"] == "screen" and k["server"] == "mock" and k["revision"] == 1
        # 다른 암호화 키로 띄우면: 풀지 못함 → 환경변수로, 경고
        c3, _, _ = client(s, db2, base_env(**{provider_keys.KEY_ENV: Fernet.generate_key().decode()}))
        k = prov(c3.get("/api/ops/providers").json()["data"], "kiwoom")
        assert k["source"] == "env" and any("풀 수 없습니다" in w for w in k["warnings"]) and not k["fields"][0]["screen_readable"]
        r = c3.post("/api/ops/providers/kiwoom", json={"values": {"app_key": "NEWKEYONLY-1234"}})
        assert r.status_code == 400 and "다시 입력" in r.json()["detail"]
        # 암호화 키 없이: 경고 + 환경변수
        e = base_env()
        e.pop(provider_keys.KEY_ENV)
        k = provider_keys.ProviderKeyStore(db2, e).status("kiwoom")
        assert k["source"] == "env" and any("암호화 키가 설정되지 않아" in w for w in k["warnings"])
        # 키 교체: 새키,옛키 → reencrypt → 새 키만으로 풀림
        new = Fernet.generate_key().decode()
        ks = provider_keys.ProviderKeyStore(db2, base_env(**{provider_keys.KEY_ENV: f"{new},{SKEY}"}))
        assert ks.reencrypt() == 2
        assert provider_keys.ProviderKeyStore(db2, base_env(**{provider_keys.KEY_ENV: new})).resolve("kiwoom").source == "screen"
        assert provider_keys.ProviderKeyStore(db2, base_env()).resolve("kiwoom").source == "env"   # 옛 키만으로는 못 풂
    finally:
        db2.close()


def test_ciphertext_bound_to_row(live):
    s, db, _ = live
    ks = provider_keys.ProviderKeyStore(db, base_env())
    ks.save("kis", {"app_key": NEW["kis_key"], "app_secret": NEW["kis_secret"], "server": "real"})
    v = db.scalar("SELECT value FROM provider_credentials WHERE provider='kis' AND field='app_key'")
    db.execute("UPDATE provider_credentials SET value=? WHERE provider='kis' AND field='app_secret'", (v,))  # 다른 칸에 옮겨 붙임
    r = ks.resolve("kis")
    assert r.source == "env" and r.warnings


# ---------------------------------------------------------------- 8. 웹 서버·수집기 반영
def test_web_reflects_immediately_and_token_reuse(live):
    s, db, _ = live
    c, fake, app = client(s, db, base_env())
    assert c.post("/api/ops/providers/kis/check").json()["data"]["result"]["auth"] == "성공(새 토큰 발급)"
    app.state.macro._last_check.clear()
    r = c.post("/api/ops/providers/kis/check").json()["data"]["result"]
    assert r["auth"] == "성공(기존 토큰 재사용)" and fake.kis_tokens == 1            # 같은 키 → 토큰 재사용
    # 너무 잦은 확인은 거절(공급처 호출 없음)
    assert c.post("/api/ops/providers/kis/check").status_code == 429 and fake.kis_tokens == 1
    # 화면에서 새 키 저장 → 다음 호출부터 새 키, 토큰도 새로
    c.post("/api/ops/providers/kis", json={"values": {"app_key": NEW["kis_key"], "app_secret": NEW["kis_secret"], "server": "real"}})
    app.state.macro._last_check.clear()
    r = c.post("/api/ops/providers/kis/check").json()["data"]["result"]
    assert r["outcome"] == "ok" and fake.kis_tokens == 2 and fake.kis_appkeys[-1] == NEW["kis_key"]
    # 매크로 조회도 같은 설정·같은 토큰
    run = c.post("/api/ops/macro/run", json={"ids": ["us_spx"], "days": 7}).json()["data"]
    assert run["indicators"][0]["status"] == "성공" and fake.kis_tokens == 2 and fake.kis_appkeys[-1] == NEW["kis_key"]
    # 마지막 확인 결과는 저장 후 '이전 설정' 으로 표시
    c.post("/api/ops/providers/kis", json={"values": {"app_secret": NEW["kis_secret2"]}})
    lc = prov(c.get("/api/ops/providers").json()["data"], "kis")["last_check"]
    assert lc["outcome"] == "ok" and lc["stale"] is True
    # 삭제 → 환경변수 키로 돌아가고 토큰 새로
    c.delete("/api/ops/providers/kis?confirm=kis")
    app.state.macro._last_check.clear()
    c.post("/api/ops/providers/kis/check")
    assert fake.kis_appkeys[-1] == ENV_KEYS["KIS_APP_KEY"] and fake.kis_tokens == 3


def test_jobs_and_collector_use_effective_keys(live, monkeypatch):
    s, db, _ = live
    env = base_env()
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    ks = provider_keys.ProviderKeyStore(db, env)
    ks.save("kiwoom", {"app_key": NEW["kw_key"], "secret_key": NEW["kw_secret"], "server": "mock"})
    # 내부 배치·명령줄이 쓰는 환경
    eff = provider_keys.effective_environ(db)
    assert eff["KIWOOM_APP_KEY"] == NEW["kw_key"] and eff["KIWOOM_ENV"] == "mock" and eff["KIS_APP_KEY"] == ENV_KEYS["KIS_APP_KEY"]
    from stockapp.live.source import LiveSource

    src = LiveSource.from_env(s, eff)
    assert src.kw.creds.app_key.reveal() == NEW["kw_key"] and src.kw.creds.env == "mock"
    # 수집기: 시작할 때 읽은 개정 번호를 상태에 남김 → 화면이 비교
    HotStore(db).set_status(state="collecting", heartbeat_s=5, cred=ks.revisions())
    c, _, _ = client(s, db, env)
    d = c.get("/api/ops/providers").json()["data"]
    kw = prov(d, "kiwoom")
    col = next(u for u in kw["used_by"] if u["process"] == "collector")
    web = next(u for u in kw["used_by"] if u["process"] == "web")
    assert col["state"] == "반영됨" and web["state"] == "즉시 반영" and d["restart_needed"] == []
    # 키를 바꾸면 수집기는 재시작 필요(자동 재시작 안 함)
    c.post("/api/ops/providers/kiwoom", json={"values": {"secret_key": "SCR-KW-SECRET-NEW1"}})
    d = c.get("/api/ops/providers").json()["data"]
    col = next(u for u in prov(d, "kiwoom")["used_by"] if u["process"] == "collector")
    assert col["state"] == "재시작 필요" and d["restart_needed"] == ["수집기(story-stock-collector)"]
    assert "자동으로 다시 시작하지 않습니다" in d["restart_note"]
    # 이 기능 이전 수집기(cred 없음) + 환경변수만 → 반영됨(환경변수)
    HotStore(db).set_status(state="collecting", heartbeat_s=5)
    d = c.get("/api/ops/providers").json()["data"]
    assert next(u for u in prov(d, "ecos")["used_by"] if u["process"] == "web")["state"] == "즉시 반영"
    assert next(u for u in prov(d, "kis")["used_by"] if u["process"] == "collector")["state"] == "반영됨(환경변수)"
    assert next(u for u in prov(d, "kiwoom")["used_by"] if u["process"] == "collector")["state"] == "재시작 필요"


def test_collector_heartbeat_records_cred(live):
    from stockapp.live.collector import Collector

    s, db, _ = live

    class Src:
        stats: dict = {}
        clock = FakeClock()

        def status(self):
            from stockapp.live.source import SourceStatus

            return SourceStatus(True, "real", False, "-")

    col = Collector(s, db, Src(), clock=FakeClock(), holidays=set(), cred_info={"kiwoom": {"source": "screen", "revision": 3}})
    col.heartbeat("idle", force=True)
    st = HotStore(db).get_status()
    assert st["cred"] == {"kiwoom": {"source": "screen", "revision": 3}} and st["started_at"]


# ---------------------------------------------------------------- 9. 연결 확인 오류 구분
def test_check_error_classification(live):
    s, db, _ = live
    c, fake, app = client(s, db, base_env())

    def chk(pid):
        app.state.macro._last_check.clear()
        return c.post(f"/api/ops/providers/{pid}/check").json()["data"]["result"]

    fake.kis_mode = "badkey"
    r = chk("kis")
    assert r["outcome"] == "auth_failed" and r["auth"] == "실패" and "실전·모의" in r["hint"]
    r = chk("kis")   # 발급 실패 직후 재발급 시도 안 함(1분 1회)
    assert r["outcome"] == "wait" and fake.kis_tokens == 0
    app.state.macro._kis_token_fail_at = 0
    fake.kis_mode = "ratelimit"
    r = chk("kis")
    assert r["outcome"] == "rate_limited" and r["auth"].startswith("성공") and r["data"] == "실패"
    fake.ecos_mode = "badkey"
    assert chk("ecos")["outcome"] == "auth_failed"
    fake.ecos_mode = "limit"
    assert chk("ecos")["outcome"] == "rate_limited"
    fake.ecos_mode = "empty"
    r = chk("ecos")
    assert r["outcome"] == "no_data" and r["auth"].startswith("성공")
    c.post("/api/ops/providers/datago", json={"values": {"service_key": NEW["datago"]}})
    fake.datago_mode = "denied"
    r = chk("datago")
    assert r["outcome"] == "permission" and "활용 신청" in r["message"] and "활용신청" in r["hint"]
    fake.datago_mode = "unauth"
    r = chk("datago")
    assert r["outcome"] == "auth_failed" and "디코딩" in r["hint"]
    fake.network_down = True
    r = chk("ecos")
    assert r["outcome"] == "network" and r["outcome_label"] == "통신 오류"
    app.state.macro._kis_token_fail_at = 0
    app.state.macro._kis = None
    assert chk("kis")["outcome"] == "network"
    fake.network_down = False
    # 키움: STOCK-03 부터 웹 서버는 키움 토큰을 발급하지 않고 수집기 기록으로만 판단(CLAUDE.md, 지시 4.2)
    r = chk("kiwoom")
    assert r["outcome"] == "worker_unknown" and fake.kw_tokens == 0 and "수집기" in r["message"]
    # 마지막 확인 시각·결과가 남음
    lc = prov(c.get("/api/ops/providers").json()["data"], "ecos")["last_check"]
    assert lc["outcome"] == "network" and lc["checked_at"] and lc["stale"] is False
    no_secrets(json.dumps(db.query("SELECT check_json FROM provider_state"), ensure_ascii=False))


def test_check_blocked_in_synthetic_and_no_key(tmp_path):
    s = Settings(data_dir=str(tmp_path))
    app = create_app(s, wall=lambda: 1_000_000.0, auth_env={}, provider_env=base_env())
    app.state.macro.tr = FakeTransport(lambda *a: (_ for _ in ()).throw(AssertionError("호출하면 안 됨")))
    c = TestClient(app, raise_server_exceptions=False)
    d = c.get("/api/ops/providers").json()["data"]
    assert d["call_allowed"] is False and "합성" in d["call_blocked_reason"]
    r = c.post("/api/ops/providers/kis/check").json()["data"]["result"]
    assert r["outcome"] == "blocked"
    assert next(u for u in prov(d, "kiwoom")["used_by"] if u["process"] == "collector")["state"] == "해당 없음"
