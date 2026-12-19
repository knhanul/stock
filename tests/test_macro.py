"""운영·설정 > 매크로 데이터 연결·추출. 외부 통신 없이 가짜 응답으로 시험한다(실제 공급처 수신은 미검증)."""

from __future__ import annotations

import json
import urllib.parse
from datetime import date

import pytest

from stockp0.http import FakeTransport, HttpResponse
from stockapp import macro
from stockapp.settings import Settings

TODAY = date(2026, 12, 19)
KEYS = {"KIS_APP_KEY": "kis-app-key-123456", "KIS_APP_SECRET": "kis-secret-abcdef", "KIS_ENV": "real",
        "KIWOOM_APP_KEY": "kw-app-key-123456", "KIWOOM_SECRET_KEY": "kw-secret-abcdef", "KIWOOM_ENV": "real",
        macro.ECOS_ENV: "ECOSKEY9876543", macro.DATAGO_ENV: "dg+Key/with=chars123"}
SECRETS = ["kis-app-key-123456", "kis-secret-abcdef", "kw-app-key-123456", "kw-secret-abcdef", "ECOSKEY9876543", "dg+Key/with=chars123",
           "TOKEN-KIS-XYZ", "TOKEN-KW-XYZ", urllib.parse.quote("dg+Key/with=chars123", safe="")]


def kis_daily(code):
    if code == "SOX":
        return HttpResponse(500, {}, {"rt_cd": "1", "msg_cd": "EGW00500", "msg1": "서버 오류"})
    if code == "VIX":
        return HttpResponse(200, {}, {"rt_cd": "0", "output1": {"hts_kor_isnm": "VIX"}, "output2": []})
    rows = [{"stck_bsop_date": d, "ovrs_nmix_prpr": v, "ovrs_nmix_oprc": v, "ovrs_nmix_hgpr": v, "ovrs_nmix_lwpr": v}
            for d, v in (("20261218", "48500.12"), ("20261217", "48210.5"), ("20261101", "40000"))]  # 기간 밖 하루 섞음
    return HttpResponse(200, {}, {"rt_cd": "0", "output1": {"hts_kor_isnm": f"이름{code}"}, "output2": rows})


def make_handler(*, kis_auth_fail=False, kis_expire_once=False, ecos="ok", datago="ok"):
    state = {"expired": kis_expire_once}

    def h(method, url, headers, body):
        u = urllib.parse.urlparse(url)
        if u.path == "/oauth2/tokenP":
            if kis_auth_fail:
                return HttpResponse(403, {}, {"error_code": "EGW00103", "error_description": "유효하지 않은 AppKey입니다."})
            return HttpResponse(200, {}, {"access_token": "TOKEN-KIS-XYZ", "expires_in": 86400})
        if u.path == macro.KIS_DAILY[1]:
            q = dict(urllib.parse.parse_qsl(u.query))
            assert headers["tr_id"] == "FHKST03030100" and q["FID_PERIOD_DIV_CODE"] == "D"
            if state["expired"]:
                state["expired"] = False
                return HttpResponse(500, {}, {"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "기간이 만료된 token 입니다."})
            return kis_daily(q["FID_INPUT_ISCD"])
        if u.path == "/oauth2/token":
            return HttpResponse(200, {}, {"token": "TOKEN-KW-XYZ", "expires_dt": "20261220235959"})
        if u.path == "/api/dostk/chart":
            assert headers["api-id"] == "ka20006"
            return HttpResponse(200, {}, {"return_code": 0, "inds_dt_pole_qry": [
                {"dt": "20261218", "cur_prc": "515048", "open_pric": "514000", "high_pric": "516000", "low_pric": "513000"}]})
        if u.netloc == "ecos.bok.or.kr":
            if ecos == "badkey":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
            if ecos == "empty":
                return HttpResponse(200, {}, {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
            return HttpResponse(200, {}, {"StatisticSearch": {"list_total_count": 2, "row": [
                {"TIME": "20261217", "DATA_VALUE": "1331.5", "UNIT_NAME": "원"}, {"TIME": "20261218", "DATA_VALUE": "1333.7"}]}})
        if u.netloc == "apis.data.go.kr":
            q = dict(urllib.parse.parse_qsl(u.query))
            if datago == "badkey":
                return HttpResponse(401, {}, "<OpenAPI_ServiceResponse><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>")
            assert q["serviceKey"] == KEYS[macro.DATAGO_ENV] and q["endBasDt"] == "20261220"  # endBasDt 는 '보다 작은' → 하루 뒤
            return HttpResponse(200, {}, {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": {
                "totalCount": 1, "items": {"item": [{"basDt": "20261218", "idxNm": q["idxNm"], "clpr": "746.92", "mkp": "744", "hipr": "748", "lopr": "743"}]}}}})
        raise AssertionError(f"예상 밖 호출 {url}")
    return h


def svc(env=None, settings=None, **hk):
    tr = FakeTransport(make_handler(**hk))
    s = settings or Settings(mode="live")
    stored = lambda code, a, b: [{"date": "2026-12-18", "value": 5150.35}] if code == "001" else []  # noqa: E731
    return macro.MacroService(s, environ=KEYS if env is None else env, transport=tr, today=lambda: TODAY, kiwoom_stored=stored), tr


def by_id(res):
    return {r["id"]: r for r in res["indicators"]}


def test_catalog_marks_unverified_and_keys():
    m, _ = svc(env={})
    c = m.catalog()
    assert c["periods"] == [7, 30, 90] and c["allowed"]
    assert {p["id"]: p["configured"] for p in c["providers"]} == {"kis": False, "kiwoom": False, "ecos": False, "datago": False}
    todo = {i["id"] for i in c["indicators"] if not i["ready"]}
    assert todo == {"cm_wti", "cm_brent", "cm_gold", "cm_silver", "cm_copper", "cm_natgas", "ust_2y"}
    assert all(i["code"] is None for i in c["indicators"] if not i["ready"])  # 미확인 항목에 임의 코드 없음
    assert "수익률" not in next(i for i in c["indicators"] if i["id"] == "ust_30y")["kind"].replace("가격·수익률 미확인", "")


def test_full_run_partial_failure_continues():
    m, tr = svc()
    res = m.run(list(macro.BY_ID), 30)
    r = by_id(res)
    assert res["requested"] == {"from": "2026-11-20", "to": "2026-12-19", "days": 30, "basis": "달력일"}
    assert r["us_dji"]["status"] == "성공" and r["us_dji"]["count"] == 2 and r["us_dji"]["latest"] == {"date": "2026-12-18", "value": 48500.12}
    assert r["us_dji"]["provider_label"] == "이름.DJI"
    assert r["us_sox"]["status"] == "실패" and "EGW00500" in r["us_sox"]["reason"]          # 한 지표 실패
    assert r["us_vix"]["status"] == "데이터 없음"
    assert r["us_spx"]["status"] == "성공"                                                   # 실패 뒤에도 계속
    assert r["cm_wti"]["status"] == "구현 확인 필요" and r["ust_2y"]["status"] == "구현 확인 필요"
    assert not any("FID_INPUT_ISCD=" + c in x["url"] for x in tr.calls for c in ("WTIF", "M0402", "NYGOLD"))  # 미확인 코드는 부르지 않음
    assert r["kw_kospi"]["status"] == "성공" and r["kw_kospi"]["latest"]["value"] == 5150.35   # 키움 직접 호출 꺼짐 → 수집기 자료
    assert r["kw_kosdaq"]["status"] == "데이터 없음" and "코스피(001)" in r["kw_kosdaq"]["reason"]
    assert not any("/api/dostk/" in x["url"] or x["url"].endswith("/oauth2/token") for x in tr.calls)  # 키움 토큰 발급 안 함
    assert r["ecos_usdkrw"]["status"] == "성공" and r["ecos_usdkrw"]["count"] == 2 and r["ecos_usdkrw"]["unit"] == "원"
    assert r["dg_kosdaq"]["status"] == "성공" and r["dg_kosdaq"]["latest"]["value"] == 746.92
    p = {x["id"]: x for x in res["providers"]}
    assert p["kis"]["auth"] == "성공" and p["kis"]["env"] == "실전" and p["kis"]["data"].startswith("성공")
    assert p["kiwoom"]["auth"].startswith("시도 안 함")
    assert sum(1 for x in tr.calls if x["url"].endswith("/oauth2/tokenP")) == 1           # 토큰 한 번만
    m.run(["us_dji"], 7)
    assert sum(1 for x in tr.calls if x["url"].endswith("/oauth2/tokenP")) == 1           # 다음 조회도 재사용
    blob = json.dumps(res, ensure_ascii=False) + macro.to_csv(res)
    for sec in SECRETS:
        assert sec not in blob, sec


def test_keys_missing_kis_still_works():
    env = {k: v for k, v in KEYS.items() if k not in (macro.ECOS_ENV, macro.DATAGO_ENV)}
    m, tr = svc(env=env)
    r = by_id(m.run(["us_dji", "ecos_usdkrw", "dg_kospi"], 7))
    assert r["us_dji"]["status"] == "성공"
    assert r["ecos_usdkrw"]["status"] == "키 미설정" and macro.ECOS_ENV in r["ecos_usdkrw"]["reason"]
    assert r["dg_kospi"]["status"] == "키 미설정"
    assert not any("ecos" in x["url"] or "data.go.kr" in x["url"] for x in tr.calls)


def test_auth_failures():
    m, _ = svc(kis_auth_fail=True, ecos="badkey", datago="badkey")
    res = m.run(["us_dji", "fx_usdkrw", "cm_gold", "ecos_usdkrw", "dg_kospi"], 7)
    r, p = by_id(res), {x["id"]: x for x in res["providers"]}
    assert p["kis"]["auth"] == "실패" and r["us_dji"]["status"] == "인증 실패" and r["fx_usdkrw"]["status"] == "인증 실패"
    assert r["cm_gold"]["status"] == "구현 확인 필요"
    assert r["ecos_usdkrw"]["status"] == "인증 실패" and p["ecos"]["auth"] == "실패"
    assert r["dg_kospi"]["status"] == "인증 실패" and "SERVICE_KEY" in r["dg_kospi"]["reason"]
    blob = json.dumps(res, ensure_ascii=False)
    for sec in SECRETS:
        assert sec not in blob, sec


def test_kis_token_expired_reissued_once_and_empty_ecos():
    m, tr = svc(kis_expire_once=True, ecos="empty")
    r = by_id(m.run(["us_dji", "ecos_usdkrw"], 7))
    assert r["us_dji"]["status"] == "성공"
    assert sum(1 for x in tr.calls if x["url"].endswith("/oauth2/tokenP")) == 2
    assert r["ecos_usdkrw"]["status"] == "데이터 없음" and "INFO-200" in r["ecos_usdkrw"]["reason"]


def test_kiwoom_live_switch_uses_ka20006():
    s = Settings(mode="live", macro_kiwoom_live=True)
    m, tr = svc(settings=s)
    r = by_id(m.run(["kw_kospi", "kw_kosdaq"], 7))
    assert r["kw_kospi"]["status"] == "성공" and r["kw_kospi"]["latest"] == {"date": "2026-12-18", "value": 5150.48}
    assert r["kw_kospi"]["rows"][0]["high"] == 5160.0
    bodies = [x["body"] for x in tr.calls if "/api/dostk/chart" in x["url"]]
    assert [b["inds_cd"] for b in bodies] == ["001", "101"] and bodies[0]["base_dt"] == "20261219"


def test_validation_busy_and_synthetic_block():
    m, _ = svc()
    with pytest.raises(ValueError):
        m.run(["us_dji"], 14)
    with pytest.raises(ValueError):
        m.run(["nope"], 7)
    with pytest.raises(ValueError):
        m.run([], 7)
    m._lock.acquire()
    with pytest.raises(macro.Busy):
        m.run(["us_dji"], 7)
    m._lock.release()
    syn, tr = svc(settings=Settings(mode="synthetic"))
    assert syn.catalog()["allowed"] is False
    with pytest.raises(PermissionError):
        syn.run(["us_dji"], 7)
    assert tr.calls == []


def test_csv_bom_and_failed_rows():
    m, _ = svc()
    res = m.run(["us_dji", "us_sox", "cm_wti"], 30)
    c = macro.to_csv(res)
    assert c.startswith("\ufeff")
    lines = c.lstrip("\ufeff").splitlines()
    assert lines[0].split(",") == macro.CSV_COLS
    assert any(l.startswith("한국투자증권,다우존스,.DJI,지수,미확인,2026-12-18,48500.12,") and l.endswith(",성공,") for l in lines)
    assert any(",필라델피아 반도체,SOX," in l and "실패" in l for l in lines)       # 실패한 지표도 한 줄
    assert any(",WTI 원유,,선물(후보),미확인,,," in l and "구현 확인 필요" in l for l in lines)


def test_api_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from stockapp.api import create_app
    from stockapp.settings import load

    s = load(env={}, data_dir=str(tmp_path), live_start_hhmm="09:20")
    c = TestClient(create_app(s, wall=lambda: 1_000_000.0, auth_env={}), raise_server_exceptions=False)
    cat = c.get("/api/ops/macro/catalog").json()["data"]
    assert cat["allowed"] is False and len(cat["indicators"]) == len(macro.CATALOG)   # 합성 모드: 실제 호출 차단
    assert c.post("/api/ops/macro/run", json={"ids": ["us_dji"], "days": 7}).status_code == 403
    assert c.post("/api/ops/macro/run", json={"ids": "x", "days": 7}).status_code == 400
    res = {"requested_at": 1797634618, "indicators": [{"provider_name": "한국은행 ECOS", "name": "원·달러", "code": "731Y001/0000001", "kind": "환율",
                                                       "unit": "원", "status": "성공", "rows": [{"date": "2026-12-18", "value": 1333.7}]}]}
    r = c.post("/api/ops/macro/csv", json=res)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert r.content.startswith("\ufeff".encode("utf-8")) and "원·달러" in r.content.decode("utf-8")
